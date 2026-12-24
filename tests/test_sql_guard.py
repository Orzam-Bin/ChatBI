import unittest

from src.guards.sql_guard import SqlGuardError, execute_sql, validate_sql


class ValidateSqlTest(unittest.TestCase):
    def test_rejects_empty(self):
        with self.assertRaises(SqlGuardError):
            validate_sql("   ")

    def test_rejects_non_select(self):
        with self.assertRaises(SqlGuardError):
            validate_sql("DELETE FROM orders")

    def test_rejects_multiple_statements(self):
        with self.assertRaises(SqlGuardError):
            validate_sql("SELECT 1; SELECT 2")

    def test_allows_trailing_semicolon(self):
        self.assertEqual(validate_sql("SELECT 1;"), "SELECT 1")

    def test_allows_with(self):
        self.assertTrue(validate_sql("WITH x AS (SELECT 1) SELECT * FROM x"))


class ExecuteSqlTest(unittest.TestCase):
    def test_select_ok(self):
        res = execute_sql("SELECT COUNT(*) AS n FROM regions")
        self.assertTrue(res["ok"])
        self.assertEqual(res["rows"], [[8]])
        self.assertEqual(res["columns"], ["n"])
        self.assertFalse(res["truncated"])

    def test_join_and_case_when_ok(self):
        sql = (
            "SELECT o.order_id, CASE WHEN o.status = 'refunded' THEN 1 ELSE 0 END AS is_refunded "
            "FROM orders o JOIN order_items oi ON o.order_id = oi.order_id LIMIT 1"
        )
        res = execute_sql(sql)
        self.assertTrue(res["ok"])
        self.assertEqual(res["row_count"], 1)

    def test_cte_ok(self):
        sql = "WITH t AS (SELECT region_id FROM regions) SELECT COUNT(*) FROM t"
        res = execute_sql(sql)
        self.assertTrue(res["ok"])
        self.assertEqual(res["rows"], [[8]])

    def test_recursive_cte_ok(self):
        sql = "WITH RECURSIVE cnt(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM cnt WHERE x < 5) SELECT COUNT(*) FROM cnt"
        res = execute_sql(sql)
        self.assertTrue(res["ok"])
        self.assertEqual(res["rows"], [[5]])

    def test_select_from_sqlite_master_denied(self):
        res = execute_sql("SELECT name FROM sqlite_master")
        self.assertFalse(res["ok"])
        self.assertIn("sqlite_master", res["error"])

    def test_with_delete_denied(self):
        res = execute_sql("WITH x AS (SELECT 1) DELETE FROM orders")
        self.assertFalse(res["ok"])

    def test_row_limit_truncates(self):
        res = execute_sql("SELECT order_id FROM orders", max_rows=5)
        self.assertTrue(res["ok"])
        self.assertEqual(res["row_count"], 5)
        self.assertTrue(res["truncated"])

    def test_timeout(self):
        sql = (
            "WITH RECURSIVE cnt(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM cnt WHERE x < 100000000) "
            "SELECT COUNT(*) FROM cnt"
        )
        res = execute_sql(sql, timeout_s=0.05)
        self.assertFalse(res["ok"])
        self.assertIn("超时", res["error"])


if __name__ == "__main__":
    unittest.main()
