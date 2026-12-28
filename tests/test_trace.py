import json
import tempfile
import unittest
from pathlib import Path

from src.agent.loop import Agent
from src.llm import FakeLLM, LLMResponse
from src.trace import TraceLogger


def tool_call(call_id: str, name: str, args: dict) -> dict:
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)},
    }


class TraceLoggerTest(unittest.TestCase):
    def test_writes_jsonl(self):
        with tempfile.TemporaryDirectory() as tmp:
            logger = TraceLogger(tmp)
            logger.log("start", question="hi")
            logger.log("finish", status="success", steps=0)
            lines = Path(logger.path).read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 2)
            first = json.loads(lines[0])
            self.assertEqual(first["run_id"], logger.run_id)
            self.assertEqual(first["event"], "start")
            self.assertIn("ts", first)
            second = json.loads(lines[1])
            self.assertEqual(second["status"], "success")


class AgentTraceTest(unittest.TestCase):
    def test_agent_writes_trace(self):
        with tempfile.TemporaryDirectory() as tmp:
            llm = FakeLLM(
                [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [tool_call("c1", "list_tables", {})],
                        }
                    },
                    {"message": {"role": "assistant", "content": "有 5 张表。"}},
                ]
            )
            result = Agent(llm, max_steps=3, trace_dir=tmp).run("你能做什么？")
            self.assertEqual(result.status, "success")
            self.assertIsNotNone(result.trace_path)
            records = [
                json.loads(line)
                for line in Path(result.trace_path).read_text(encoding="utf-8").splitlines()
            ]
            events = [r["event"] for r in records]
            self.assertEqual(
                events,
                ["start", "llm_call", "tool_call", "llm_call", "verify", "finish"],
            )
            tool_event = next(r for r in records if r["event"] == "tool_call")
            self.assertEqual(tool_event["tool"], "list_tables")
            self.assertTrue(tool_event["ok"])
            self.assertIn("rows", tool_event)
            self.assertIn("elapsed_ms", tool_event)
            finish = records[-1]
            self.assertEqual(finish["status"], "success")

    def test_agent_logs_cache_tokens(self):
        with tempfile.TemporaryDirectory() as tmp:
            llm = FakeLLM(
                [
                    LLMResponse(
                        message={
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                tool_call("c1", "run_sql", {"sql": "SELECT COUNT(*) AS n FROM regions"})
                            ],
                        },
                        prompt_tokens=100,
                        completion_tokens=10,
                        prompt_cache_hit_tokens=60,
                        prompt_cache_miss_tokens=40,
                    ),
                    LLMResponse(
                        message={"role": "assistant", "content": "共有 8 个区域。"},
                        prompt_tokens=120,
                        completion_tokens=8,
                    ),
                ]
            )
            result = Agent(llm, max_steps=3, trace_dir=tmp).run("有多少个区域？")
            self.assertEqual(result.status, "success")
            records = [
                json.loads(line)
                for line in Path(result.trace_path).read_text(encoding="utf-8").splitlines()
            ]
            first_llm = next(r for r in records if r["event"] == "llm_call")
            self.assertEqual(first_llm["prompt_cache_hit_tokens"], 60)
            self.assertEqual(first_llm["prompt_cache_miss_tokens"], 40)


if __name__ == "__main__":
    unittest.main()
