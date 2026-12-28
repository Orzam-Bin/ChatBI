import unittest

from src.tools.schema_tools import describe_table, list_tables, schema_summary


class SchemaToolsTest(unittest.TestCase):
    def test_list_tables(self):
        res = list_tables()
        self.assertTrue(res.ok)
        self.assertEqual(
            res.content["tables"],
            ["customers", "order_items", "orders", "products", "regions"],
        )

    def test_describe_orders(self):
        res = describe_table("orders")
        self.assertTrue(res.ok)
        names = [c["name"] for c in res.content["columns"]]
        self.assertEqual(names, ["order_id", "customer_id", "order_date", "status"])

    def test_describe_not_allowed(self):
        res = describe_table("sqlite_master")
        self.assertFalse(res.ok)
        self.assertEqual(res.error, "table_not_allowed")

    def test_schema_summary_compact(self):
        summary = schema_summary()
        lines = summary.splitlines()
        self.assertEqual(len(lines), 5)
        orders = next(line for line in lines if line.startswith("orders("))
        self.assertIn("order_id INTEGER PK", orders)
        self.assertIn("customer_id INTEGER->customers", orders)
        self.assertIn("status TEXT", orders)
        items = next(line for line in lines if line.startswith("order_items("))
        self.assertIn("order_id INTEGER PK->orders", items)
        self.assertIn("product_id INTEGER PK->products", items)
        # 不含 CHECK/UNIQUE 等约束，保持紧凑
        self.assertNotIn("CHECK", summary)


if __name__ == "__main__":
    unittest.main()
