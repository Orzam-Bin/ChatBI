"""LLM 客户端：DeepSeek（OpenAI 兼容接口）与测试用 FakeLLM。"""
from __future__ import annotations

import copy
import json
import os
import random
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Protocol

from .config import ROOT

RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504}


class LLMError(RuntimeError):
    pass


class _ApiError(Exception):
    """内部用：包一层 LLMError，并标记是否可重试。"""

    def __init__(self, error: LLMError, retryable: bool):
        super().__init__(str(error))
        self.error = error
        self.retryable = retryable


def load_env_file(path: Path | str = ROOT / ".env") -> None:
    """读取简单的 KEY=VALUE .env 文件，不覆盖已存在的环境变量。"""
    p = Path(path)
    if not p.exists():
        return
    for raw in p.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


@dataclass
class LLMResponse:
    message: dict[str, Any]
    prompt_tokens: int = 0
    completion_tokens: int = 0
    prompt_cache_hit_tokens: int = 0
    prompt_cache_miss_tokens: int = 0


class LLM(Protocol):
    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> LLMResponse: ...


class DeepSeekLLM:
    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str = "https://api.deepseek.com",
        timeout: int = 60,
        max_attempts: int = 3,
        backoff_base: float = 0.5,
        sleep: Callable[[float], None] = time.sleep,
    ):
        load_env_file()
        self.api_key = api_key or os.environ.get("DEEPSEEK_API_KEY", "")
        if not self.api_key:
            raise LLMError("缺少 DEEPSEEK_API_KEY，请在项目根目录 .env 中配置")
        # 模型可用环境变量 CHATBI_MODEL 全局切换（如 deepseek-flash / deepseek-v4-pro）
        self.model = model or os.environ.get("CHATBI_MODEL") or "deepseek-chat"
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.timeout = timeout
        self.max_attempts = max(1, max_attempts)
        self.backoff_base = backoff_base
        self._sleep = sleep

    def _backoff_delay(self, attempt: int) -> float:
        """指数退避 + 抖动：0.5s、1s…（最多 8s 基数），再加 [0, base] 的随机抖动。"""
        base = min(8.0, self.backoff_base * (2 ** (attempt - 1)))
        return base + random.uniform(0, self.backoff_base)

    def _post(self, payload: dict[str, Any]) -> str:
        request = urllib.request.Request(
            self.url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as resp:
                return resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
            error = LLMError(f"DeepSeek API 错误 {exc.code}: {detail}")
            raise _ApiError(error, retryable=exc.code in RETRYABLE_STATUS) from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            reason = getattr(exc, "reason", exc)
            raise _ApiError(LLMError(f"DeepSeek API 请求失败: {reason}"), retryable=True) from exc

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> LLMResponse:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": 0,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        body = ""
        for attempt in range(1, self.max_attempts + 1):
            try:
                body = self._post(payload)
                break
            except _ApiError as exc:
                if not exc.retryable or attempt >= self.max_attempts:
                    raise exc.error from exc
                self._sleep(self._backoff_delay(attempt))

        try:
            data = json.loads(body)
            message = data["choices"][0]["message"]
            usage = data.get("usage") or {}
        except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
            raise LLMError(f"DeepSeek 返回格式异常: {body[:300]}") from exc
        return LLMResponse(
            message=message,
            prompt_tokens=int(usage.get("prompt_tokens", 0) or 0),
            completion_tokens=int(usage.get("completion_tokens", 0) or 0),
            prompt_cache_hit_tokens=int(usage.get("prompt_cache_hit_tokens", 0) or 0),
            prompt_cache_miss_tokens=int(usage.get("prompt_cache_miss_tokens", 0) or 0),
        )


class FakeLLM:
    """按预设顺序返回响应，用于离线测试。"""

    def __init__(self, responses: list[LLMResponse | dict[str, Any]]):
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> LLMResponse:
        self.calls.append({"messages": copy.deepcopy(messages), "tools": tools})
        if not self.responses:
            raise LLMError("FakeLLM 没有更多预设响应")
        item = self.responses.pop(0)
        if isinstance(item, LLMResponse):
            return item
        if isinstance(item, dict) and "message" in item:
            return LLMResponse(
                message=item["message"],
                prompt_tokens=int(item.get("prompt_tokens", 0) or 0),
                completion_tokens=int(item.get("completion_tokens", 0) or 0),
            )
        return LLMResponse(message=item)
