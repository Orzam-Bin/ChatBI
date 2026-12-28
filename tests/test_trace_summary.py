import json
import tempfile
import unittest
from pathlib import Path

from src.trace_summary import load_runs, percentile, summarize


def _write_run(directory: Path, name: str, records: list[dict]) -> None:
    lines = "\n".join(json.dumps(r, ensure_ascii=False) for r in records)
    (directory / name).write_text(lines + "\n", encoding="utf-8")


class PercentileTest(unittest.TestCase):
    def test_nearest_rank(self):
        self.assertEqual(percentile([1, 2, 3, 4], 50), 2)
        self.assertEqual(percentile([1, 2, 3, 4], 95), 4)
        self.assertEqual(percentile([5], 95), 5)
        self.assertEqual(percentile([], 50), 0.0)


class SummarizeTest(unittest.TestCase):
    def _runs(self):
        run1 = [
            {"event": "start"},
            {"event": "llm_call", "elapsed_ms": 100, "prompt_tokens": 100, "completion_tokens": 10,
             "prompt_cache_hit_tokens": 60, "prompt_cache_miss_tokens": 40},
            {"event": "tool_call", "tool": "search_rules", "ok": True, "elapsed_ms": 5},
            {"event": "tool_call", "tool": "run_sql", "ok": False, "elapsed_ms": 3},
            {"event": "repair", "round": 1},
            {"event": "finish", "status": "success", "steps": 2},
        ]
        run2 = [
            {"event": "start"},
            {"event": "finish", "status": "refused", "steps": 0},
        ]
        return [run1, run2]

    def test_metrics(self):
        summary = summarize(self._runs())
        self.assertEqual(summary["runs"], 2)
        self.assertEqual(summary["runs_with_llm"], 1)
        self.assertEqual(summary["statuses"], {"success": 1, "refused": 1})
        self.assertEqual(summary["steps"]["avg"], 2.0)
        self.assertEqual(summary["steps"]["max"], 2.0)
        self.assertEqual(summary["llm_latency_ms"]["calls"], 1)
        self.assertEqual(summary["tool_latency_ms"]["calls"], 2)
        tools = summary["tools"]
        self.assertEqual(tools["calls"], 2)
        self.assertEqual(tools["failure_rate"], 0.5)
        self.assertEqual(tools["failures_by_tool"], {"run_sql": 1})
        tokens = summary["tokens"]
        self.assertEqual(tokens["total"], 110)
        self.assertEqual(tokens["avg_per_run"], 110.0)
        self.assertEqual(summary["cache"]["hit_tokens"], 60)
        self.assertEqual(summary["cache"]["hit_rate"], 0.6)
        self.assertEqual(summary["repair_rounds"], 1)
        self.assertEqual(summary["no_progress_events"], 0)

    def test_load_runs_last_and_bad_lines(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            _write_run(directory, "a.jsonl", [{"event": "finish", "status": "success", "steps": 1}])
            _write_run(directory, "b.jsonl", [{"event": "finish", "status": "success", "steps": 2}])
            with (directory / "c.jsonl").open("w", encoding="utf-8") as fh:
                fh.write('{"event": "start"}\n{not json\n')
            for i, name in enumerate(["a.jsonl", "b.jsonl", "c.jsonl"]):
                os.utime(directory / name, (1000 + i, 1000 + i))
            runs = load_runs(tmp, last=2)
            self.assertEqual(len(runs), 2)
            self.assertEqual(len(runs[1]), 1)


if __name__ == "__main__":
    unittest.main()
