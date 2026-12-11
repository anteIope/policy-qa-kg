"""构建条款级向量索引（Chroma + bge-small-zh-v1.5）。

用法：python -m scripts.build_index
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import vectorstore  # noqa: E402
from core.ingest import all_clauses  # noqa: E402


def main() -> None:
    t0 = time.time()
    clauses = all_clauses()
    if not clauses:
        print("未解析到任何条款，请检查 data/policies/ 下的政策文件。")
        return
    n = vectorstore.build_index(clauses)
    print(f"已索引 {n} 条政策条款，耗时 {time.time() - t0:.1f}s")
    print(f"索引目录：{vectorstore.config.VECTOR_DIR}")


if __name__ == "__main__":
    main()
