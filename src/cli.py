from __future__ import annotations

import argparse
from typing import Callable

from .agent.loop import Agent
from .agent.state import AgentResult, Turn
from .llm import DeepSeekLLM, LLMError
from .tools.base import ToolResult
from .tools.export_tool import export_result, find_last_sql_result


def format_result(result: AgentResult) -> str:
    lines: list[str] = [result.answer.strip() or "（空回答）", "", f"状态：{result.status}"]
    rules: list[str] = []
    for step in result.steps:
        if step.tool == "search_rules" and step.ok:
            for item in (step.content or {}).get("results") or []:
                title = item.get("title") if isinstance(item, dict) else None
                if title and title not in rules:
                    rules.append(title)
    if rules:
        lines.append("依据（检索到的规则）：")
        for title in rules:
            lines.append("  " + title)
    if result.sqls:
        lines.append("SQL：")
        for sql in result.sqls:
            lines.append("  " + " ".join(sql.split()))
    if result.steps:
        lines.append("步骤：")
        for step in result.steps:
            state = "成功" if step.ok else f"失败（{step.error}）"
            lines.append(f"  {step.step}. {step.tool} {state} - {step.summary}")
    if result.trace_path:
        lines.append(f"Trace：{result.trace_path}")
    return "\n".join(lines)


def run_once(agent: Agent, question: str) -> str:
    return format_result(agent.run(question))


def export_last(result: AgentResult, path: str, confirm_fn: Callable[[str], bool]) -> ToolResult:
    content = find_last_sql_result(result.steps)
    if not content:
        return ToolResult(False, {}, "上一次回答没有可导出的查询结果", error="no_result")
    return export_result(
        content.get("columns") or [],
        content.get("rows") or [],
        path,
        confirm_fn,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ChatBI Agent CLI")
    parser.add_argument("-q", "--question", help="只问一个问题后退出")
    parser.add_argument(
        "--memory",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="启用长期记忆：成功问答写入 data/memory.jsonl，新问题检索相似历史 SQL 作参考（默认开启，--no-memory 关闭）",
    )
    parser.add_argument(
        "--compact",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="长对话时用摘要压缩较早轮次（默认开启，--no-compact 只用最近 2 轮窗口）",
    )
    args = parser.parse_args(argv)

    try:
        agent = Agent(DeepSeekLLM(), max_steps=8, use_memory=args.memory, compact_history=args.compact)
    except LLMError as exc:
        print(f"初始化失败：{exc}")
        return 1

    if args.question:
        print(run_once(agent, args.question))
        return 0

    print("ChatBI Agent（输入 exit 退出，输入 reset 清空对话历史，输入 export [路径] 导出上一次查询结果）")
    last_result: AgentResult | None = None
    history: list[Turn] = []
    while True:
        try:
            question = input("你> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not question:
            continue
        lowered = question.lower()
        if lowered in {"exit", "quit", "退出"}:
            break
        if lowered in {"reset", "清空", "重置"}:
            history.clear()
            print("已清空对话历史。")
            print()
            continue
        if lowered.startswith("export"):
            parts = question.split(maxsplit=1)
            path = parts[1].strip() if len(parts) > 1 else "export.csv"
            if last_result is None:
                print("还没有查询结果可以导出。")
            else:
                res = export_last(
                    last_result,
                    path,
                    lambda prompt: input(f"{prompt} [y/N] ").strip().lower() in {"y", "yes"},
                )
                print(res.summary if res.ok else f"导出失败：{res.error}")
            print()
            continue
        try:
            last_result = agent.run(question, history=history)
            history.append(
                Turn(question=question, answer=last_result.answer, sqls=list(last_result.sqls))
            )
            print(format_result(last_result))
        except LLMError as exc:
            print(f"调用失败：{exc}")
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
