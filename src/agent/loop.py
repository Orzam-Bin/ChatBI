from __future__ import annotations

import json
from typing import Any

from ..llm import LLM
from ..tools.base import ToolResult
from ..tools.registry import TOOL_SCHEMAS, dispatch_tool

from .prompt import SYSTEM_PROMPT
from .state import AgentResult, Step


class Agent:
    def __init__(self, llm: LLM, max_steps: int = 8):
        self.llm = llm
        self.max_steps = max_steps

    def run(self, question: str) -> AgentResult:
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": question},
        ]
        steps: list[Step] = []
        sqls: list[str] = []

        for step_no in range(1, self.max_steps + 1):
            response = self.llm.chat(messages, TOOL_SCHEMAS)
            message = response.message
            tool_calls = message.get("tool_calls") or []

            assistant_msg: dict[str, Any] = {
                "role": "assistant",
                "content": message.get("content") or "",
            }
            if tool_calls:
                assistant_msg["tool_calls"] = tool_calls
            messages.append(assistant_msg)

            if not tool_calls:
                return AgentResult(
                    answer=assistant_msg["content"],
                    status="success",
                    steps=steps,
                    sqls=sqls,
                )

            for call in tool_calls:
                function = call.get("function") or {}
                name = function.get("name", "")
                raw_args = function.get("arguments", "{}")
                try:
                    args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                    if not isinstance(args, dict):
                        raise TypeError("arguments must be an object")
                except (json.JSONDecodeError, TypeError):
                    args = {}
                    result = ToolResult(False, {}, "工具参数不是合法 JSON", error="invalid_json")
                else:
                    result = dispatch_tool(name, args)

                if name == "run_sql" and isinstance(args.get("sql"), str):
                    sqls.append(args["sql"])
                steps.append(
                    Step(
                        step=step_no,
                        tool=name,
                        args=args,
                        ok=result.ok,
                        summary=result.summary,
                        error=result.error,
                        prompt_tokens=response.prompt_tokens,
                        completion_tokens=response.completion_tokens,
                    )
                )
                tool_content = json.dumps(
                    {"ok": result.ok, "content": result.content, "error": result.error},
                    ensure_ascii=False,
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.get("id", ""),
                        "content": tool_content,
                    }
                )

        return AgentResult(
            answer="已达到最大步数，未能完成分析。",
            status="max_steps",
            steps=steps,
            sqls=sqls,
        )
