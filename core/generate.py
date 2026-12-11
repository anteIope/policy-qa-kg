"""答案生成：拼上下文 → 调可切换的大模型 → 流式输出；拒答、澄清、无模型兜底。

三种输出路径：
1. 有可用模型（GLM / DeepSeek / 本地）：模型只负责组织语言；
2. 无模型（provider=none）：抽取式模板，直接摘录条款原文 + 规则计算结果，绝不编造；
3. 拒答：检索证据不足或问题不在政策领域。
"""
from __future__ import annotations

import re
from collections.abc import Iterator

from core import config, llm, retrieve
from core.rules import CalcResult


class StreamError(RuntimeError):
    """流式生成中途失败：调用方据此决定不把残缺内容写入历史。"""


def suggestions(results: list[dict], limit: int = 3) -> list[str]:
    out: list[str] = []
    for r in results:
        q = f"{r['heading']}怎么规定的？"
        if q not in out:
            out.append(q)
        if len(out) >= limit:
            break
    return out


def build_messages(query: str, results: list[dict], calc: CalcResult | None,
                   graph_results: list[dict] | None = None) -> list[dict]:
    context = retrieve.format_context(results, graph_results)
    extra = ""
    if calc and calc.applicable:
        extra = (
            "\n\n【规则引擎计算结果（确定性计算，可直接引用，不要自行重算）】\n"
            + calc.to_text()
        )
    user = f"<参考资料>\n{context}{extra}\n</参考资料>\n\n村民问题：{query}"
    return [
        {"role": "system", "content": config.SYSTEM_PROMPT},
        {"role": "user", "content": user},
    ]


DEFAULT_SUGGESTIONS = ["医保怎么报销？", "低保怎么申请？", "养老金怎么领？"]


def refusal_text(res) -> str:
    """res 可以是检索结果 dict，也可以直接是 results 列表（向后兼容）。"""
    if isinstance(res, dict):
        results = res.get("results", [])
        in_domain = res.get("has_domain_signal", True)
    else:
        results, in_domain = res, True
    # 完全不沾政策领域时，别拿检索到的无关条款凑建议
    sug = suggestions(results) if in_domain else DEFAULT_SUGGESTIONS
    body = config.REFUSAL_TEXT
    if sug:
        body += "\n\n您是不是想问：\n" + "\n".join(f"- {s}" for s in sug)
    return body + "\n\n" + config.DISCLAIMER


def _sentences(text: str) -> list[str]:
    parts = re.split(r"[。；\n]", text)
    return [p.strip(" ，、") for p in parts if len(p.strip()) > 6]


def extractive_answer(query: str, results: list[dict], calc: CalcResult | None) -> str:
    """无大模型时的兜底：只摘录原文、只引用规则计算结果，不做改写或推断。"""
    blocks: list[str] = []
    if calc and calc.applicable:
        blocks.append(calc.to_text())

    keywords = re.findall(r"[\u4e00-\u9fa5]{2,}", query)
    for r in results[:2]:
        picked: list[str] = []
        for s in _sentences(r["text"]):
            if any(k in s for k in keywords) or re.search(r"\d", s):
                picked.append(s)
            if len(picked) >= 3:
                break
        if not picked:
            picked = _sentences(r["text"])[:2]
        if picked:
            body = "；".join(picked) + "。"
            blocks.append(f"**{r['file']} · {r['number']}、{r['heading']}**：{body}")

    if not blocks:
        return config.REFUSAL_TEXT + "\n\n" + config.DISCLAIMER

    return "根据本村政策文件，相关内容如下：\n\n" + "\n\n".join(blocks) + "\n\n" + config.DISCLAIMER


def stream_answer(query: str, results: list[dict], calc: CalcResult | None = None,
                  graph_results: list[dict] | None = None) -> Iterator[str]:
    if llm.resolve_provider() == "none":
        yield extractive_answer(query, results, calc)
        return
    messages = build_messages(query, results, calc, graph_results)
    try:
        for piece in llm.stream_chat(messages):
            yield piece
    except Exception as exc:  # noqa: BLE001
        raise StreamError(str(exc)) from exc


def answer_once(query: str, results: list[dict], calc: CalcResult | None = None,
                graph_results: list[dict] | None = None) -> str:
    """非流式版本，供评测脚本使用。"""
    if llm.resolve_provider() == "none":
        return extractive_answer(query, results, calc)
    return "".join(stream_answer(query, results, calc, graph_results))
