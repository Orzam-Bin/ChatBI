from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from ..config import TRACE_DIR
from ..llm import LLM
from ..tools.base import ToolResult
from ..tools.registry import TOOL_SCHEMAS, dispatch_tool
from ..trace import TraceLogger

from .prompt import SYSTEM_PROMPT
from .state import AgentResult, Step


def _elapsed_ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 2)


class Agent:
    def __init__(
        self,
        llm: LLM,
        max_steps: int = 8,
        trace_dir: Path | str | None = None,
    ):
        self.llm = llm
        self.max_steps = max_steps
        self.trace_dir = trace_dir if trace_dir is not None else TRACE_DIR

    def run(self, question: str) -> AgentResult:
        trace = TraceLogger(self.trace_dir)
        trace.log("start", question=question)
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": question},
        ]
        steps: list[Step] = []
        sqls: list[str] = []

        for step_no in range(1, self.max_steps + 1):
            call_started = time.perf_counter()
            try:
                response = self.llm.chat(messages, TOOL_SCHEMAS)
            except Exception as exc:
                trace.log(
                    "llm_error",
                    step=step_no,
                    error=str(exc),
                    elapsed_ms=_elapsed_ms(call_started),
                )
                raise
            call_ms = _elapsed_ms(call_started)
            message = response.message
            tool_calls = message.get("tool_calls") or []
            trace.log(
                "llm_call",
                step=step_no,
                tool_call_count=len(tool_calls),
                prompt_tokens=response.prompt_tokens,
                completion_tokens=response.completion_tokens,
                elapsed_ms=call_ms,
            )

            assistant_msg: dict[str, Any] = {
                "role": "assistant",
                "content": message.get("content") or "",
            }
            if tool_calls:
                assistant_msg["tool_calls"] = tool_calls
            messages.append(assistant_msg)

            if not tool_calls:
                trace.log("finish", status="success", steps=len(steps))
                return AgentResult(
                    answer=assistant_msg["content"],
                    status="success",
                    steps=steps,
                    sqls=sqls,
                    trace_path=str(trace.path),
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

                tool_started = time.perf_counter()
                if name == "run_sql" and isinstance(args.get("sql"), str):
                    sqls.append(args["sql"])
                elapsed_ms = _elapsed_ms(tool_started)
                steps.append(
                    Step(
                        step=step_no,
                        tool=name,
                        args=args,
                        ok=result.ok,
                        summary=result.summary,
                        error=result.error,
                        elapsed_ms=elapsed_ms,
                        prompt_tokens=response.prompt_tokens,
                        completion_tokens=response.completion_tokens,
                    )
                )
                rows = result.content.get("row_count") if isinstance(result.content, dict) else None
                trace.log(
                    "tool_call",
                    step=step_no,
                    tool=name,
                    args=args,
                    ok=result.ok,
                    result_summary=result.summary,
                    error=result.error,
                    rows=rows,
                    elapsed_ms=elapsed_ms,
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

        trace.log("finish", status="max_steps", steps=len(steps))
        return AgentResult(
            answer="已达到最大步数，未能完成分析。",
            status="max_steps",
            steps=steps,
            sqls=sqls,
            trace_path=str(trace.path),
        )
