"""构建知识图谱：html 抽取 → SQLite。

用法：
    python -m scripts.build_graph            # 规则抽取（默认，零成本）
    python -m scripts.build_graph --llm      # 规则 + LLM 辅助（需 DEEPSEEK_API_KEY）
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import config, extract, graph  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--llm", action="store_true", help="启用 LLM 辅助抽取")
    ap.add_argument("--dump", action="store_true", help="导出抽取结果 JSON 供人工校验")
    args = ap.parse_args()

    payload = extract.extract_all(use_llm=args.llm)
    stats = graph.build(payload)
    extra = graph.stats()

    if args.dump:
        out = config.KG_DB.parent / "extracted.json"
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"抽取结果已导出：{out}")

    print("知识图谱构建完成：")
    for k, v in stats.items():
        print(f"  {k}: {v}")
    print("实体分布：", extra["entities_by_type"])
    print("关系分布：", extra["relations_by_type"])
    print(f"数据库：{config.KG_DB}")


if __name__ == "__main__":
    main()
