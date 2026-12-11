"""Streamlit 单页问答界面（DeepSeek 风格：极简、居中、对话优先、移动端友好）。

运行：streamlit run app/main.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# 云端 Secrets → 环境变量（必须在 core.config 导入前完成）
try:
    for _k in ("LLM_PROVIDER", "ZHIPU_API_KEY", "ZHIPU_MODEL", "DEEPSEEK_API_KEY", "LOCAL_MODEL"):
        if _k in st.secrets and not os.getenv(_k):
            os.environ[_k] = str(st.secrets[_k])
except Exception:
    pass

from core import asr, config, generate, graph, llm, retrieve, rules  # noqa: E402

st.set_page_config(page_title="乡村政策助手", page_icon="💬", layout="centered",
                   initial_sidebar_state="collapsed")

QUICK = [
    ("看病怎么报销？", "医保住院、门诊比例"),
    ("养老金能领多少？", "缴费档次与测算"),
    ("低保怎么申请？", "条件、材料、流程"),
    ("种地补贴有哪些？", "补贴项目与标准"),
]

ENTITY_LABEL = {"population": "适用人群", "facility": "机构等级", "event": "事项",
                "material": "材料", "agency": "机构", "policy": "政策", "clause": "条款"}

CSS = """
<style>
:root{
  --fg:#1f2328; --muted:#6b7280; --line:#ececf0; --soft:#f7f7f8;
  --accent:#4d6bfe; --accent-soft:#eef2ff;
}
[data-testid="stHeader"],[data-testid="stToolbar"],[data-testid="stDecoration"]{display:none!important;}
[data-testid="stAppViewContainer"]{background:#fff;}
footer{visibility:hidden;}
.block-container{max-width:820px;padding:1.2rem 16px 130px!important;}
html,body,[class*="css"]{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif;color:var(--fg);}

.brand{display:flex;align-items:center;gap:10px;padding:6px 0 2px;}
.brand .dot{width:26px;height:26px;border-radius:9px;background:linear-gradient(135deg,#4d6bfe,#7c9bff);
  display:flex;align-items:center;justify-content:center;color:#fff;font-size:13px;font-weight:600;}
.brand .name{font-size:16px;font-weight:600;letter-spacing:.2px;}
.brand .sub{font-size:12px;color:var(--muted);margin-left:2px;}
.pill{display:inline-block;padding:3px 9px;border-radius:999px;background:var(--soft);
  color:var(--muted);font-size:12px;border:1px solid var(--line);}

.welcome{text-align:center;padding:34px 0 10px;}
.welcome h1{font-size:26px;font-weight:600;margin:0 0 10px;letter-spacing:-.3px;}
.welcome p{color:var(--muted);font-size:14px;margin:0;line-height:1.7;}

[data-testid="stChatMessage"]{background:transparent;border:none;padding:2px 0;gap:0;}
[data-testid="stChatMessage"] [data-testid="chatAvatarIcon-user"],
[data-testid="stChatMessage"] [data-testid="chatAvatarIcon-assistant"]{display:none;}
[data-testid="stChatMessage"] .stMarkdown{font-size:15px;line-height:1.8;}
[data-testid="stChatMessage"]:has([data-testid="chatAvatarIcon-assistant"]) .stMarkdown{
  background:var(--soft);border-radius:16px 16px 16px 4px;padding:12px 16px;}
[data-testid="stChatMessage"]:has([data-testid="chatAvatarIcon-user"]){flex-direction:row-reverse;}
[data-testid="stChatMessage"]:has([data-testid="chatAvatarIcon-user"]) .stMarkdown{
  background:var(--accent-soft);border-radius:16px 16px 4px 16px;padding:10px 16px;margin-left:auto;}

[data-testid="stChatInput"]{border-radius:18px!important;border:1px solid var(--line)!important;
  box-shadow:0 6px 24px rgba(17,24,39,.07);background:#fff;}
[data-testid="stChatInput"] textarea{font-size:15px;}
[data-testid="stBottom"]{background:#fff;}

.stButton>button{width:100%;border-radius:14px;border:1px solid var(--line);background:#fff;
  color:var(--fg);text-align:left;padding:12px 14px;min-height:56px;font-size:14px;line-height:1.45;
  white-space:normal;transition:all .15s ease;}
.stButton>button:hover{border-color:var(--accent);color:var(--accent);background:#f8faff;}

[data-testid="stExpander"]{border:1px solid var(--line);border-radius:14px;background:#fff;}
[data-testid="stExpander"] summary{font-size:13px;color:var(--muted);}
[data-testid="stCaptionContainer"]{color:var(--muted);}

.jump{position:fixed;right:22px;bottom:108px;width:38px;height:38px;border-radius:50%;
  background:#fff;border:1px solid var(--line);box-shadow:0 4px 16px rgba(17,24,39,.10);
  display:flex;align-items:center;justify-content:center;color:var(--muted);
  text-decoration:none!important;font-size:16px;z-index:999;}
.jump:hover{color:var(--accent);border-color:var(--accent);}
.asrcard{border:1px solid var(--line);border-radius:16px;padding:12px 14px 4px;background:#fcfcfe;}

@media (max-width:640px){
  .block-container{padding:0.6rem 12px 120px!important;}
  .welcome h1{font-size:22px;}
  .welcome{padding:22px 0 8px;}
  [data-testid="stChatMessage"] .stMarkdown{font-size:15px;line-height:1.75;}
  .brand .sub{display:none;}
  .stButton>button{min-height:52px;padding:11px 13px;font-size:14px;}
}
</style>
"""


@st.cache_resource(show_spinner="正在准备政策知识库…")
def warm_up() -> bool:
    from core import bootstrap, vectorstore

    bootstrap.ensure_ready()
    vectorstore.get_collection()
    vectorstore.get_model()
    return True


@st.cache_data(ttl=3600, show_spinner=False)
def cached_retrieve(q: str) -> dict:
    return retrieve.retrieve(q)


def render_evidence(res: dict) -> None:
    with st.expander("查看政策原文与图谱关联"):
        for r in res["results"]:
            st.markdown(f"**{r['file']} · {r['number']}、{r['heading']}**")
            st.caption(r["text"][:240] + ("…" if len(r["text"]) > 240 else ""))
        if res.get("graph_results"):
            st.markdown("**知识图谱关联条款**")
            for r in res["graph_results"]:
                st.caption(f"{r['file']} · {r['number']}、{r['heading']}")
        if res["results"]:
            ents = graph.get_clause_entities(res["results"][0]["clause_id"])
            if ents:
                groups: dict[str, list[str]] = {}
                for e in ents:
                    groups.setdefault(e["etype"], []).append(e["name"])
                line = " · ".join(f"{ENTITY_LABEL.get(k, k)}：{'、'.join(v)}" for k, v in groups.items())
                st.caption(line)


def main() -> None:
    st.markdown(CSS, unsafe_allow_html=True)

    top_l, top_r = st.columns([3, 1])
    with top_l:
        st.markdown(
            '<div class="brand"><div class="dot">政</div>'
            '<div><div class="name">乡村政策助手</div>'
            '<div class="sub">面向乡村的 AI 政策问答 · 只依据本地政策文件回答</div></div></div>',
            unsafe_allow_html=True,
        )
    with top_r:
        st.markdown(f'<div style="text-align:right;padding-top:6px">'
                    f'<span class="pill">{llm.describe()}</span></div>', unsafe_allow_html=True)

    if "messages" not in st.session_state:
        st.session_state.messages = []

    warm_up()

    if not st.session_state.messages:
        st.markdown(
            '<div class="welcome"><h1>有什么政策问题，直接问</h1>'
            '<p>用大白话就行，比如“住院花八千能报多少”。'
            '金额由规则引擎计算，答案都能追溯到具体条款。</p></div>',
            unsafe_allow_html=True,
        )
        c1, c2 = st.columns(2)
        for i, (q, hint) in enumerate(QUICK):
            col = c1 if i % 2 == 0 else c2
            with col:
                if st.button(f"{q}\n{hint}", key=f"quick_{i}"):
                    st.session_state.pending = q.replace("\n", "")
                    st.rerun()

    chat_box = st.container()
    with chat_box:
        for m in st.session_state.messages:
            with st.chat_message(m["role"]):
                st.markdown(m["content"])
                if m.get("evidence"):
                    render_evidence(m["evidence"])

    st.markdown('<div id="chat-end"></div>', unsafe_allow_html=True)
    if st.session_state.messages:
        st.markdown('<a class="jump" href="#chat-end" aria-label="回到底部">↓</a>',
                    unsafe_allow_html=True)

    # 语音识别结果确认（识别可能有误，允许改完再发）
    if st.session_state.get("asr_text"):
        with st.container(border=True):
            st.caption("语音识别结果，可直接修改后发送")
            edited = st.text_area(
                "识别结果", value=st.session_state.asr_text, key="asr_edit",
                label_visibility="collapsed", height=80,
            )
            b1, b2 = st.columns([1, 1])
            if b1.button("发送", key="asr_send", type="primary", use_container_width=True):
                st.session_state.pending = (edited or "").strip()
                st.session_state.pop("asr_text", None)
                st.rerun()
            if b2.button("取消", key="asr_cancel", use_container_width=True):
                st.session_state.pop("asr_text", None)
                st.rerun()

    if st.session_state.pop("asr_error", False):
        st.warning("没听清，请靠近麦克风再说一次，或直接打字。")

    value = st.chat_input(
        "发送消息，或点右侧麦克风说话",
        accept_audio=asr.available() and config.ASR_ENABLED,
    )
    prompt = ""
    audio = None
    if isinstance(value, str):
        prompt = value
    elif value is not None:
        prompt = (getattr(value, "text", "") or "").strip()
        audio = getattr(value, "audio", None)

    if audio is not None:
        text = asr.transcribe_bytes(audio.getvalue())
        if text:
            st.session_state.asr_text = text
        else:
            st.session_state.asr_error = True
        st.rerun()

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
                text = generate.refusal_text(res)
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

            evidence = {"results": res["results"], "graph_results": res.get("graph_results", [])}
            render_evidence(evidence)
            st.session_state.messages.append(
                {"role": "assistant", "content": buf, "evidence": evidence}
            )


if __name__ == "__main__":
    main()
