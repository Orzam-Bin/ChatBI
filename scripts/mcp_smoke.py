"""MCP 端到端冒烟：起一个 stdio 子进程 server，按 MCP 流程调一遍。

用法:
    python scripts/mcp_smoke.py
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


class McpClient:
    def __init__(self) -> None:
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "src.mcp_server"],
            cwd=str(ROOT),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
        self._id = 0

    def request(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self._id += 1
        msg: dict[str, Any] = {"jsonrpc": "2.0", "id": self._id, "method": method}
        if params is not None:
            msg["params"] = params
        self._write(msg)
        line = self.proc.stdout.readline()
        if not line:
            err = self.proc.stderr.read() if self.proc.stderr else ""
            raise RuntimeError(f"server 没有返回，stderr: {err}")
        return json.loads(line)

    def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        msg: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        self._write(msg)

    def _write(self, msg: dict[str, Any]) -> None:
        self.proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()

    def close(self) -> None:
        if self.proc.stdin:
            self.proc.stdin.close()
        self.proc.wait(timeout=5)


def main() -> int:
    client = McpClient()
    try:
        init = client.request(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "chatbi-smoke", "version": "0.1.0"},
            },
        )
        info = init["result"]["serverInfo"]
        print(f"initialize: {info['name']} {info['version']}")
        client.notify("notifications/initialized")

        tools = client.request("tools/list")["result"]["tools"]
        print("tools:", [t["name"] for t in tools])

        rules = client.request(
            "tools/call", {"name": "search_rules", "arguments": {"query": "退款率怎么算"}}
        )["result"]
        payload = json.loads(rules["content"][0]["text"])
        titles = [r["title"] for r in payload["content"]["results"]]
        print("search_rules ->", titles[:3])

        sql = client.request(
            "tools/call",
            {
                "name": "run_sql",
                "arguments": {"sql": "SELECT COUNT(*) AS n FROM orders WHERE order_date >= '2026-10-01'"},
            },
        )["result"]
        payload = json.loads(sql["content"][0]["text"])
        print("run_sql ->", payload["content"]["rows"])

        bad = client.request(
            "tools/call", {"name": "run_sql", "arguments": {"sql": "DELETE FROM orders"}}
        )["result"]
        print("guard blocks DELETE: isError =", bad["isError"])

        resources = client.request("resources/list")["result"]["resources"]
        print("resources:", len(resources), "个（含 schema 与规则块）")
        schema = client.request("resources/read", {"uri": "chatbi://schema"})["result"]
        print("schema 第一行:", schema["contents"][0]["text"].splitlines()[0])

        prompt = client.request(
            "prompts/get",
            {"name": "ask_business_data", "arguments": {"question": "2026年10月退款率是多少？"}},
        )["result"]
        print("prompt 首句:", prompt["messages"][0]["content"]["text"].splitlines()[0])
    finally:
        client.close()
    print("\nMCP smoke OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
