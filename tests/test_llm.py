import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.llm import FakeLLM, LLMResponse, load_env_file


class LoadEnvTest(unittest.TestCase):
    def test_load_env_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            env_path.write_text('DEEPSEEK_API_KEY="abc123"\n# comment\n', encoding="utf-8")
            with patch.dict(os.environ, {}, clear=True):
                load_env_file(env_path)
                self.assertEqual(os.environ["DEEPSEEK_API_KEY"], "abc123")


class FakeLLMTest(unittest.TestCase):
    def test_returns_responses_in_order(self):
        llm = FakeLLM([LLMResponse(message={"role": "assistant", "content": "a"}),
                       {"message": {"role": "assistant", "content": "b"}}])
        first = llm.chat([{"role": "user", "content": "hi"}], [])
        second = llm.chat([{"role": "user", "content": "hi"}], [])
        self.assertEqual(first.message["content"], "a")
        self.assertEqual(second.message["content"], "b")
        self.assertEqual(len(llm.calls), 2)


if __name__ == "__main__":
    unittest.main()
