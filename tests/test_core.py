"""核心逻辑单元测试（不依赖大模型、不联网）。

运行：pytest -q  或  python -m tests.test_core
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import rules  # noqa: E402
from core.retrieve import tokenize  # noqa: E402


def test_tokenize_keeps_numbers():
    toks = tokenize("低保户住院花800元报销70%")
    assert "800" in toks and "70%" in toks
    assert "低保" in toks


def test_calc_township_800():
    r = rules.compute("在乡镇卫生院住院花了800元能报多少")
    assert r.applicable
    assert r.deductible == 200
    # 起付线以上 600 元 × 70% = 420 元
    assert abs(r.total_reimb - 420.0) < 0.01
    assert abs(r.self_pay - 380.0) < 0.01


def test_calc_county_bracket():
    r = rules.compute("县级医院住院花费1500元报销多少")
    assert r.applicable
    # 500 起付 → 1000 × 65% = 650
    assert abs(r.total_reimb - 650.0) < 0.01


def test_calc_child_deductible_halved():
    r = rules.compute("14岁孩子在乡镇卫生院住院花800元")
    assert r.deductible == 100
    # 起付线减半后起算点随之下移：700 × 70% = 490，必须高于成人 420，不能出现"减半反而更少"
    assert abs(r.total_reimb - 490.0) < 0.01
    assert any("减半" in m for m in r.modifiers)


def test_calc_not_applicable():
    assert not rules.compute("低保怎么申请").applicable


def test_parse_wan_unit():
    p = rules.parse_question("省外住院花了3万元")
    assert p and p["amount"] == 30000
