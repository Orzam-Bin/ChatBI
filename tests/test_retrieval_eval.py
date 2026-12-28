import json
import unittest
from pathlib import Path

from eval.run_retrieval_eval import evaluate_retrieval, load_labels, missed_rules
from src.retrieval.bm25 import load_rules

ROOT = Path(__file__).resolve().parents[1]


class FakeIndex:
    def __init__(self, rankings: dict[str, list[str]], n_chunks: int = 10):
        self.rankings = rankings
        self.chunks = [object()] * n_chunks

    def search(self, query: str, top_k: int) -> list[dict]:
        return [{"id": rid} for rid in self.rankings[query][:top_k]]


class EvaluateRetrievalTest(unittest.TestCase):
    def _summary(self):
        questions = [
            {"id": "Q1", "question": "a"},
            {"id": "Q2", "question": "b"},
        ]
        labels = {"Q1": ["R01"], "Q2": ["R01", "R02"]}
        index = FakeIndex(
            {
                "a": ["R01", "R03", "R04"],
                "b": ["R03", "R02", "R01", "R04"],
            }
        )
        return evaluate_retrieval(index, questions, labels, ks=(1, 3))

    def test_hit_and_full(self):
        m = self._summary()["metrics"]
        # Q1: 第一条就是 R01；Q2: 第一条期望规则是 R02 在第 2 名
        self.assertEqual(m["hit@1"], 0.5)
        self.assertEqual(m["full@1"], 0.5)
        self.assertEqual(m["hit@3"], 1.0)
        self.assertEqual(m["full@3"], 1.0)
        self.assertEqual(m["mrr"], 0.75)

    def test_missed_rules(self):
        lines = missed_rules(self._summary(), 1)
        self.assertEqual(len(lines), 1)
        self.assertIn("Q2", lines[0])
        self.assertIn("R01", lines[0])
        self.assertIn("R02", lines[0])

    def test_unlabeled_question_skipped(self):
        index = FakeIndex({"a": ["R01"]})
        summary = evaluate_retrieval(index, [{"id": "QX", "question": "a"}], {})
        self.assertEqual(summary["total"], 0)

    def test_no_hit_scores_zero(self):
        index = FakeIndex({"a": ["R99"]})
        summary = evaluate_retrieval(
            index, [{"id": "Q1", "question": "a"}], {"Q1": ["R01"]}, ks=(1,)
        )
        self.assertEqual(summary["metrics"]["hit@1"], 0.0)
        self.assertEqual(summary["metrics"]["mrr"], 0.0)


class LabelsTest(unittest.TestCase):
    def test_labels_cover_all_data_questions(self):
        questions = json.loads((ROOT / "data" / "questions.json").read_text(encoding="utf-8"))
        data_ids = [q["id"] for q in questions if not q.get("refusal")]
        labels = load_labels()
        self.assertEqual(sorted(labels), sorted(data_ids))

    def test_label_rule_ids_exist(self):
        valid_ids = {c.id for c in load_rules()}
        for qid, rules in load_labels().items():
            for rid in rules:
                self.assertIn(rid, valid_ids, f"{qid} 标注了不存在的规则 {rid}")
            self.assertTrue(rules, f"{qid} 没有标注任何规则")


if __name__ == "__main__":
    unittest.main()
