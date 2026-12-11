"""大模型提供方抽象：一处切换，四种后端。

设计动机：政策问答的核心价值在检索与结构化，不应被"用哪家的 API"绑定。
因此把生成层做成可替换后端，答辩演示可用本地模型或免费接口，零成本也能跑通。

可选后端（环境变量 LLM_PROVIDER）：
    auto     按 glm → deepseek → local → none 顺序取第一个可用
    glm      智谱 GLM-4-Flash（免费，OpenAI 兼容）
    deepseek DeepSeek（付费）
    local    本地 transformers 推理（离线，CPU 较慢）
    none     不调用模型，走抽取式模板
"""
from __future__ import annotations

import os
from collections.abc import Iterator
from functools import lru_cache

from core import config

ORIGIN_MARK = {"glm": "GLM", "deepseek": "DeepSeek", "local": "本地模型", "none": "模板抽取"}


def zhipu_available() -> bool:
    return bool(config.ZHIPU_API_KEY)


def deepseek_available() -> bool:
    return bool(config.API_KEY)


@lru_cache(maxsize=1)
def local_model_cached() -> bool:
    """本地模型是否已下载到 HF 缓存（只查缓存目录，不联网）。"""
    model = config.LOCAL_MODEL
    hub = os.path.expanduser("~/.cache/huggingface/hub")
    key = "models--" + model.replace("/", "--")
    return os.path.isdir(os.path.join(hub, key))


def resolve_provider() -> str:
    p = (config.LLM_PROVIDER or "auto").lower()
    if p in ORIGIN_MARK:
        return p
    if zhipu_available():
        return "glm"
    if deepseek_available():
        return "deepseek"
    if local_model_cached():
        return "local"
    return "none"


def describe() -> str:
    p = resolve_provider()
    return f"{p}（{ORIGIN_MARK[p]}）"


def _openai_client(kind: str):
    from openai import OpenAI

    if kind == "glm":
        return OpenAI(api_key=config.ZHIPU_API_KEY, base_url=config.ZHIPU_BASE_URL)
    return OpenAI(api_key=config.API_KEY, base_url=config.API_BASE_URL)


@lru_cache(maxsize=1)
def _load_local():
    from transformers import AutoModelForCausalLM, AutoTokenizer

    tok = AutoTokenizer.from_pretrained(config.LOCAL_MODEL)
    model = AutoModelForCausalLM.from_pretrained(config.LOCAL_MODEL, dtype="auto")
    model.eval()
    return tok, model


def stream_chat(messages: list[dict], max_tokens: int | None = None) -> Iterator[str]:
    kind = resolve_provider()
    if kind == "none":
        raise RuntimeError("no_llm")

    if kind in ("glm", "deepseek"):
        client = _openai_client(kind)
        if kind == "glm":
            models = list(dict.fromkeys(config.ZHIPU_FALLBACKS))
        else:
            models = [config.MODEL_NAME]

        yielded = False
        last_err: Exception | None = None
        for model in models:
            try:
                stream = client.chat.completions.create(
                    model=model,
                    messages=messages,
                    temperature=config.MODEL_TEMPERATURE,
                    max_tokens=max_tokens or config.MODEL_MAX_TOKENS,
                    top_p=config.MODEL_TOP_P,
                    stream=True,
                )
                for chunk in stream:
                    delta = chunk.choices[0].delta
                    text = getattr(delta, "content", None) or ""
                    # 混合思考模型可能只返回 reasoning_content，正文为空 → 换下一个型号
                    if text:
                        yielded = True
                        yield text
                if yielded:
                    return
                last_err = RuntimeError(f"{model} 未返回正文内容")
                continue
            except Exception as exc:  # noqa: BLE001
                last_err = exc
                # 已产出部分内容则不再换型号，避免重复输出
                if yielded:
                    raise
                if kind == "glm" and ("429" in str(exc) or "1305" in str(exc) or "访问量" in str(exc)):
                    continue
                raise
        if last_err:
            raise last_err
        return

    # 本地 transformers：用 TextIteratorStreamer 做流式
    import threading

    from transformers import TextIteratorStreamer

    tok, model = _load_local()
    text = tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
    inputs = tok(text, return_tensors="pt")
    streamer = TextIteratorStreamer(tok, skip_prompt=True, skip_special_tokens=True)
    kwargs = dict(
        **inputs,
        streamer=streamer,
        max_new_tokens=max_tokens or config.LOCAL_MAX_NEW_TOKENS,
        do_sample=False,
        repetition_penalty=1.05,
    )
    thread = threading.Thread(target=model.generate, kwargs=kwargs, daemon=True)
    thread.start()
    for piece in streamer:
        if piece:
            yield piece
    thread.join(timeout=1)


def complete(messages: list[dict], max_tokens: int | None = None) -> str:
    return "".join(stream_chat(messages, max_tokens=max_tokens))
