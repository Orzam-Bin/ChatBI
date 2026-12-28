"""BIRD dev 子集评测：把 Agent / 单轮基线放到公开 text-to-SQL 基准上跑。

用法:
    python eval/run_bird_eval.py --mode both            # Agent + 单轮基线
    python eval/run_bird_eval.py --mode agent --limit 10

设计:
- 子集来自 eval/bird_subset.json（5 个 BIRD dev 库 × 20 题，见 scripts/build_bird_subset.py）
- 通过环境变量 CHATBI_DB_PATH / CHATBI_ALLOWED_TABLES 在子进程里切换数据库与白名单
  （src/config.py 在导入时读取环境变量，所以每个库单独起一个 worker 子进程）
- Agent：schema 进 system prompt、无业务规则（rules_enabled=False）、问题自带 evidence 注入 extra_context
- 基线：schema + evidence + 问题 → 一条 SQL（单轮，无工具）
- 比对：严格集合比对（行数相同、列数相同、数值保留 2 位），比主评测的宽松规则更严格
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
SUBSET_PATH = ROOT / "eval" / "bird_subset.json"
DBS_DIR = ROOT / "data" / "bird" / "extract" / "dev_databases" / "dev_databases"

BASELINE_SYSTEM = (
    "你是 SQL 生成助手。根据下面的 SQLite 表结构和补充信息，把用户问题翻译成一条只读 SELECT 查询。"
    "只输出 SQL，不要解释，不要 Markdown 代码块。\n\n"
    "表结构：\n{schema}\n\n补充信息（可为空）：\n{evidence}"
)

GENERIC_AGENT_SYSTEM = """You are a data analysis agent answering questions about a SQLite database.
Follow these rules:
1. The database schema is given below; do not try to list tables.
2. Use run_sql to execute a read-only SELECT query. If a query fails or returns nothing, fix it and retry.
3. Use exact table and column names; quote identifiers that contain spaces or reserved words with double quotes.
4. Return ONLY the columns the question asks for; do not add extra columns.
   If the question asks for one item, return LIMIT 1; if it asks for N, return N rows.
5. Keep the final answer concise and based on the run_sql result.

Database schema:
{schema}"""


def _norm_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return round(float(value), 2)
    return str(value).strip()


def strict_match(gold: list[list[Any]] | None, pred: list[list[Any]] | None) -> bool:
    """行数、列数都要相同；按行多重集比较（忽略行顺序）。"""
    if gold is None or pred is None:
        return False
    if len(gold) != len(pred):
        return False
    if gold and pred and len(gold[0]) != len(pred[0]):
        return False
    g = sorted(tuple(_norm_value(v) for v in row) for row in gold)
    p = sorted(tuple(_norm_value(v) for v in row) for row in pred)
    return g == p


def _run_sql_raw(db_path: Path, sql: str, timeout_s: float = 5.0) -> list[list[Any]] | None:
    conn = sqlite3.connect(f"file:{db_path.resolve().as_posix()}?mode=ro", uri=True)
    deadline = time.monotonic() + timeout_s

    def _progress() -> int:
        return 1 if time.monotonic() > deadline else 0

    try:
        conn.set_progress_handler(_progress, 10000)
        rows = conn.execute(sql).fetchmany(501)
        return [list(row) for row in rows]
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def _worker(args: argparse.Namespace) -> int:
    # 此函数在独立子进程里运行：环境变量 CHATBI_DB_PATH / CHATBI_ALLOWED_TABLES 已在进程启动前设好
    from eval.run_eval import extract_sql_from_text, trace_tokens
    from src.agent.loop import Agent
    from src.llm import DeepSeekLLM
    from src.tools.schema_tools import schema_summary

    questions = json.loads(Path(args.questions_file).read_text(encoding="utf-8"))
    db_path = Path(args.db_path)
    llm = DeepSeekLLM()
    results: list[dict[str, Any]] = []

    if args.mode in {"agent", "agent_generic"}:
        if args.mode == "agent_generic":
            system_prompt_override = GENERIC_AGENT_SYSTEM.format(schema=schema_summary())
        for q in questions:
            agent = Agent(
                llm,
                max_steps=8,
                include_schema=True,
                rules_enabled=False,
                use_memory=False,
                extra_context=q.get("evidence") or None,
                system_prompt_override=system_prompt_override if args.mode == "agent_generic" else None,
            )
            result = agent.run(q["question"])
            pred_rows = None
            last_sql = ""
            for step in reversed(result.steps):
                if step.tool == "run_sql" and step.ok:
                    content = step.content or {}
                    if isinstance(content, dict) and "rows" in content:
                        pred_rows = content["rows"]
                        step_args = step.args if isinstance(step.args, dict) else {}
                        last_sql = str(step_args.get("sql") or "")
                        break
            gold = _run_sql_raw(db_path, q["gold_sql"])
            results.append(
                {
                    "id": q["id"],
                    "db_id": q["db_id"],
                    "mode": args.mode,
                    "correct": strict_match(gold, pred_rows),
                    "status": result.status,
                    "steps": len(result.steps),
                    "tokens": trace_tokens(result.trace_path),
                    "sql": last_sql[:300],
                }
            )
    else:
        schema = schema_summary()
        for q in questions:
            content = q["question"]
            messages = [
                {
                    "role": "system",
                    "content": BASELINE_SYSTEM.format(schema=schema, evidence=q.get("evidence") or "（无）"),
                },
                {"role": "user", "content": content},
            ]
            response = llm.chat(messages, None)
            text = response.message.get("content") if isinstance(response.message, dict) else ""
            sql = extract_sql_from_text(text)
            pred_rows = _run_sql_raw(db_path, sql) if sql else None
            gold = _run_sql_raw(db_path, q["gold_sql"])
            results.append(
                {
                    "id": q["id"],
                    "db_id": q["db_id"],
                    "mode": "baseline",
                    "correct": strict_match(gold, pred_rows),
                    "sql": (sql or "")[:300],
                    "tokens": int(response.prompt_tokens) + int(response.completion_tokens),
                }
            )

    out_path = Path(args.out)
    with out_path.open("w", encoding="utf-8") as fh:
        for item in results:
            fh.write(json.dumps(item, ensure_ascii=False) + "\n")
    return 0


def _allowed_names(db_path: Path) -> list[str]:
    conn = sqlite3.connect(f"file:{db_path.resolve().as_posix()}?mode=ro", uri=True)
    try:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table', 'view') "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
        return [name for (name,) in rows]
    finally:
        conn.close()


def _run_worker(mode: str, db_id: str, db_path: Path, questions: list[dict], tmp_dir: Path) -> list[dict]:
    qfile = tmp_dir / f"{mode}_{db_id}_q.json"
    ofile = tmp_dir / f"{mode}_{db_id}_out.jsonl"
    qfile.write_text(json.dumps(questions, ensure_ascii=False), encoding="utf-8")
    tables = _allowed_names(db_path)
    env = {
        **os.environ,
        "CHATBI_DB_PATH": str(db_path),
        "CHATBI_ALLOWED_TABLES": ",".join(tables),
        "PYTHONIOENCODING": "utf-8",
    }
    cmd = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--worker",
        "--mode",
        mode,
        "--db-id",
        db_id,
        "--db-path",
        str(db_path),
        "--questions-file",
        str(qfile),
        "--out",
        str(ofile),
    ]
    subprocess.run(cmd, cwd=str(ROOT), env=env, check=True)
    return [json.loads(line) for line in ofile.read_text(encoding="utf-8").splitlines() if line.strip()]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="BIRD dev 子集评测")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument(
        "--mode",
        choices=["agent", "agent_generic", "baseline", "both", "all"],
        default="both",
        help="agent=ChatBI 默认中文 prompt；agent_generic=通用英文 prompt；both=agent+baseline；all=三种全跑",
    )
    parser.add_argument("--subset", default=str(SUBSET_PATH))
    parser.add_argument("--dbs-dir", default=str(DBS_DIR))
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--runs", type=int, default=1, help="重复运行次数，多跑输出均值/最低/最高")
    parser.add_argument("--db-id", default=None)
    parser.add_argument("--db-path", default=None)
    parser.add_argument("--questions-file", default=None)
    parser.add_argument("--out", default=None)
    args = parser.parse_args(argv)

    if args.worker:
        return _worker(args)

    subset = json.loads(Path(args.subset).read_text(encoding="utf-8"))
    questions = subset["questions"]
    if args.limit is not None:
        questions = questions[: args.limit]
    if args.mode == "both":
        modes = ["agent", "baseline"]
    elif args.mode == "all":
        modes = ["agent", "agent_generic", "baseline"]
    else:
        modes = [args.mode]

    by_db: dict[str, list[dict]] = {}
    for q in questions:
        by_db.setdefault(q["db_id"], []).append(q)

    runs = max(1, args.runs)
    all_results: dict[str, list[list[dict]]] = {mode: [[] for _ in range(runs)] for mode in modes}
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        for run_idx in range(runs):
            if runs > 1:
                print(f"\n--- 第 {run_idx + 1}/{runs} 轮 ---", flush=True)
            for db_id, db_questions in by_db.items():
                db_path = Path(args.dbs_dir) / db_id / f"{db_id}.sqlite"
                if not db_path.exists():
                    print(f"跳过 {db_id}: 找不到 {db_path}")
                    continue
                for mode in modes:
                    rows = _run_worker(mode, db_id, db_path, db_questions, tmp_dir)
                    for row in rows:
                        row["run"] = run_idx + 1
                    all_results[mode][run_idx].extend(rows)
                    print(
                        f"[{mode}] {db_id}: {sum(1 for r in rows if r['correct'])}/{len(rows)}",
                        flush=True,
                    )

    difficulty = {q["id"]: q.get("difficulty") for q in questions}
    for mode in modes:
        per_run = all_results[mode]
        flat = [r for run in per_run for r in run]
        if not flat:
            continue
        accs = [sum(1 for r in run if r["correct"]) / len(run) for run in per_run if run]
        steps_avg = [sum(r.get("steps", 0) for r in run) / len(run) for run in per_run if run]
        tokens_avg = [sum(r.get("tokens", 0) for r in run) / len(run) for run in per_run if run]
        print(f"\n== BIRD 子集 · {mode} · {runs} 次运行 ==")
        if runs > 1:
            print(
                f"执行准确率：均值={sum(accs) / len(accs):.2%} 最低={min(accs):.2%} "
                f"最高={max(accs):.2%}"
            )
            print(f"每次准确率：{', '.join(f'{a:.2%}' for a in accs)}")
        else:
            total = len(flat)
            correct = sum(1 for r in flat if r["correct"])
            print(f"执行准确率（严格比对）：{correct}/{total} = {correct / total:.2%}")
        if any("steps" in r for r in flat):
            print(f"平均步数：{sum(steps_avg) / len(steps_avg):.2f}")
        print(f"平均 token/题：{sum(tokens_avg) / len(tokens_avg):.1f}")
        for diff in ("simple", "moderate", "challenging"):
            part_by_run = [[r for r in run if difficulty.get(r["id"]) == diff] for run in per_run]
            part_accs = [sum(1 for r in p if r["correct"]) / len(p) for p in part_by_run if p]
            if part_accs:
                ok = sum(1 for p in part_by_run for r in p if r["correct"])
                n = sum(len(p) for p in part_by_run)
                print(
                    f"  {diff}: {ok}/{n}（每次均值 {sum(part_accs) / len(part_accs):.2%}）"
                )
        out = ROOT / "eval" / f"_bird_results_{mode}.jsonl"
        out.write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in flat) + "\n", encoding="utf-8"
        )
        print(f"明细写入 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
