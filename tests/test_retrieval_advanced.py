import json
import tempfile
import unittest

from src.agent.loop import Agent
from src.llm import FakeLLM
from src.retrieval.advanced import (
    HybridIndex,
    MultiQueryIndex,
    RerankIndex,
    _parse_json_array,
    expand_queries,
    rerank_rules,
)
from src.retrieval.bm25 import RulesIndex, load_rules
from src.retrieval.fusion import rrf_fuse
from src.retrieval.hashing import HashingIndex
from src.tools.rules_tool import search_rules_reranked


class RrfFuseTest(unittest.TestCase):
    def test_merges_two_rankings(self):
        a = [{"id": "R01", "title": "a", "text": ""}, {"id": "R02", "title": "b", "text": ""}]
        b = [{"id": "R02", "title": "b", "text": ""}, {"id": "R03", "title": "c", "text": ""}]
        fused = rrf_fuse([a, b], k=60)
        ids = [item["id"] for item in fused]
        self.assertEqual(ids[0], "R02")
        self.assertEqual(set(ids), {"R01", "R02", "R03"})
        self.assertGreater(fused[0]["score"], fused[1]["score"])
        self.assertEqual(len(rrf_fuse([a, b], top_k=2)), 2)


class HashingIndexTest(unittest.TestCase):
    def test_search_refund_rate(self):
        index = HashingIndex(load_rules())
        results = index.search("退款率怎么算", top_k=3)
        self.assertTrue(results)
        self.assertIn("退款率", results[0]["title"])

    def test_empty_query(self):
        self.assertEqual(HashingIndex(load_rules()).search("   "), [])


class ParseJsonArrayTest(unittest.TestCase):
    def test_extracts_array_from_prose(self):
        self.assertEqual(_parse_json_array('结果如下：["R01", "R02"] 供参考'), ["R01", "R02"])

    def test_invalid(self):
        self.assertIsNone(_parse_json_array("没有数组"))
        self.assertIsNone(_parse_json_array(None))
        self.assertIsNone(_parse_json_array("[not json]"))


class LlmHelperTest(unittest.TestCase):
    def test_expand_queries(self):
        llm = FakeLLM([{"message": {"role": "assistant", "content": '["退款率 口径", "退款 订单 比例"]'}}])
        queries = expand_queries(llm, "退款率怎么算", n=2)
        self.assertEqual(queries, ["退款率 口径", "退款 订单 比例"])

    def test_expand_queries_bad_output(self):
        llm = FakeLLM([{"message": {"role": "assistant", "content": "抱歉"}}])
        self.assertEqual(expand_queries(llm, "退款率怎么算"), [])

    def test_rerank_rules(self):
        candidates = [
            {"id": "R01", "title": "1. 金额", "text": "x"},
            {"id": "R02", "title": "2. 销售额", "text": "y"},
            {"id": "R03", "title": "3. GMV", "text": "z"},
        ]
        llm = FakeLLM([{"message": {"role": "assistant", "content": '["R03", "R01", "R99"]'}}])
        ordered = rerank_rules(llm, "GMV 是多少", candidates, top_k=2)
        self.assertEqual([c["id"] for c in ordered], ["R03", "R01"])

    def test_rerank_rules_fallback(self):
        candidates = [
            {"id": "R01", "title": "1. 金额", "text": "x"},
            {"id": "R02", "title": "2. 销售额", "text": "y"},
        ]
        llm = FakeLLM([{"message": {"role": "assistant", "content": "无法排序"}}])
        ordered = rerank_rules(llm, "q", candidates, top_k=1)
        self.assertEqual([c["id"] for c in ordered], ["R01"])


class CompositeIndexTest(unittest.TestCase):
    def test_multi_query_and_rerank(self):
        base = RulesIndex(load_rules())
        llm = FakeLLM(
            [
                {"message": {"role": "assistant", "content": '["GMV 成交总额"]'}},
                {"message": {"role": "assistant", "content": '["R03", "R02"]'}},
            ]
        )
        multi = MultiQueryIndex(base, llm)
        reranked = RerankIndex(multi, llm)
        results = reranked.search("GMV 怎么算", top_k=3)
        self.assertTrue(results)
        self.assertEqual(results[0]["id"], "R03")

    def test_hybrid_prefers_expected_rule(self):
        index = HybridIndex(RulesIndex(load_rules()))
        results = index.search("退款率怎么算", top_k=3)
        self.assertIn("退款率", results[0]["title"])


class SearchRulesRerankedTest(unittest.TestCase):
    def test_rerank_tool_result(self):
        llm = FakeLLM(
            [
                {
                    "message": {"role": "assistant", "content": '["R03", "R02"]'},
                    "prompt_tokens": 120,
                    "completion_tokens": 8,
                }
            ]
        )
        res = search_rules_reranked("GMV 怎么算", llm, top_k=2)
        self.assertTrue(res.ok)
        ids = [item["id"] for item in res.content["results"]]
        self.assertEqual(ids[0], "R03")
        self.assertIn("规则", res.summary)
        self.assertEqual(res.meta["llm_prompt_tokens"], 120)
        self.assertEqual(res.meta["llm_completion_tokens"], 8)

    def test_empty_query(self):
        res = search_rules_reranked("   ", FakeLLM([]))
        self.assertFalse(res.ok)
        self.assertEqual(res.error, "empty_query")

    def test_agent_rule_rerank_uses_llm_for_search(self):
        tool_call = {
            "id": "c1",
            "type": "function",
            "function": {"name": "search_rules", "arguments": json.dumps({"query": "GMV 怎么算"})},
        }
        llm = FakeLLM(
            [
                {"message": {"role": "assistant", "content": "", "tool_calls": [tool_call]}},
                {"message": {"role": "assistant", "content": '["R03", "R02"]'}},
                {"message": {"role": "assistant", "content": "GMV 口径见规则 3。"}},
            ]
        )
        with tempfile.TemporaryDirectory() as tmp:
            agent = Agent(llm, max_steps=3, rule_rerank=True, trace_dir=tmp)
            result = agent.run("GMV 怎么算")
        self.assertEqual(result.status, "success")
        self.assertEqual(len(llm.calls), 3)
        self.assertEqual(result.steps[0].content["results"][0]["id"], "R03")


if __name__ == "__main__":
    unittest.main()
