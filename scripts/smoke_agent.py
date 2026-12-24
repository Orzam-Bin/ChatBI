"""用真实 DeepSeek API 跑一个问题的冒烟脚本。

用法:
    python scripts/smoke_agent.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.agent.loop import Agent  # noqa: E402
from src.llm import DeepSeekLLM  # noqa: E402


def main() -> None:
    agent = Agent(DeepSeekLLM(), max_steps=6)
    result = agent.run("2026年10月总净销售额是多少？")
    print("status:", result.status)
    print("answer:", result.answer)
    print("sqls:", result.sqls)
    print("trace:", result.trace_path)
    for step in result.steps:
        print(f"step {step.step}: {step.tool} ok={step.ok} summary={step.summary} error={step.error}")


if __name__ == "__main__":
    main()
