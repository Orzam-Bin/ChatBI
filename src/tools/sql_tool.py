from __future__ import annotations

from pathlib import Path

from ..config import DB_PATH
from ..guards.sql_guard import execute_sql
from .base import ToolResult


def run_sql(sql: str, db_path: Path | str = DB_PATH) -> ToolResult:
    res = execute_sql(sql, db_path=db_path)
    if not res["ok"]:
        return ToolResult(False, {}, "SQL 执行失败", error=res["error"])
    content = {
        "columns": res["columns"],
        "rows": res["rows"],
        "row_count": res["row_count"],
        "truncated": res["truncated"],
    }
    summary = f"查询成功，返回 {res['row_count']} 行"
    if res["truncated"]:
        summary += "（已截断）"
    return ToolResult(True, content, summary)
