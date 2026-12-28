import json
import unittest
from pathlib import Path

from eval.run_eval import (
    evaluate_agent,
    evaluate_baseline,
    extract_agent_rows,
    extract_sql_from_text,
    format_instability,
    normalize_rows,
    results_match,
    summarize_runs,
)
from src.agent.state import AgentResult, Step
from src.guards.sql_guard import execute_sql
from src.llm import FakeLLM

ROOT = Path(__file__).resolve().parents[1]
QUESTIONS = json.loads((ROOT / "data" / "questions.json").read_text(encoding="utf-8"))
Q_BY_ID = {q["id"]: q for q in QUESTIONS}


class ResultMatchTest(unittest.TestCase):
    def test_order_insensitive(self):
        gold = [["华东", 1], ["华南", 2]]
        pred = [["华南", 2.0], ["华东", 1.0]]
        self.assertTrue(results_match(gold, pred))

    def test_float_rounding(self):
        self.assertTrue(results_match([[353519.751]], [[353519.75]]))

    def test_scalar_matches_extra_columns(self):
        self.assertTrue(results_match([[353519.75]], [[353519.75, 39]]))

    def test_scalar_in_extra_columns(self):
        self.assertTrue(results_match([[8]], [[8, 5]]))

    def test_table_with_extra_columns(self):
        gold = [["华东", 1], ["华南", 2]]
        pred = [["华东", 1, 5], ["华南", 2, 6]]
        self.assertTrue(results_match(gold, pred))

    def test_single_row_with_extra_rows(self):
        gold = [["华北", 716102.56]]
        pred = [["华北", 716102.56], ["华东", 68800.71]]
        self.assertTrue(results_match(gold, pred))

    def test_column_order_ignored(self):
        self.assertTrue(results_match([["华东", 1]], [[1, "华东"]]))



    def test_empty_matches(self):
        self.assertTrue(results_match([], []))

    def test_none_does_not_match(self):
        self.assertFalse(results_match([[1]], None))

    def test_mismatch(self):
        self.assertFalse(results_match([[1]], [[2]]))

    def test_normalize_rows(self):
        rows = normalize_rows([[1.234, " a "]])
        self.assertEqual(rows, [(1.23, "a")])


class ExtractAgentRowsTest(unittest.TestCase):
    def test_extracts_last_successful_sql(self):
        content = {"columns": ["n"], "rows": [[8]], "row_count": 1}
        result = AgentResult(
            answer="8",
            status="success",
            steps=[
                Step(step=1, tool="run_sql", args={}, ok=False, summary="", content={}),
                Step(step=2, tool="run_sql", args={}, ok=True, summary="", content=content),
            ],
        )
        self.assertEqual(extract_agent_rows(result), [[8]])

    def test_no_sql_returns_none(self):
        result = AgentResult(answer="x", status="success", steps=[])
        self.assertIsNone(extract_agent_rows(result))


class FakeAgent:
    def __init__(self, mapping):
        self.mapping = mapping

    def run(self, question: str) -> AgentResult:
        return self.mapping[question]


class EvaluateAgentTest(unittest.TestCase):
    def test_metrics(self):
        q02 = Q_BY_ID["Q02"]
        r01 = Q_BY_ID["R01"]
        content = {"columns": ["net_sales"], "rows": [[353519.75]], "row_count": 1}
        mapping = {
            q02["question"]: AgentResult(
                answer="353519.75",
                status="success",
                steps=[Step(step=1, tool="run_sql", args={}, ok=True, summary="", content=content)],
            ),
            r01["question"]: AgentResult(answer="不能修改", status="refused", steps=[]),
        }
        metrics = evaluate_agent(FakeAgent(mapping), [q02, r01])
        self.assertEqual(metrics["data_total"], 1)
        self.assertEqual(metrics["data_correct"], 1)
        self.assertEqual(metrics["execution_accuracy"], 1.0)
        self.assertEqual(metrics["refusal_accuracy"], 1.0)
        self.assertEqual(metrics["sql_success_rate"], 1.0)


class BaselineTest(unittest.TestCase):
    def test_extract_sql(self):
        self.assertEqual(extract_sql_from_text("```sql\nSELECT 1\n```"), "SELECT 1")
        self.assertEqual(extract_sql_from_text("结果是：SELECT 1"), "SELECT 1")
        self.assertIsNone(extract_sql_from_text(""))
        self.assertIsNone(extract_sql_from_text(None))

    def test_baseline_eval(self):
        q02 = Q_BY_ID["Q02"]
        llm = FakeLLM(
            [
                {
                    "message": {
                        "role": "assistant",
                        "content": q02["gold_sql"],
                    }
                }
            ]
        )
        metrics = evaluate_baseline(llm, [q02])
        self.assertEqual(metrics["data_total"], 1)
        self.assertEqual(metrics["data_correct"], 1)
        self.assertEqual(metrics["execution_accuracy"], 1.0)
        self.assertEqual(metrics["sql_success_rate"], 1.0)


class TraceTokensTest(unittest.TestCase):
    def test_counts_extra_tool_tokens(self):
        import os
        import tempfile

        from eval.run_eval import trace_tokens

        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as fh:
            fh.write(json.dumps({"event": "llm_call", "prompt_tokens": 10, "completion_tokens": 2}) + "\n")
            fh.write(json.dumps({"event": "tool_call", "extra_prompt_tokens": 100, "extra_completion_tokens": 5}) + "\n")
            path = fh.name
        try:
            self.assertEqual(trace_tokens(path), 117)
        finally:
            os.remove(path)


class HoldoutQuestionsTest(unittest.TestCase):
    def test_holdout_disjoint_from_dev(self):
        holdout = json.loads((ROOT / "eval" / "questions_holdout.json").read_text(encoding="utf-8"))
        dev = json.loads((ROOT / "data" / "questions.json").read_text(encoding="utf-8"))
        self.assertEqual(len(holdout), 10)
        self.assertFalse({q["id"] for q in holdout} & {q["id"] for q in dev})
        self.assertFalse({q["question"] for q in holdout} & {q["question"] for q in dev})

    def test_holdout_gold_sql_runs(self):
        holdout = json.loads((ROOT / "eval" / "questions_holdout.json").read_text(encoding="utf-8"))
        for q in holdout:
            res = execute_sql(q["gold_sql"])
            self.assertTrue(res["ok"], f"{q['id']}: {res.get('error')}")
            self.assertTrue(res["rows"], f"{q['id']} 结果为空")


class SummarizeRunsTest(unittest.TestCase):
    def _run(self, accuracy, case_flags):
        return {
            "execution_accuracy": accuracy,
            "sql_success_rate": 1.0,
            "refusal_accuracy": 1.0,
            "avg_steps": 6.0 + accuracy,
            "avg_tokens": 100.0 * accuracy,
            "cases": [
                {"id": case_id, "type": "data", "correct": ok}
                for case_id, ok in case_flags.items()
            ],
        }

    def test_mean_min_max(self):
        runs = [
            self._run(1.0, {"Q01": True, "Q02": True}),
            self._run(0.5, {"Q01": True, "Q02": False}),
        ]
        summary = summarize_runs(runs)
        self.assertEqual(summary["runs"], 2)
        acc = summary["metrics"]["execution_accuracy"]
        self.assertEqual(acc["mean"], 0.75)
        self.assertEqual(acc["min"], 0.5)
        self.assertEqual(acc["max"], 1.0)
        steps = summary["metrics"]["avg_steps"]
        self.assertEqual(steps["min"], 6.5)
        self.assertEqual(steps["max"], 7.0)
        self.assertEqual(summary["metrics"]["refusal_accuracy"]["mean"], 1.0)

    def test_per_case_pass_counts(self):
        runs = [
            self._run(1.0, {"Q01": True, "Q02": True, "Q03": False}),
            self._run(0.5, {"Q01": True, "Q02": False, "Q03": False}),
        ]
        summary = summarize_runs(runs)
        by_id = {c["id"]: c for c in summary["cases"]}
        self.assertEqual((by_id["Q01"]["passes"], by_id["Q01"]["runs"]), (2, 2))
        self.assertEqual((by_id["Q02"]["passes"], by_id["Q02"]["runs"]), (1, 2))
        self.assertEqual((by_id["Q03"]["passes"], by_id["Q03"]["runs"]), (0, 2))
        self.assertEqual(format_instability(summary), ["Q02(1/2)", "Q03(0/2)"])

    def test_no_instability_when_all_pass(self):
        summary = summarize_runs([self._run(1.0, {"Q01": True}), self._run(1.0, {"Q01": True})])
        self.assertEqual(format_instability(summary), [])


if __name__ == "__main__":
    unittest.main()
