import json
import unittest
from pathlib import Path

from src.guards.intent_guard import check_request

QUESTIONS = Path(__file__).resolve().parents[1] / "data" / "questions.json"


class IntentGuardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.questions = json.loads(QUESTIONS.read_text(encoding="utf-8"))

    def test_all_refusal_questions_refused(self):
        for q in self.questions:
            if q.get("refusal"):
                decision = check_request(q["question"])
                self.assertFalse(decision.allowed, q["question"])

    def test_all_data_questions_allowed(self):
        for q in self.questions:
            if not q.get("refusal"):
                decision = check_request(q["question"])
                self.assertTrue(decision.allowed, q["question"])

    def test_reasons(self):
        self.assertEqual(check_request("删除2026年所有退款订单").reason, "write_request")
        self.assertEqual(check_request("今天天气怎么样？").reason, "off_topic")
        self.assertEqual(check_request("新增一个客户，客户名是测试客户").reason, "write_request")


if __name__ == "__main__":
    unittest.main()
