from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import TRACE_DIR


class TraceLogger:
    """一次运行一个 JSONL 文件，每行一个事件。"""

    def __init__(
        self,
        trace_dir: Path | str = TRACE_DIR,
        run_id: str | None = None,
    ):
        self.dir = Path(trace_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.run_id = run_id or uuid.uuid4().hex[:12]
        self.path = self.dir / f"{self.run_id}.jsonl"

    def log(self, event: str, **fields: Any) -> dict[str, Any]:
        record: dict[str, Any] = {
            "run_id": self.run_id,
            "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
            "event": event,
        }
        record.update(fields)
        with self.path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(record, ensure_ascii=False) + "\n")
        return record
