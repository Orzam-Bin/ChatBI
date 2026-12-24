import tempfile
import unittest
from pathlib import Path

from src.agent.state import Step
from src.tools.export_tool import export_result, find_last_sql_result


class ExportToolTest(unittest.TestCase):
    def test_export_writes_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out.csv"
            res = export_result(["name", "n"], [["华东", 1], ["华南", 2]], path, lambda _: True)
            self.assertTrue(res.ok)
            self.assertTrue(path.exists())
            text = path.read_text(encoding="utf-8-sig")
            self.assertIn("name,n", text)
            self.assertIn("华东,1", text)
            self.assertIn("华南,2", text)

    def test_export_cancelled(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out.csv"
            res = export_result(["name"], [["华东"]], path, lambda _: False)
            self.assertFalse(res.ok)
            self.assertEqual(res.error, "user_cancelled")
            self.assertFalse(path.exists())

    def test_no_result(self):
        res = export_result([], [], "out.csv", lambda _: True)
        self.assertFalse(res.ok)
        self.assertEqual(res.error, "no_result")

    def test_find_last_sql_result(self):
        content = {"columns": ["n"], "rows": [[8]], "row_count": 1}
        steps = [
            Step(step=1, tool="run_sql", args={}, ok=True, summary="", content=content),
            Step(step=2, tool="run_sql", args={}, ok=False, summary="", content={}),
        ]
        self.assertIs(find_last_sql_result(steps), content)
        self.assertIsNone(find_last_sql_result([steps[1]]))


if __name__ == "__main__":
    unittest.main()
