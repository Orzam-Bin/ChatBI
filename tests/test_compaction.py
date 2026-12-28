import json
import tempfile
import unittest
from pathlib import Path

from src.agent.loop import Agent
from src.agent.state import Turn
from src.llm import FakeLLM


def tool_call(call_id: str, name: str, args: dict) -> dict:
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)},
    }


HISTORY = [
    Turn(question="2026年10月各区域净销售额排名", answer="华东第一。", sqls=["SELECT 1"]),
    Turn(question="Q2", answer="A2", sqls=[]),
    Turn(question="Q3", answer="A3", sqls=[]),
]


class CompactionTest(unittest.TestCase):
    def test_summary_injected_and_trace(self):
        with tempfile.TemporaryDirectory() as tmp:
            llm = FakeLLM(
                [
                    {
                        "message": {"role": "assistant", "content": "摘要：最早问的是2026年10月区域净销售额排名，第一名华东。"},
                        "prompt_tokens": 80,
                        "completion_tokens": 20,
                    },
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [tool_call("c1", "run_sql", {"sql": "SELECT 123 AS n"})],
                        },
                        "prompt_tokens": 200,
                        "completion_tokens": 10,
                    },
                    {
                        "message": {"role": "assistant", "content": "华东 2025 年净销售额是 123。"},
                        "prompt_tokens": 220,
                        "completion_tokens": 12,
                    },
                ]
            )
            agent = Agent(llm, max_steps=3, trace_dir=tmp, compact_history=True)
            result = agent.run("回到最开始那个问题，排名第一的那个，2025 年全年的净销售额是多少？", history=HISTORY)
            records = [
                json.loads(line)
                for line in Path(result.trace_path).read_text(encoding="utf-8").splitlines()
            ]
        self.assertEqual(result.status, "success")
        # 第 1 次调用是摘要调用
        self.assertIn("较早的对话", llm.calls[0]["messages"][0]["content"])
        # 第 2 次才是主循环：system prompt 里带上摘要
        system = llm.calls[1]["messages"][0]["content"]
        self.assertIn("较早对话的摘要", system)
        self.assertIn("第一名华东", system)
        # trace 里有 compaction 事件
        events = [r["event"] for r in records]
        self.assertIn("compaction", events)
        compaction = next(r for r in records if r["event"] == "compaction")
        self.assertEqual(compaction["older_turns"], 1)
        self.assertEqual(compaction["prompt_tokens"], 80)
        self.assertEqual(compaction["completion_tokens"], 20)

    def test_window_mode_has_no_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            llm = FakeLLM(
                [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [tool_call("c1", "run_sql", {"sql": "SELECT 123 AS n"})],
                        }
                    },
                    {"message": {"role": "assistant", "content": "答案是 123。"}},
                ]
            )
            agent = Agent(llm, max_steps=3, trace_dir=tmp, compact_history=False)
            result = agent.run("2026年10月总净销售额是多少？", history=HISTORY)
        self.assertEqual(result.status, "success")
        self.assertNotIn("较早对话的摘要", llm.calls[0]["messages"][0]["content"])

    def test_summary_failure_falls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            agent = Agent(FakeLLM([]), trace_dir=tmp, compact_history=True)
            text, pt, ct = agent._summarize_history(HISTORY[:1])
        self.assertEqual((text, pt, ct), ("", 0, 0))

    def test_trace_tokens_counts_compaction(self):
        import os

        from eval.run_eval import trace_tokens

        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as fh:
            fh.write(json.dumps({"event": "llm_call", "prompt_tokens": 10, "completion_tokens": 2}) + "\n")
            fh.write(
                json.dumps({"event": "compaction", "prompt_tokens": 100, "completion_tokens": 5}) + "\n"
            )
            path = fh.name
        try:
            self.assertEqual(trace_tokens(path), 117)
        finally:
            os.remove(path)


if __name__ == "__main__":
    unittest.main()
