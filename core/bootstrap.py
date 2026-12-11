"""首次运行自举：确保知识图谱与向量索引就绪。

用于 Streamlit Cloud 部署：仓库里只存政策 txt 与规则 CSV，
启动时若发现 kg.sqlite 或向量集合缺失/为空，则自动重建，避免把二进制索引提交进 git。
"""
from __future__ import annotations

from core import config, extract, graph, vectorstore
from core.ingest import all_clauses


def ensure_ready(verbose: bool = False) -> dict:
    status = {"graph_built": False, "index_built": False}

    if not config.KG_DB.exists() or config.KG_DB.stat().st_size == 0:
        payload = extract.extract_all(use_llm=False)
        graph.build(payload)
        status["graph_built"] = True
        if verbose:
            print(f"已构建知识图谱：{config.KG_DB}")

    try:
        col = vectorstore.get_collection()
        count = col.count()
    except Exception:
        count = 0

    if count == 0:
        clauses = all_clauses()
        n = vectorstore.build_index(clauses)
        status["index_built"] = True
        if verbose:
            print(f"已索引 {n} 条条款")

    return status


if __name__ == "__main__":
    print(ensure_ready(verbose=True))
