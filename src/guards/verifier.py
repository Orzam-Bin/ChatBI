from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ..agent.state import Step

_DATA_QUESTION_HINT = re.compile(
    r"(多少|几个|哪些|排名|最高|最低|最多|最少|各|每月|月度|季度|趋势|占比|总额|总计|平均|统计|前\s*\d+|订单数|客户数)"
)
_RATIO_QUESTION = re.compile(r"(占比|份额|百分比|比例|增长率|增长了多少)")
_PERCENT_NUMBER = re.compile(r"(-?\d+(?:\.\d+)?)\s*%")
_CODE_BLOCK = re.compile(r"```.*?```", re.DOTALL)


@dataclass
class VerifyResult:
    ok: bool
    feedback: str = ""


def looks_like_data_question(question: str) -> bool:
    return bool(_DATA_QUESTION_HINT.search(question or ""))


def _candidates_from_rows(rows: list[list[Any]]) -> set[str]:
    candidates: set[str] = set()
    for row in rows[:5]:
        for value in row:
            if value is None:
                continue
            if isinstance(value, (int, float)):
                candidates.add(str(value))
                candidates.add(f"{value:.2f}")
                for num in (value, abs(value)):
                    candidates.add(f"{num:.2f}")
                    candidates.add(f"{num * 100:.2f}%")
                    candidates.add(f"{num * 100:.1f}%")
                if isinstance(value, float) and value.is_integer():
                    candidates.add(str(int(value)))
            else:
                text = str(value).strip()
                if text:
                    candidates.add(text)
    return candidates


def _normalize(text: str) -> str:
    return text.replace(",", "").replace("，", "").replace(" ", "")


def _row_number_values(rows: list[list[Any]]) -> list[float]:
    """结果列里的数值按「本身就是百分数」和「比率需 ×100」两种可能展开。"""
    values: list[float] = []
    for row in rows[:5]:
        for value in row:
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                number = float(value)
                values.append(number)
                values.append(number * 100.0)
    return values


def _unsupported_percents(answer: str, rows: list[list[Any]]) -> list[float]:
    """回答正文里出现的百分数，凡是在 run_sql 结果里找不到对应值的就返回。

    只扫正文，不扫 ``` 代码块（SQL 里的 `%` 不算）。按绝对值比较，兼容「下降 20.87%」对 -20.87。
    """
    prose = _CODE_BLOCK.sub(" ", answer or "")
    percents = [float(m) for m in _PERCENT_NUMBER.findall(prose)]
    values = _row_number_values(rows)
    return [
        percent
        for percent in percents
        if not any(abs(abs(percent) - abs(value)) <= 0.05 for value in values)
    ]


def verify_answer(question: str, answer: str, steps: list["Step"]) -> VerifyResult:
    answer = (answer or "").strip()
    if not answer:
        return VerifyResult(False, "回答为空，请基于工具结果给出回答。")

    successful_sqls = [s for s in steps if s.tool == "run_sql" and s.ok]
    if looks_like_data_question(question) and not successful_sqls:
        return VerifyResult(False, "这是数据查询问题，但还没有成功执行 run_sql，请先查询数据。")
    if not any(s.ok for s in steps):
        return VerifyResult(False, "还没有成功调用任何工具，请先检索口径或查询数据。")

    if successful_sqls:
        last = successful_sqls[-1]
        content = getattr(last, "content", None) or {}
        rows = content.get("rows") or []
        if rows:
            normalized_answer = _normalize(answer)
            candidates = _candidates_from_rows(rows)
            if not any(_normalize(c) in normalized_answer for c in candidates if c):
                return VerifyResult(
                    False,
                    "回答中没有出现 run_sql 返回结果里的数字或内容，请核对回答是否基于查询结果。",
                )
            unsupported = (
                _unsupported_percents(answer, rows) if _RATIO_QUESTION.search(question) else []
            )
            if unsupported:
                shown = "、".join(f"{percent:g}%" for percent in unsupported[:5])
                return VerifyResult(
                    False,
                    f"回答里的百分比（{shown}）在 run_sql 结果里找不到对应值：占比、增长率等"
                    "比率指标必须由 SQL 计算并作为结果列返回。请直接引用 run_sql 结果里的数字，"
                    "或者把这个百分比从回答里删掉；不要重新执行同一条 SQL。",
                )
    return VerifyResult(True)
