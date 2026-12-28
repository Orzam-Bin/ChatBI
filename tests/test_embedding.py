import unittest

from src.retrieval.bm25 import Chunk, RulesIndex
from src.retrieval.embedding import EmbeddingIndex, HybridEmbeddingIndex


def _embed(texts):
    vecs = []
    for text in texts:
        if "退款" in text:
            vecs.append([1.0, 0.0])
        elif "GMV" in text:
            vecs.append([0.0, 1.0])
        else:
            vecs.append([0.2, 0.2])
    return vecs


CHUNKS = [
    Chunk("R01", "1. 金额", "订单明细金额 = quantity * unit_price * (1 - discount)"),
    Chunk("R03", "3. GMV", "GMV = completed 或 refunded 订单金额之和"),
    Chunk("R04", "4. 退款率", "退款率 = 退款订单数 / (completed + refunded)"),
]


class EmbeddingIndexTest(unittest.TestCase):
    def test_search_ranks_semantic_match(self):
        index = EmbeddingIndex(CHUNKS, embed_fn=_embed)
        results = index.search("退款率怎么算", top_k=2)
        self.assertTrue(results)
        self.assertEqual(results[0]["id"], "R04")
        self.assertEqual(len(index.doc_vectors), 3)

    def test_empty_query(self):
        index = EmbeddingIndex(CHUNKS, embed_fn=_embed)
        self.assertEqual(index.search("  "), [])

    def test_hybrid_fuses_bm25_and_embedding(self):
        hybrid = HybridEmbeddingIndex(RulesIndex(CHUNKS), EmbeddingIndex(CHUNKS, embed_fn=_embed))
        results = hybrid.search("GMV 怎么算", top_k=3)
        self.assertTrue(results)
        self.assertEqual(results[0]["id"], "R03")
        self.assertLessEqual(len(results), 3)


if __name__ == "__main__":
    unittest.main()
