"""多轮追问评测：带历史 vs 不带历史。

用法:
    python eval/run_multi_eval.py --mode both --verbose
    python eval/run_multi_eval.py --ids M01,M02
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

from eval.run_eval import extract_agent_rows, gold_rows, results_match, trace_tokens  # noqa: E402
from src.agent.loop import Agent  # noqa: E402
from src.agent.state import Turn  # noqa: E402
from src.llm import DeepSeekLLM  # noqa: E402

QUESTIONS_PATH = ROOT / "eval" / "questions_multi.json"


def evaluate_multi(
    agent: Any,
    cases: list[dict[str, Any]],
    with_history: bool,
    verbose: bool = False,
) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    for case in cases:
        setup_tokens = 0
        setup_status = None
        history: list[Turn] | None = None
        if with_history:
            setup_result = agent.run(case["setup"])
            setup_tokens = trace_tokens(setup_result.trace_path)
            setup_status = setup_result.status
            history = [
                Turn(
                    question=case["setup"],
                    answer=setup_result.answer,
                    sqls=list(setup_result.sqls),
                )
            ]
        result = agent.run(case["question"], history=history)
        pred_rows = extract_agent_rows(result)
        correct = results_match(gold_rows(case), pred_rows)
        tokens = trace_tokens(result.trace_path)
        results.append(
            {
                "id": case["id"],
                "correct": correct,
                "status": result.status,
                "setup_status": setup_status,
                "steps": len(result.steps),
                "tokens": tokens,
                "setup_tokens": setup_tokens,
            }
        )
        if verbose:
            extra = f" setup={setup_status}" if with_history else ""
            print(
                f"{case['id']} {'PASS' if correct else 'FAIL'} status={result.status}{extra} "
                f"steps={len(result.steps)} tokens={tokens} | {case['question']}"
            )
    total = len(results)
    correct_n = sum(1 for r in results if r["correct"])
    avg_tokens = round(sum(r["tokens"] for r in results) / total, 1) if total else 0
    return {
        "total": total,
        "correct": correct_n,
        "accuracy": round(correct_n / total, 4) if total else 0.0,
        "avg_tokens": avg_tokens,
        "cases": results,
    }


def print_summary(name: str, metrics: dict[str, Any]) -> None:
    print(f"\n== {name} ==")
    print(
        f"追问题: {metrics['correct']}/{metrics['total']}  "
        f"执行准确率={metrics['accuracy']:.2%}"
    )
    print(f"平均 token（仅追问问答）: {metrics['avg_tokens']}")
    bad = [c["id"] for c in metrics["cases"] if not c["correct"]]
    if bad:
        print("未通过: " + ", ".join(bad))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="多轮追问评测")
    parser.add_argument("--mode", choices=["history", "no_history", "both"], default="both")
    parser.add_argument("--ids", default=None, help="只跑指定题号，逗号分隔，如 M01,M02")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--questions", default=str(QUESTIONS_PATH))
    args = parser.parse_args(argv)

    cases = json.loads(Path(args.questions).read_text(encoding="utf-8"))
    if args.ids:
        wanted = {item.strip().upper() for item in args.ids.split(",") if item.strip()}
        cases = [c for c in cases if c["id"].upper() in wanted]

    llm = DeepSeekLLM()
    if args.mode in {"history", "both"}:
        agent = Agent(llm, max_steps=8)
        print_summary("多轮追问 · 带历史", evaluate_multi(agent, cases, True, args.verbose))
    if args.mode in {"no_history", "both"}:
        agent = Agent(llm, max_steps=8)
        print_summary("多轮追问 · 不带历史", evaluate_multi(agent, cases, False, args.verbose))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
