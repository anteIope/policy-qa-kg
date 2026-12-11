"""Streamlit 单页问答界面：纯政策问答，无地图、无村情简介。

运行：streamlit run app/main.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# 云端 Secrets → 环境变量（必须在 core.config 导入前完成，config 在导入时读取环境变量）
try:
    for _k in ("LLM_PROVIDER", "ZHIPU_API_KEY", "ZHIPU_MODEL", "DEEPSEEK_API_KEY", "LOCAL_MODEL"):
        if _k in st.secrets and not os.getenv(_k):
            os.environ[_k] = str(st.secrets[_k])
except Exception:
    pass

from core import config, generate, graph, llm, retrieve, rules  # noqa: E402

st.set_page_config(page_title="政策问答助手", page_icon="📋", layout="centered",
                   initial_sidebar_state="collapsed")

QUICK = ["看病怎么报销", "老了能领多少钱", "低保怎么申请", "种地补贴怎么办", "盖房怎么审批"]

ENTITY_LABEL = {"population": "适用人群", "facility": "机构等级", "event": "事项",
                "material": "材料", "agency": "机构", "policy": "政策", "clause": "条款"}


@st.cache_resource(show_spinner="首次启动：正在准备政策知识库…")
def warm_up() -> bool:
    from core import bootstrap, vectorstore

    bootstrap.ensure_ready()
    vectorstore.get_collection()
    vectorstore.get_model()
    return True


@st.cache_data(ttl=3600, show_spinner=False)
def cached_retrieve(q: str) -> dict:
    return retrieve.retrieve(q)


def _source_block(r: dict, tag: str = "") -> None:
    st.markdown(f"**{r['file']} · {r['number']}、{r['heading']}**{tag}")
    st.caption(r["text"][:220] + ("…" if len(r["text"]) > 220 else ""))


def render_evidence(res: dict) -> None:
    with st.expander("📄 查看检索到的政策原文"):
        if not res["results"]:
            st.caption("没有检索到相关条款。")
            return
        for r in res["results"]:
            _source_block(r)
            st.divider()
        if res.get("graph_results"):
            st.markdown("**知识图谱关联条款**")
            for r in res["graph_results"]:
                _source_block(r, " ｜图谱")
                st.divider()


def render_graph_panel(res: dict) -> None:
    if not res["results"]:
        return
    cid = res["results"][0]["clause_id"]
    ents = graph.get_clause_entities(cid)
    if not ents:
        return
    with st.expander("🔗 知识图谱关联"):
        groups: dict[str, list[str]] = {}
        for e in ents:
            groups.setdefault(e["etype"], []).append(e["name"])
        for et, names in groups.items():
            st.markdown(f"- **{ENTITY_LABEL.get(et, et)}**：{'、'.join(names)}")


def main() -> None:
    st.markdown(
        """
        <style>
        .block-container {max-width: 820px; padding-top: 2rem;}
        .big .stMarkdown p, .big .stMarkdown li {font-size: 18px !important; line-height: 1.8 !important;}
        .big .stButton button {min-height: 46px; font-size: 16px;}
        </style>
        """,
        unsafe_allow_html=True,
    )

    c1, c2 = st.columns([3, 1])
    with c1:
        st.title("政策问答助手")
        st.caption("只依据本地政策文件回答；找不到就说不知道，金额由规则引擎计算。")
        st.caption(f"回答引擎：{llm.describe()}")
    with c2:
        big = st.toggle("大字模式", value=False)

    if big:
        st.markdown('<div class="big">', unsafe_allow_html=True)

    if "messages" not in st.session_state:
        st.session_state.messages = [
            {"role": "assistant",
             "content": "您好，想咨询哪项政策？可以直接用大白话问，比如“看病能报多少”。"}
        ]

    warm_up()
    chat_box = st.container(height=460)
    with chat_box:
        for m in st.session_state.messages:
            with st.chat_message(m["role"]):
                st.markdown(m["content"])
                if m.get("evidence"):
                    render_evidence(m["evidence"])
                    render_graph_panel(m["evidence"])

    cols = st.columns(len(QUICK))
    for i, q in enumerate(QUICK):
        if cols[i].button(q, use_container_width=True, key=f"quick_{i}"):
            st.session_state.pending = q
            st.rerun()

    prompt = st.chat_input("例如：低保户在镇卫生院住院花800能报多少？")
    if "pending" in st.session_state:
        prompt = st.session_state.pop("pending")
    if not prompt:
        return

    st.session_state.messages.append({"role": "user", "content": prompt})
    with chat_box:
        with st.chat_message("user"):
            st.markdown(prompt)
        with st.chat_message("assistant"):
            res = cached_retrieve(prompt)
            calc = rules.compute(prompt) if res["intent"] == "amount" else None

            if res["should_refuse"] and not (calc and calc.applicable):
                text = generate.refusal_text(res["results"])
                st.markdown(text)
                st.session_state.messages.append({"role": "assistant", "content": text})
                return

            placeholder = st.empty()
            buf = ""
            try:
                if calc and calc.applicable:
                    buf = calc.to_text() + "\n\n"
                    placeholder.markdown(buf + "▌")
                for chunk in generate.stream_answer(
                    prompt, res["results"], calc, res.get("graph_results")
                ):
                    buf += chunk
                    placeholder.markdown(buf + "▌")
                placeholder.markdown(buf)
            except generate.StreamError:
                placeholder.error("生成中断，请重试。本次回答未保存。")
                return

            evidence = {
                "results": res["results"],
                "graph_results": res.get("graph_results", []),
            }
            render_evidence(evidence)
            render_graph_panel(evidence)
            st.session_state.messages.append(
                {"role": "assistant", "content": buf, "evidence": evidence}
            )

    if big:
        st.markdown("</div>", unsafe_allow_html=True)


if __name__ == "__main__":
    main()
