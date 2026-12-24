from __future__ import annotations

import csv
from pathlib import Path
from typing import Any, Callable, Sequence

from .base import ToolResult


def find_last_sql_result(steps) -> dict[str, Any] | None:
    for step in reversed(steps):
        if getattr(step, "tool", None) == "run_sql" and getattr(step, "ok", False):
            content = getattr(step, "content", None) or {}
            if isinstance(content, dict) and "columns" in content and "rows" in content:
                return content
    return None


def export_result(
    columns: Sequence[str],
    rows: Sequence[Sequence[Any]],
    path: str | Path,
    confirm_fn: Callable[[str], bool],
) -> ToolResult:
    if not columns or rows is None:
        return ToolResult(False, {}, "没有可导出的结果", error="no_result")
    dest = Path(path)
    if not confirm_fn(f"将 {len(rows)} 行结果导出到 {dest}，确认吗？"):
        return ToolResult(False, {}, "已取消导出", error="user_cancelled")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(columns)
        writer.writerows(rows)
    return ToolResult(True, {"path": str(dest), "rows": len(rows)}, f"已导出 {len(rows)} 行到 {dest}")
