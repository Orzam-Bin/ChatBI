"""ChatBI MCP server（stdio + JSON-RPC 2.0，只依赖标准库）。

用法:
    python -m src.mcp_server

暴露内容:
- tools: search_rules, run_sql
- resources: chatbi://schema, chatbi://rules/{id}（rules.md 的 17 个规则块）
- prompts: ask_business_data（问数模板）

协议: MCP over stdio，一行一条 JSON-RPC 消息，UTF-8；
stdout 只写协议消息，日志写 stderr。
"""
from __future__ import annotations

import json
import sys
from typing import Any, TextIO

from .retrieval.bm25 import load_rules
from .tools.registry import TOOL_SCHEMAS, dispatch_tool
from .tools.schema_tools import schema_summary

SERVER_NAME = "chatbi-mcp"
SERVER_VERSION = "0.1.0"
DEFAULT_PROTOCOL_VERSION = "2024-11-05"
SUPPORTED_PROTOCOL_VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18")

MCP_TOOL_NAMES = ("search_rules", "run_sql")
TOOL_DEFS = {item["function"]["name"]: item["function"] for item in TOOL_SCHEMAS}

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602


class McpError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def list_tools() -> list[dict[str, Any]]:
    tools = []
    for name in MCP_TOOL_NAMES:
        fn = TOOL_DEFS[name]
        tools.append(
            {"name": name, "description": fn["description"], "inputSchema": fn["parameters"]}
        )
    return tools


def list_resources() -> list[dict[str, Any]]:
    resources = [
        {
            "uri": "chatbi://schema",
            "name": "数据库表结构",
            "description": "紧凑 schema 摘要：一行一张表，列名+类型，PK=主键，→=外键目标",
            "mimeType": "text/plain",
        }
    ]
    for chunk in load_rules():
        resources.append(
            {
                "uri": f"chatbi://rules/{chunk.id}",
                "name": chunk.title,
                "description": f"业务口径规则 {chunk.id}",
                "mimeType": "text/markdown",
            }
        )
    return resources


def read_resource(uri: str) -> dict[str, Any]:
    if uri == "chatbi://schema":
        return {"contents": [{"uri": uri, "mimeType": "text/plain", "text": schema_summary()}]}
    prefix = "chatbi://rules/"
    if uri.startswith(prefix):
        rule_id = uri[len(prefix) :]
        for chunk in load_rules():
            if chunk.id == rule_id:
                text = f"# {chunk.title}\n\n{chunk.text}\n"
                return {"contents": [{"uri": uri, "mimeType": "text/markdown", "text": text}]}
    raise McpError(INVALID_PARAMS, f"未知 resource: {uri}")


ASK_PROMPT_DESCRIPTION = "中文业务问数：先查业务口径，再用只读 SQL 查数，最后基于结果回答"
ASK_PROMPT_TEMPLATE = (
    "你是业务数据分析助手。回答下面的问题前，先用 search_rules 查业务口径，"
    "再用 run_sql 执行只读 SELECT 查询；回答必须基于查询结果，并说明使用的 SQL 和关键数字。\n\n"
    "用户问题：{question}"
)


def list_prompts() -> list[dict[str, Any]]:
    return [
        {
            "name": "ask_business_data",
            "description": ASK_PROMPT_DESCRIPTION,
            "arguments": [
                {"name": "question", "description": "用户的中文业务问题", "required": True}
            ],
        }
    ]


def get_prompt(name: str, arguments: dict[str, Any] | None) -> dict[str, Any]:
    if name != "ask_business_data":
        raise McpError(INVALID_PARAMS, f"未知 prompt: {name}")
    question = str((arguments or {}).get("question") or "").strip()
    if not question:
        raise McpError(INVALID_PARAMS, "缺少参数 question")
    return {
        "description": ASK_PROMPT_DESCRIPTION,
        "messages": [
            {"role": "user", "content": {"type": "text", "text": ASK_PROMPT_TEMPLATE.format(question=question)}}
        ],
    }


def call_tool(name: str, arguments: dict[str, Any] | None) -> dict[str, Any]:
    if name not in MCP_TOOL_NAMES:
        raise McpError(INVALID_PARAMS, f"未知工具: {name}")
    args = arguments if isinstance(arguments, dict) else {}
    result = dispatch_tool(name, args)
    payload = {"ok": result.ok, "content": result.content, "error": result.error}
    return {
        "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
        "isError": not result.ok,
    }


def _initialize(params: dict[str, Any]) -> dict[str, Any]:
    requested = params.get("protocolVersion")
    version = requested if requested in SUPPORTED_PROTOCOL_VERSIONS else DEFAULT_PROTOCOL_VERSION
    return {
        "protocolVersion": version,
        "capabilities": {
            "tools": {"listChanged": False},
            "resources": {"subscribe": False, "listChanged": False},
            "prompts": {"listChanged": False},
        },
        "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
    }


def _dispatch(method: str, params: dict[str, Any]) -> dict[str, Any]:
    if method == "initialize":
        return _initialize(params)
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": list_tools()}
    if method == "tools/call":
        return call_tool(params.get("name", ""), params.get("arguments"))
    if method == "resources/list":
        return {"resources": list_resources()}
    if method == "resources/read":
        uri = params.get("uri")
        if not isinstance(uri, str) or not uri:
            raise McpError(INVALID_PARAMS, "缺少参数 uri")
        return read_resource(uri)
    if method == "prompts/list":
        return {"prompts": list_prompts()}
    if method == "prompts/get":
        return get_prompt(params.get("name", ""), params.get("arguments"))
    raise McpError(METHOD_NOT_FOUND, f"未知方法: {method}")


def _error(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def handle_message(message: Any) -> dict[str, Any] | None:
    """处理一条 JSON-RPC 消息；通知（没有 id）返回 None。"""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
        req_id = message.get("id") if isinstance(message, dict) else None
        return _error(req_id, INVALID_REQUEST, "Invalid Request")
    method = message["method"]
    req_id = message.get("id")
    is_notification = "id" not in message
    params = message.get("params")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        return None if is_notification else _error(req_id, INVALID_PARAMS, "params 必须是对象")
    if method.startswith("notifications/"):
        return None
    try:
        result = _dispatch(method, params)
    except McpError as exc:
        return None if is_notification else _error(req_id, exc.code, exc.message)
    except Exception as exc:  # noqa: BLE001 - 协议层兜底，不让单条消息打断服务
        return None if is_notification else _error(req_id, -32603, f"内部错误: {exc}")
    if is_notification:
        return None
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def handle_line(line: str) -> dict[str, Any] | None:
    line = line.strip()
    if not line:
        return None
    try:
        message = json.loads(line)
    except json.JSONDecodeError:
        return _error(None, PARSE_ERROR, "Parse error")
    return handle_message(message)


def serve(stdin: TextIO, stdout: TextIO) -> None:
    for line in stdin:
        response = handle_line(line)
        if response is not None:
            stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            stdout.flush()


def main() -> None:
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8")
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    serve(sys.stdin, sys.stdout)


if __name__ == "__main__":
    main()
