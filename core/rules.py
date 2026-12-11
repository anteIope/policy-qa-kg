"""结构化规则计算：金额/比例类问题不走大模型心算。

为什么要有这一层（答辩可讲）：
LLM 做算术不可靠，政策问答里"能报多少钱"恰恰是村民最关心的问题。
因此把政策条款中的梯次报销规则结构化进 CSV，用确定性代码计算，
再把结果交给 LLM 组织语言，从根上避免"模型把 420 算成 480"。

规则来源：01_医保政策 三、住院报销比例 + 十二、高龄优待，数值原样摘录，未做任何修改。
"""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field

from core import config

FACILITY_PATTERNS = [
    (["乡镇卫生院", "镇卫生院", "卫生院", "一级"], "乡镇卫生院"),
    (["县级医院", "县医院", "二级"], "县级医院"),
    (["市级", "市医院", "三级"], "市级三级医院"),
    (["省级", "省医院"], "省级三级医院"),
    (["省外", "外地", "外省"], "省外医院"),
]

MONEY_UNIT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(万元|万|元|块)")
MONEY_PREFIX_RE = re.compile(r"(?:花了|花费|花|用了|一共|总共|费用|住院费|医疗费)[^\d]{0,6}(\d+(?:\.\d+)?)")
NOT_MONEY_RE = re.compile(r"\d+(?:\.\d+)?\s*(?:岁|周岁|年|个月|天|人|次|%|％)")


@dataclass
class CalcResult:
    applicable: bool
    facility: str = ""
    bill: float = 0.0
    deductible: float = 0.0
    segments: list[dict] = field(default_factory=list)
    total_reimb: float = 0.0
    self_pay: float = 0.0
    capped: bool = False
    modifiers: list[str] = field(default_factory=list)
    citation: str = ""

    def to_text(self) -> str:
        if not self.applicable:
            return ""
        lines = [
            f"按**{self.facility}**住院、医疗费用 **{self.bill:g} 元**计算：",
            f"- 先扣起付线 **{self.deductible:g} 元**（这部分不报）",
        ]
        for s in self.segments:
            lines.append(
                f"- {s['range']} 部分按 **{s['ratio']*100:g}%** 报销 → **{s['amount']:g} 元**"
            )
        if self.capped:
            lines.append("- 已达到年度住院报销封顶线 **150000 元**")
        lines.append(f"- 合计可报销 **{self.total_reimb:g} 元**，个人自付约 **{self.self_pay:g} 元**")
        if self.modifiers:
            lines.append("- 已考虑的优待：" + "；".join(self.modifiers))
        lines.append(f"（依据：{self.citation}）")
        return "\n".join(lines)


def load_rules() -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    if not config.RULE_CSV.exists():
        return out
    with config.RULE_CSV.open(encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            out.setdefault(row["facility"], []).append(
                {
                    "deductible": float(row["deductible"]),
                    "min": float(row["bracket_min"]),
                    "max": float(row["bracket_max"]) if row["bracket_max"] else float("inf"),
                    "ratio": float(row["ratio"]),
                    "citation": row["citation"],
                }
            )
    for k in out:
        out[k].sort(key=lambda x: x["min"])
    return out


def parse_question(q: str) -> dict | None:
    facility = ""
    for keys, norm in FACILITY_PATTERNS:
        if any(k in q for k in keys):
            facility = norm
            break
    amount = None
    # 优先取带单位的金额（元/块/万），避免把"80岁""14周岁"误当账单
    cleaned = NOT_MONEY_RE.sub(" ", q)
    for m in MONEY_UNIT_RE.finditer(cleaned):
        val = float(m.group(1))
        if m.group(2) in ("万元", "万"):
            val *= 10000
        if val >= 30:
            amount = val
            break
    if amount is None:
        for m in MONEY_PREFIX_RE.finditer(q):
            val = float(m.group(1))
            if val >= 30:
                amount = val
                break
    if not facility or amount is None:
        return None
    return {
        "facility": facility,
        "amount": amount,
        "elderly": any(k in q for k in ["80岁", "80周岁", "八十"]),
        "child": any(k in q for k in ["14岁", "14周岁", "儿童", "孩子", "小孩"]),
        "tcm": "中医" in q,
    }


def compute(q: str) -> CalcResult:
    parsed = parse_question(q)
    if not parsed:
        return CalcResult(applicable=False)
    rules = load_rules()
    fac_rules = rules.get(parsed["facility"])
    if not fac_rules:
        return CalcResult(applicable=False)

    deductible = fac_rules[0]["deductible"]
    citation = fac_rules[0]["citation"]
    modifiers: list[str] = []
    if parsed["child"]:
        deductible /= 2
        modifiers.append("14 周岁以下儿童住院起付标准减半")
    if parsed["tcm"]:
        deductible = max(0, deductible - 100)
        modifiers.append("中医医院住院起付标准降低 100 元")

    bill = parsed["amount"]
    segments: list[dict] = []
    total = 0.0
    for idx, r in enumerate(fac_rules):
        # 第一档的起点必须跟着起付线走（起付线减半时整个起算点随之下移），
        # 否则会出现"儿童减半后报销反而更少"的逻辑矛盾；后续档固定按条款区间起点。
        start = deductible if idx == 0 else r["min"]
        end = min(bill, r["max"])
        if end <= start:
            continue
        covered = end - start
        ratio = r["ratio"] + (0.05 if parsed["elderly"] else 0.0)
        seg_amount = covered * ratio
        total += seg_amount
        seg_label = (
            f"{start + 1:g}-{end:g} 元"
            if r["max"] != float("inf")
            else f"{start + 1:g} 元以上"
        )
        segments.append({"range": seg_label, "ratio": ratio, "amount": round(seg_amount, 2)})
    if parsed["elderly"]:
        modifiers.append("80 岁以上老人住院报销比例提高 5 个百分点")

    cap = 150000.0
    capped = total > cap
    total = min(total, cap)
    return CalcResult(
        applicable=True,
        facility=parsed["facility"],
        bill=bill,
        deductible=deductible,
        segments=segments,
        total_reimb=round(total, 2),
        self_pay=round(bill - total, 2),
        capped=capped,
        modifiers=modifiers,
        citation=citation,
    )
