"""多轮上下文压缩评测：6 轮对话，第 6 轮引用第 1 轮出现的实体。

用法:
    python eval/run_compaction_eval.py --runs 3 --verbose

对比两种历史处理：
- window：只用最近 max_history_turns=2 轮（默认）
- compact：较早轮次用 LLM 摘要压缩（compact_history=True），摘要放进 system prompt

第 2–5 轮是 4 个中性问题（总净销售额 / 退款率 / 平均订单金额 / 活跃客户数），
窗口里看不到第 1 轮的实体，只有摘要里才有，用来检验压缩是否保住了关键信息。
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

QUESTIONS_PATH = ROOT / "eval" / "questions_compaction.json"


def evaluate_mode(
    llm: Any,
    conversations: list[dict[str, Any]],
    compact: bool,
    runs: int,
    verbose: bool = False,
) -> dict[str, Any]:
    run_metrics: list[dict[str, float]] = []
    per_conv_pass: list[dict[str, bool]] = []
    for run_idx in range(runs):
        agent = Agent(llm, max_steps=8, compact_history=compact)
        correct = 0
        final_tokens: list[int] = []
        conv_pass: dict[str, bool] = {}
        for conv in conversations:
            history: list[Turn] = []
            result = None
            for turn in conv["turns"]:
                result = agent.run(turn, history=history)
                history.append(
                    Turn(question=turn, answer=result.answer, sqls=list(result.sqls))
                )
            pred_rows = extract_agent_rows(result)
            ok = results_match(
                gold_rows({"id": conv["id"], "gold_sql": conv["final_gold_sql"]}), pred_rows
            )
            correct += 1 if ok else 0
            final_tokens.append(trace_tokens(result.trace_path))
            conv_pass[conv["id"]] = ok
            if verbose:
                print(
                    f"  [{run_idx + 1}/{runs}] {conv['id']} {'PASS' if ok else 'FAIL'} "
                    f"status={result.status} tokens={final_tokens[-1]}",
                    flush=True,
                )
        total = len(conversations)
        run_metrics.append(
            {
                "accuracy": round(correct / total, 4) if total else 0.0,
                "avg_tokens": round(sum(final_tokens) / total, 1) if total else 0.0,
            }
        )
        per_conv_pass.append(conv_pass)

    def _agg(key: str) -> dict[str, float]:
        values = [m[key] for m in run_metrics]
        return {"mean": round(sum(values) / len(values), 4), "min": min(values), "max": max(values)}

    return {
        "mode": "compact" if compact else "window",
        "runs": runs,
        "accuracy": _agg("accuracy"),
        "avg_tokens": _agg("avg_tokens"),
        "per_conv_pass": per_conv_pass,
    }


def print_mode(summary: dict[str, Any], conv_ids: list[str]) -> None:
    acc = summary["accuracy"]
    tokens = summary["avg_tokens"]
    print(f"\n== {summary['mode']} · {summary['runs']} 次运行 ==")
    print(f"末轮准确率: 均值={acc['mean']:.2%}  最低={acc['min']:.2%}  最高={acc['max']:.2%}")
    print(f"末轮平均 token: 均值={tokens['mean']:.1f}  最低={tokens['min']:.1f}  最高={tokens['max']:.1f}")
    for conv_id in conv_ids:
        passes = sum(1 for run in summary["per_conv_pass"] if run.get(conv_id))
        print(f"  {conv_id}: {passes}/{summary['runs']}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="多轮上下文压缩评测")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--questions", default=str(QUESTIONS_PATH))
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)

    conversations = json.loads(Path(args.questions).read_text(encoding="utf-8"))
    conv_ids = [c["id"] for c in conversations]
    llm = DeepSeekLLM()
    runs = max(1, args.runs)
    for compact in (False, True):
        summary = evaluate_mode(llm, conversations, compact, runs, verbose=args.verbose)
        print_mode(summary, conv_ids)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
