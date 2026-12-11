"""条款级向量库：ChromaDB（余弦距离）+ bge-small-zh-v1.5 本地编码。

与旧项目的差别：
1. 索引粒度是「条款」而不是固定 300 字切块，一条政策条款一个向量，语义完整；
2. 使用中文小模型 bge-small-zh-v1.5，query 侧加官方检索指令；
3. 显式指定余弦距离，阈值含义稳定，便于评测校准。
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from core import config

COLLECTION = "policy_clauses"


@lru_cache(maxsize=1)
def get_model():
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(config.EMBEDDING_MODEL, device="cpu")


def embed_documents(texts: list[str]) -> list[list[float]]:
    model = get_model()
    vecs = model.encode(texts, normalize_embeddings=True, batch_size=16, show_progress_bar=False)
    return [v.tolist() for v in vecs]


def embed_query(text: str) -> list[float]:
    model = get_model()
    v = model.encode(
        config.BGE_QUERY_INSTRUCTION + text,
        normalize_embeddings=True,
        show_progress_bar=False,
    )
    return v.tolist()


def get_client(path: Path | None = None):
    import chromadb
    from chromadb.config import Settings

    path = path or config.VECTOR_DIR
    path.mkdir(parents=True, exist_ok=True)
    return chromadb.PersistentClient(
        path=str(path), settings=Settings(anonymized_telemetry=False, allow_reset=True)
    )


def build_index(clauses: list, path: Path | None = None) -> int:
    client = get_client(path)
    try:
        client.delete_collection(COLLECTION)
    except Exception:
        pass
    col = client.create_collection(COLLECTION, metadata={"hnsw:space": "cosine"})
    if not clauses:
        return 0
    ids = [c.clause_id for c in clauses]
    docs = [c.text for c in clauses]
    metas = [
        {
            "policy": c.policy_title,
            "file": c.policy_file,
            "number": c.number,
            "heading": c.heading,
        }
        for c in clauses
    ]
    # 上下文化编码：把「政策名 · 章节名」拼进编码文本，缓解短条款语义孤立；
    # 展示与引用仍用原文（documents=docs），不改动政策内容。
    embed_texts = [f"{c.policy_title} · {c.heading}\n{c.text}" for c in clauses]
    col.add(
        ids=ids,
        documents=docs,
        metadatas=metas,
        embeddings=embed_documents(embed_texts),
    )
    return len(ids)


def get_collection(path: Path | None = None):
    client = get_client(path)
    return client.get_or_create_collection(COLLECTION, metadata={"hnsw:space": "cosine"})


def search(query: str, k: int | None = None, path: Path | None = None) -> list[dict]:
    """返回 [{clause_id, distance, ...}]，distance = 1 - cos，越小越相关。"""
    k = k or config.VECTOR_TOP_K
    col = get_collection(path)
    if col.count() == 0:
        return []
    res = col.query(query_embeddings=[embed_query(query)], n_results=min(k, col.count()))
    out = []
    for cid, dist, meta, doc in zip(
        res["ids"][0], res["distances"][0], res["metadatas"][0], res["documents"][0]
    ):
        out.append(
            {
                "clause_id": cid,
                "distance": float(dist),
                "policy": meta.get("policy", ""),
                "file": meta.get("file", ""),
                "number": meta.get("number", ""),
                "heading": meta.get("heading", ""),
                "text": doc,
            }
        )
    return out
