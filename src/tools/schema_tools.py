from __future__ import annotations

from pathlib import Path

from ..config import ALLOWED_TABLES, DB_PATH
from ..db import connect_readonly
from .base import ToolResult


def _quote_ident(name: str) -> str:
    """双引号包住标识符，兼容 BIRD 这类含空格/保留字的表名（如 order）。"""
    return '"' + str(name).replace('"', '""') + '"'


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
        rows = conn.execute(f"PRAGMA table_info({_quote_ident(table)})").fetchall()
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


def schema_summary(db_path: Path | str = DB_PATH) -> str:
    """紧凑的 schema 摘要：一行一张表，列名 + 类型，PK=主键，→=外键目标。"""
    conn = connect_readonly(db_path)
    try:
        lines = []
        for table in ALLOWED_TABLES:
            cols = conn.execute(f"PRAGMA table_info({_quote_ident(table)})").fetchall()
            fks = {
                row[3]: row[2]
                for row in conn.execute(f"PRAGMA foreign_key_list({_quote_ident(table)})").fetchall()
            }
            parts = []
            for c in cols:
                name = c[1]
                ctype = (c[2] or "").split("(")[0].strip()
                part = f"{name} {ctype}".strip()
                if c[5]:
                    part += " PK"
                if name in fks:
                    part += f"->{fks[name]}"
                parts.append(part)
            lines.append(f"{table}(" + ", ".join(parts) + ")")
        return "\n".join(lines)
    finally:
        conn.close()
