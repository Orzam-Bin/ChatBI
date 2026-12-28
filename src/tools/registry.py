"""工具 JSON Schema 与分发。"""
from __future__ import annotations

import json
from typing import Any

from ..config import RULES_TOP_K
from .base import ToolResult
from .rules_tool import search_rules
from .schema_tools import describe_table, list_tables
from .sql_tool import run_sql

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_tables",
            "description": "列出数据库中允许查询的所有业务表。",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "describe_table",
            "description": "查看指定表的列名、类型和主键。",
            "parameters": {
                "type": "object",
                "properties": {
                    "table": {"type": "string", "description": "表名，必须是白名单表"}
                },
                "required": ["table"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_rules",
            "description": "检索业务口径与规则，例如销售额、GMV、退款率、客单价、活跃客户的定义。",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "要查的口径或业务规则"},
                    "top_k": {
                        "type": "integer",
                        "description": f"返回几条规则，默认 {RULES_TOP_K}",
                        "default": RULES_TOP_K,
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_sql",
            "description": "执行一条只读 SELECT 查询并返回结果。只能查询白名单表，不能修改数据。",
            "parameters": {
                "type": "object",
                "properties": {
                    "sql": {"type": "string", "description": "单条 SELECT 查询语句"}
                },
                "required": ["sql"],
            },
        },
    },
]


# 把表结构放进 system prompt 时使用：去掉 list_tables / describe_table 两个工具
TOOL_SCHEMAS_WITHOUT_SCHEMA = [
    item
    for item in TOOL_SCHEMAS
    if item["function"]["name"] not in {"list_tables", "describe_table"}
]


def dispatch_tool(name: str, arguments: dict[str, Any] | str | None = None) -> ToolResult:
    if isinstance(arguments, str):
        try:
            args = json.loads(arguments or "{}")
        except json.JSONDecodeError:
            return ToolResult(False, {}, "工具参数不是合法 JSON", error="invalid_json")
    elif arguments is None:
        args = {}
    else:
        args = arguments
    if not isinstance(args, dict):
        return ToolResult(False, {}, "工具参数必须是对象", error="invalid_arguments")

    if name == "list_tables":
        return list_tables()
    if name == "describe_table":
        table = args.get("table")
        if not isinstance(table, str) or not table.strip():
            return ToolResult(False, {}, "缺少参数 table", error="missing_argument")
        return describe_table(table.strip())
    if name == "search_rules":
        query = args.get("query")
        if not isinstance(query, str) or not query.strip():
            return ToolResult(False, {}, "缺少参数 query", error="missing_argument")
        top_k = args.get("top_k", RULES_TOP_K)
        if not isinstance(top_k, int) or top_k <= 0:
            top_k = RULES_TOP_K
        return search_rules(query, top_k=top_k)
    if name == "run_sql":
        sql = args.get("sql")
        if not isinstance(sql, str) or not sql.strip():
            return ToolResult(False, {}, "缺少参数 sql", error="missing_argument")
        return run_sql(sql)
    return ToolResult(False, {}, f"未知工具 {name}", error="unknown_tool")
