import json
import unittest

from src.mcp_server import (
    DEFAULT_PROTOCOL_VERSION,
    handle_line,
    handle_message,
)


def request(method: str, params: dict | None = None, req_id: int = 1) -> dict:
    msg = {"jsonrpc": "2.0", "id": req_id, "method": method}
    if params is not None:
        msg["params"] = params
    return msg


class McpProtocolTest(unittest.TestCase):
    def test_initialize(self):
        resp = handle_message(
            request(
                "initialize",
                {
                    "protocolVersion": DEFAULT_PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "test", "version": "0"},
                },
            )
        )
        self.assertEqual(resp["id"], 1)
        result = resp["result"]
        self.assertEqual(result["protocolVersion"], DEFAULT_PROTOCOL_VERSION)
        self.assertIn("tools", result["capabilities"])
        self.assertIn("resources", result["capabilities"])
        self.assertIn("prompts", result["capabilities"])
        self.assertEqual(result["serverInfo"]["name"], "chatbi-mcp")

    def test_initialize_unknown_version_falls_back(self):
        resp = handle_message(request("initialize", {"protocolVersion": "1999-01-01"}))
        self.assertEqual(resp["result"]["protocolVersion"], DEFAULT_PROTOCOL_VERSION)

    def test_notifications_get_no_response(self):
        self.assertIsNone(
            handle_line(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        )
        # 没有 id 的普通方法也按通知处理，不返回
        self.assertIsNone(handle_message({"jsonrpc": "2.0", "method": "ping"}))

    def test_ping(self):
        resp = handle_message(request("ping"))
        self.assertEqual(resp["result"], {})

    def test_tools_list(self):
        resp = handle_message(request("tools/list"))
        tools = resp["result"]["tools"]
        self.assertEqual([t["name"] for t in tools], ["search_rules", "run_sql"])
        for tool in tools:
            self.assertEqual(tool["inputSchema"]["type"], "object")
            self.assertTrue(tool["description"])

    def test_tools_call_search_rules(self):
        resp = handle_message(
            request(
                "tools/call",
                {"name": "search_rules", "arguments": {"query": "GMV 怎么算"}},
            )
        )
        result = resp["result"]
        self.assertFalse(result["isError"])
        payload = json.loads(result["content"][0]["text"])
        self.assertTrue(payload["ok"])
        self.assertIn("GMV", payload["content"]["results"][0]["title"])

    def test_tools_call_run_sql(self):
        resp = handle_message(
            request(
                "tools/call",
                {"name": "run_sql", "arguments": {"sql": "SELECT COUNT(*) AS n FROM regions"}},
            )
        )
        result = resp["result"]
        self.assertFalse(result["isError"])
        payload = json.loads(result["content"][0]["text"])
        self.assertEqual(payload["content"]["rows"], [[8]])

    def test_tools_call_run_sql_guard_error(self):
        resp = handle_message(
            request(
                "tools/call",
                {"name": "run_sql", "arguments": {"sql": "DELETE FROM orders"}},
            )
        )
        result = resp["result"]
        self.assertTrue(result["isError"])
        payload = json.loads(result["content"][0]["text"])
        self.assertFalse(payload["ok"])

    def test_unknown_tool_is_protocol_error(self):
        resp = handle_message(
            request("tools/call", {"name": "drop_database", "arguments": {}})
        )
        self.assertEqual(resp["error"]["code"], -32602)

    def test_resources_list(self):
        resp = handle_message(request("resources/list"))
        uris = [r["uri"] for r in resp["result"]["resources"]]
        self.assertIn("chatbi://schema", uris)
        self.assertIn("chatbi://rules/R02", uris)
        self.assertIn("chatbi://rules/R16", uris)
        self.assertEqual(len(uris), 18)  # schema + R00..R16

    def test_resources_read_schema(self):
        resp = handle_message(request("resources/read", {"uri": "chatbi://schema"}))
        text = resp["result"]["contents"][0]["text"]
        self.assertIn("orders(order_id INTEGER PK", text)

    def test_resources_read_rule(self):
        resp = handle_message(request("resources/read", {"uri": "chatbi://rules/R02"}))
        text = resp["result"]["contents"][0]["text"]
        self.assertIn("净销售额", text)

    def test_resources_read_unknown(self):
        resp = handle_message(request("resources/read", {"uri": "chatbi://rules/R99"}))
        self.assertEqual(resp["error"]["code"], -32602)

    def test_prompts_list_and_get(self):
        resp = handle_message(request("prompts/list"))
        names = [p["name"] for p in resp["result"]["prompts"]]
        self.assertEqual(names, ["ask_business_data"])
        resp = handle_message(
            request(
                "prompts/get",
                {
                    "name": "ask_business_data",
                    "arguments": {"question": "2026年10月总净销售额是多少？"},
                },
            )
        )
        text = resp["result"]["messages"][0]["content"]["text"]
        self.assertIn("2026年10月总净销售额是多少？", text)
        self.assertIn("search_rules", text)

    def test_prompts_get_missing_argument(self):
        resp = handle_message(
            request("prompts/get", {"name": "ask_business_data", "arguments": {}})
        )
        self.assertEqual(resp["error"]["code"], -32602)

    def test_unknown_method(self):
        resp = handle_message(request("foo/bar"))
        self.assertEqual(resp["error"]["code"], -32601)

    def test_parse_error(self):
        resp = handle_line("{not json")
        self.assertEqual(resp["error"]["code"], -32700)
        self.assertIsNone(resp["id"])

    def test_invalid_request(self):
        resp = handle_message({"jsonrpc": "2.0"})
        self.assertEqual(resp["error"]["code"], -32600)


if __name__ == "__main__":
    unittest.main()
