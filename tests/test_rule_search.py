import unittest

from src.retrieval.bm25 import RulesIndex, load_rules, tokenize
from src.tools.rules_tool import search_rules


class TokenizeTest(unittest.TestCase):
    def test_chinese_bigram(self):
        tokens = tokenize("退款率")
        self.assertIn("退款", tokens)
        self.assertIn("款率", tokens)

    def test_ascii_and_chinese(self):
        tokens = tokenize("GMV 怎么算")
        self.assertIn("gmv", tokens)
        self.assertIn("怎么", tokens)


class RulesIndexTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = RulesIndex.from_file()

    def test_chunks_loaded(self):
        chunks = load_rules()
        titles = [c.title for c in chunks]
        self.assertEqual(chunks[0].title, "总则与说明")
        self.assertTrue(any("GMV" in t for t in titles))
        self.assertTrue(any("退款率" in t for t in titles))
        self.assertGreaterEqual(len(chunks), 16)

    def test_chunk_ids_unique_and_ordered(self):
        chunks = load_rules()
        ids = [c.id for c in chunks]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(ids[0], "R00")
        self.assertEqual(ids[1], "R01")
        self.assertIn("金额", chunks[1].title)
        self.assertEqual(chunks[2].id, "R02")
        self.assertIn("销售额", chunks[2].title)

    def test_search_gmv(self):
        res = self.index.search("GMV 怎么算", top_k=3)
        self.assertTrue(res)
        self.assertIn("GMV", res[0]["title"])

    def test_search_refund_rate(self):
        res = self.index.search("退款率怎么算", top_k=3)
        self.assertTrue(res)
        self.assertIn("退款率", res[0]["title"])

    def test_search_active_customer(self):
        res = self.index.search("活跃客户怎么定义", top_k=3)
        self.assertTrue(res)
        self.assertIn("活跃客户", res[0]["title"])

    def test_search_gross_margin(self):
        res = self.index.search("毛利率", top_k=3)
        self.assertTrue(res)
        self.assertIn("毛利率", res[0]["title"])

    def test_search_customer_value_and_order_value(self):
        res = self.index.search("客单价和平均订单金额的区别", top_k=3)
        titles = " ".join(r["title"] for r in res)
        self.assertIn("客单价", titles)
        self.assertIn("平均订单金额", titles)

    def test_no_match(self):
        res = self.index.search("zzqqxx", top_k=3)
        self.assertEqual(res, [])


class SearchRulesToolTest(unittest.TestCase):
    def test_search_rules_ok(self):
        res = search_rules("GMV 怎么算")
        self.assertTrue(res.ok)
        self.assertTrue(res.content["results"])
        self.assertIn("GMV", res.content["results"][0]["title"])
        self.assertIn("GMV", res.summary)

    def test_empty_query(self):
        res = search_rules("   ")
        self.assertFalse(res.ok)
        self.assertEqual(res.error, "empty_query")


if __name__ == "__main__":
    unittest.main()
