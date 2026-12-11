"""文档接入：解析政策 txt → 政策对象 + 条款列表。

解析规则（与 data/policies 下的文件格式对应）：
1. 顶部 ===== 包围的【键】值 元数据块；
2. 正文用「一、二、三、」切分条款；
3. 条款内保留原文，不重写、不改数字（保真契约）。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from core import config

HEADER_RE = re.compile(r"^={5,}\s*$")
META_RE = re.compile(r"^【([^】]+)】\s*(.*)$")
CLAUSE_RE = re.compile(r"^([一二三四五六七八九十]+)、\s*(.+)$")


@dataclass
class Clause:
    clause_id: str
    policy_file: str
    policy_title: str
    number: str
    heading: str
    text: str

    @property
    def label(self) -> str:
        return f"{self.number}、{self.heading}"

    def as_document_text(self) -> str:
        return f"【来源：{self.policy_file} · {self.label}】\n{self.text}"


@dataclass
class Policy:
    file: str
    title: str
    meta: dict[str, str] = field(default_factory=dict)
    clauses: list[Clause] = field(default_factory=list)

    @property
    def topic(self) -> str:
        return self.meta.get("政策主题", Path(self.file).stem)


def parse_policy_file(path: Path) -> Policy:
    raw = path.read_text(encoding="utf-8")
    lines = raw.splitlines()

    meta: dict[str, str] = {}
    i = 0
    in_header = False
    # 解析顶部元数据块：第一个 ===== 到第二个 =====
    while i < len(lines):
        line = lines[i].strip()
        if HEADER_RE.match(line):
            if not in_header:
                in_header = True
                i += 1
                continue
            in_header = False
            i += 1
            break
        if in_header:
            m = META_RE.match(line)
            if m:
                meta[m.group(1).strip()] = m.group(2).strip()
        i += 1

    body = lines[i:]
    title = meta.get("政策主题") or Path(path).stem
    if body and body[0].strip().startswith("【"):
        # 无元数据头的老文件：第一行当作标题
        m = re.match(r"^【(.+?)】", body[0].strip())
        if m:
            title = m.group(1)
            body = body[1:]

    policy = Policy(file=path.name, title=title, meta=meta)
    current_number = ""
    current_heading = ""
    buf: list[str] = []

    def flush() -> None:
        nonlocal buf, current_number, current_heading
        text = "\n".join([x for x in buf if x.strip()]).strip()
        if current_number and text and len(text) >= config.CLAUSE_MIN_CHARS:
            policy.clauses.append(
                Clause(
                    clause_id=f"{Path(path).stem}#{current_number}",
                    policy_file=path.name,
                    policy_title=title,
                    number=current_number,
                    heading=current_heading,
                    text=text,
                )
            )
        buf = []

    for line in body:
        m = CLAUSE_RE.match(line.strip())
        if m:
            flush()
            current_number, current_heading = m.group(1), m.group(2).strip()
            buf = [line]
        else:
            buf.append(line)
    flush()
    return policy


def load_all_policies(policy_dir: Path | None = None) -> list[Policy]:
    policy_dir = policy_dir or config.POLICY_DIR
    files = sorted(p for p in policy_dir.glob("*.txt") if p.name != "SOURCES.md")
    return [parse_policy_file(p) for p in files]


def all_clauses(policies: list[Policy] | None = None) -> list[Clause]:
    policies = policies if policies is not None else load_all_policies()
    out: list[Clause] = []
    for p in policies:
        out.extend(p.clauses)
    return out


if __name__ == "__main__":
    ps = load_all_policies()
    cs = all_clauses(ps)
    print(f"解析到 {len(ps)} 份政策，{len(cs)} 条条款")
    for p in ps:
        print(f"  {p.file}: {p.title} → {len(p.clauses)} 条")
