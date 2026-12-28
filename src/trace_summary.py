"""Trace 汇总：跑完一批任务后看过程指标（步数、延迟、工具失败率、token、缓存）。

用法:
    python -m src.trace_summary
    python -m src.trace_summary --last 105
    python -m src.trace_summary --dir traces --json
"""
from __future__ import annotations

import argparse
import json
import math
from collections import Counter
from pathlib import Path
from typing import Any

from .config import TRACE_DIR


def percentile(values: list[float], p: float) -> float:
    """最近秩百分位（nearest-rank）。"""
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil(p / 100 * len(ordered)) - 1))
    return float(ordered[index])


def load_runs(trace_dir: Path | str = TRACE_DIR, last: int | None = None) -> list[list[dict[str, Any]]]:
    """按修改时间读 JSONL trace；last 只取最近 N 个文件。"""
    files = sorted(Path(trace_dir).glob("*.jsonl"), key=lambda p: p.stat().st_mtime)
    if last is not None:
        files = files[-last:]
    runs: list[list[dict[str, Any]]] = []
    for path in files:
        records = []
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        if records:
            runs.append(records)
    return runs


def _ratio(numerator: float, denominator: float) -> float:
    return round(numerator / denominator, 4) if denominator else 0.0


def summarize(runs: list[list[dict[str, Any]]]) -> dict[str, Any]:
    statuses: Counter[str] = Counter()
    steps: list[float] = []
    llm_ms: list[float] = []
    tool_ms: list[float] = []
    tool_counts: Counter[str] = Counter()
    tool_failures: Counter[str] = Counter()
    prompt_tokens = completion_tokens = 0
    cache_hit = cache_miss = 0
    repair_rounds = no_progress_events = 0
    runs_with_llm = 0

    for records in runs:
        finish = next((r for r in records if r.get("event") == "finish"), {})
        status = finish.get("status", "unknown")
        statuses[status] += 1
        has_llm = False
        for record in records:
            event = record.get("event")
            if event == "llm_call":
                has_llm = True
                llm_ms.append(float(record.get("elapsed_ms") or 0))
                prompt_tokens += int(record.get("prompt_tokens") or 0)
                completion_tokens += int(record.get("completion_tokens") or 0)
                cache_hit += int(record.get("prompt_cache_hit_tokens") or 0)
                cache_miss += int(record.get("prompt_cache_miss_tokens") or 0)
            elif event == "tool_call":
                tool = str(record.get("tool") or "unknown")
                tool_counts[tool] += 1
                tool_ms.append(float(record.get("elapsed_ms") or 0))
                if not record.get("ok"):
                    tool_failures[tool] += 1
            elif event == "repair":
                repair_rounds += 1
            elif event == "no_progress":
                no_progress_events += 1
        if has_llm:
            runs_with_llm += 1
            # 步数只统计真正调用过模型的运行（拒答题 steps=0 不算进来）
            if isinstance(finish.get("steps"), int):
                steps.append(float(finish["steps"]))

    tool_calls = sum(tool_counts.values())
    tool_failed = sum(tool_failures.values())
    total_tokens = prompt_tokens + completion_tokens
    return {
        "runs": len(runs),
        "runs_with_llm": runs_with_llm,
        "statuses": dict(statuses),
        "steps": {
            "avg": round(sum(steps) / len(steps), 2) if steps else 0.0,
            "p50": percentile(steps, 50),
            "p95": percentile(steps, 95),
            "max": max(steps) if steps else 0.0,
        },
        "llm_latency_ms": {
            "calls": len(llm_ms),
            "p50": round(percentile(llm_ms, 50), 1),
            "p95": round(percentile(llm_ms, 95), 1),
        },
        "tool_latency_ms": {
            "calls": len(tool_ms),
            "p50": round(percentile(tool_ms, 50), 1),
            "p95": round(percentile(tool_ms, 95), 1),
        },
        "tools": {
            "calls": tool_calls,
            "failure_rate": _ratio(tool_failed, tool_calls),
            "by_tool": dict(tool_counts),
            "failures_by_tool": dict(tool_failures),
        },
        "tokens": {
            "prompt": prompt_tokens,
            "completion": completion_tokens,
            "total": total_tokens,
            "avg_per_run": round(total_tokens / runs_with_llm, 1) if runs_with_llm else 0.0,
        },
        "cache": {
            "hit_tokens": cache_hit,
            "miss_tokens": cache_miss,
            "hit_rate": _ratio(cache_hit, cache_hit + cache_miss),
        },
        "repair_rounds": repair_rounds,
        "no_progress_events": no_progress_events,
    }


def print_summary(summary: dict[str, Any]) -> None:
    print("== Trace 汇总 ==")
    print(f"运行：{summary['runs']}（其中有 LLM 调用 {summary['runs_with_llm']}）")
    print("状态：" + ", ".join(f"{k}={v}" for k, v in sorted(summary["statuses"].items())))
    s = summary["steps"]
    print(f"步数：平均 {s['avg']}  P50 {s['p50']}  P95 {s['p95']}  最大 {s['max']}")
    llm = summary["llm_latency_ms"]
    tool = summary["tool_latency_ms"]
    print(f"LLM 调用：{llm['calls']} 次  延迟 P50 {llm['p50']}ms  P95 {llm['p95']}ms")
    tools = summary["tools"]
    print(
        f"工具调用：{tools['calls']} 次  失败率 {tools['failure_rate']:.2%}  "
        f"按工具 {tools['by_tool']}"
    )
    if tools["failures_by_tool"]:
        print(f"工具失败：{tools['failures_by_tool']}")
    print(f"工具延迟：P50 {tool['p50']}ms  P95 {tool['p95']}ms")
    tokens = summary["tokens"]
    print(
        f"Token：prompt {tokens['prompt']} + completion {tokens['completion']} = {tokens['total']}"
        f"，平均每次运行 {tokens['avg_per_run']}"
    )
    cache = summary["cache"]
    print(
        f"缓存：命中 {cache['hit_tokens']} / 未命中 {cache['miss_tokens']}，"
        f"命中率 {cache['hit_rate']:.2%}（接口未返回缓存字段时为空）"
    )
    print(f"修复轮：{summary['repair_rounds']} 次；no_progress 事件：{summary['no_progress_events']} 次")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Trace 汇总")
    parser.add_argument("--dir", default=str(TRACE_DIR))
    parser.add_argument("--last", type=int, default=None, help="只看最近 N 个 trace 文件")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args(argv)

    runs = load_runs(args.dir, last=args.last)
    summary = summarize(runs)
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print_summary(summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
