from __future__ import annotations

import re
import sqlite3
import time
from pathlib import Path
from typing import Any

from ..config import ALLOWED_TABLES, DB_PATH, MAX_ROWS, QUERY_TIMEOUT_S

_CTE_PATTERN = re.compile(
    r"(?i)(?:\bwith\b(?:\s+recursive\b)?\s*|,\s*)([a-zA-Z_][a-zA-Z0-9_]*)\s*(?:\([^)]*\))?\s+as\s*\("
)


class SqlGuardError(ValueError):
    """SQL 未通过基础检查。"""


def validate_sql(sql: str) -> str:
    if not isinstance(sql, str):
        raise SqlGuardError("SQL 必须是字符串")
    text = sql.strip()
    if not text:
        raise SqlGuardError("SQL 为空")
    while text.endswith(";"):
        text = text[:-1].rstrip()
    if ";" in text:
        raise SqlGuardError("只允许单条 SQL")
    lowered = text.lower()
    if not (lowered.startswith("select") or lowered.startswith("with")):
        raise SqlGuardError("只允许 SELECT 查询")
    return text


def _extract_cte_names(sql: str) -> set[str]:
    return {name.lower() for name in _CTE_PATTERN.findall(sql)}


def _make_authorizer(
    allowed_tables: tuple[str, ...], denied: list[str], cte_names: set[str] | None = None
):
    allowed = {name.lower() for name in allowed_tables} | (cte_names or set())

    def authorizer(action: int, arg1, arg2, dbname, source) -> int:
        if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_FUNCTION):
            return sqlite3.SQLITE_OK
        if action == getattr(sqlite3, "SQLITE_RECURSIVE", -1):
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ:
            table = (arg1 or "").lower()
            if table in allowed:
                return sqlite3.SQLITE_OK
            denied.append(f"不允许读取表 {arg1}")
            return sqlite3.SQLITE_DENY
        denied.append(f"不允许的操作（action={action}）")
        return sqlite3.SQLITE_DENY

    return authorizer


def execute_sql(
    sql: str,
    *,
    db_path: Path | str = DB_PATH,
    allowed_tables: tuple[str, ...] = ALLOWED_TABLES,
    max_rows: int = MAX_ROWS,
    timeout_s: float = QUERY_TIMEOUT_S,
) -> dict[str, Any]:
    """校验并只读执行一条 SQL。

    返回:
        成功: {"ok": True, "columns": [...], "rows": [[...]], "row_count": n, "truncated": bool}
        失败: {"ok": False, "error": "..."}
    """
    try:
        text = validate_sql(sql)
    except SqlGuardError as exc:
        return {"ok": False, "error": str(exc)}

    path = Path(db_path).resolve().as_posix()
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    denied: list[str] = []
    try:
        conn.execute("PRAGMA query_only = ON")
        conn.set_authorizer(_make_authorizer(allowed_tables, denied, _extract_cte_names(text)))
        deadline = time.monotonic() + timeout_s

        def progress() -> int:
            return 1 if time.monotonic() > deadline else 0

        conn.set_progress_handler(progress, 1000)
        cur = conn.execute(text)
        columns = [d[0] for d in cur.description] if cur.description else []
        rows = cur.fetchmany(max_rows + 1)
        truncated = len(rows) > max_rows
        rows = rows[:max_rows]
        return {
            "ok": True,
            "columns": columns,
            "rows": [list(r) for r in rows],
            "row_count": len(rows),
            "truncated": truncated,
        }
    except sqlite3.OperationalError as exc:
        msg = str(exc)
        lower = msg.lower()
        if "interrupted" in lower:
            msg = f"查询超时（>{timeout_s}s）"
        elif (
            "not authorized" in lower
            or "authorization denied" in lower
            or "prohibited" in lower
        ):
            msg = denied[-1] if denied else "查询被护栏拒绝"
        elif "one statement at a time" in lower:
            msg = "只允许单条 SQL"
        return {"ok": False, "error": msg}
    except sqlite3.DatabaseError as exc:
        msg = str(exc)
        lower = msg.lower()
        if "prohibited" in lower or "not authorized" in lower or "authorization denied" in lower:
            msg = denied[-1] if denied else "查询被护栏拒绝"
        return {"ok": False, "error": msg}
    finally:
        conn.close()
