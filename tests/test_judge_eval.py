import unittest

from eval.run_judge_eval import _last_sql_and_rows, evaluate_judge, judge_answer, parse_verdict
from src.agent.state import AgentResult, Step
from src.llm import FakeLLM


class ParseVerdictTest(unittest.TestCase):
    def test_plain_json(self):
        verdict = parse_verdict('{"score": 5, "pass": true, "reason": "好"}')
        self.assertEqual(verdict["score"], 5)
        self.assertTrue(verdict["pass"])

    def test_fenced_json_and_clamp(self):
        verdict = parse_verdict('```json\n{"score": 9, "reason": "x"}\n```')
        self.assertEqual(verdict["score"], 5)
        self.assertTrue(verdict["pass"])

    def test_score_below_pass_threshold(self):
        verdict = parse_verdict('{"score": 3, "pass": true, "reason": "x"}')
        self.assertEqual(verdict["score"], 3)
        self.assertFalse(verdict["pass"])

    def test_invalid(self):
        self.assertIsNone(parse_verdict("没有 JSON"))
        self.assertIsNone(parse_verdict('{"score": "abc"}'))
        self.assertIsNone(parse_verdict(None))


class JudgeAnswerTest(unittest.TestCase):
    def test_parses_llm_output(self):
        llm = FakeLLM([{"message": {"role": "assistant", "content": '{"score": 4, "pass": true, "reason": "ok"}'}}])
        verdict = judge_answer(llm, "问题", "SELECT 1", "[[1]]", "答案是 1")
        self.assertEqual(verdict["score"], 4)
        self.assertTrue(verdict["pass"])
        sent = llm.calls[0]["messages"]
        self.assertEqual(sent[0]["role"], "system")
        self.assertIn("SELECT 1", sent[1]["content"])

    def test_unparseable_falls_back(self):
        llm = FakeLLM([{"message": {"role": "assistant", "content": "我觉得还不错"}}])
        verdict = judge_answer(llm, "问题", "SELECT 1", "[[1]]", "答案是 1")
        self.assertFalse(verdict["pass"])
        self.assertTrue(verdict.get("parse_error"))


class _FakeAgent:
    def __init__(self, mapping):
        self.mapping = mapping

    def run(self, question: str) -> AgentResult:
        return self.mapping[question]


class EvaluateJudgeTest(unittest.TestCase):
    def test_metrics(self):
        content = {"columns": ["n"], "rows": [[8]], "row_count": 1}
        good = AgentResult(
            answer="共有 8 个区域。",
            status="success",
            steps=[Step(step=1, tool="run_sql", args={"sql": "SELECT COUNT(*) AS n FROM regions"}, ok=True, summary="", content=content)],
        )
        bad = AgentResult(answer="我没有查到。", status="success", steps=[])
        agent = _FakeAgent({"有多少个区域？": good, "有多少订单？": bad})
        llm = FakeLLM(
            [
                {"message": {"role": "assistant", "content": '{"score": 5, "pass": true, "reason": "准确"}'}},
            ]
        )
        questions = [
            {"id": "Q01", "question": "有多少个区域？", "refusal": False},
            {"id": "Q02", "question": "有多少订单？", "refusal": False},
        ]
        summary = evaluate_judge(agent, llm, questions)
        self.assertEqual(summary["total"], 2)
        self.assertEqual(summary["passed"], 1)
        self.assertEqual(summary["pass_rate"], 0.5)
        self.assertEqual(summary["avg_score"], 3.0)
        self.assertEqual(summary["cases"][0]["score"], 5)
        self.assertEqual(summary["cases"][1]["score"], 1)

    def test_last_sql_and_rows(self):
        content = {"columns": ["n"], "rows": [[8]]}
        failed = Step(step=1, tool="run_sql", args={"sql": "SELECT bad"}, ok=False, summary="", error="e")
        ok_step = Step(step=2, tool="run_sql", args={"sql": "SELECT 8"}, ok=True, summary="", content=content)
        result = AgentResult(answer="8", status="success", steps=[failed, ok_step])
        sql, rows = _last_sql_and_rows(result)
        self.assertEqual(sql, "SELECT 8")
        self.assertEqual(rows, [[8]])


if __name__ == "__main__":
    unittest.main()
