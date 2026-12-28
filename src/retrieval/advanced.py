"""LLM 辅助检索：查询改写（multi-query）与 LLM 重排（LLM 版 cross-encoder）。"""
from __future__ import annotations

import json
import re
from typing import Any

from .bm25 import RulesIndex
from .fusion import rrf_fuse
from .hashing import HashingIndex

_EXPAND_PROMPT = """你是检索查询改写器。用户的问题是：
{question}

请生成 {n} 条用于检索「业务口径规则库」的检索词（每条是关键词组合，不是回答问题），要求：
- 保留原问题的业务名词（如 净销售额、GMV、退款率、客单价、活跃客户、完成订单数、销量、毛利率、占比、增长率、季度、月度）
- 可以做同义/口语化改写、拆关键词、补充可能的术语
只输出 JSON 字符串数组，不要解释。例如 ["销售额 口径 completed", "净销售额 定义"]"""

_RERANK_PROMPT = """你是业务口径规则的重排器。用户的问题：
{question}

候选规则（id: 标题 —— 内容摘要）：
{candidates}

请按与问题回答所需口径的相关性从高到低排序，返回候选 id 的 JSON 数组（最多 {top_k} 个，只能从上面的 id 中选）。
只输出 JSON 数组，不要解释。"""


def _parse_json_array(text: str | None) -> list[Any] | None:
    if not text:
        return None
    match = re.search(r"\[.*\]", text, re.DOTALL)
    if not match:
        return None
    try:
        value = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, list) else None


def _content(response: Any) -> str:
    message = getattr(response, "message", None)
    if isinstance(message, dict):
        return str(message.get("content") or "")
    return ""


def expand_queries(llm: Any, question: str, n: int = 2) -> list[str]:
    """用模型把问题改写成 n 条检索词；失败返回空列表。"""
    prompt = _EXPAND_PROMPT.format(question=question, n=n)
    response = llm.chat([{"role": "user", "content": prompt}], None)
    values = _parse_json_array(_content(response)) or []
    queries: list[str] = []
    for value in values:
        if not isinstance(value, str):
            continue
        query = " ".join(value.split())
        if query and query != question and query not in queries:
            queries.append(query[:80])
    return queries[:n]


def rerank_rules(
    llm: Any,
    question: str,
    candidates: list[dict[str, Any]],
    top_k: int = 5,
    usage: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    """用模型对候选规则重排；解析失败时退回原顺序。

    usage 传入 dict 时，把这次模型调用的 token 用量写进去（便于计入 Trace）。
    """
    if not candidates:
        return []
    lines = []
    for item in candidates:
        text = " ".join(str(item.get("text", "")).split())
        lines.append(f"- {item['id']}: {item.get('title', '')} —— {text[:80]}")
    prompt = _RERANK_PROMPT.format(
        question=question, candidates="\n".join(lines), top_k=top_k
    )
    response = llm.chat([{"role": "user", "content": prompt}], None)
    if usage is not None:
        usage["prompt_tokens"] = int(getattr(response, "prompt_tokens", 0) or 0)
        usage["completion_tokens"] = int(getattr(response, "completion_tokens", 0) or 0)
    ids = _parse_json_array(_content(response))
    if not ids:
        return list(candidates[:top_k])
    by_id = {item["id"]: item for item in candidates}
    ordered: list[dict[str, Any]] = []
    for rule_id in ids:
        if isinstance(rule_id, str) and rule_id in by_id and by_id[rule_id] not in ordered:
            ordered.append(by_id[rule_id])
    if not ordered:
        return list(candidates[:top_k])
    return ordered[:top_k]


class MultiQueryIndex:
    """原问题 + LLM 改写 query，多路 BM25，RRF 融合。"""

    def __init__(self, index: RulesIndex, llm: Any, n_variants: int = 2):
        self.index = index
        self.chunks = index.chunks
        self.llm = llm
        self.n_variants = n_variants

    def search(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        queries = [query] + expand_queries(self.llm, query, n=self.n_variants)
        rankings = [self.index.search(q, top_k=len(self.chunks)) for q in queries]
        return rrf_fuse(rankings, top_k=top_k)


class RerankIndex:
    """先取 BM25 候选，再让 LLM 精排。"""

    def __init__(self, index: Any, llm: Any, candidates: int = 10):
        self.index = index
        self.chunks = index.chunks
        self.llm = llm
        self.candidates = candidates

    def search(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        cands = self.index.search(query, top_k=self.candidates)
        return rerank_rules(self.llm, query, cands, top_k=top_k)


class HybridIndex:
    """BM25 + 特征哈希向量两路，RRF 融合（非语义 embedding，作对照）。"""

    def __init__(self, index: RulesIndex, dim: int = 256, candidates: int = 10):
        self.index = index
        self.chunks = index.chunks
        self.hashing = HashingIndex(index.chunks, dim=dim)
        self.candidates = candidates

    def search(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        rankings = [
            self.index.search(query, top_k=self.candidates),
            self.hashing.search(query, top_k=self.candidates),
        ]
        return rrf_fuse(rankings, top_k=top_k)
