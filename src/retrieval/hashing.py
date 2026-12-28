"""特征哈希向量检索（非语义）：token 哈希到固定维度，再算余弦相似度。

说明：本机没有可用的 embedding 模型/接口（DeepSeek 无 embeddings 端点），
这里用确定性的特征哈希做向量检索对照；它仍然是词面匹配，不是语义向量。
"""
from __future__ import annotations

import zlib
from math import sqrt
from typing import Any

from .bm25 import Chunk, tokenize

DEFAULT_DIM = 256


def _hash_token(token: str, dim: int) -> int:
    return zlib.crc32(token.encode("utf-8")) % dim


def _vectorize(text: str, dim: int) -> dict[int, float]:
    vector: dict[int, float] = {}
    for token in tokenize(text):
        index = _hash_token(token, dim)
        vector[index] = vector.get(index, 0.0) + 1.0
    return vector


def _cosine(a: dict[int, float], b: dict[int, float]) -> float:
    if len(a) > len(b):
        a, b = b, a
    dot = sum(value * b.get(index, 0.0) for index, value in a.items())
    if dot == 0:
        return 0.0
    norm_a = sqrt(sum(v * v for v in a.values()))
    norm_b = sqrt(sum(v * v for v in b.values()))
    return dot / (norm_a * norm_b) if norm_a and norm_b else 0.0


class HashingIndex:
    """和 RulesIndex 同接口的 search(query, top_k)，用于混合检索对照。"""

    def __init__(self, chunks: list[Chunk], dim: int = DEFAULT_DIM):
        self.chunks = chunks
        self.dim = dim
        self.vectors = [_vectorize(c.title + "\n" + c.text, dim) for c in chunks]

    def search(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        query_vec = _vectorize(query, self.dim)
        if not query_vec or not self.chunks:
            return []
        scored: list[tuple[float, int]] = []
        for i, vec in enumerate(self.vectors):
            score = _cosine(query_vec, vec)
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
                    "score": round(score, 4),
                }
            )
        return results
