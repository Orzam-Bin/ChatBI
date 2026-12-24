import tempfile
import unittest

from src.agent.loop import Agent
from src.agent.state import AgentResult, Step
from src.cli import format_result, run_once
from src.llm import FakeLLM


class FormatResultTest(unittest.TestCase):
    def test_format_result(self):
        result = AgentResult(
            answer="共有 5 张表。",
            status="success",
            steps=[
                Step(
                    step=1,
                    tool="list_tables",
                    args={},
                    ok=True,
                    summary="共有 5 张表",
                    elapsed_ms=1.2,
                )
            ],
            sqls=["SELECT COUNT(*) FROM regions"],
            trace_path="traces/demo.jsonl",
        )
        text = format_result(result)
        self.assertIn("共有 5 张表。", text)
        self.assertIn("状态：success", text)
        self.assertIn("SELECT COUNT(*) FROM regions", text)
        self.assertIn("list_tables", text)
        self.assertIn("traces/demo.jsonl", text)


class RunOnceTest(unittest.TestCase):
    def test_run_once_with_fake_llm(self):
        with tempfile.TemporaryDirectory() as tmp:
            llm = FakeLLM([{"message": {"role": "assistant", "content": "回答内容"}}])
            agent = Agent(llm, max_steps=2, trace_dir=tmp)
            text = run_once(agent, "测试问题")
            self.assertIn("回答内容", text)
            self.assertIn("状态：success", text)
            self.assertIn("Trace：", text)


if __name__ == "__main__":
    unittest.main()
