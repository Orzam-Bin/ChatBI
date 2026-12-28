import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CODE = "import src.config as c; print(c.ALLOWED_TABLES); print(c.DB_PATH)"


class ConfigEnvTest(unittest.TestCase):
    def _run(self, env: dict) -> str:
        return subprocess.check_output(
            [sys.executable, "-c", CODE], cwd=str(ROOT), env=env, text=True
        )

    def test_default_tables(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("CHATBI_")}
        out = self._run(env)
        self.assertIn("regions", out)
        self.assertIn("chatbi.db", out)

    def test_env_override(self):
        env = {
            **os.environ,
            "CHATBI_DB_PATH": "X:/tmp/other.sqlite",
            "CHATBI_ALLOWED_TABLES": "orders, items",
        }
        out = self._run(env)
        self.assertIn("('orders', 'items')", out)
        self.assertIn("other.sqlite", out)


if __name__ == "__main__":
    unittest.main()
