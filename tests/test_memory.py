import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.agent.loop import Agent
from src.llm import FakeLLM
from src.memory import MemoryStore, format_memory_block


def tool_call(call_id: str, name: str, args: dict) -> dict:
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)},
    }


class MemoryStoreTest(unittest.TestCase):
    def test_add_dedupe_empty_and_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "memory.jsonl"
            store = MemoryStore(path)
            self.assertTrue(store.add("2026年10月总净销售额是多少？", "SELECT 1"))
            self.assertFalse(store.add("2026年10月总净销售额是多少？", "SELECT 2"))
            self.assertFalse(store.add("  ", "SELECT 3"))
            self.assertFalse(store.add("问题", ""))
            self.assertEqual(len(store.entries), 1)
            self.assertEqual(store.entries[0].sql, "SELECT 2")
            reloaded = MemoryStore(path)
            self.assertEqual(len(reloaded.entries), 1)
            self.assertEqual(reloaded.entries[0].sql, "SELECT 2")

    def test_retrieve_similarity(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = MemoryStore(Path(tmp) / "m.jsonl")
            store.add("2026年10月各区域净销售额排名", "SELECT region")
            store.add("2025年各月退款订单数", "SELECT refund")
            results = store.retrieve("2026年10月各区域净销售额是多少", top_k=1)
            self.assertEqual(len(results), 1)
            self.assertIn("净销售额", results[0]["question"])
            self.assertGreater(results[0]["score"], 0)

    def test_time_decay(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = MemoryStore(Path(tmp) / "m.jsonl", half_life_days=30)
            t0 = datetime(2026, 12, 1, tzinfo=timezone.utc)
            store.add("2026年10月总净销售额是多少？", "SELECT 1", now=t0)
            fresh = store.retrieve("2026年10月总净销售额是多少？", top_k=1, now=t0)[0]
            stale = store.retrieve("2026年10月总净销售额是多少？", top_k=1, now=t0 + timedelta(days=60))[0]
            self.assertEqual(fresh["decay"], 1.0)
            self.assertAlmostEqual(stale["decay"], 0.25, places=2)
            self.assertAlmostEqual(stale["score"], fresh["score"] * 0.25, places=2)

    def test_max_entries_evicts_oldest(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = MemoryStore(Path(tmp) / "m.jsonl", max_entries=2)
            store.add("问题一", "SELECT 1")
            store.add("问题二", "SELECT 2")
            store.add("问题三", "SELECT 3")
            self.assertEqual([e.question for e in store.entries], ["问题二", "问题三"])

    def test_clear_and_stats(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = MemoryStore(Path(tmp) / "m.jsonl")
            store.add("问题", "SELECT 1")
            self.assertEqual(store.stats()["entries"], 1)
            self.assertEqual(store.clear(), 1)
            self.assertEqual(store.stats()["entries"], 0)

    def test_format_memory_block(self):
        self.assertEqual(format_memory_block([]), "")
        block = format_memory_block([{"question": "q1", "sql": "SELECT\n1"}])
        self.assertIn("历史相似问题", block)
        self.assertIn("问题：q1", block)
        self.assertIn("SQL：SELECT 1", block)


class AgentMemoryTest(unittest.TestCase):
    def test_retrieves_memory_into_system_prompt(self):
        with tempfile.TemporaryDirectory() as tmp:
            mem_path = Path(tmp) / "m.jsonl"
            MemoryStore(mem_path).add("2026年10月总净销售额是多少？", "SELECT SUM(x) FROM t")
            llm = FakeLLM(
                [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                tool_call("c1", "run_sql", {"sql": "SELECT COUNT(*) AS n FROM regions"})
                            ],
                        }
                    },
                    {"message": {"role": "assistant", "content": "共有 8 个区域。"}},
                ]
            )
            agent = Agent(
                llm,
                max_steps=3,
                trace_dir=tmp,
                use_memory=True,
                memory_path=mem_path,
                memory_write=False,
            )
            result = agent.run("2026年10月总净销售额是多少？")
            self.assertEqual(result.status, "success")
            system = llm.calls[0]["messages"][0]["content"]
            self.assertIn("历史相似问题", system)
            self.assertIn("SELECT SUM(x) FROM t", system)
            self.assertEqual(len(MemoryStore(mem_path).entries), 1)

    def test_writes_memory_after_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            mem_path = Path(tmp) / "m.jsonl"
            llm = FakeLLM(
                [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                tool_call("c1", "run_sql", {"sql": "SELECT COUNT(*) AS n FROM regions"})
                            ],
                        }
                    },
                    {"message": {"role": "assistant", "content": "共有 8 个区域。"}},
                ]
            )
            agent = Agent(
                llm, max_steps=3, trace_dir=tmp, use_memory=True, memory_path=mem_path
            )
            result = agent.run("有多少个区域？")
            self.assertEqual(result.status, "success")
            questions = [e.question for e in MemoryStore(mem_path).entries]
            self.assertEqual(questions, ["有多少个区域？"])


if __name__ == "__main__":
    unittest.main()
