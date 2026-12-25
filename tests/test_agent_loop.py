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

    def make_agent(
        self,
        llm: FakeLLM,
        max_steps: int = 5,
        max_repair_rounds: int = 2,
    ) -> Agent:
        return Agent(
            llm,
            max_steps=max_steps,
            max_repair_rounds=max_repair_rounds,
            trace_dir=self.trace_dir,
        )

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

    def test_refuses_write_request_without_llm_call(self):
        llm = FakeLLM([])
        result = self.make_agent(llm).run("删除2026年所有退款订单")
        self.assertEqual(result.status, "refused")
        self.assertIn("只读", result.answer)
        self.assertEqual(result.steps, [])
        self.assertEqual(len(llm.calls), 0)

    def test_refuses_off_topic(self):
        llm = FakeLLM([])
        result = self.make_agent(llm).run("今天天气怎么样？")
        self.assertEqual(result.status, "refused")
        self.assertEqual(len(llm.calls), 0)

    def test_repair_loop(self):
        llm = FakeLLM(
            [
                final_message("我不知道。"),
                tool_message([tool_call("c1", "run_sql", {"sql": "SELECT COUNT(*) AS n FROM regions"})]),
                final_message("共有 8 个区域。"),
            ]
        )
        result = self.make_agent(llm, 5).run("有多少个区域？")
        self.assertEqual(result.status, "success")
        self.assertEqual(result.answer, "共有 8 个区域。")
        self.assertEqual(len(result.steps), 1)
        feedback_messages = [
            m for m in llm.calls[1]["messages"] if m["role"] == "user" and "校验" in m["content"]
        ]
        self.assertTrue(feedback_messages)

    def test_max_repair_rounds(self):
        llm = FakeLLM([final_message("不知道一"), final_message("不知道二")])
        result = self.make_agent(llm, max_steps=5, max_repair_rounds=1).run("有多少个区域？")
        self.assertEqual(result.status, "max_repair")
        self.assertEqual(result.answer, "不知道二")

    def test_duplicate_sql_stops(self):
        llm = FakeLLM(
            [
                tool_message([tool_call("c1", "run_sql", {"sql": "SELECT COUNT(*) AS n FROM regions"})]),
                tool_message([tool_call("c2", "run_sql", {"sql": "select count(*) as n from regions"})]),
                tool_message([tool_call("c3", "run_sql", {"sql": "SELECT COUNT(*) AS n FROM regions"})]),
            ]
        )
        result = self.make_agent(llm, max_steps=5).run("有多少个区域？")
        self.assertEqual(result.status, "no_progress")
        self.assertEqual(len(result.steps), 1)
        self.assertEqual(len(llm.calls), 3)

    def test_duplicate_sql_gives_hint_and_can_finish(self):
        llm = FakeLLM(
            [
                tool_message([tool_call("c1", "run_sql", {"sql": "SELECT COUNT(*) AS n FROM regions"})]),
                tool_message([tool_call("c2", "run_sql", {"sql": "SELECT COUNT(*) AS n FROM regions"})]),
                final_message("共有 8 个区域。"),
            ]
        )
        result = self.make_agent(llm, max_steps=5).run("有多少个区域？")
        self.assertEqual(result.status, "success")
        self.assertEqual(len(result.steps), 1)
        hint_messages = [
            m
            for m in llm.calls[2]["messages"]
            if m["role"] == "tool" and "duplicate_sql" in m["content"]
        ]
        self.assertTrue(hint_messages)

    def test_history_messages_prepended(self):
        from src.agent.state import Turn

        llm = FakeLLM(
            [
                tool_message([tool_call("c1", "run_sql", {"sql": "SELECT COUNT(*) AS n FROM regions"})]),
                final_message("共有 8 个区域。"),
            ]
        )
        history = [
            Turn(
                question="有哪些区域？",
                answer="华东、华北。",
                sqls=["SELECT region_name FROM regions"],
            )
        ]
        result = self.make_agent(llm, 5).run("有多少个区域？", history=history)
        self.assertEqual(result.status, "success")
        msgs = llm.calls[0]["messages"]
        self.assertEqual([m["role"] for m in msgs[:4]], ["system", "user", "assistant", "user"])
        self.assertEqual(msgs[1]["content"], "有哪些区域？")
        self.assertIn("华东、华北", msgs[2]["content"])
        self.assertIn("SELECT region_name FROM regions", msgs[2]["content"])
        self.assertEqual(msgs[3]["content"], "有多少个区域？")

    def test_history_trims_turns_and_answer(self):
        from src.agent.state import Turn

        history = [Turn(question=f"q{i}", answer="答" * 20) for i in range(4)]
        agent = Agent(
            FakeLLM([]),
            trace_dir=self.trace_dir,
            max_history_turns=2,
            max_history_answer_chars=10,
        )
        msgs = agent._history_messages(history)
        self.assertEqual(len(msgs), 4)
        self.assertEqual(msgs[0]["content"], "q2")
        self.assertEqual(msgs[2]["content"], "q3")
        self.assertIn("已截断", msgs[1]["content"])

    def test_unknown_tool_does_not_crash(self):
        llm = FakeLLM(
            [
                tool_message([tool_call("c1", "unknown_tool", {})]),
                tool_message([tool_call("c2", "run_sql", {"sql": "SELECT COUNT(*) AS n FROM regions"})]),
                final_message("共有 8 个区域。"),
            ]
        )
        result = self.make_agent(llm, 5).run("有多少个区域？")
        self.assertEqual(result.status, "success")
        self.assertFalse(result.steps[0].ok)
        self.assertEqual(result.steps[0].error, "unknown_tool")
        self.assertTrue(result.steps[1].ok)

    def test_invalid_arguments_json(self):
        bad_call = {
            "id": "c1",
            "type": "function",
            "function": {"name": "run_sql", "arguments": "{bad json"},
        }
        llm = FakeLLM(
            [
                tool_message([bad_call]),
                tool_message([tool_call("c2", "run_sql", {"sql": "SELECT COUNT(*) AS n FROM regions"})]),
                final_message("共有 8 个区域。"),
            ]
        )
        result = self.make_agent(llm, 5).run("有多少个区域？")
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
        result = self.make_agent(llm, max_steps=2).run("一直调工具")
        self.assertEqual(result.status, "max_steps")
        self.assertEqual(len(result.steps), 2)
        self.assertIn("最大步数", result.answer)

    def test_tool_result_is_appended_to_messages(self):
        llm = FakeLLM(
            [
                tool_message([tool_call("c1", "list_tables", {})]),
                tool_message([tool_call("c2", "run_sql", {"sql": "SELECT COUNT(*) AS n FROM regions"})]),
                final_message("共有 8 个区域。"),
            ]
        )
        self.make_agent(llm, 5).run("有多少个区域？")
        second_call_messages = llm.calls[1]["messages"]
        self.assertEqual(second_call_messages[-1]["role"], "tool")
        self.assertEqual(second_call_messages[-1]["tool_call_id"], "c1")
        payload = json.loads(second_call_messages[-1]["content"])
        self.assertTrue(payload["ok"])


if __name__ == "__main__":
    unittest.main()
