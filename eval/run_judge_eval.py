"""LLM-as-judge：对回答质量按 rubric 打分（执行准确率看不出的那一面）。

用法:
    python eval/run_judge_eval.py --ablation none --verbose
    python eval/run_judge_eval.py --ablation no-verifier

评分维度（1-5，pass = score >= 4）：
- 回答是否直接回答了问题
- 回答里的数字/事实是否都能在 SQL 结果里找到依据（允许 0.9675 → 96.75% 这类换算）
- 是否说明了口径/SQL，表述是否清楚

局限：评审和被测是同一个模型（DeepSeek），存在同模型偏差与长度偏差，只作相对比较。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eval.run_eval import QUESTIONS_PATH  # noqa: E402
from src.agent.loop import Agent  # noqa: E402
from src.llm import DeepSeekLLM  # noqa: E402

JUDGE_SYSTEM = """你是严格的数据问答评审。你会看到：用户问题、执行的 SQL、SQL 返回的行、以及 Agent 的回答。
请根据以下标准给回答打 1-5 分（整数）：
- 5：直接回答了问题；回答中的数字/事实都能在 SQL 结果里找到依据（允许占比/百分比换算，如 0.9675 与 96.75%）；表述清楚
- 4：基本正确，有小瑕疵（如少了单位、说明不完整），但结果有依据
- 3：部分正确，或关键信息缺失
- 2：有错误或与 SQL 结果对不上
- 1：答非所问或编造
只输出 JSON，不要 Markdown：{"score": 整数, "pass": true/false, "reason": "一句话理由"}；pass 等价于 score >= 4。"""


def build_judge_user(question: str, sql: str, rows: str, answer: str) -> str:
    return (
        f"【用户问题】\n{question}\n\n"
        f"【执行的 SQL】\n{sql or '（无）'}\n\n"
        f"【SQL 返回】\n{rows}\n\n"
        f"【Agent 回答】\n{answer}\n\n"
        "请输出 JSON 评审结果。"
    )


def parse_verdict(text: str | None) -> dict[str, Any] | None:
    if not text:
        return None
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    try:
        score = int(data.get("score"))
    except (TypeError, ValueError):
        return None
    score = max(1, min(5, score))
    return {
        "score": score,
        "pass": score >= 4,
        "reason": str(data.get("reason") or "")[:200],
    }


def judge_answer(llm: Any, question: str, sql: str, rows: str, answer: str) -> dict[str, Any]:
    response = llm.chat(
        [
            {"role": "system", "content": JUDGE_SYSTEM},
            {"role": "user", "content": build_judge_user(question, sql, rows, answer)},
        ],
        None,
    )
    content = response.message.get("content") if isinstance(response.message, dict) else ""
    verdict = parse_verdict(content)
    if verdict is None:
        return {"score": 3, "pass": False, "reason": "评审输出无法解析", "parse_error": True}
    return verdict


def _last_sql_and_rows(result: Any) -> tuple[str, list[list[Any]] | None]:
    sql = ""
    rows = None
    for step in result.steps:
        if getattr(step, "tool", None) == "run_sql" and step.ok:
            args = getattr(step, "args", None) or {}
            if isinstance(args, dict) and args.get("sql"):
                sql = str(args["sql"])
            content = getattr(step, "content", None) or {}
            if isinstance(content, dict) and "rows" in content:
                rows = content.get("rows")
    return sql, rows


def evaluate_judge(agent: Any, llm: Any, questions: list[dict[str, Any]], verbose: bool = False) -> dict[str, Any]:
    data_qs = [q for q in questions if not q.get("refusal")]
    cases: list[dict[str, Any]] = []
    for q in data_qs:
        result = agent.run(q["question"])
        sql, rows = _last_sql_and_rows(result)
        if rows is None:
            case = {
                "id": q["id"],
                "question": q["question"],
                "status": result.status,
                "score": 1,
                "passed": False,
                "reason": "没有成功的 SQL 结果",
                "answer": result.answer,
            }
        else:
            rows_text = json.dumps(rows[:20], ensure_ascii=False)[:2000]
            verdict = judge_answer(llm, q["question"], sql, rows_text, result.answer)
            case = {
                "id": q["id"],
                "question": q["question"],
                "status": result.status,
                "score": verdict["score"],
                "passed": verdict["pass"],
                "reason": verdict["reason"],
                "parse_error": verdict.get("parse_error", False),
                "answer": result.answer,
            }
        cases.append(case)
        if verbose:
            print(
                f"{case['id']} score={case['score']} {'PASS' if case['passed'] else 'FAIL'} "
                f"status={case['status']} | {case['reason']} | {q['question'][:30]}"
            )
    total = len(cases)
    avg = round(sum(c["score"] for c in cases) / total, 2) if total else 0.0
    passed = sum(1 for c in cases if c["passed"])
    return {
        "total": total,
        "avg_score": avg,
        "passed": passed,
        "pass_rate": round(passed / total, 4) if total else 0.0,
        "parse_errors": sum(1 for c in cases if c.get("parse_error")),
        "cases": cases,
    }


def print_summary(summary: dict[str, Any]) -> None:
    print(
        f"\n== LLM-as-judge ==\n题数 {summary['total']} 平均分 {summary['avg_score']} "
        f"通过 {summary['passed']}/{summary['total']} = {summary['pass_rate']:.2%}"
    )
    if summary["parse_errors"]:
        print(f"评审输出无法解析：{summary['parse_errors']} 次（按 3 分记）")
    for case in summary["cases"]:
        if not case["passed"]:
            print(f"- {case['id']} score={case['score']}: {case['reason']}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="LLM-as-judge 回答质量评测")
    parser.add_argument("--ablation", choices=["none", "no-verifier"], default="none")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--questions", default=str(QUESTIONS_PATH))
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    questions = json.loads(Path(args.questions).read_text(encoding="utf-8"))
    if args.limit is not None:
        questions = [q for q in questions if not q.get("refusal")][: args.limit]
    llm = DeepSeekLLM()
    agent = Agent(llm, max_steps=8, verify_enabled=args.ablation != "no-verifier")
    print(f"ablation={args.ablation}")
    summary = evaluate_judge(agent, llm, questions, verbose=args.verbose)
    if args.json:
        print(json.dumps({k: v for k, v in summary.items() if k != "cases"}, ensure_ascii=False, indent=2))
    else:
        print_summary(summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
