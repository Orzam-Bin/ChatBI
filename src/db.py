from __future__ import annotations

import sqlite3
from pathlib import Path

from .config import DB_PATH


def connect_readonly(db_path: Path | str = DB_PATH) -> sqlite3.Connection:
    """以只读方式打开 SQLite 数据库。"""
    path = Path(db_path).resolve().as_posix()
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.execute("PRAGMA query_only = ON")
    return conn
