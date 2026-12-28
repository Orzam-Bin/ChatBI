"""真实语义 embedding 检索（可选依赖 fastembed；缺少时给出明确报错）。

默认模型 BAAI/bge-small-zh-v1.5（中文小模型）；下载慢时可以设环境变量 HF_ENDPOINT 指向镜像。
"""
from __future__ import annotations

from typing import Any, Callable

from .bm25 import Chunk, RulesIndex
from .fusion import rrf_fuse

DEFAULT_EMBED_MODEL = "BAAI/bge-small-zh-v1.5"
QUERY_PREFIX = "为这个句子生成表示以用于检索相关文章："


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    if dot == 0:
        return 0.0
    norm_a = sum(x * x for x in a) ** 0.5
    norm_b = sum(y * y for y in b) ** 0.5
    return dot / (norm_a * norm_b) if norm_a and norm_b else 0.0


def _make_fastembed_embedder(model_name: str) -> Callable[[list[str]], list[list[float]]]:
    try:
        from fastembed import TextEmbedding
    except ImportError as exc:  # pragma: no cover - 依赖缺失分支
        raise RuntimeError("embedding 检索需要可选依赖 fastembed：pip install fastembed") from exc
    embedder = TextEmbedding(model_name=model_name)

    def embed(texts: list[str]) -> list[list[float]]:
        return [[float(v) for v in vec] for vec in embedder.embed(texts)]

    return embed


class EmbeddingIndex:
    """和 RulesIndex 同接口的 search(query, top_k)：向量余弦相似度。"""

    def __init__(
        self,
        chunks: list[Chunk],
        model_name: str = DEFAULT_EMBED_MODEL,
        embed_fn: Callable[[list[str]], list[list[float]]] | None = None,
        query_prefix: str = QUERY_PREFIX,
    ):
        self.chunks = chunks
        self.model_name = model_name
        self.query_prefix = query_prefix
        self._embed = embed_fn or _make_fastembed_embedder(model_name)
        texts = [c.title + "\n" + c.text for c in chunks]
        self.doc_vectors = self._embed(texts) if texts else []

    def search(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        query = (query or "").strip()
        if not query or not self.chunks:
            return []
        query_vec = self._embed([self.query_prefix + query])[0]
        scored = []
        for i, doc_vec in enumerate(self.doc_vectors):
            score = _cosine(query_vec, doc_vec)
            if score > 0:
                scored.append((score, i))
        scored.sort(key=lambda pair: (-pair[0], pair[1]))
        results = []
        for score, i in scored[:top_k]:
            chunk = self.chunks[i]
            results.append(
                {
                    "id": chunk.id,
                    "title": chunk.title,
                    "text": chunk.text,
                    "score": round(float(score), 4),
                }
            )
        return results


class HybridEmbeddingIndex:
    """BM25 + 语义 embedding 双路，RRF 融合。"""

    def __init__(self, bm25_index: RulesIndex, embed_index: EmbeddingIndex, candidates: int = 10):
        self.bm25 = bm25_index
        self.embed = embed_index
        self.chunks = bm25_index.chunks
        self.candidates = candidates

    def search(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        rankings = [
            self.bm25.search(query, top_k=self.candidates),
            self.embed.search(query, top_k=self.candidates),
        ]
        return rrf_fuse(rankings, top_k=top_k)
