from __future__ import annotations

from pathlib import Path

from ..config import ALLOWED_TABLES, DB_PATH
from ..db import connect_readonly
from .base import ToolResult


def list_tables(db_path: Path | str = DB_PATH) -> ToolResult:
    conn = connect_readonly(db_path)
    try:
        rows = conn.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
        tables = [name for (name,) in rows if name in ALLOWED_TABLES]
        return ToolResult(True, {"tables": tables}, f"共有 {len(tables)} 张表")
    finally:
        conn.close()


def describe_table(table: str, db_path: Path | str = DB_PATH) -> ToolResult:
    if table not in ALLOWED_TABLES:
        return ToolResult(False, {}, f"表 {table} 不在白名单内", error="table_not_allowed")
    conn = connect_readonly(db_path)
    try:
        rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
        columns = [
            {
                "name": r[1],
                "type": r[2],
                "notnull": bool(r[3]),
                "default": r[4],
                "pk": bool(r[5]),
            }
            for r in rows
        ]
        return ToolResult(True, {"table": table, "columns": columns}, f"{table} 有 {len(columns)} 列")
    finally:
        conn.close()
