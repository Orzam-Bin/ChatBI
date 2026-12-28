import tempfile
import unittest

from src.agent.loop import Agent
from src.agent.prompt import SYSTEM_PROMPT, build_system_prompt
from src.llm import FakeLLM
from src.tools.registry import TOOL_SCHEMAS, TOOL_SCHEMAS_WITHOUT_SCHEMA


class BuildSystemPromptTest(unittest.TestCase):
    def test_default_unchanged(self):
        self.assertEqual(build_system_prompt(), SYSTEM_PROMPT)
        self.assertEqual(build_system_prompt(""), SYSTEM_PROMPT)

    def test_with_schema(self):
        text = build_system_prompt("orders(order_id INTEGER PK, customer_id INTEGER->customers)")
        self.assertIn("orders(order_id INTEGER PK", text)
        self.assertNotIn("- list_tables / describe_table：了解数据库表结构", text)
        self.assertIn("不需要再调用表结构工具", text)
        self.assertIn("search_rules", text)
        self.assertIn("当前业务基准日期：2026-12-01", text)

    def test_agent_default_includes_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            agent = Agent(FakeLLM([]), trace_dir=tmp)
            self.assertIn("数据库表结构", agent.system_prompt)
            self.assertIn("orders(order_id INTEGER PK", agent.system_prompt)
            names = [t["function"]["name"] for t in agent.tool_schemas]
            self.assertEqual(names, ["search_rules", "run_sql"])

    def test_agent_without_schema_keeps_all_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            agent = Agent(FakeLLM([]), include_schema=False, trace_dir=tmp)
            self.assertEqual(agent.system_prompt, SYSTEM_PROMPT)
            self.assertEqual(len(agent.tool_schemas), len(TOOL_SCHEMAS))
            self.assertEqual(len(TOOL_SCHEMAS_WITHOUT_SCHEMA), 2)

    def test_prompt_builder_without_rules(self):
        text = build_system_prompt(None, include_rules=False)
        self.assertNotIn("search_rules", text)
        self.assertIn("list_tables / describe_table", text)
        with_schema = build_system_prompt("orders(order_id INTEGER PK)", include_rules=False)
        self.assertIn("orders(order_id INTEGER PK", with_schema)
        self.assertNotIn("- search_rules", with_schema)
        self.assertIn("不需要再调用表结构工具", with_schema)

    def test_agent_rules_disabled_prompt_and_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            agent = Agent(FakeLLM([]), include_schema=True, rules_enabled=False, trace_dir=tmp)
            self.assertIn("数据库表结构", agent.system_prompt)
            self.assertNotIn("- search_rules", agent.system_prompt)
            self.assertNotIn("先调用 search_rules", agent.system_prompt)
            names = [t["function"]["name"] for t in agent.tool_schemas]
            self.assertEqual(names, ["run_sql"])

    def test_verify_disabled_accepts_answer_without_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            llm = FakeLLM([{"message": {"role": "assistant", "content": "随便说说。"}}])
            agent = Agent(llm, verify_enabled=False, trace_dir=tmp)
            result = agent.run("2026年10月总净销售额是多少？")
            self.assertEqual(result.status, "success")
            self.assertEqual(len(llm.calls), 1)


if __name__ == "__main__":
    unittest.main()
