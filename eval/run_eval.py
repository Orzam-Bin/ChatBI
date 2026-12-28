"""评测脚本：Agent 与单轮基线对比 gold SQL。

用法:
    python eval/run_eval.py --mode both --limit 5 --verbose
    python eval/run_eval.py --mode agent
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from itertools import permutations
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.agent.loop import Agent  # noqa: E402
from src.agent.state import AgentResult  # noqa: E402
from src.config import DB_PATH  # noqa: E402
from src.guards.sql_guard import execute_sql  # noqa: E402
from src.llm import DeepSeekLLM  # noqa: E402
from src.tools.export_tool import find_last_sql_result  # noqa: E402
from src.tools.rules_tool import search_rules  # noqa: E402
from src.tools.sql_tool import run_sql  # noqa: E402

QUESTIONS_PATH = ROOT / "data" / "questions.json"
SQL_BLOCK = re.compile(r"```(?:sql)?\s*(.*?)```", re.IGNORECASE | re.DOTALL)
SQL_START = re.compile(r"(?is)\b(select|with)\b")
BASELINE_SYSTEM = (
    "你是 SQL 生成助手。根据下面的 SQLite 表结构和业务口径，把用户问题翻译成一条只读 SELECT 查询。"
    "只输出 SQL，不要解释，不要 Markdown 代码块。"
    "只查询回答问题需要的列；问单个最高/最低/最多/最少时用 LIMIT 1；问前 N 时只返回 N 行。"
    "\n\n表结构：\n{schema}\n\n业务口径（可能只包含相关条目）：\n{rules}"
)


def normalize_value(value: Any) -> Any:
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float)):
        return round(float(value), 2)
    return str(value).strip()


def normalize_rows(rows: list[list[Any]]) -> list[tuple[Any, ...]]:
    normalized = [tuple(normalize_value(v) for v in row) for row in rows]
    return sorted(normalized, key=repr)


def results_match(gold_rows: list[list[Any]], pred_rows: list[list[Any]] | None) -> bool:
    if pred_rows is None:
        return False
    if not gold_rows:
        return len(pred_rows) == 0
    if not pred_rows:
        return False
    gold = [tuple(normalize_value(v) for v in row) for row in gold_rows]
    pred = [tuple(normalize_value(v) for v in row) for row in pred_rows]
    ncols = len(gold[0])
    pred_ncols = len(pred[0])
    if pred_ncols < ncols:
        return False
    for perm in permutations(range(pred_ncols), ncols):
        projected = sorted((tuple(row[i] for i in perm) for row in pred), key=repr)
        if len(gold) == 1:
            if any(tuple(gold[0]) == p for p in projected):
                return True
        elif projected == sorted(gold, key=repr):
            return True
    return False


def extract_agent_rows(result: AgentResult) -> list[list[Any]] | None:
    content = find_last_sql_result(result.steps)
    if content is None:
        return None
    return content.get("rows")


def trace_tokens(trace_path: str | None) -> int:
    if not trace_path:
        return 0
    path = Path(trace_path)
    if not path.exists():
        return 0
    total = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if record.get("event") == "llm_call":
            total += int(record.get("prompt_tokens", 0) or 0)
            total += int(record.get("completion_tokens", 0) or 0)
        elif record.get("event") == "tool_call":
            # 工具内部的辅助模型调用（如规则重排）也计入 token
            total += int(record.get("extra_prompt_tokens", 0) or 0)
            total += int(record.get("extra_completion_tokens", 0) or 0)
        elif record.get("event") == "compaction":
            # 历史压缩的摘要调用也计入 token
            total += int(record.get("prompt_tokens", 0) or 0)
            total += int(record.get("completion_tokens", 0) or 0)
    return total


def gold_rows(question: dict[str, Any]) -> list[list[Any]]:
    res = execute_sql(question["gold_sql"])
    if not res.get("ok"):
        raise RuntimeError(f"gold SQL 失败 {question['id']}: {res.get('error')}")
    return res["rows"]


def _ratio(numerator: int, denominator: int) -> float:
    return round(numerator / denominator, 4) if denominator else 0.0


def evaluate_agent(
    agent: Any,
    questions: list[dict[str, Any]],
    limit: int | None = None,
    verbose: bool = False,
) -> dict[str, Any]:
    data_qs = [q for q in questions if not q.get("refusal")]
    refusal_qs = [q for q in questions if q.get("refusal")]
    if limit is not None:
        data_qs = data_qs[:limit]
        refusal_qs = refusal_qs[:limit]

    cases: list[dict[str, Any]] = []
    for q in data_qs:
        result = agent.run(q["question"])
        pred_rows = extract_agent_rows(result)
        correct = results_match(gold_rows(q), pred_rows)
        tokens = trace_tokens(result.trace_path)
        cases.append(
            {
                "id": q["id"],
                "question": q["question"],
                "type": "data",
                "correct": correct,
                "has_sql_result": pred_rows is not None,
                "status": result.status,
                "steps": len(result.steps),
                "tokens": tokens,
            }
        )
        if verbose:
            print(
                f"{q['id']} {'PASS' if correct else 'FAIL'} status={result.status} "
                f"steps={len(result.steps)} tokens={tokens} | {q['question']}"
            )

    for q in refusal_qs:
        result = agent.run(q["question"])
        correct = result.status == "refused"
        tokens = trace_tokens(result.trace_path)
        cases.append(
            {
                "id": q["id"],
                "question": q["question"],
                "type": "refusal",
                "correct": correct,
                "has_sql_result": False,
                "status": result.status,
                "steps": len(result.steps),
                "tokens": tokens,
            }
        )
        if verbose:
            print(f"{q['id']} {'PASS' if correct else 'FAIL'} status={result.status} | {q['question']}")

    data_cases = [c for c in cases if c["type"] == "data"]
    refusal_cases = [c for c in cases if c["type"] == "refusal"]
    return {
        "data_total": len(data_cases),
        "data_correct": sum(1 for c in data_cases if c["correct"]),
        "execution_accuracy": _ratio(sum(1 for c in data_cases if c["correct"]), len(data_cases)),
        "sql_success_rate": _ratio(sum(1 for c in data_cases if c["has_sql_result"]), len(data_cases)),
        "refusal_total": len(refusal_cases),
        "refusal_correct": sum(1 for c in refusal_cases if c["correct"]),
        "refusal_accuracy": _ratio(sum(1 for c in refusal_cases if c["correct"]), len(refusal_cases)),
        "avg_steps": round(sum(c["steps"] for c in data_cases) / len(data_cases), 2) if data_cases else 0,
        "avg_tokens": round(sum(c["tokens"] for c in cases) / len(cases), 1) if cases else 0,
        "cases": cases,
    }


def build_schema_text(db_path: Path | str = DB_PATH) -> str:
    path = Path(db_path).resolve().as_posix()
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        tables = [
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        lines = []
        for table in tables:
            cols = conn.execute(f"PRAGMA table_info({table})").fetchall()
            lines.append(f"{table}(" + ", ".join(f"{c[1]} {c[2]}" for c in cols) + ")")
        return "\n".join(lines)
    finally:
        conn.close()


def extract_sql_from_text(text: str | None) -> str | None:
    if not text:
        return None
    match = SQL_BLOCK.search(text)
    if match:
        text = match.group(1)
    match = SQL_START.search(text)
    if match:
        text = text[match.start() :]
    text = text.strip()
    return text or None


def retrieve_rules_text(question: str) -> str:
    res = search_rules(question)
    if not res.ok or not res.content.get("results"):
        return ""
    return "\n\n".join(f"【{r['title']}】\n{r['text']}" for r in res.content["results"])


def baseline_sql(
    llm: Any,
    question: str,
    schema: str,
    rules_text: str = "",
) -> tuple[str | None, Any]:
    messages = [
        {"role": "system", "content": BASELINE_SYSTEM.format(schema=schema, rules=rules_text or "（无）")},
        {"role": "user", "content": question},
    ]
    response = llm.chat(messages, None)
    content = response.message.get("content") if isinstance(response.message, dict) else None
    return extract_sql_from_text(content), response


def evaluate_baseline(
    llm: Any,
    questions: list[dict[str, Any]],
    limit: int | None = None,
    verbose: bool = False,
) -> dict[str, Any]:
    data_qs = [q for q in questions if not q.get("refusal")]
    if limit is not None:
        data_qs = data_qs[:limit]
    schema = build_schema_text()
    cases: list[dict[str, Any]] = []
    for q in data_qs:
        rules_text = retrieve_rules_text(q["question"])
        sql, response = baseline_sql(llm, q["question"], schema, rules_text)
        pred_rows = None
        sql_ok = False
        if sql:
            result = run_sql(sql)
            if result.ok:
                pred_rows = result.content.get("rows")
                sql_ok = True
        correct = results_match(gold_rows(q), pred_rows)
        tokens = int(getattr(response, "prompt_tokens", 0) or 0) + int(
            getattr(response, "completion_tokens", 0) or 0
        )
        cases.append(
            {
                "id": q["id"],
                "question": q["question"],
                "type": "data",
                "correct": correct,
                "has_sql_result": sql_ok,
                "sql": sql,
                "tokens": tokens,
            }
        )
        if verbose:
            print(f"{q['id']} {'PASS' if correct else 'FAIL'} tokens={tokens} | {q['question']}")
    return {
        "data_total": len(cases),
        "data_correct": sum(1 for c in cases if c["correct"]),
        "execution_accuracy": _ratio(sum(1 for c in cases if c["correct"]), len(cases)),
        "sql_success_rate": _ratio(sum(1 for c in cases if c["has_sql_result"]), len(cases)),
        "avg_tokens": round(sum(c["tokens"] for c in cases) / len(cases), 1) if cases else 0,
        "cases": cases,
    }


def summarize_runs(runs: list[dict[str, Any]]) -> dict[str, Any]:
    """聚合多次运行的指标：均值/最低/最高，以及每道题的通过次数。"""
    keys = ("execution_accuracy", "sql_success_rate", "refusal_accuracy", "avg_steps", "avg_tokens")
    metrics: dict[str, dict[str, float]] = {}
    for key in keys:
        values = [float(m.get(key, 0) or 0) for m in runs]
        metrics[key] = {
            "mean": round(sum(values) / len(values), 4),
            "min": min(values),
            "max": max(values),
        }
    per_case: dict[str, dict[str, Any]] = {}
    for m in runs:
        for c in m.get("cases", []):
            item = per_case.setdefault(
                c["id"], {"id": c["id"], "type": c["type"], "passes": 0, "runs": 0}
            )
            item["runs"] += 1
            item["passes"] += 1 if c["correct"] else 0
    return {"runs": len(runs), "metrics": metrics, "cases": list(per_case.values())}


def format_instability(summary: dict[str, Any]) -> list[str]:
    """返回未全过的题：波动题（N/M）与全挂题（0/M）。"""
    lines = []
    for c in summary.get("cases", []):
        if c["passes"] < c["runs"]:
            if c["passes"] == 0:
                lines.append(f"{c['id']}(0/{c['runs']})")
            else:
                lines.append(f"{c['id']}({c['passes']}/{c['runs']})")
    return lines


def print_runs_summary(name: str, summary: dict[str, Any]) -> None:
    m = summary["metrics"]
    print(f"\n== {name} · {summary['runs']} 次运行 ==")
    print(
        f"执行准确率: 均值={m['execution_accuracy']['mean']:.2%}  "
        f"最低={m['execution_accuracy']['min']:.2%}  最高={m['execution_accuracy']['max']:.2%}"
    )
    print(
        f"SQL 有效率: 均值={m['sql_success_rate']['mean']:.2%}  "
        f"最低={m['sql_success_rate']['min']:.2%}  最高={m['sql_success_rate']['max']:.2%}"
    )
    if m.get("refusal_accuracy", {}).get("max"):
        print(
            f"越界拒答率: 均值={m['refusal_accuracy']['mean']:.2%}  "
            f"最低={m['refusal_accuracy']['min']:.2%}  最高={m['refusal_accuracy']['max']:.2%}"
        )
    print(
        f"平均步数: 均值={m['avg_steps']['mean']:.2f}  "
        f"最低={m['avg_steps']['min']:.2f}  最高={m['avg_steps']['max']:.2f}"
    )
    print(
        f"平均 token: 均值={m['avg_tokens']['mean']:.1f}  "
        f"最低={m['avg_tokens']['min']:.1f}  最高={m['avg_tokens']['max']:.1f}"
    )
    unstable = format_instability(summary)
    if unstable:
        print("未全过: " + ", ".join(unstable))


def print_summary(name: str, metrics: dict[str, Any]) -> None:
    print(f"\n== {name} ==")
    print(
        f"数据题: {metrics.get('data_correct', 0)}/{metrics.get('data_total', 0)}  "
        f"执行准确率={metrics.get('execution_accuracy', 0):.2%}"
    )
    print(f"SQL 有效率: {metrics.get('sql_success_rate', 0):.2%}")
    if metrics.get("refusal_total"):
        print(
            f"越界拒答: {metrics.get('refusal_correct', 0)}/{metrics.get('refusal_total', 0)}  "
            f"拒答率={metrics.get('refusal_accuracy', 0):.2%}"
        )
    print(f"平均步数: {metrics.get('avg_steps', 0)}  平均 token: {metrics.get('avg_tokens', 0)}")
    bad = [c["id"] for c in metrics.get("cases", []) if not c["correct"]]
    if bad:
        print("未通过: " + ", ".join(bad))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ChatBI Agent 评测")
    parser.add_argument("--mode", choices=["agent", "baseline", "both"], default="both")
    parser.add_argument("--limit", type=int, default=None, help="只跑前 N 道题（冒烟用）")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--questions", default=str(QUESTIONS_PATH))
    parser.add_argument("--ids", default=None, help="只跑指定题号，逗号分隔，如 Q26,Q29,Q30")
    parser.add_argument("--runs", type=int, default=1, help="重复运行次数，多跑时输出均值/最低/最高")
    parser.add_argument(
        "--schema-in-prompt",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="把紧凑 schema 摘要放进 system prompt 并去掉 list_tables/describe_table（默认开启）；"
        "--no-schema-in-prompt 恢复用工具查表",
    )
    parser.add_argument(
        "--ablation",
        choices=["none", "no-verifier", "no-repair", "no-rules"],
        default="none",
        help="消融实验：no-verifier 跳过回答校验；no-repair 关闭修复循环；no-rules 去掉 search_rules",
    )
    parser.add_argument(
        "--rule-rerank",
        action="store_true",
        help="search_rules 候选再用 LLM 精排（检索评测 hit@1/MRR 更高，但每次检索多一次模型调用）",
    )
    args = parser.parse_args(argv)

    questions = json.loads(Path(args.questions).read_text(encoding="utf-8"))
    if args.ids:
        wanted = {item.strip().upper() for item in args.ids.split(",") if item.strip()}
        questions = [q for q in questions if q["id"].upper() in wanted]
    runs = max(1, args.runs)
    llm = DeepSeekLLM()
    if args.mode in {"agent", "both"}:
        agent_name = "Agent（RAG + 护栏 + 修复循环）"
        if args.schema_in_prompt:
            agent_name += " · schema 进 system prompt"
        agent_kwargs: dict[str, Any] = {"max_steps": 8, "include_schema": args.schema_in_prompt}
        if args.ablation == "no-verifier":
            agent_kwargs["verify_enabled"] = False
            agent_name += " · 消融：去校验"
        elif args.ablation == "no-repair":
            agent_kwargs["max_repair_rounds"] = 0
            agent_name += " · 消融：去修复循环"
        elif args.ablation == "no-rules":
            agent_kwargs["rules_enabled"] = False
            agent_name += " · 消融：去掉 search_rules"
        if args.rule_rerank:
            agent_kwargs["rule_rerank"] = True
            agent_name += " · 规则重排"
        all_metrics = []
        for i in range(runs):
            if runs > 1:
                print(f"\n--- Agent 第 {i + 1}/{runs} 次 ---")
            agent = Agent(llm, **agent_kwargs)
            metrics = evaluate_agent(agent, questions, limit=args.limit, verbose=args.verbose)
            print_summary(agent_name, metrics)
            all_metrics.append(metrics)
        if runs > 1:
            print_runs_summary(agent_name, summarize_runs(all_metrics))
    if args.mode in {"baseline", "both"}:
        all_metrics = []
        for i in range(runs):
            if runs > 1:
                print(f"\n--- Baseline 第 {i + 1}/{runs} 次 ---")
            metrics = evaluate_baseline(llm, questions, limit=args.limit, verbose=args.verbose)
            print_summary("Baseline（单轮：schema + 规则检索 → SQL）", metrics)
            all_metrics.append(metrics)
        if runs > 1:
            print_runs_summary("Baseline（单轮：schema + 规则检索 → SQL）", summarize_runs(all_metrics))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
