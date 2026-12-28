from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ToolResult:
    ok: bool
    content: dict[str, Any] = field(default_factory=dict)
    summary: str = ""
    error: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)
