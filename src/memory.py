"""长期记忆：历史成功问答的（问题，SQL）存储、检索与时间衰减。

用法:
    python -m src.memory stats
    python -m src.memory list
    python -m src.memory clear

设计:
- 只存成功问答：问题非空、SQL 非空、由 Agent 在校验通过后写入
- 同一问题去重（更新 SQL 与时间）；超过上限丢最旧的
- 检索：BM25（中文 bigram）按问题相似度打分 × 时间衰减 0.5 ** (age_days / half_life)
"""
from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import MEMORY_HALF_LIFE_DAYS, MEMORY_MAX_ENTRIES, MEMORY_PATH, MEMORY_TOP_K
from .retrieval.bm25 import Chunk, RulesIndex


@dataclass
class MemoryEntry:
    question: str
    sql: str
    created_at: str


def _now_iso(now: datetime | None = None) -> str:
    return (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")


def _parse_ts(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return datetime.now(timezone.utc)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


class MemoryStore:
    def __init__(
        self,
        path: Path | str = MEMORY_PATH,
        max_entries: int = MEMORY_MAX_ENTRIES,
        half_life_days: float = MEMORY_HALF_LIFE_DAYS,
    ):
        self.path = Path(path)
        self.max_entries = max_entries
        self.half_life_days = half_life_days
        self.entries: list[MemoryEntry] = self._load()
        self._index: RulesIndex | None = None

    # ---- 持久化 ----
    def _load(self) -> list[MemoryEntry]:
        if not self.path.exists():
            return []
        entries: list[MemoryEntry] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                continue
            question = data.get("question") if isinstance(data, dict) else None
            sql = data.get("sql") if isinstance(data, dict) else None
            if isinstance(question, str) and isinstance(sql, str) and question.strip() and sql.strip():
                entries.append(
                    MemoryEntry(question.strip(), sql.strip(), str(data.get("created_at") or _now_iso()))
                )
        return entries

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("w", encoding="utf-8") as fh:
            for entry in self.entries:
                fh.write(json.dumps(asdict(entry), ensure_ascii=False) + "\n")

    # ---- 写入 ----
    def add(self, question: str, sql: str, now: datetime | None = None) -> bool:
        """新增一条记忆；问题或 SQL 为空不写，重复问题只更新时间与 SQL。返回是否新增。"""
        question = (question or "").strip()
        sql = (sql or "").strip()
        if not question or not sql:
            return False
        for i, entry in enumerate(self.entries):
            if entry.question == question:
                self.entries[i] = MemoryEntry(question, sql, _now_iso(now))
                self._index = None
                self._save()
                return False
        self.entries.append(MemoryEntry(question, sql, _now_iso(now)))
        if len(self.entries) > self.max_entries:
            self.entries = self.entries[-self.max_entries :]
        self._index = None
        self._save()
        return True

    # ---- 检索 ----
    def retrieve(
        self,
        question: str,
        top_k: int = MEMORY_TOP_K,
        now: datetime | None = None,
    ) -> list[dict[str, Any]]:
        """按问题相似度检索历史 SQL，再乘时间衰减：score = bm25 × 0.5 ** (age_days / half_life)。"""
        question = (question or "").strip()
        if not question or not self.entries:
            return []
        if self._index is None:
            chunks = [Chunk(f"M{i:03d}", e.question, "") for i, e in enumerate(self.entries)]
            self._index = RulesIndex(chunks)
        raw = self._index.search(question, top_k=min(max(top_k * 3, top_k), len(self.entries)))
        now_dt = now or datetime.now(timezone.utc)
        results: list[dict[str, Any]] = []
        for item in raw:
            idx = int(item["id"][1:])
            entry = self.entries[idx]
            age_days = max(0.0, (now_dt - _parse_ts(entry.created_at)).total_seconds() / 86400)
            decay = 0.5 ** (age_days / self.half_life_days) if self.half_life_days > 0 else 1.0
            results.append(
                {
                    "question": entry.question,
                    "sql": entry.sql,
                    "score": round(float(item["score"]) * decay, 4),
                    "bm25": item["score"],
                    "decay": round(decay, 4),
                    "age_days": round(age_days, 1),
                }
            )
        results.sort(key=lambda r: (-r["score"], r["question"]))
        return results[:top_k]

    def stats(self) -> dict[str, Any]:
        return {"entries": len(self.entries), "path": str(self.path), "max_entries": self.max_entries}

    def clear(self) -> int:
        count = len(self.entries)
        self.entries = []
        self._index = None
        self._save()
        return count


def format_memory_block(examples: list[dict[str, Any]]) -> str:
    """把检索到的历史 SQL 拼成进 system prompt 的动态块。"""
    if not examples:
        return ""
    lines = ["【历史相似问题的 SQL（仅供参考，日期和筛选条件必须以当前问题为准）】"]
    for i, item in enumerate(examples, start=1):
        sql = " ".join(str(item.get("sql", "")).split())[:400]
        lines.append(f"{i}. 问题：{item.get('question', '')}\n   SQL：{sql}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ChatBI 长期记忆管理")
    parser.add_argument("command", choices=["stats", "list", "clear"])
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args(argv)
    store = MemoryStore()
    if args.command == "stats":
        print(json.dumps(store.stats(), ensure_ascii=False))
    elif args.command == "list":
        for entry in store.entries[-args.limit :]:
            print(f"- {entry.created_at} | {entry.question}")
            print(f"    {entry.sql[:120]}")
    else:
        print(f"已清空 {store.clear()} 条记忆")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
