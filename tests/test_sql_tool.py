import unittest

from src.tools.sql_tool import run_sql


class SqlToolTest(unittest.TestCase):
    def test_run_sql_ok(self):
        res = run_sql("SELECT COUNT(*) AS n FROM regions")
        self.assertTrue(res.ok)
        self.assertEqual(res.content["rows"], [[8]])
        self.assertIn("1 行", res.summary)

    def test_run_sql_invalid(self):
        res = run_sql("UPDATE orders SET status = 'completed'")
        self.assertFalse(res.ok)
        self.assertIsNotNone(res.error)


if __name__ == "__main__":
    unittest.main()
