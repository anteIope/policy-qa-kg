"""全局配置：模型、检索、路径、提示词。

原则：所有可调参数集中在此，代码里不出现魔法数字。
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# ---------- 路径 ----------
POLICY_DIR = ROOT / "data" / "policies"
KG_DB = ROOT / "data" / "kg" / "kg.sqlite"
VECTOR_DIR = ROOT / "data" / "kg" / "index"
EVAL_SET = ROOT / "data" / "eval" / "questions.jsonl"
RULE_CSV = ROOT / "data" / "kg" / "reimburse_rules.csv"

# ---------- 大模型 ----------
# LLM_PROVIDER 可选：auto / local / glm / deepseek / none
#   auto     —— 按 glm → deepseek → local → none 的顺序取第一个可用的
#   local    —— 本地 transformers 推理（完全离线，CPU 上较慢）
#   glm      —— 智谱 GLM-4-Flash 免费接口（需注册获取 ZHIPU_API_KEY）
#   deepseek —— DeepSeek 付费接口（需 DEEPSEEK_API_KEY）
#   none     —— 不调用任何模型，用抽取式模板直接展示条款原文与规则计算结果
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "auto")

API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
API_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")
MODEL_NAME = "deepseek-chat"

ZHIPU_API_KEY = os.getenv("ZHIPU_API_KEY", "")
ZHIPU_BASE_URL = "https://open.bigmodel.cn/api/paas/v4"
# 主型号 + 免费备用型号链：主型号限流（429/1305）时自动降级
ZHIPU_MODEL = os.getenv("ZHIPU_MODEL", "glm-4-flash-250414")
ZHIPU_FALLBACKS = [ZHIPU_MODEL, "glm-4-flash-250414", "glm-4-flash", "glm-4.7-flash"]

LOCAL_MODEL = os.getenv("LOCAL_MODEL", "Qwen/Qwen2.5-1.5B-Instruct")
LOCAL_MAX_NEW_TOKENS = 500

# ---------- 语音转写 ----------
ASR_MODEL = os.getenv("ASR_MODEL", "base")   # faster-whisper 模型：base（75MB，快）/ small（460MB，准）
ASR_ENABLED = os.getenv("ASR_ENABLED", "1") == "1"

MODEL_TEMPERATURE = 0.1
MODEL_MAX_TOKENS = 900
MODEL_TOP_P = 0.9

# ---------- Embedding ----------
# bge-small-zh-v1.5：中文小模型，95MB，本地运行
EMBEDDING_MODEL = "BAAI/bge-small-zh-v1.5"
# bge 官方建议：检索类 query 加指令前缀，文档侧不加
BGE_QUERY_INSTRUCTION = "为这个句子生成表示以用于检索相关文章："

# ---------- 检索 ----------
VECTOR_TOP_K = 12         # 向量召回条数（先多召，再融合重排）
BM25_TOP_K = 8
FINAL_TOP_K = 5           # 最终交给模型/展示的条款数
# 余弦距离（1 - cos），越小越相关。初始值，由 scripts/evaluate.py 校准
SIMILARITY_THRESHOLD = 0.52
RRF_K = 60                # RRF 融合常数
WEIGHT_VECTOR = 0.35
WEIGHT_BM25 = 0.25
WEIGHT_ENTITY = 0.25
WEIGHT_INTENT = 0.15
WEIGHT_HEADING = 0.0
WEIGHT_HEADING_LOCKED = 0.50  # 仅在"政策锁定"生效时启用的标题对齐权重
WEIGHT_POLICY = 0.0
WEIGHT_POLICY_STRONG = 0.0
# 问句明确点名单一政策的"材料/流程/机构"时，把候选锁定在该政策内（硬约束，防跨政策误答）
POLICY_LOCK_FOR_PROCEDURAL = True
GRAPH_FACTOR = 0.85       # 图扩展候选的权重系数，<1 表示只作补充证据
BM25_MIN_EVIDENCE = 2.0   # 拒答判定：BM25 低于该值视为无有效命中
BM25_USE_HEADING = False  # 关键词通道是否并入章节标题（并入会抬高单条款、压低复合题覆盖）
QUERY_INTENT_EXPANSION = False  # 意图驱动查询扩展（实测会稀释查询，默认关闭）

# ---------- 切块 ----------
CLAUSE_MIN_CHARS = 12     # 短于该长度的小节标题不单独成块

# ---------- 生成 ----------
SYSTEM_PROMPT = """你是乡村便民政策问答助手，只依据<参考资料>回答村民的问题。规则：

1. 只能使用参考资料中的信息，不得使用常识补全，不得编造金额、比例、日期、材料清单。
2. 金额、比例、天数、起付线等数字必须原样摘录参考资料中的写法，禁止自行计算、换算或四舍五入。
3. 每条结论后用（依据：文件名 · 条款标题）标注出处。
4. 村民可能用大白话提问，用通俗中文回答，关键数字用**加粗**。
5. 参考资料不足以回答时，不要猜测，直接说明"当前政策文件中未找到相关信息"，并列出 2-3 个可能想问的相关问题。
6. 回答结构：先给结论，再给条件/材料/流程（如有），最后一句免责声明。

参考资料的每一条都带有【来源：文件名 · 条款标题】，引用时照抄该标注。
"""
DISCLAIMER = "（以上信息仅供参考，具体执行以当地主管部门解释为准）"

# ---------- 拒答话术 ----------
REFUSAL_TEXT = "当前政策文件中没有找到与您问题相关的内容。"
