"""长期记忆评测：历史成功问答做 few-shot，在 holdout 10 题上对比带记忆 / 不带记忆。

用法:
    python eval/run_memory_eval.py --build        # 用 30 道开发题跑 Agent，把成功问答写入记忆文件
    python eval/run_memory_eval.py --runs 3       # holdout 10 题对比：带记忆 vs 不带记忆

设计:
- 记忆来源：30 道开发题（不是 holdout）；只有 status=success 的问答才写入
- 检验集：eval/questions_holdout.json 的 10 题（从未参与调参）
- 带记忆：Agent(use_memory=True, memory_write=False)，检索 top-2 相似历史 SQL
- 不带记忆：Agent(use_memory=False)
- 指标：执行准确率、平均步数、平均 token、记忆命中题数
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

from eval.run_eval import (  # noqa: E402
    QUESTIONS_PATH,
    extract_agent_rows,
    gold_rows,
    results_match,
    trace_tokens,
)
from src.agent.loop import Agent  # noqa: E402
from src.llm import DeepSeekLLM  # noqa: E402
from src.memory import MemoryStore  # noqa: E402

HOLDOUT_PATH = ROOT / "eval" / "questions_holdout.json"
MEMORY_FILE = ROOT / "eval" / "_memory_eval.jsonl"


def _last_success_sql(result: Any) -> str:
    for step in reversed(result.steps):
        if getattr(step, "tool", None) == "run_sql" and step.ok:
            args = getattr(step, "args", None) or {}
            sql = args.get("sql") if isinstance(args, dict) else None
            if isinstance(sql, str) and sql.strip():
                return sql.strip()
    return ""


def build_memory(llm: Any, dev_questions: list[dict[str, Any]], memory_file: Path) -> int:
    store = MemoryStore(memory_file)
    store.clear()
    agent = Agent(llm, max_steps=8, use_memory=False, memory_write=False)
    stored = 0
    for q in dev_questions:
        if q.get("refusal"):
            continue
        result = agent.run(q["question"])
        sql = _last_success_sql(result)
        if result.status == "success" and sql and store.add(q["question"], sql):
            stored += 1
    return stored


def memory_hits(questions: list[dict[str, Any]], memory_file: Path) -> list[dict[str, Any]]:
    store = MemoryStore(memory_file)
    hits = []
    for q in questions:
        top = store.retrieve(q["question"], top_k=2)
        hits.append(
            {
                "id": q["id"],
                "question": q["question"],
                "hit": bool(top),
                "top": (
                    {
                        "question": top[0]["question"],
                        "score": top[0]["score"],
                        "bm25": top[0]["bm25"],
                        "decay": top[0]["decay"],
                    }
                    if top
                    else None
                ),
            }
        )
    return hits


def evaluate_mode(
    llm: Any,
    questions: list[dict[str, Any]],
    memory_file: Path,
    use_memory: bool,
    runs: int,
    verbose: bool = False,
) -> dict[str, Any]:
    run_metrics: list[dict[str, float]] = []
    for run_idx in range(runs):
        agent = Agent(
            llm,
            max_steps=8,
            use_memory=use_memory,
            memory_path=memory_file,
            memory_write=False,
        )
        correct = 0
        steps_list: list[int] = []
        tokens_list: list[int] = []
        for q in questions:
            result = agent.run(q["question"])
            ok = results_match(gold_rows(q), extract_agent_rows(result))
            correct += 1 if ok else 0
            steps_list.append(len(result.steps))
            tokens_list.append(trace_tokens(result.trace_path))
            if verbose:
                print(
                    f"  [{run_idx + 1}/{runs}] {q['id']} {'PASS' if ok else 'FAIL'} "
                    f"status={result.status} steps={len(result.steps)} tokens={tokens_list[-1]}"
                )
        total = len(questions)
        run_metrics.append(
            {
                "accuracy": round(correct / total, 4) if total else 0.0,
                "avg_steps": round(sum(steps_list) / total, 2) if total else 0.0,
                "avg_tokens": round(sum(tokens_list) / total, 1) if total else 0.0,
            }
        )
    def _agg(key: str) -> dict[str, float]:
        values = [m[key] for m in run_metrics]
        return {"mean": round(sum(values) / len(values), 4), "min": min(values), "max": max(values)}
    return {
        "mode": "memory" if use_memory else "no-memory",
        "runs": runs,
        "accuracy": _agg("accuracy"),
        "avg_steps": _agg("avg_steps"),
        "avg_tokens": _agg("avg_tokens"),
        "runs_detail": run_metrics,
    }


def print_mode(summary: dict[str, Any]) -> None:
    print(f"\n== {summary['mode']} · {summary['runs']} 次运行 ==")
    acc = summary["accuracy"]
    print(f"执行准确率: 均值={acc['mean']:.2%}  最低={acc['min']:.2%}  最高={acc['max']:.2%}")
    steps = summary["avg_steps"]
    print(f"平均步数: 均值={steps['mean']:.2f}  最低={steps['min']:.2f}  最高={steps['max']:.2f}")
    tokens = summary["avg_tokens"]
    print(f"平均 token: 均值={tokens['mean']:.1f}  最低={tokens['min']:.1f}  最高={tokens['max']:.1f}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="长期记忆评测")
    parser.add_argument("--build", action="store_true", help="用开发题构建记忆文件")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--questions", default=str(QUESTIONS_PATH))
    parser.add_argument("--holdout", default=str(HOLDOUT_PATH))
    parser.add_argument("--memory-file", default=str(MEMORY_FILE))
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)

    memory_file = Path(args.memory_file)
    llm = DeepSeekLLM()
    if args.build:
        dev_questions = json.loads(Path(args.questions).read_text(encoding="utf-8"))
        stored = build_memory(llm, dev_questions, memory_file)
        print(f"已用开发题构建记忆：{stored} 条 → {memory_file}")
        return 0

    holdout = json.loads(Path(args.holdout).read_text(encoding="utf-8"))
    hits = memory_hits(holdout, memory_file)
    hit_count = sum(1 for h in hits if h["hit"])
    print(f"记忆命中：{hit_count}/{len(holdout)} 道 holdout 题")
    for h in hits:
        top = h["top"]
        if top:
            print(f"  {h['id']} -> {top['question'][:36]}  score={top['score']} (bm25={top['bm25']}, decay={top['decay']})")

    runs = max(1, args.runs)
    for use_memory in (False, True):
        summary = evaluate_mode(llm, holdout, memory_file, use_memory, runs, verbose=args.verbose)
        print_mode(summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
