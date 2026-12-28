import json
import tempfile
import unittest
from pathlib import Path

from src.agent.loop import Agent
from src.agent.state import AgentResult, Step
from src.cli import export_last, format_result, run_once
from src.llm import FakeLLM


def tool_call(call_id: str, name: str, args: dict) -> dict:
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)},
    }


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

    def test_format_result_lists_rule_sources(self):
        result = AgentResult(
            answer="退款率 0.093",
            status="success",
            steps=[
                Step(
                    step=1,
                    tool="search_rules",
                    args={},
                    ok=True,
                    summary="",
                    content={"results": [{"id": "R04", "title": "4. 退款率", "text": ""}]},
                )
            ],
        )
        text = format_result(result)
        self.assertIn("依据（检索到的规则）：", text)
        self.assertIn("4. 退款率", text)


class RunOnceTest(unittest.TestCase):
    def test_run_once_with_fake_llm(self):
        with tempfile.TemporaryDirectory() as tmp:
            llm = FakeLLM(
                [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                tool_call(
                                    "c1",
                                    "run_sql",
                                    {"sql": "SELECT COUNT(*) AS n FROM regions"},
                                )
                            ],
                        }
                    },
                    {"message": {"role": "assistant", "content": "共有 8 个区域。"}},
                ]
            )
            agent = Agent(llm, max_steps=3, trace_dir=tmp)
            text = run_once(agent, "有多少个区域？")
            self.assertIn("共有 8 个区域。", text)
            self.assertIn("状态：success", text)
            self.assertIn("Trace：", text)

    def test_export_last(self):
        with tempfile.TemporaryDirectory() as tmp:
            content = {
                "columns": ["n"],
                "rows": [[8]],
                "row_count": 1,
                "truncated": False,
            }
            result = AgentResult(
                answer="8",
                status="success",
                steps=[Step(step=1, tool="run_sql", args={}, ok=True, summary="", content=content)],
            )
            path = Path(tmp) / "out.csv"
            res = export_last(result, str(path), lambda _: True)
            self.assertTrue(res.ok)
            self.assertTrue(path.exists())


if __name__ == "__main__":
    unittest.main()
