"""检索评测与消融实验：vector / hybrid / hybrid_graph 三档对比。

两组评测：
1. 单条款题（questions.jsonl）：Hit@1 / Hit@3 / MRR / 拒答准确率
2. 复合题（composite.jsonl）：Coverage@3（前 3 是否覆盖全部预期条款），用来检验图谱扩展的实际价值

用法：python -m scripts.evaluate [--out data/eval/report.md]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import config, retrieve  # noqa: E402

MODES = ["vector", "hybrid", "hybrid_graph"]
MODE_NAMES = {"vector": "纯向量", "hybrid": "向量+BM25", "hybrid_graph": "向量+BM25+图谱"}
COMPOSITE = config.EVAL_SET.parent / "composite.jsonl"


def load(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def run_single(mode: str, items: list[dict]) -> dict:
    hit1 = hit3 = 0
    mrr = 0.0
    n_ans = 0
    refuse_ok = 0
    n_ref = 0
    ans_d: list[float] = []
    ref_d: list[float] = []

    for it in items:
        r = retrieve.retrieve(it["q"], mode=mode)
        top = [x["clause_id"] for x in r["results"]]
        if it["type"] == "answerable":
            n_ans += 1
            exp = set(it.get("expected") or [])
            if exp:
                if top[:1] and top[0] in exp:
                    hit1 += 1
                if exp & set(top[:3]):
                    hit3 += 1
                for rank, cid in enumerate(top, start=1):
                    if cid in exp:
                        mrr += 1.0 / rank
                        break
            ans_d.append(r["best_distance"])
        else:
            n_ref += 1
            refuse_ok += int(r["should_refuse"])
            ref_d.append(r["best_distance"])

    return {
        "mode": mode,
        "hit1": hit1 / max(n_ans, 1),
        "hit3": hit3 / max(n_ans, 1),
        "mrr": mrr / max(n_ans, 1),
        "refuse_acc": refuse_ok / max(n_ref, 1),
        "n_ans": n_ans,
        "n_ref": n_ref,
        "ans_d": ans_d,
        "ref_d": ref_d,
    }


def run_composite(mode: str, items: list[dict]) -> dict:
    cov3 = cov_ctx = 0.0
    rec = 0.0
    for it in items:
        r = retrieve.retrieve(it["q"], mode=mode)
        top = [x["clause_id"] for x in r["results"]]
        ctx = top + [x["clause_id"] for x in r.get("graph_results", [])]
        exp = set(it["expected"])
        if exp <= set(top[:3]):
            cov3 += 1
        if exp <= set(ctx):
            cov_ctx += 1
        rec += len(exp & set(top)) / max(len(exp), 1)
    n = max(len(items), 1)
    return {"mode": mode, "cov3": cov3 / n, "cov_ctx": cov_ctx / n, "recall": rec / n, "n": len(items)}


def table_single(rows: list[dict]) -> str:
    lines = ["| 检索策略 | Hit@1 | Hit@3 | MRR | 拒答准确率 |", "|---|---|---|---|---|"]
    for r in rows:
        lines.append(
            f"| {MODE_NAMES[r['mode']]} | {r['hit1']:.1%} | {r['hit3']:.1%} | {r['mrr']:.3f} | {r['refuse_acc']:.1%} |"
        )
    return "\n".join(lines)


def table_composite(rows: list[dict]) -> str:
    lines = ["| 检索策略 | Coverage@3 | 上下文覆盖率 | Recall@5 |", "|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {MODE_NAMES[r['mode']]} | {r['cov3']:.1%} | {r['cov_ctx']:.1%} | {r['recall']:.1%} |")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    items = load(config.EVAL_SET)
    if not items:
        print(f"未找到 {config.EVAL_SET}，先运行 python -m scripts.make_eval_seed")
        return

    rows = [run_single(m, items) for m in MODES]
    t1 = table_single(rows)

    print(f"【单条款题】{len(items)} 条（可答 {rows[0]['n_ans']}，拒答 {rows[0]['n_ref']}）\n")
    print(t1)

    ans = sorted(rows[0]["ans_d"])
    ref = sorted(rows[0]["ref_d"])
    if ans:
        print(f"\n可答题 top1 余弦距离：min={ans[0]:.3f} 中位={ans[len(ans)//2]:.3f} max={ans[-1]:.3f}")
    if ref:
        print(f"拒答题 top1 余弦距离：min={ref[0]:.3f} 中位={ref[len(ref)//2]:.3f} max={ref[-1]:.3f}")

    t2 = ""
    comp = load(COMPOSITE)
    if comp:
        crows = [run_composite(m, comp) for m in MODES]
        t2 = table_composite(crows)
        print(f"\n【复合题】{len(comp)} 条（考查多个条款是否都被检索到）\n")
        print(t2)

    if args.out:
        p = Path(args.out)
        p.parent.mkdir(parents=True, exist_ok=True)
        body = ["# 检索消融实验\n", "## 单条款题\n", t1, ""]
        if ans:
            body.append(f"- 可答题 top1 距离中位数：{ans[len(ans)//2]:.3f}\n")
        if t2:
            body += ["## 复合题\n", t2, ""]
        body.append(f"\n当前阈值：{config.SIMILARITY_THRESHOLD}\n")
        p.write_text("\n".join(body), encoding="utf-8")
        print(f"\n报告已写入 {p}")


if __name__ == "__main__":
    main()
