"""混合检索：查询理解 → 向量召回 + BM25 召回 → RRF 融合 → 图谱扩展 → 重排。

BM25 用纯标准库实现（中文按相邻二元组切词，数字整体成词），不引入额外依赖。
图扩展只补"共享人群/机构/事项"的条款，避免同一份文件无差别扩散。
"""
from __future__ import annotations

import math
import re
from collections import Counter

from core import config, graph, schema, vectorstore

PUNCT_RE = re.compile(r"[^\u4e00-\u9fa5a-zA-Z0-9%.]+")
NUM_RE = re.compile(r"\d+(?:\.\d+)?%?")
CJK_RE = re.compile(r"[\u4e00-\u9fa5]+")


def tokenize(text: str) -> list[str]:
    text = text.lower()
    tokens: list[str] = []
    tokens.extend(NUM_RE.findall(text))
    for seg in CJK_RE.findall(PUNCT_RE.sub(" ", text)):
        if len(seg) == 1:
            tokens.append(seg)
        else:
            tokens.extend(seg[i : i + 2] for i in range(len(seg) - 1))
    tokens.extend(re.findall(r"[a-z]{2,}", text))
    return tokens


class BM25:
    def __init__(self, docs: list[dict], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.docs = docs
        self.tokens = [tokenize(d.get("bm_text") or d["text"]) for d in docs]
        self.lens = [len(t) for t in self.tokens]
        self.avgdl = sum(self.lens) / max(len(self.lens), 1)
        self.tf = [Counter(t) for t in self.tokens]
        df: Counter = Counter()
        for t in self.tokens:
            for w in set(t):
                df[w] += 1
        n = len(docs)
        self.idf = {w: math.log(1 + (n - c + 0.5) / (c + 0.5)) for w, c in df.items()}
        self.n = n

    def search(self, query: str, k: int = 8) -> list[tuple[int, float]]:
        q = tokenize(query)
        scores: list[tuple[int, float]] = []
        for i in range(self.n):
            s = 0.0
            for w in q:
                if w not in self.tf[i]:
                    continue
                f = self.tf[i][w]
                s += (
                    self.idf.get(w, 0.0)
                    * f
                    * (self.k1 + 1)
                    / (f + self.k1 * (1 - self.b + self.b * self.lens[i] / self.avgdl))
                )
            if s > 0:
                scores.append((i, s))
        scores.sort(key=lambda x: -x[1])
        return scores[:k]


_policy_terms: dict[str, set[str]] | None = None


_GENERIC_TERMS = {"政策", "办法", "管理", "制度", "规定", "通知", "意见", "实施", "细则", "方案"}


def policy_keywords() -> dict[str, set[str]]:
    """每份政策的主题词：标题分词 + 元数据里的「关键词/别名」，过滤泛化词。"""
    global _policy_terms
    if _policy_terms is not None:
        return _policy_terms
    import json

    out: dict[str, set[str]] = {}
    conn = graph.connect()
    for r in conn.execute("SELECT title, meta_json FROM policies"):
        terms: set[str] = set()
        for seg in re.split(r"[（）()、，,；;]", r["title"]):
            seg = seg.strip()
            if len(seg) >= 2 and seg not in _GENERIC_TERMS:
                terms.add(seg)
        try:
            meta = json.loads(r["meta_json"] or "{}")
        except Exception:
            meta = {}
        for kw in re.split(r"[、，,；;\s]+", meta.get("关键词/别名", "") or ""):
            kw = kw.strip()
            if len(kw) >= 2 and kw not in _GENERIC_TERMS:
                terms.add(kw)
        out[r["title"]] = terms
    conn.close()
    _policy_terms = out
    return out


def _policy_match(query: str, policy_title: str) -> float:
    terms = policy_keywords().get(policy_title, set())
    return 1.0 if any(t in query for t in terms) else 0.0


def matched_policies(query: str) -> set[str]:
    return {t for t, terms in policy_keywords().items() if any(x in query for x in terms)}


_bm25_index: BM25 | None = None


def get_bm25() -> BM25:
    global _bm25_index
    if _bm25_index is None:
        clauses = _load_clauses()
        _bm25_index = BM25(clauses)
    return _bm25_index


def _load_clauses() -> list[dict]:
    conn = graph.connect()
    rows = [
        dict(r)
        for r in conn.execute(
            "SELECT clause_id, policy, file, number, heading, text FROM clauses"
        ).fetchall()
    ]
    conn.close()
    # 关键词通道可选并入章节标题，避免"所需材料""办理流程"这类标题词检索不到
    for r in rows:
        r["bm_text"] = f"{r['heading']} {r['text']}" if config.BM25_USE_HEADING else r["text"]
    return rows


# ---------- 查询理解 ----------
def detect_intent(query: str) -> str:
    for intent, words in schema.INTENT_PATTERNS.items():
        if any(w in query for w in words):
            return intent
    return "general"


def extract_query_entities(query: str) -> list[str]:
    hits: list[str] = []
    for words in (schema.POPULATIONS, schema.FACILITIES, schema.EVENTS, schema.MATERIALS):
        hits.extend([w for w in words if w in query])
    return sorted(set(hits))


def expand_query(query: str, intent: str = "general") -> tuple[str, list[str]]:
    extra: list[str] = []
    for trigger, words in schema.SYNONYM_GROUPS.items():
        if trigger in query:
            extra.extend(words)
    # 意图驱动扩展默认关闭：实测会把查询稀释，反而不如原始口语查询
    if config.QUERY_INTENT_EXPANSION:
        extra.extend(schema.INTENT_EXPANSION.get(intent, []))
    if not extra:
        return query, []
    uniq = sorted({w for w in extra if w and w not in query})
    if not uniq:
        return query, []
    return query + " " + " ".join(uniq), uniq


# ---------- 融合 ----------
def _rrf(rank_lists: list[list[str]], k: int = None) -> dict[str, float]:
    k = k or config.RRF_K
    score: dict[str, float] = {}
    for lst in rank_lists:
        for rank, cid in enumerate(lst, start=1):
            score[cid] = score.get(cid, 0.0) + 1.0 / (k + rank)
    return score


def _norm(d: dict[str, float]) -> dict[str, float]:
    if not d:
        return {}
    lo, hi = min(d.values()), max(d.values())
    if hi == lo:
        return {k: 1.0 for k in d}
    return {k: (v - lo) / (hi - lo) for k, v in d.items()}


def retrieve(query: str, top_k: int | None = None, mode: str = "hybrid_graph") -> dict:
    """mode: vector | hybrid | hybrid_graph，用于消融实验。"""
    top_k = top_k or config.FINAL_TOP_K
    use_bm25 = mode in ("hybrid", "hybrid_graph")
    use_graph = mode == "hybrid_graph"
    intent = detect_intent(query)
    q_entities = extract_query_entities(query)
    expanded, syns = expand_query(query, intent)

    vec = vectorstore.search(expanded, k=config.VECTOR_TOP_K)
    vec_ids = [v["clause_id"] for v in vec]
    vec_sim = {v["clause_id"]: max(0.0, 1.0 - v["distance"]) for v in vec}
    vec_dist = {v["clause_id"]: v["distance"] for v in vec}

    bm = get_bm25()
    if use_bm25:
        bm_hits = bm.search(expanded, k=config.BM25_TOP_K)
    else:
        bm_hits = []
    clauses = bm.docs
    bm_ids = [clauses[i]["clause_id"] for i, _ in bm_hits]
    bm_score = {clauses[i]["clause_id"]: s for i, s in bm_hits}

    rrf = _rrf([vec_ids, bm_ids]) if use_bm25 else {cid: 1.0 / (config.RRF_K + i) for i, cid in enumerate(vec_ids, 1)}
    cand = set(vec_ids) | set(bm_ids)
    by_id = {c["clause_id"]: c for c in clauses}
    hits_policy = matched_policies(query)

    # 图扩展：作为补充证据单独返回，不参与排名竞争（避免挤掉高置信正确答案）
    base_ids = [cid for cid in (vec_ids + bm_ids)]
    graph_results: list[dict] = []
    if use_graph and base_ids:
        seen = set(cand)
        for row in graph.expand_by_entities(base_ids[: config.FINAL_TOP_K + 2], limit=8):
            if row["clause_id"] in seen:
                continue
            seen.add(row["clause_id"])
            graph_results.append(
                {
                    "clause_id": row["clause_id"],
                    "file": row.get("file", ""),
                    "policy": row.get("policy", ""),
                    "number": row.get("number", ""),
                    "heading": row.get("heading", ""),
                    "text": row.get("text", ""),
                    "graph_score": row.get("graph_score", 0),
                    "via_graph": True,
                }
            )
            if len(graph_results) >= 3:
                break

    # 重排
    v_n = _norm({cid: vec_sim.get(cid, 0.0) for cid in cand})
    b_n = _norm({cid: bm_score.get(cid, 0.0) for cid in cand})
    r_n = _norm({cid: rrf.get(cid, 0.0) for cid in cand})

    # 政策范围锁定：明确点名一份政策、且问的是材料/流程/机构时，只在该政策内检索
    locked = False
    if (
        config.POLICY_LOCK_FOR_PROCEDURAL
        and len(hits_policy) == 1
        and intent != "general"
    ):
        target = next(iter(hits_policy))
        subset = {cid for cid in cand if by_id.get(cid, {}).get("policy") == target}
        if subset:
            cand = subset
            locked = True

    # 主题先验强度随歧义度变化：只点名一份政策 → 强先验；点到多份 → 弱先验
    policy_w = config.WEIGHT_POLICY_STRONG if len(hits_policy) == 1 else config.WEIGHT_POLICY

    results = []
    for cid in cand:
        c = by_id.get(cid)
        if not c:
            continue
        c_entities = {e["name"] for e in graph.get_clause_entities(cid)}
        overlap = len(set(q_entities) & c_entities) / max(len(q_entities), 1)
        intent_hit = 1.0 if _intent_match(intent, c.get("text", "")) else 0.0
        heading_hit = 1.0 if _heading_intent_match(intent, c.get("heading", "")) else 0.0
        topic_hit = 1.0 if c.get("policy", "") in hits_policy else 0.0
        score = (
            config.WEIGHT_VECTOR * v_n.get(cid, 0.0)
            + config.WEIGHT_BM25 * b_n.get(cid, 0.0)
            + config.WEIGHT_ENTITY * overlap
            + config.WEIGHT_INTENT * intent_hit
            + (config.WEIGHT_HEADING_LOCKED * heading_hit if locked else 0.0)
            + policy_w * topic_hit
            + 0.15 * r_n.get(cid, 0.0)
        )
        results.append(
            {
                "clause_id": cid,
                "score": round(score, 4),
                "vector_sim": round(vec_sim.get(cid, 0.0), 4),
                "distance": vec_dist.get(cid),
                "bm25": round(bm_score.get(cid, 0.0), 3),
                "entity_overlap": round(overlap, 2),
                "via_graph": False,
                "file": c.get("file", ""),
                "policy": c.get("policy", ""),
                "number": c.get("number", ""),
                "heading": c.get("heading", ""),
                "text": c.get("text", ""),
            }
        )

    results.sort(key=lambda x: -x["score"])
    top = results[:top_k]
    best_dist = min((r["distance"] for r in top if r["distance"] is not None), default=9.9)
    has_domain = has_domain_signal(query)
    # 拒答判定：① 完全不沾政策领域；或 ② 检索证据过弱（距离远且 BM25 无有效命中）
    should_refuse = (not has_domain) or (
        best_dist > config.SIMILARITY_THRESHOLD and (not top or top[0]["bm25"] < 2.0)
    )
    return {
        "query": query,
        "expanded_query": expanded,
        "synonyms": syns,
        "intent": intent,
        "entities": q_entities,
        "has_domain_signal": has_domain,
        "results": top,
        "graph_results": graph_results,
        "best_distance": best_dist,
        "should_refuse": should_refuse,
    }


def has_domain_signal(query: str) -> bool:
    return any(t in query for t in schema.DOMAIN_TERMS)


def _intent_match(intent: str, text: str) -> bool:
    table = {
        "amount": ["元", "%", "报销", "标准", "限额", "封顶", "起付", "补助", "资助"],
        "condition": ["条件", "对象", "应当", "符合", "以下", "以上", "人员", "均可"],
        "material": ["材料", "身份证", "证件", "发票", "清单", "小结", "证明"],
        "procedure": ["流程", "办理", "备案", "申请", "结算", "渠道", "步骤"],
        "agency": ["村委会", "局", "中心", "服务厅", "电话", "部门"],
    }
    return any(w in text for w in table.get(intent, []))


def _heading_intent_match(intent: str, heading: str) -> bool:
    """章节标题与意图对齐时给额外权重（问材料就该排到"所需材料"那一节）。"""
    table = {
        "amount": ["标准", "待遇", "报销", "测算", "缴费", "金额", "比例", "限额", "补助标准"],
        "condition": ["条件", "对象", "认定", "情形"],
        "material": ["材料", "所需"],
        "procedure": ["流程", "申请", "办理", "渠道", "审批"],
        "agency": ["机构", "渠道", "部门", "窗口"],
    }
    return any(w in heading for w in table.get(intent, []))


def format_context(results: list[dict], graph_results: list[dict] | None = None) -> str:
    parts = []
    for r in results:
        parts.append(
            f"【来源：{r['file']} · {r['number']}、{r['heading']}】\n{r['text']}"
        )
    if graph_results:
        parts.append("【以下为知识图谱关联条款，供补充参考】")
        for r in graph_results:
            parts.append(
                f"【关联来源：{r['file']} · {r['number']}、{r['heading']}】\n{r['text']}"
            )
    return "\n\n".join(parts)
