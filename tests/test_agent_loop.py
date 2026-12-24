import json
import tempfile
import unittest
from pathlib import Path

from src.agent.loop import Agent
from src.llm import FakeLLM


def tool_call(call_id: str, name: str, args: dict) -> dict:
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)},
    }


def tool_message(calls: list[dict]) -> dict:
    return {"message": {"role": "assistant", "content": "", "tool_calls": calls}}


def final_message(text: str) -> dict:
    return {"message": {"role": "assistant", "content": text}}


class AgentLoopTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.trace_dir = Path(self._tmp.name)

    def make_agent(self, llm: FakeLLM, max_steps: int) -> Agent:
        return Agent(llm, max_steps=max_steps, trace_dir=self.trace_dir)

    def test_success_flow(self):
        llm = FakeLLM(
            [
                tool_message([tool_call("c1", "search_rules", {"query": "销售额"})]),
                tool_message([tool_call("c2", "run_sql", {"sql": "SELECT COUNT(*) AS n FROM regions"})]),
                final_message("共有 8 个区域。"),
            ]
        )
        result = self.make_agent(llm, 5).run("有多少个区域？")
        self.assertEqual(result.status, "success")
        self.assertEqual(result.answer, "共有 8 个区域。")
        self.assertEqual(len(result.steps), 2)
        self.assertEqual(result.steps[0].tool, "search_rules")
        self.assertTrue(result.steps[1].ok)
        self.assertEqual(result.sqls, ["SELECT COUNT(*) AS n FROM regions"])
        self.assertEqual(len(llm.calls), 3)

    def test_direct_answer_without_tools(self):
        llm = FakeLLM([final_message("无法处理该问题。")])
        result = self.make_agent(llm, 3).run("今天天气怎么样？")
        self.assertEqual(result.status, "success")
        self.assertEqual(result.steps, [])
        self.assertEqual(result.answer, "无法处理该问题。")

    def test_unknown_tool_does_not_crash(self):
        llm = FakeLLM(
            [
                tool_message([tool_call("c1", "unknown_tool", {})]),
                final_message("工具不可用。"),
            ]
        )
        result = self.make_agent(llm, 3).run("试试未知工具")
        self.assertEqual(result.status, "success")
        self.assertFalse(result.steps[0].ok)
        self.assertEqual(result.steps[0].error, "unknown_tool")

    def test_invalid_arguments_json(self):
        bad_call = {
            "id": "c1",
            "type": "function",
            "function": {"name": "run_sql", "arguments": "{bad json"},
        }
        llm = FakeLLM(
            [
                tool_message([bad_call]),
                final_message("参数有问题。"),
            ]
        )
        result = self.make_agent(llm, 3).run("测试坏参数")
        self.assertEqual(result.status, "success")
        self.assertFalse(result.steps[0].ok)
        self.assertEqual(result.steps[0].error, "invalid_json")

    def test_max_steps(self):
        llm = FakeLLM(
            [
                tool_message([tool_call("c1", "list_tables", {})]),
                tool_message([tool_call("c2", "list_tables", {})]),
            ]
        )
        result = self.make_agent(llm, 2).run("一直调工具")
        self.assertEqual(result.status, "max_steps")
        self.assertEqual(len(result.steps), 2)
        self.assertIn("最大步数", result.answer)

    def test_tool_result_is_appended_to_messages(self):
        llm = FakeLLM(
            [
                tool_message([tool_call("c1", "list_tables", {})]),
                final_message("完成。"),
            ]
        )
        self.make_agent(llm, 3).run("有哪些表？")
        second_call_messages = llm.calls[1]["messages"]
        self.assertEqual(second_call_messages[-1]["role"], "tool")
        self.assertEqual(second_call_messages[-1]["tool_call_id"], "c1")
        payload = json.loads(second_call_messages[-1]["content"])
        self.assertTrue(payload["ok"])


if __name__ == "__main__":
    unittest.main()
