import unittest

from src.agent.state import Step
from src.guards.verifier import verify_answer


def make_step(tool: str, ok: bool = True, rows=None, columns=None) -> Step:
    content = {}
    if rows is not None:
        content = {
            "columns": columns or ["x"],
            "rows": rows,
            "row_count": len(rows),
            "truncated": False,
        }
    return Step(step=1, tool=tool, args={}, ok=ok, summary="", content=content)


class VerifierTest(unittest.TestCase):
    def test_no_tools_fails(self):
        res = verify_answer("有多少个区域？", "8", [])
        self.assertFalse(res.ok)

    def test_data_question_requires_sql(self):
        steps = [make_step("search_rules")]
        res = verify_answer("有多少个区域？", "8", steps)
        self.assertFalse(res.ok)
        self.assertIn("run_sql", res.feedback)

    def test_scalar_match_with_commas(self):
        steps = [make_step("run_sql", rows=[[353519.75]], columns=["net_sales"])]
        res = verify_answer("2026年10月总净销售额是多少？", "总净销售额为 353,519.75 元。", steps)
        self.assertTrue(res.ok)

    def test_scalar_missing_value(self):
        steps = [make_step("run_sql", rows=[[353519.75]], columns=["net_sales"])]
        res = verify_answer("2026年10月总净销售额是多少？", "大约是 35 万元。", steps)
        self.assertFalse(res.ok)

    def test_percent_format(self):
        steps = [make_step("run_sql", rows=[[0.093]], columns=["refund_rate"])]
        res = verify_answer("2026年10月的退款率是多少？", "退款率为 9.3%。", steps)
        self.assertTrue(res.ok)

    def test_text_value_match(self):
        steps = [make_step("run_sql", rows=[["华北", 716102.56]], columns=["region_name", "gmv"])]
        res = verify_answer("2025年全年GMV最高的区域是哪个？", "GMV 最高的是华北。", steps)
        self.assertTrue(res.ok)

    def test_definition_question_with_rules_ok(self):
        steps = [make_step("search_rules")]
        res = verify_answer("GMV 怎么算？", "GMV 包含 completed 和 refunded。", steps)
        self.assertTrue(res.ok)

    def test_empty_result_is_ok(self):
        steps = [make_step("run_sql", rows=[], columns=["n"])]
        res = verify_answer("有多少个区域？", "没有查到数据。", steps)
        self.assertTrue(res.ok)


if __name__ == "__main__":
    unittest.main()
