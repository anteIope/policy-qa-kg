"""答案生成：拼上下文 → 调 DeepSeek → 流式输出；拒答与澄清也在这一层。

诚实边界：本模块只做「把检索到的政策原文与规则计算结果交给模型组织语言」，
不负责生成政策内容；模型被明确约束不得使用参考资料之外的信息。
"""
from __future__ import annotations

from collections.abc import Iterator

from core import config, retrieve
from core.rules import CalcResult


class StreamError(RuntimeError):
    """流式生成中途失败：调用方据此决定不把残缺内容写入历史。"""


def _client():
    from openai import OpenAI

    return OpenAI(api_key=config.API_KEY, base_url=config.API_BASE_URL)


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


def refusal_text(results: list[dict]) -> str:
    sug = suggestions(results)
    body = config.REFUSAL_TEXT
    if sug:
        body += "\n\n您是不是想问：\n" + "\n".join(f"- {s}" for s in sug)
    return body + "\n\n" + config.DISCLAIMER


def stream_answer(query: str, results: list[dict], calc: CalcResult | None = None,
                  graph_results: list[dict] | None = None) -> Iterator[str]:
    if not config.API_KEY:
        yield "服务未配置大模型密钥（DEEPSEEK_API_KEY），暂时无法生成回答。"
        return
    messages = build_messages(query, results, calc, graph_results)
    try:
        stream = _client().chat.completions.create(
            model=config.MODEL_NAME,
            messages=messages,
            temperature=config.MODEL_TEMPERATURE,
            max_tokens=config.MODEL_MAX_TOKENS,
            top_p=config.MODEL_TOP_P,
            stream=True,
        )
        for chunk in stream:
            delta = chunk.choices[0].delta.content or ""
            if delta:
                yield delta
    except Exception as exc:  # noqa: BLE001
        raise StreamError(str(exc)) from exc


def answer_once(query: str, results: list[dict], calc: CalcResult | None = None,
                graph_results: list[dict] | None = None) -> str:
    """非流式版本，供评测脚本使用。"""
    if not config.API_KEY:
        return "[未配置密钥]"
    messages = build_messages(query, results, calc, graph_results)
    r = _client().chat.completions.create(
        model=config.MODEL_NAME,
        messages=messages,
        temperature=config.MODEL_TEMPERATURE,
        max_tokens=config.MODEL_MAX_TOKENS,
        top_p=config.MODEL_TOP_P,
    )
    return r.choices[0].message.content
