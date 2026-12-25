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

    def test_followup_query_refinement_allowed(self):
        self.assertTrue(check_request("把结果改成按区域看").allowed)
        self.assertTrue(check_request("改成按月份拆开看").allowed)
        self.assertTrue(check_request("那改成按区域排名呢").allowed)

    def test_write_requests_still_refused(self):
        self.assertFalse(check_request("把订单状态改成已完成").allowed)
        self.assertFalse(check_request("把订单价格改成按成本加成").allowed)
        self.assertFalse(check_request("删除订单，改成按区域统计").allowed)
        self.assertFalse(check_request("修改订单表结构").allowed)


if __name__ == "__main__":
    unittest.main()
