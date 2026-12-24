import unittest

from src.tools.registry import TOOL_SCHEMAS, dispatch_tool


class ToolRegistryTest(unittest.TestCase):
    def test_schemas(self):
        names = [item["function"]["name"] for item in TOOL_SCHEMAS]
        self.assertEqual(names, ["list_tables", "describe_table", "search_rules", "run_sql"])

    def test_list_tables(self):
        res = dispatch_tool("list_tables", {})
        self.assertTrue(res.ok)
        self.assertEqual(len(res.content["tables"]), 5)

    def test_describe_table(self):
        res = dispatch_tool("describe_table", {"table": "orders"})
        self.assertTrue(res.ok)
        self.assertEqual(res.content["table"], "orders")

    def test_search_rules(self):
        res = dispatch_tool("search_rules", {"query": "GMV 怎么算"})
        self.assertTrue(res.ok)
        self.assertIn("GMV", res.content["results"][0]["title"])

    def test_run_sql_accepts_json_string(self):
        res = dispatch_tool("run_sql", '{"sql": "SELECT COUNT(*) AS n FROM regions"}')
        self.assertTrue(res.ok)
        self.assertEqual(res.content["rows"], [[8]])

    def test_invalid_json(self):
        res = dispatch_tool("run_sql", "{bad json")
        self.assertFalse(res.ok)
        self.assertEqual(res.error, "invalid_json")

    def test_missing_argument(self):
        res = dispatch_tool("run_sql", {})
        self.assertFalse(res.ok)
        self.assertEqual(res.error, "missing_argument")

    def test_unknown_tool(self):
        res = dispatch_tool("drop_database", {})
        self.assertFalse(res.ok)
        self.assertEqual(res.error, "unknown_tool")


if __name__ == "__main__":
    unittest.main()
