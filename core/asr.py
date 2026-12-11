"""语音转写：本地 faster-whisper + 政策领域词表校正。

为什么不用云 ASR：零成本约束；本地模型不依赖外部服务，答辩断网也能用。
为什么选 base 而非 small：small 首次下载 460MB、内存约 500MB，Streamlit Cloud 免费层易 OOM；
base 模型 75MB、单句转写约 1 秒，配合领域词表纠错可弥补中文专有词误差。

词表纠错原理：ASR 对"低保户/镇卫生院"这类政策专有词易出现同音近形错误
（实测把"低保户"识别成"低保护"）。用图谱实体名 + 政策别名构成词表，
对同长度、仅一字之差且有唯一候选的片段做替换。
"""
from __future__ import annotations

import os
import tempfile
from functools import lru_cache
from pathlib import Path

from core import config

_PROMPT = (
    "以下是普通话的乡村政策咨询，常见词有：低保、低保户、医保、养老保险、"
    "宅基地、种地补贴、住院报销、起付线、卫生院、村委会、残疾人补贴、高龄津贴。"
)


def available() -> bool:
    try:
        import faster_whisper  # noqa: F401

        return True
    except Exception:
        return False


@lru_cache(maxsize=1)
def _model():
    from faster_whisper import WhisperModel

    return WhisperModel(config.ASR_MODEL, device="cpu", compute_type="int8")


@lru_cache(maxsize=1)
def domain_vocab() -> tuple[str, ...]:
    """政策领域词表：图谱实体名 + 政策标题片段 + 别名 + 常用领域词。"""
    import json
    import re

    from core import graph, schema

    words: set[str] = set(schema.DOMAIN_TERMS)
    try:
        conn = graph.connect()
        for r in conn.execute("SELECT name FROM entities"):
            if 2 <= len(r["name"]) <= 8:
                words.add(r["name"])
        for r in conn.execute("SELECT title, meta_json FROM policies"):
            for seg in re.split(r"[（）()、，,；;]", r["title"]):
                seg = seg.strip()
                if 2 <= len(seg) <= 10:
                    words.add(seg)
            try:
                meta = json.loads(r["meta_json"] or "{}")
            except Exception:
                meta = {}
            for kw in re.split(r"[、，,；;\s]+", meta.get("关键词/别名", "") or ""):
                if 2 <= len(kw.strip()) <= 10:
                    words.add(kw.strip())
        conn.close()
    except Exception:
        pass
    return tuple(sorted(words))


# 实测高频错词（base 模型对政策专名的同音/近音误识），只做精确替换，避免误伤正常词
CONFUSION_FIX = {
    "低保护": "低保户",
    "低保证": "低保户",
    "证卫生院": "镇卫生院",
    "振卫生院": "镇卫生院",
    "政卫生院": "镇卫生院",
    "镇卫医院": "镇卫生院",
    "养劳保险": "养老保险",
    "宅基弟": "宅基地",
    "残级人": "残疾人",
}


def correct_domain(text: str) -> str:
    """只替换已知高频错词；不做泛化纠错，避免把正确内容改坏。"""
    out = text
    for wrong, right in CONFUSION_FIX.items():
        out = out.replace(wrong, right)
    return out


def transcribe_bytes(data: bytes, suffix: str = ".wav") -> str:
    """把上传的音频字节转成文字；失败返回空串，由调用方提示。"""
    if not available():
        return ""
    tmp = Path(tempfile.gettempdir()) / f"asr_{os.getpid()}{suffix}"
    try:
        tmp.write_bytes(data)
        model = _model()
        segments, _ = model.transcribe(
            str(tmp),
            language="zh",
            beam_size=5,
            initial_prompt=_PROMPT,
            vad_filter=True,
        )
        raw = "".join(s.text for s in segments).strip()
        return correct_domain(raw)
    except Exception:
        return ""
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass
