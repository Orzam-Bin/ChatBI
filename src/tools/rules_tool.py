from __future__ import annotations

from pathlib import Path
from typing import Any

from ..config import RULES_PATH, RULES_TOP_K
from ..retrieval.advanced import rerank_rules
from ..retrieval.bm25 import RulesIndex
from .base import ToolResult

_INDEX_CACHE: dict[str, RulesIndex] = {}


def _get_index(rules_path: Path | str = RULES_PATH) -> RulesIndex:
    key = str(Path(rules_path).resolve())
    if key not in _INDEX_CACHE:
        _INDEX_CACHE[key] = RulesIndex.from_file(rules_path)
    return _INDEX_CACHE[key]


def search_rules(
    query: str,
    top_k: int = RULES_TOP_K,
    rules_path: Path | str = RULES_PATH,
) -> ToolResult:
    query = (query or "").strip()
    if not query:
        return ToolResult(False, {}, "查询为空", error="empty_query")
    index = _get_index(rules_path)
    results = index.search(query, top_k=top_k)
    if not results:
        return ToolResult(True, {"query": query, "results": []}, "没有匹配到规则")
    titles = "、".join(item["title"] for item in results)
    return ToolResult(
        True,
        {"query": query, "results": results},
        f"匹配到 {len(results)} 条规则：{titles}",
    )


def search_rules_reranked(
    query: str,
    llm: Any,
    top_k: int = RULES_TOP_K,
    candidates: int = 10,
    rules_path: Path | str = RULES_PATH,
) -> ToolResult:
    """BM25 取候选，再用 LLM 精排（可选开关，成本更高）。"""
    query = (query or "").strip()
    if not query:
        return ToolResult(False, {}, "查询为空", error="empty_query")
    index = _get_index(rules_path)
    cands = index.search(query, top_k=candidates)
    if not cands:
        return ToolResult(True, {"query": query, "results": []}, "没有匹配到规则")
    usage: dict[str, int] = {}
    results = rerank_rules(llm, query, cands, top_k=top_k, usage=usage)
    titles = "、".join(item["title"] for item in results)
    return ToolResult(
        True,
        {"query": query, "results": results},
        f"匹配到 {len(results)} 条规则：{titles}",
        meta={
            "llm_prompt_tokens": usage.get("prompt_tokens", 0),
            "llm_completion_tokens": usage.get("completion_tokens", 0),
        },
    )
