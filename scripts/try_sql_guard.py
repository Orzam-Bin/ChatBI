"""手动体验 SQL 护栏：正常查询与几种会被拦截的 SQL。

用法:
    python scripts/try_sql_guard.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.tools.sql_tool import run_sql  # noqa: E402

CASES = [
    "SELECT region_name FROM regions ORDER BY region_id LIMIT 3",
    "UPDATE orders SET status = 'completed'",
    "SELECT name FROM sqlite_master",
    "SELECT 1; SELECT 2",
]


def main() -> None:
    for sql in CASES:
        res = run_sql(sql)
        print("SQL:", sql)
        print("ok:", res.ok)
        print("summary:", res.summary)
        print("content:", res.content)
        print("error:", res.error)
        print("-" * 50)


if __name__ == "__main__":
    main()
