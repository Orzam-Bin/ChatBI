import io
import json
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

from src.llm import DeepSeekLLM, FakeLLM, LLMError, LLMResponse, load_env_file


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


class _FakeResp:
    def __init__(self, body: bytes):
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _ok_body() -> bytes:
    payload = {
        "choices": [{"message": {"role": "assistant", "content": "hi"}}],
        "usage": {
            "prompt_tokens": 100,
            "completion_tokens": 20,
            "prompt_cache_hit_tokens": 60,
            "prompt_cache_miss_tokens": 40,
        },
    }
    return json.dumps(payload).encode("utf-8")


def _http_error(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        "https://api.deepseek.com/chat/completions", code, "err", hdrs=None, fp=io.BytesIO(b"err")
    )


class ModelEnvTest(unittest.TestCase):
    def test_env_model_override(self):
        with patch.dict(os.environ, {"CHATBI_MODEL": "deepseek-flash"}):
            llm = DeepSeekLLM(api_key="k")
            self.assertEqual(llm.model, "deepseek-flash")

    def test_explicit_model_wins(self):
        with patch.dict(os.environ, {"CHATBI_MODEL": "deepseek-flash"}):
            llm = DeepSeekLLM(api_key="k", model="deepseek-v4-pro")
            self.assertEqual(llm.model, "deepseek-v4-pro")

    def test_default_model_chat(self):
        env = {k: v for k, v in os.environ.items() if k != "CHATBI_MODEL"}
        with patch.dict(os.environ, env, clear=True):
            llm = DeepSeekLLM(api_key="k")
            self.assertEqual(llm.model, "deepseek-chat")


class DeepSeekRetryTest(unittest.TestCase):
    def _llm(self, delays: list[float], **kwargs) -> DeepSeekLLM:
        return DeepSeekLLM(api_key="test-key", sleep=delays.append, **kwargs)

    def test_cache_tokens_parsed(self):
        with patch("src.llm.urllib.request.urlopen", return_value=_FakeResp(_ok_body())) as mocked:
            resp = self._llm([]).chat([{"role": "user", "content": "hi"}])
        self.assertEqual(mocked.call_count, 1)
        self.assertEqual(resp.prompt_tokens, 100)
        self.assertEqual(resp.completion_tokens, 20)
        self.assertEqual(resp.prompt_cache_hit_tokens, 60)
        self.assertEqual(resp.prompt_cache_miss_tokens, 40)

    def test_retries_transient_then_succeeds(self):
        delays: list[float] = []
        side_effect = [_http_error(503), _http_error(429), _FakeResp(_ok_body())]
        with patch("src.llm.urllib.request.urlopen", side_effect=side_effect) as mocked:
            resp = self._llm(delays).chat([{"role": "user", "content": "hi"}])
        self.assertEqual(resp.message["content"], "hi")
        self.assertEqual(mocked.call_count, 3)
        self.assertEqual(len(delays), 2)
        self.assertTrue(all(d > 0 for d in delays))

    def test_network_error_is_retried(self):
        delays: list[float] = []
        side_effect = [urllib.error.URLError("boom"), _FakeResp(_ok_body())]
        with patch("src.llm.urllib.request.urlopen", side_effect=side_effect) as mocked:
            resp = self._llm(delays).chat([{"role": "user", "content": "hi"}])
        self.assertEqual(resp.message["content"], "hi")
        self.assertEqual(mocked.call_count, 2)
        self.assertEqual(len(delays), 1)

    def test_400_is_not_retried(self):
        delays: list[float] = []
        with patch("src.llm.urllib.request.urlopen", side_effect=[_http_error(400)]) as mocked:
            with self.assertRaises(LLMError) as ctx:
                self._llm(delays).chat([{"role": "user", "content": "hi"}])
        self.assertEqual(mocked.call_count, 1)
        self.assertEqual(delays, [])
        self.assertIn("400", str(ctx.exception))

    def test_retries_exhausted_raises(self):
        delays: list[float] = []
        side_effect = [_http_error(502), _http_error(502)]
        with patch("src.llm.urllib.request.urlopen", side_effect=side_effect) as mocked:
            with self.assertRaises(LLMError):
                self._llm(delays, max_attempts=2).chat([{"role": "user", "content": "hi"}])
        self.assertEqual(mocked.call_count, 2)
        self.assertEqual(len(delays), 1)

    def test_backoff_grows(self):
        llm = self._llm([])
        first = llm._backoff_delay(1)
        second = llm._backoff_delay(2)
        third = llm._backoff_delay(3)
        self.assertGreaterEqual(first, 0.5)
        self.assertGreater(second, first)
        self.assertGreater(third, second)


if __name__ == "__main__":
    unittest.main()
