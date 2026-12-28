import sqlite3
import tempfile
import unittest
from pathlib import Path

from eval.run_bird_eval import _allowed_names, _run_sql_raw, strict_match


class StrictMatchTest(unittest.TestCase):
    def test_order_insensitive(self):
        gold = [["a", 1], ["b", 2]]
        pred = [["b", 2.0], ["a", 1.0]]
        self.assertTrue(strict_match(gold, pred))

    def test_float_rounding_and_strip(self):
        self.assertTrue(strict_match([[" a ", 1.234]], [["a", 1.23]]))

    def test_row_count_must_match(self):
        self.assertFalse(strict_match([["a", 1]], [["a", 1], ["b", 2]]))

    def test_column_count_must_match(self):
        self.assertFalse(strict_match([["a", 1]], [["a", 1, 9]]))

    def test_none_values(self):
        self.assertTrue(strict_match([[None, 1]], [[None, 1.0]]))
        self.assertFalse(strict_match([[None, 1]], [[0, 1]]))
        self.assertFalse(strict_match(None, []))
        self.assertFalse(strict_match([], None))

    def test_empty_results(self):
        self.assertTrue(strict_match([], []))


class SqliteHelpersTest(unittest.TestCase):
    def test_allowed_names_and_run_sql(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "t.sqlite"
            conn = sqlite3.connect(db)
            conn.execute("CREATE TABLE items (id INTEGER, name TEXT)")
            conn.execute("INSERT INTO items VALUES (1, 'a'), (2, 'b')")
            conn.execute("CREATE VIEW item_names AS SELECT name FROM items")
            conn.commit()
            conn.close()
            self.assertEqual(_allowed_names(db), ["item_names", "items"])
            self.assertEqual(_run_sql_raw(db, "SELECT COUNT(*) FROM items"), [[2]])
            self.assertIsNone(_run_sql_raw(db, "SELECT bad_column FROM items"))


if __name__ == "__main__":
    unittest.main()
