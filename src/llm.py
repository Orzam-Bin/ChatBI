"""LLM 客户端：DeepSeek（OpenAI 兼容接口）与测试用 FakeLLM。"""
from __future__ import annotations

import copy
import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from .config import ROOT


class LLMError(RuntimeError):
    pass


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


class LLM(Protocol):
    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> LLMResponse: ...


class DeepSeekLLM:
    def __init__(
        self,
        api_key: str | None = None,
        model: str = "deepseek-chat",
        base_url: str = "https://api.deepseek.com",
        timeout: int = 60,
    ):
        load_env_file()
        self.api_key = api_key or os.environ.get("DEEPSEEK_API_KEY", "")
        if not self.api_key:
            raise LLMError("缺少 DEEPSEEK_API_KEY，请在项目根目录 .env 中配置")
        self.model = model
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.timeout = timeout

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> LLMResponse:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": 0,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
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
                body = resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
            raise LLMError(f"DeepSeek API 错误 {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise LLMError(f"DeepSeek API 请求失败: {exc.reason}") from exc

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
