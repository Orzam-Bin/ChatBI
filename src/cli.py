from __future__ import annotations

import argparse

from .agent.loop import Agent
from .agent.state import AgentResult
from .llm import DeepSeekLLM, LLMError


def format_result(result: AgentResult) -> str:
    lines: list[str] = [result.answer.strip() or "（空回答）", "", f"状态：{result.status}"]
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ChatBI Agent CLI")
    parser.add_argument("-q", "--question", help="只问一个问题后退出")
    args = parser.parse_args(argv)

    try:
        agent = Agent(DeepSeekLLM(), max_steps=8)
    except LLMError as exc:
        print(f"初始化失败：{exc}")
        return 1

    if args.question:
        print(run_once(agent, args.question))
        return 0

    print("ChatBI Agent（输入 exit 退出）")
    while True:
        try:
            question = input("你> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not question:
            continue
        if question.lower() in {"exit", "quit", "退出"}:
            break
        try:
            print(run_once(agent, question))
        except LLMError as exc:
            print(f"调用失败：{exc}")
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
