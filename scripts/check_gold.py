"""校验 data/questions.json 中的标准 SQL 都能执行。

用法:
    python scripts/check_gold.py
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "chatbi.db"
QUESTIONS = ROOT / "data" / "questions.json"


def main() -> None:
    questions = json.loads(QUESTIONS.read_text(encoding="utf-8"))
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
