"""校验题目文件中的标准 SQL 都能执行。

用法:
    python scripts/check_gold.py
    python scripts/check_gold.py eval/questions_holdout.json
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "chatbi.db"
QUESTIONS = ROOT / "data" / "questions.json"


def main() -> None:
    questions_path = Path(sys.argv[1]) if len(sys.argv) > 1 else QUESTIONS
    questions = json.loads(questions_path.read_text(encoding="utf-8"))
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    failed = 0
    for q in questions:
        if q.get("refusal"):
            continue
        try:
            rows = conn.execute(q["gold_sql"]).fetchall()
            first = rows[0] if rows else None
            print(f"{q['id']} OK rows={len(rows)} first={first}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"{q['id']} FAIL {exc}")
    conn.close()
    print(f"\n{len(questions)} questions, failed={failed}")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
