"""知识图谱存储与查询：SQLite 持久化 + NetworkX 视图。

选型说明：SQLite 零部署、随仓库走、Streamlit Cloud 直接可用；
NetworkX 只在需要图算法/可视化时从 SQLite 构建内存图，不引入外部图数据库。
"""
from __future__ import annotations

import json
import sqlite3
from collections import Counter
from pathlib import Path

from core import config

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS policies (
    title TEXT PRIMARY KEY,
    file TEXT,
    meta_json TEXT
);
CREATE TABLE IF NOT EXISTS clauses (
    clause_id TEXT PRIMARY KEY,
    policy TEXT,
    file TEXT,
    number TEXT,
    heading TEXT,
    text TEXT
);
CREATE TABLE IF NOT EXISTS entities (
    entity_id TEXT PRIMARY KEY,
    etype TEXT,
    name TEXT
);
CREATE TABLE IF NOT EXISTS relations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    head TEXT,
    rel TEXT,
    tail TEXT,
    clause_id TEXT
);
CREATE TABLE IF NOT EXISTS benefits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    clause_id TEXT,
    policy TEXT,
    facility TEXT,
    item TEXT,
    value REAL,
    unit TEXT,
    raw TEXT
);
CREATE TABLE IF NOT EXISTS clause_entities (
    clause_id TEXT,
    entity_id TEXT,
    PRIMARY KEY (clause_id, entity_id)
);
CREATE INDEX IF NOT EXISTS idx_rel_clause ON relations(clause_id);
CREATE INDEX IF NOT EXISTS idx_rel_head ON relations(head);
CREATE INDEX IF NOT EXISTS idx_rel_tail ON relations(tail);
CREATE INDEX IF NOT EXISTS idx_ce_entity ON clause_entities(entity_id);
CREATE INDEX IF NOT EXISTS idx_ben_clause ON benefits(clause_id);
"""


def connect(db_path: Path | None = None) -> sqlite3.Connection:
    path = db_path or config.KG_DB
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    return conn


def reset(conn: sqlite3.Connection) -> None:
    for t in ["policies", "clauses", "entities", "relations", "benefits", "clause_entities"]:
        conn.execute(f"DELETE FROM {t}")


def build(payload: dict, db_path: Path | None = None) -> dict:
    conn = connect(db_path)
    conn.executescript(SCHEMA_SQL)
    reset(conn)

    for p in payload["policies"]:
        conn.execute(
            "INSERT OR REPLACE INTO policies(title, file, meta_json) VALUES (?,?,?)",
            (p["title"], p["file"], json.dumps(p.get("meta", {}), ensure_ascii=False)),
        )

    for c in payload["clauses"]:
        conn.execute(
            "INSERT OR REPLACE INTO clauses(clause_id, policy, file, number, heading, text) VALUES (?,?,?,?,?,?)",
            (c["clause_id"], c["policy"], c["file"], c["number"], c["heading"], c["text"]),
        )

    seen_entities: set[str] = set()
    for r in payload["relations"]:
        conn.execute(
            "INSERT INTO relations(head, rel, tail, clause_id) VALUES (?,?,?,?)",
            (r["head"], r["rel"], r["tail"], r["clause_id"]),
        )
        for node in (r["head"], r["tail"]):
            if node in seen_entities:
                continue
            seen_entities.add(node)
            etype, _, name = node.partition(":")
            conn.execute(
                "INSERT OR REPLACE INTO entities(entity_id, etype, name) VALUES (?,?,?)",
                (node, etype, name),
            )
        if r["head"].startswith("clause:"):
            cid = r["head"].split(":", 1)[1]
            conn.execute(
                "INSERT OR IGNORE INTO clause_entities(clause_id, entity_id) VALUES (?,?)",
                (cid, r["tail"]),
            )

    for b in payload["benefits"]:
        conn.execute(
            "INSERT INTO benefits(clause_id, policy, facility, item, value, unit, raw) VALUES (?,?,?,?,?,?,?)",
            (b["clause_id"], b["policy"], b["facility"], b["item"], b["value"], b["unit"], b["raw"]),
        )

    conn.commit()
    stats = {
        "policies": conn.execute("SELECT COUNT(*) FROM policies").fetchone()[0],
        "clauses": conn.execute("SELECT COUNT(*) FROM clauses").fetchone()[0],
        "entities": conn.execute("SELECT COUNT(*) FROM entities").fetchone()[0],
        "relations": conn.execute("SELECT COUNT(*) FROM relations").fetchone()[0],
        "benefits": conn.execute("SELECT COUNT(*) FROM benefits").fetchone()[0],
    }
    conn.close()
    return stats


def _rows(conn: sqlite3.Connection, sql: str, args: tuple = ()) -> list[dict]:
    return [dict(r) for r in conn.execute(sql, args).fetchall()]


def get_clause(clause_id: str, conn: sqlite3.Connection | None = None) -> dict | None:
    own = conn is None
    conn = conn or connect()
    r = conn.execute("SELECT * FROM clauses WHERE clause_id=?", (clause_id,)).fetchone()
    if own:
        conn.close()
    return dict(r) if r else None


def get_clause_entities(clause_id: str, conn: sqlite3.Connection | None = None) -> list[dict]:
    own = conn is None
    conn = conn or connect()
    rows = _rows(
        conn,
        """SELECT e.entity_id, e.etype, e.name
           FROM clause_entities ce JOIN entities e ON e.entity_id = ce.entity_id
           WHERE ce.clause_id=?""",
        (clause_id,),
    )
    if own:
        conn.close()
    return rows


def expand_by_entities(clause_ids: list[str], limit: int = 8,
                       conn: sqlite3.Connection | None = None) -> list[dict]:
    """图扩展：找与命中条款共享实体（人群/机构/事项）的其他条款。

    只共享"政策"实体的条款不收，避免同一份文件内部无差别扩散。
    """
    if not clause_ids:
        return []
    own = conn is None
    conn = conn or connect()
    placeholders = ",".join("?" * len(clause_ids))
    rows = _rows(
        conn,
        f"""SELECT ce.entity_id AS eid, ce.clause_id AS other
            FROM clause_entities ce
            JOIN entities e ON e.entity_id = ce.entity_id
            WHERE ce.entity_id IN (
                SELECT entity_id FROM clause_entities WHERE clause_id IN ({placeholders})
            )
            AND e.etype NOT IN ('policy','clause')
            AND ce.clause_id NOT IN ({placeholders})""",
        tuple(clause_ids) * 2,
    )
    if own:
        conn.close()

    score = Counter()
    why: dict[str, set] = {}
    for r in rows:
        score[r["other"]] += 1
        why.setdefault(r["other"], set()).add(r["eid"])

    out = []
    for cid, cnt in score.most_common(limit):
        c = get_clause(cid)
        if not c:
            continue
        out.append({**c, "graph_score": cnt, "via": sorted(why[cid])})
    return out


def to_networkx() -> "object":
    """从 SQLite 构建内存图，供统计/可视化使用。"""
    import networkx as nx

    conn = connect()
    g = nx.Graph()
    for r in conn.execute("SELECT head, rel, tail FROM relations"):
        g.add_edge(r["head"], r["tail"], rel=r["rel"])
    conn.close()
    return g


def stats(conn: sqlite3.Connection | None = None) -> dict:
    own = conn is None
    conn = conn or connect()
    by_type = {
        r["etype"]: r["n"]
        for r in conn.execute("SELECT etype, COUNT(*) AS n FROM entities GROUP BY etype")
    }
    by_rel = {
        r["rel"]: r["n"]
        for r in conn.execute("SELECT rel, COUNT(*) AS n FROM relations GROUP BY rel")
    }
    if own:
        conn.close()
    return {"entities_by_type": by_type, "relations_by_type": by_rel}
