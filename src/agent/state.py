from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Step:
    step: int
    tool: str
    args: dict[str, Any]
    ok: bool
    summary: str
    error: str | None = None
    elapsed_ms: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    content: dict[str, Any] = field(default_factory=dict)


@dataclass
class AgentResult:
    answer: str
    status: str
    steps: list[Step] = field(default_factory=list)
    sqls: list[str] = field(default_factory=list)
    trace_path: str | None = None
