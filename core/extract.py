"""知识抽取：从条款文本中抽取实体、待遇与关系。

两条路径：
1. 规则抽取（默认）：基于 schema 词表 + 正则，确定性、零成本、可复现；
2. LLM 辅助抽取（可选，--llm）：调用 DeepSeek 补抽规则漏掉的实体关系，结果需人工校验。

论文口径：本模块属"规则抽取为主、LLM 辅助、人工校验"的半自动构建，
不宣称全自动知识图谱构建。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from core import config, schema
from core.ingest import Clause, Policy

ALIAS = {
    "低保户": "低保对象",
    "老年人": "80岁以上老人",
    "三级医院": "市级三级医院",
    "一级医院": "乡镇卫生院",
    "二级医院": "县级医院",
    "医保电子凭证": "医保卡",
}

RATIO_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")
MONEY_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(万元|元)")
DEDUCTIBLE_RE = re.compile(r"起付(?:线|标准)[^\d]{0,6}(\d+(?:\.\d+)?)\s*(万元|元)")
BRACKET_RE = re.compile(
    r"(\d+)\s*[-至到]\s*(\d+)\s*元[^。；]{0,8}?报销\s*(\d+(?:\.\d+)?)\s*%"
)
ABOVE_RE = re.compile(r"(\d+)\s*元以上[^。；]{0,8}?报销\s*(\d+(?:\.\d+)?)\s*%")


@dataclass
class Extracted:
    entities: dict[str, set[str]] = field(default_factory=dict)
    relations: set[tuple[str, str, str]] = field(default_factory=set)  # (head, rel, tail)
    benefits: list[dict] = field(default_factory=list)

    def add_entity(self, etype: str, name: str) -> None:
        name = ALIAS.get(name, name)
        self.entities.setdefault(etype, set()).add(name)


def _gazetteer_hits(text: str, words: list[str]) -> list[str]:
    return [w for w in words if w in text]


def extract_rule_based(policy: Policy, clause: Clause) -> Extracted:
    out = Extracted()
    text = clause.text
    pid = f"policy:{policy.title}"
    cid = f"clause:{clause.clause_id}"
    out.relations.add((pid, "has_clause", cid))
    out.add_entity("policy", policy.title)

    for name in _gazetteer_hits(text, schema.POPULATIONS):
        out.add_entity("population", name)
        out.relations.add((cid, "applies_to", f"population:{ALIAS.get(name, name)}"))
    for name in _gazetteer_hits(text, schema.FACILITIES):
        out.add_entity("facility", name)
        out.relations.add((cid, "at_facility", f"facility:{ALIAS.get(name, name)}"))
    for name in _gazetteer_hits(text, schema.EVENTS):
        out.add_entity("event", name)
        out.relations.add((cid, "covers_event", f"event:{name}"))
    for name in _gazetteer_hits(text, schema.MATERIALS):
        out.add_entity("material", name)
        out.relations.add((cid, "requires", f"material:{ALIAS.get(name, name)}"))
    for name in _gazetteer_hits(text, schema.AGENCIES):
        out.add_entity("agency", name)
        out.relations.add((cid, "handled_by", f"agency:{name}"))

    # 待遇：比例 / 金额 / 起付线
    facs = _gazetteer_hits(text, schema.FACILITIES)
    for sent in re.split(r"[。；\n]", text):
        if not sent.strip():
            continue
        fac = next((f for f in facs if f in sent), "")
        for m in RATIO_RE.finditer(sent):
            out.benefits.append(
                {
                    "clause_id": clause.clause_id,
                    "policy": policy.title,
                    "facility": fac,
                    "item": "报销比例",
                    "value": float(m.group(1)),
                    "unit": "%",
                    "raw": sent.strip(),
                }
            )
        for m in DEDUCTIBLE_RE.finditer(sent):
            val = float(m.group(1)) * (10000 if m.group(2) == "万元" else 1)
            out.benefits.append(
                {
                    "clause_id": clause.clause_id,
                    "policy": policy.title,
                    "facility": fac,
                    "item": "起付线",
                    "value": val,
                    "unit": "元",
                    "raw": sent.strip(),
                }
            )
    return out


def llm_assist(policy: Policy, clause: Clause) -> Extracted:
    """可选：LLM 补抽。失败时静默降级为规则结果。"""
    out = Extracted()
    if not config.API_KEY:
        return out
    try:
        from openai import OpenAI

        client = OpenAI(api_key=config.API_KEY, base_url=config.API_BASE_URL)
        prompt = f"""从下面的政策条款中抽取实体。只输出 JSON，不要解释。
实体类型仅限：population(人群)、facility(医疗机构等级)、event(事项)、material(材料)、agency(机构)。
格式：{{"population":[],"facility":[],"event":[],"material":[],"agency":[]}}
只抽取原文中明确出现的词，不要推理。

条款：{clause.text}"""
        r = client.chat.completions.create(
            model=config.MODEL_NAME,
            messages=[{"role": "user", "content": prompt}],
            temperature=0,
            max_tokens=300,
            response_format={"type": "json_object"},
        )
        data = json.loads(r.choices[0].message.content)
        for k, vals in data.items():
            for v in vals or []:
                if isinstance(v, str) and v.strip() and v in clause.text:
                    out.add_entity(k, v.strip())
    except Exception:
        return Extracted()
    return out


def extract_all(use_llm: bool = False) -> dict:
    from core.ingest import load_all_policies

    policies = load_all_policies()
    payload: dict = {"policies": [], "clauses": [], "relations": [], "benefits": []}
    for p in policies:
        payload["policies"].append({"title": p.title, "file": p.file, "meta": p.meta})
        for c in p.clauses:
            ex = extract_rule_based(p, c)
            if use_llm:
                extra = llm_assist(p, c)
                for t, names in extra.entities.items():
                    for n in names:
                        ex.add_entity(t, n)
                        ex.relations.add((f"clause:{c.clause_id}", _rel_for(t), f"{t}:{ALIAS.get(n, n)}"))
            payload["clauses"].append(
                {
                    "clause_id": c.clause_id,
                    "policy": p.title,
                    "file": c.policy_file,
                    "number": c.number,
                    "heading": c.heading,
                    "text": c.text,
                }
            )
            for head, rel, tail in sorted(ex.relations):
                payload["relations"].append(
                    {"head": head, "rel": rel, "tail": tail, "clause_id": c.clause_id}
                )
            payload["benefits"].extend(ex.benefits)
    return payload


def _rel_for(etype: str) -> str:
    return {
        "population": "applies_to",
        "facility": "at_facility",
        "event": "covers_event",
        "material": "requires",
        "agency": "handled_by",
    }.get(etype, "covers_event")
