"""规则检索评测：用标注的期望规则衡量 BM25 命中率。

标注文件 `eval/retrieval_labels.json`：
- 键是题号（Q01-Q30），值是期望命中的规则 id 列表 + 一句备注
- 规则 id 来自 `load_rules()`：R00 总则，R01-R16 对应 rules.md 的 16 条规则
- 只标注做对这道题需要的口径规则（公式、定义）；Top N 只在题目明确要求前 N 时标注

指标：
- hit@k：top-k 里至少有 1 条期望规则
- full@k：top-k 覆盖全部期望规则
- MRR：第一条期望规则名次的倒数，取平均（没命中记 0）

用途：用数据决定 RULES_TOP_K 取多少、是否需要上 embedding。

用法:
    python eval/run_retrieval_eval.py --verbose
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.retrieval.bm25 import RulesIndex, load_rules  # noqa: E402

QUESTIONS_PATH = ROOT / "data" / "questions.json"
LABELS_PATH = ROOT / "eval" / "retrieval_labels.json"


def load_labels(path: Path | str = LABELS_PATH) -> dict[str, list[str]]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    labels: dict[str, list[str]] = {}
    for qid, value in raw.items():
        if isinstance(value, dict):
            labels[qid] = list(value.get("rules", []))
        else:
            labels[qid] = list(value)
    return labels


def evaluate_retrieval(
    index: Any,
    questions: list[dict[str, Any]],
    labels: dict[str, list[str]],
    ks: tuple[int, ...] = (1, 3, 5),
) -> dict[str, Any]:
    """对每个标注题跑一次全量排序，算 hit@k / full@k / MRR。"""
    cases: list[dict[str, Any]] = []
    for q in questions:
        qid = q["id"]
        expected = labels.get(qid)
        if not expected:
            continue
        total_chunks = len(index.chunks)
        ranked = [r["id"] for r in index.search(q["question"], top_k=total_chunks)]
        rank_of = {rid: (ranked.index(rid) + 1 if rid in ranked else None) for rid in expected}
        found_ranks = [r for r in rank_of.values() if r is not None]
        first_rank = min(found_ranks) if found_ranks else None
        case = {
            "id": qid,
            "question": q["question"],
            "expected": expected,
            "rank_of": rank_of,
            "first_rank": first_rank,
            "top1": ranked[0] if ranked else None,
        }
        for k in ks:
            case[f"hit@{k}"] = any(r is not None and r <= k for r in rank_of.values())
            case[f"full@{k}"] = all(r is not None and r <= k for r in rank_of.values())
        cases.append(case)

    metrics: dict[str, float] = {}
    for k in ks:
        metrics[f"hit@{k}"] = _ratio(sum(1 for c in cases if c[f"hit@{k}"]), len(cases))
        metrics[f"full@{k}"] = _ratio(sum(1 for c in cases if c[f"full@{k}"]), len(cases))
    metrics["mrr"] = _ratio(
        sum((1.0 / c["first_rank"]) if c["first_rank"] else 0.0 for c in cases), len(cases)
    )
    return {"total": len(cases), "ks": list(ks), "metrics": metrics, "cases": cases}


def _ratio(numerator: float, denominator: int) -> float:
    return round(numerator / denominator, 4) if denominator else 0.0


def missed_rules(summary: dict[str, Any], k: int, title_by_id: dict[str, str] | None = None) -> list[str]:
    """top-k 里没覆盖到的期望规则（按题列出）。"""
    titles = title_by_id or {}
    lines = []
    for c in summary["cases"]:
        missing = []
        for rid in c["expected"]:
            rank = c["rank_of"][rid]
            if rank is None or rank > k:
                name = titles.get(rid, "")
                label = f"{rid} {name}".strip()
                missing.append(f"{label}（{'未命中' if rank is None else f'第 {rank} 名'}）")
        if missing:
            lines.append(f"{c['id']}: " + "，".join(missing))
    return lines


def print_summary(summary: dict[str, Any], title_by_id: dict[str, str]) -> None:
    m = summary["metrics"]
    print(f"\n== 规则检索评测（{summary['total']} 题） ==")
    for k in summary["ks"]:
        print(f"hit@{k}: {m[f'hit@{k}']:.2%}   full@{k}: {m[f'full@{k}']:.2%}")
    print(f"MRR: {m['mrr']:.4f}")
    k = summary["ks"][-1]
    misses = missed_rules(summary, k, title_by_id)
    print(f"\ntop-{k} 未覆盖的期望规则：")
    if not misses:
        print("  无")
    else:
        for line in misses:
            print("  " + line)


def _build_index(method: str, chunks: list[Any], model_name: str = "BAAI/bge-small-zh-v1.5") -> Any:
    base = RulesIndex(chunks)
    if method == "bm25":
        return base
    if method == "hybrid":
        from src.retrieval.advanced import HybridIndex

        return HybridIndex(base)
    if method in {"embedding", "hybrid-embed"}:
        from src.retrieval.embedding import EmbeddingIndex, HybridEmbeddingIndex

        embed_index = EmbeddingIndex(chunks, model_name=model_name)
        return embed_index if method == "embedding" else HybridEmbeddingIndex(base, embed_index)
    from src.llm import DeepSeekLLM
    from src.retrieval.advanced import MultiQueryIndex, RerankIndex

    llm = DeepSeekLLM()
    if method == "multi-query":
        return MultiQueryIndex(base, llm)
    if method == "rerank":
        return RerankIndex(base, llm)
    if method == "multi-query+rerank":
        return RerankIndex(MultiQueryIndex(base, llm), llm)
    raise ValueError(f"未知 method: {method}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="规则检索评测")
    parser.add_argument("--verbose", action="store_true", help="逐题打印名次和 top-1")
    parser.add_argument("--labels", default=str(LABELS_PATH))
    parser.add_argument("--questions", default=str(QUESTIONS_PATH))
    parser.add_argument("--ks", default="1,3,5", help="命中率考察的 k 列表，逗号分隔，如 1,3,5,6,7")
    parser.add_argument(
        "--method",
        choices=["bm25", "multi-query", "hybrid", "rerank", "multi-query+rerank", "embedding", "hybrid-embed"],
        default="bm25",
        help="检索方法：bm25 基线 / multi-query / rerank / hybrid（特征哈希）/ embedding（fastembed 语义向量）/ hybrid-embed（BM25+语义 RRF）",
    )
    parser.add_argument("--model", default="BAAI/bge-small-zh-v1.5", help="embedding 方法使用的模型")
    args = parser.parse_args(argv)

    ks = tuple(int(x) for x in args.ks.split(",") if x.strip())
    questions = json.loads(Path(args.questions).read_text(encoding="utf-8"))
    labels = load_labels(args.labels)
    chunks = load_rules()
    title_by_id = {c.id: c.title for c in chunks}
    index = _build_index(args.method, chunks, model_name=args.model)
    print(f"method={args.method}")
    summary = evaluate_retrieval(index, questions, labels, ks=ks)

    if args.verbose:
        for c in summary["cases"]:
            first = f"第一命中@{c['first_rank']}" if c["first_rank"] else "未命中"
            ranks = ", ".join(f"{rid}:{r or '-'}" for rid, r in c["rank_of"].items())
            print(f"{c['id']} {first} | {ranks} | {c['question']}")
    print_summary(summary, title_by_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
