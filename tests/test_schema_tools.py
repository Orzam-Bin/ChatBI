import unittest

from src.tools.schema_tools import describe_table, list_tables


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


if __name__ == "__main__":
    unittest.main()
