"""多路检索融合：Reciprocal Rank Fusion（RRF）。"""
from __future__ import annotations

from typing import Any


def rrf_fuse(
    rankings: list[list[dict[str, Any]]],
    k: int = 60,
    top_k: int | None = None,
) -> list[dict[str, Any]]:
    """把多路排序结果按 RRF 融合：score(d) = Σ 1 / (k + rank)。

    每一路是已经按相关性排好序的列表（元素要有 id/title/text）；
    返回合并后按分数降序的列表，元素带 rrf_score。
    """
    merged: dict[str, dict[str, Any]] = {}
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            rule_id = item["id"]
            scores[rule_id] = scores.get(rule_id, 0.0) + 1.0 / (k + rank)
            if rule_id not in merged:
                merged[rule_id] = {
                    "id": rule_id,
                    "title": item.get("title", ""),
                    "text": item.get("text", ""),
                }
    ordered = sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))
    results = []
    for rule_id, score in ordered:
        item = dict(merged[rule_id])
        item["score"] = round(score, 6)
        results.append(item)
    return results[:top_k] if top_k is not None else results
