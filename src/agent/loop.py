from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from ..config import HISTORY_MAX_ANSWER_CHARS, HISTORY_MAX_TURNS, MEMORY_TOP_K, RULES_TOP_K, TRACE_DIR
from ..guards.intent_guard import check_request
from ..guards.verifier import VerifyResult, verify_answer
from ..llm import LLM
from ..memory import MemoryStore, format_memory_block
from ..tools.base import ToolResult
from ..tools.registry import TOOL_SCHEMAS, dispatch_tool
from ..tools.rules_tool import search_rules_reranked
from ..tools.schema_tools import schema_summary
from ..trace import TraceLogger

from .prompt import build_system_prompt
from .state import AgentResult, Step, Turn


HISTORY_SUMMARY_PROMPT = """请把下面较早的多轮对话压缩成不超过 150 字的要点摘要，供后续追问参考。
必须保留：用户问过的实体（区域/品类/客户/商品名等）、时间范围、指标口径、得到的结论和关键数字。
不要编造，不要回答新问题。只输出摘要文本。

较早的对话：
{transcript}"""


def _elapsed_ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 2)


def _last_success_sql(steps: list[Step]) -> str:
    for step in reversed(steps):
        if step.tool == "run_sql" and step.ok:
            args = step.args if isinstance(step.args, dict) else {}
            sql = args.get("sql")
            if isinstance(sql, str) and sql.strip():
                return sql.strip()
    return ""


class Agent:
    def __init__(
        self,
        llm: LLM,
        max_steps: int = 8,
        max_repair_rounds: int = 3,
        trace_dir: Path | str | None = None,
        max_history_turns: int = HISTORY_MAX_TURNS,
        max_history_answer_chars: int = HISTORY_MAX_ANSWER_CHARS,
        include_schema: bool = True,
        verify_enabled: bool = True,
        rules_enabled: bool = True,
        rule_rerank: bool = False,
        use_memory: bool = False,
        memory_path: Path | str | None = None,
        memory_top_k: int = MEMORY_TOP_K,
        memory_write: bool = True,
        extra_context: str | None = None,
        system_prompt_override: str | None = None,
        compact_history: bool = False,
    ):
        self.llm = llm
        self.max_steps = max_steps
        self.max_repair_rounds = max_repair_rounds
        self.trace_dir = trace_dir if trace_dir is not None else TRACE_DIR
        self.max_history_turns = max_history_turns
        self.max_history_answer_chars = max_history_answer_chars
        self.include_schema = include_schema
        self.verify_enabled = verify_enabled
        self.rules_enabled = rules_enabled
        self.rule_rerank = rule_rerank
        self.use_memory = use_memory
        self.memory = MemoryStore(memory_path) if use_memory else None
        self.memory_top_k = memory_top_k
        self.memory_write = memory_write
        self.extra_context = extra_context
        self.compact_history = compact_history
        schema_text = schema_summary() if include_schema else None
        self.system_prompt = build_system_prompt(schema_text, include_rules=rules_enabled)
        if system_prompt_override:
            self.system_prompt = system_prompt_override
        schemas = list(TOOL_SCHEMAS)
        if include_schema:
            schemas = [
                t for t in schemas if t["function"]["name"] not in {"list_tables", "describe_table"}
            ]
        if not rules_enabled:
            schemas = [t for t in schemas if t["function"]["name"] != "search_rules"]
        self.tool_schemas = schemas

    def _summarize_history(self, turns: list[Turn]) -> tuple[str, int, int]:
        """把较早的轮次压成要点摘要；失败时退回空串（等同只用滑动窗口）。"""
        lines = []
        for i, turn in enumerate(turns, start=1):
            q = " ".join(turn.question.split())[:200]
            a = " ".join((turn.answer or "").split())[:300]
            lines.append(f"{i}. 问：{q}\n   答：{a}")
        prompt = HISTORY_SUMMARY_PROMPT.format(transcript="\n".join(lines))
        try:
            response = self.llm.chat([{"role": "user", "content": prompt}], None)
        except Exception:  # noqa: BLE001 - 摘要失败不影响主流程
            return "", 0, 0
        message = getattr(response, "message", None)
        text = str(message.get("content") or "").strip() if isinstance(message, dict) else ""
        pt = int(getattr(response, "prompt_tokens", 0) or 0)
        ct = int(getattr(response, "completion_tokens", 0) or 0)
        return text[:800], pt, ct

    def _history_messages(self, history: list[Turn]) -> list[dict[str, Any]]:
        """把最近几轮问答压成 user/assistant 消息放进上下文头部。

        只保留最近 max_history_turns 轮；回答超过长度就截断；回答里没带 SQL 时补上一轮最后一条。
        """
        if self.max_history_turns <= 0:
            return []
        messages: list[dict[str, Any]] = []
        for turn in history[-self.max_history_turns :]:
            messages.append({"role": "user", "content": turn.question})
            content = (turn.answer or "").strip()
            if len(content) > self.max_history_answer_chars:
                content = content[: self.max_history_answer_chars] + "…（已截断）"
            if turn.sqls:
                lowered = content.lower()
                if "select" not in lowered and "with" not in lowered:
                    last_sql = " ".join(turn.sqls[-1].split())
                    content = f"{content}\n上一轮 SQL：{last_sql}".strip()
            messages.append({"role": "assistant", "content": content or "（上一轮无回答）"})
        return messages

    def run(self, question: str, history: list[Turn] | None = None) -> AgentResult:
        trace = TraceLogger(self.trace_dir)
        trace.log("start", question=question, history_turns=len(history or []))

        decision = check_request(question)
        if not decision.allowed:
            trace.log("refused", reason=decision.reason, message=decision.message)
            trace.log("finish", status="refused", steps=0)
            return AgentResult(
                answer=decision.message or "",
                status="refused",
                steps=[],
                sqls=[],
                trace_path=str(trace.path),
            )

        history_summary = ""
        if self.compact_history and history and len(history) > self.max_history_turns:
            older = history[: -self.max_history_turns] if self.max_history_turns > 0 else history
            history_summary, sum_pt, sum_ct = self._summarize_history(older)
            trace.log(
                "compaction",
                older_turns=len(older),
                summary_chars=len(history_summary),
                prompt_tokens=sum_pt,
                completion_tokens=sum_ct,
            )
        memory_examples = (
            self.memory.retrieve(question, top_k=self.memory_top_k) if self.memory is not None else []
        )
        if self.memory is not None:
            trace.log(
                "memory",
                hits=[
                    {"question": item["question"], "score": item["score"]}
                    for item in memory_examples
                ],
            )
        system_content = self.system_prompt
        if self.extra_context and self.extra_context.strip():
            system_content = (
                system_content.rstrip()
                + "\n\n【补充信息（问题附带的外部知识，回答可参考）】\n"
                + self.extra_context.strip()
            )
        if history_summary:
            system_content = (
                system_content.rstrip()
                + "\n\n【较早对话的摘要（更早的轮次已压缩）】\n"
                + history_summary
            )
        memory_block = format_memory_block(memory_examples)
        if memory_block:
            system_content = system_content.rstrip() + "\n\n" + memory_block
        messages: list[dict[str, Any]] = [{"role": "system", "content": system_content}]
        messages.extend(self._history_messages(history or []))
        messages.append({"role": "user", "content": question})
        steps: list[Step] = []
        sqls: list[str] = []
        repair_rounds = 0
        call_counts: dict[tuple[str, str], int] = {}
        error_counts: dict[str, int] = {}
        best_answer = ""
        best_sqls: list[str] = []

        for step_no in range(1, self.max_steps + 1):
            call_started = time.perf_counter()
            try:
                response = self.llm.chat(messages, self.tool_schemas)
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
                prompt_cache_hit_tokens=getattr(response, "prompt_cache_hit_tokens", 0),
                prompt_cache_miss_tokens=getattr(response, "prompt_cache_miss_tokens", 0),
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
                answer = assistant_msg["content"]
                verdict = verify_answer(question, answer, steps) if self.verify_enabled else VerifyResult(True)
                trace.log(
                    "verify",
                    step=step_no,
                    ok=verdict.ok,
                    feedback=verdict.feedback,
                    answer=answer[:4000],
                )
                has_success_sql = any(s.tool == "run_sql" and s.ok for s in steps)
                if answer.strip() and has_success_sql:
                    best_answer = answer
                    best_sqls = list(sqls)
                if verdict.ok:
                    if self.memory is not None and self.memory_write:
                        last_sql = _last_success_sql(steps)
                        if last_sql:
                            self.memory.add(question, last_sql)
                    trace.log("finish", status="success", steps=len(steps), repair_rounds=repair_rounds)
                    return AgentResult(
                        answer=answer,
                        status="success",
                        steps=steps,
                        sqls=sqls,
                        trace_path=str(trace.path),
                    )
                if repair_rounds >= self.max_repair_rounds:
                    trace.log("finish", status="max_repair", steps=len(steps), repair_rounds=repair_rounds)
                    return AgentResult(
                        answer=best_answer or answer,
                        status="max_repair",
                        steps=steps,
                        sqls=best_sqls or sqls,
                        trace_path=str(trace.path),
                    )
                repair_rounds += 1
                trace.log("repair", step=step_no, round=repair_rounds, feedback=verdict.feedback)
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            f"上一次回答没有通过校验：{verdict.feedback}\n"
                            "请根据工具结果修正回答，必要时重新调用工具。"
                        ),
                    }
                )
                continue

            for call in tool_calls:
                function = call.get("function") or {}
                name = function.get("name", "")
                raw_args = function.get("arguments", "{}")
                parse_error = False
                try:
                    args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                    if not isinstance(args, dict):
                        raise TypeError("arguments must be an object")
                except (json.JSONDecodeError, TypeError):
                    args = {}
                    parse_error = True

                if not parse_error:
                    if name == "run_sql" and isinstance(args.get("sql"), str):
                        signature = (name, " ".join(args["sql"].split()).lower())
                    else:
                        signature = (name, json.dumps(args, sort_keys=True, ensure_ascii=False))
                    count = call_counts.get(signature, 0) + 1
                    call_counts[signature] = count
                    if name == "run_sql" and count == 2:
                        trace.log("duplicate_sql", step=step_no, tool=name, args=args)
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": call.get("id", ""),
                                "content": json.dumps(
                                    {
                                        "ok": False,
                                        "content": {},
                                        "error": "duplicate_sql",
                                        "hint": (
                                            "这条 SQL 本轮已经执行过，结果与上次相同，见上文工具结果。"
                                            "不要重复执行；请直接基于已有结果回答，或修改 SQL 获取新数据。"
                                        ),
                                    },
                                    ensure_ascii=False,
                                ),
                            }
                        )
                        continue
                    if name == "run_sql" and count > 2:
                        trace.log("no_progress", step=step_no, tool=name, args=args, reason="duplicate_sql")
                        trace.log("finish", status="no_progress", steps=len(steps), repair_rounds=repair_rounds)
                        return AgentResult(
                            answer=best_answer or "检测到重复 SQL，已停止。",
                            status="no_progress",
                            steps=steps,
                            sqls=best_sqls or sqls,
                            trace_path=str(trace.path),
                        )

                tool_started = time.perf_counter()
                if parse_error:
                    result = ToolResult(False, {}, "工具参数不是合法 JSON", error="invalid_json")
                elif name == "search_rules" and self.rule_rerank:
                    query = args.get("query")
                    if not isinstance(query, str) or not query.strip():
                        result = ToolResult(False, {}, "缺少参数 query", error="missing_argument")
                    else:
                        top_k = args.get("top_k", RULES_TOP_K)
                        if not isinstance(top_k, int) or top_k <= 0:
                            top_k = RULES_TOP_K
                        result = search_rules_reranked(query, self.llm, top_k=top_k)
                else:
                    result = dispatch_tool(name, args)
                if name == "run_sql" and isinstance(args.get("sql"), str):
                    sqls.append(args["sql"])
                elapsed_ms = _elapsed_ms(tool_started)
                content = result.content if isinstance(result.content, dict) else {}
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
                        content=content,
                    )
                )
                rows = content.get("row_count")
                meta = getattr(result, "meta", None) or {}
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
                    extra_prompt_tokens=int(meta.get("llm_prompt_tokens", 0)),
                    extra_completion_tokens=int(meta.get("llm_completion_tokens", 0)),
                )

                err_count = 0
                if result.error:
                    err_count = error_counts.get(result.error, 0) + 1
                    error_counts[result.error] = err_count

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

                if result.error and err_count >= 2:
                    trace.log(
                        "no_progress",
                        step=step_no,
                        tool=name,
                        args=args,
                        reason="repeated_error",
                        error=result.error,
                    )
                    trace.log("finish", status="no_progress", steps=len(steps), repair_rounds=repair_rounds)
                    return AgentResult(
                        answer=best_answer or "同一错误重复出现，已停止。",
                        status="no_progress",
                        steps=steps,
                        sqls=best_sqls or sqls,
                        trace_path=str(trace.path),
                    )

        trace.log("finish", status="max_steps", steps=len(steps), repair_rounds=repair_rounds)
        return AgentResult(
            answer=best_answer or "已达到最大步数，未能完成分析。",
            status="max_steps",
            steps=steps,
            sqls=best_sqls or sqls,
            trace_path=str(trace.path),
        )
