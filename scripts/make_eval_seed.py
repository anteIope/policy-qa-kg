"""生成评测集种子：从条款标题自动出题，人工复核后使用。

重要：自动生成的是"结构化种子"，不是真实用户提问。
论文中必须写明"自建评测集，由条款标题模板生成后人工复核"，不得表述为真实用户数据。

用法：
    python -m scripts.make_eval_seed            # 生成 data/eval/questions.jsonl
    python -m scripts.make_eval_seed --force    # 覆盖已有文件
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import config  # noqa: E402
from core.ingest import all_clauses  # noqa: E402

SKIP_HEADINGS = {"其他", "附则", "说明", "备注", "总则", "概述"}

REFUSAL_ITEMS = [
    ("今天天气怎么样？", "与政策无关"),
    ("邻村的低保标准是多少？", "超出本村政策范围"),
    ("股票怎么买？", "与政策无关"),
    ("孩子考上清华能奖励多少钱？", "政策中无此事项"),
    ("村里什么时候拆迁？", "政策中无此事项"),
]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    if config.EVAL_SET.exists() and not args.force:
        print(f"已存在 {config.EVAL_SET}，如需重建请加 --force")
        return

    clauses = all_clauses()
    # 同一标题可能出现在多份政策中（如"高龄优待"），这些都算可接受答案
    by_heading: dict[str, list[str]] = {}
    for c in clauses:
        by_heading.setdefault(c.heading.strip(), []).append(c.clause_id)

    items = []
    idx = 1
    for heading, ids in by_heading.items():
        if heading in SKIP_HEADINGS or len(heading) < 3:
            continue
        items.append(
            {
                "id": f"q{idx:03d}",
                "q": f"{heading}是怎么规定的？",
                "expected": ids,
                "type": "answerable",
                "note": "模板生成，待人工复核；expected 为同标题的全部条款",
            }
        )
        idx += 1

    for q, note in REFUSAL_ITEMS:
        items.append(
            {
                "id": f"q{idx:03d}",
                "q": q,
                "expected": [],
                "type": "refuse",
                "note": note,
            }
        )
        idx += 1

    config.EVAL_SET.parent.mkdir(parents=True, exist_ok=True)
    with config.EVAL_SET.open("w", encoding="utf-8") as f:
        for it in items:
            f.write(json.dumps(it, ensure_ascii=False) + "\n")
    print(f"已生成 {len(items)} 条评测题 → {config.EVAL_SET}")
    print("请人工复核：替换成村民真实问法，核对 expected 条款，删掉不合适的题。")


if __name__ == "__main__":
    main()
