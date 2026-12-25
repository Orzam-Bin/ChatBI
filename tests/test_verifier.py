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

    def test_ratio_percent_must_come_from_sql(self):
        steps = [make_step("run_sql", rows=[[100.0], [120.0]], columns=["net_sales"])]
        res = verify_answer(
            "2026年11月净销售额相比10月增长了多少百分比？",
            "10月为 100.00，11月为 120.00，增长了 20%。",
            steps,
        )
        self.assertFalse(res.ok)
        self.assertIn("SQL", res.feedback)

    def test_ratio_percent_from_sql_ok(self):
        steps = [make_step("run_sql", rows=[[20.0]], columns=["growth_pct"])]
        res = verify_answer(
            "2026年11月净销售额相比10月增长了多少百分比？",
            "增长率为 20.00%。",
            steps,
        )
        self.assertTrue(res.ok)

    def test_share_decimal_in_rows_matches_percent_answer(self):
        steps = [
            make_step(
                "run_sql",
                rows=[["数码", 0.6060, 123.45]],
                columns=["category", "share", "net_sales"],
            )
        ]
        res = verify_answer(
            "2026年10月净销售额占比最高的前3个品类及其占比",
            "占比最高的是数码，占比 60.60%。",
            steps,
        )
        self.assertTrue(res.ok)

    def test_ratio_feedback_names_offending_percent(self):
        steps = [make_step("run_sql", rows=[[0.606]], columns=["share"])]
        res = verify_answer(
            "2026年10月净销售额占比最高的前3个品类及其占比",
            "数码占比 60.60%，前三名合计占比 98.21%。",
            steps,
        )
        self.assertFalse(res.ok)
        self.assertIn("98.21%", res.feedback)

    def test_percent_inside_code_block_is_ignored(self):
        steps = [make_step("run_sql", rows=[[0.606]], columns=["share"])]
        res = verify_answer(
            "2026年10月净销售额占比最高的前3个品类及其占比",
            "数码占比 0.606。\n```sql\nSELECT '99.9%' AS note\n```",
            steps,
        )
        self.assertTrue(res.ok)


if __name__ == "__main__":
    unittest.main()
