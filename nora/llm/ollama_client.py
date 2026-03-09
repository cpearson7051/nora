from __future__ import annotations

import httpx
import asyncio
import json as jsonlib
import logging
from dataclasses import dataclass, field
from typing import Any, AsyncIterator

logger = logging.getLogger(__name__)


@dataclass
class LLMResponse:
    text: str
    model: str
    total_duration_ms: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0


@dataclass
class ToolCall:
    """A tool call returned by the chat API."""
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass
class ChatResponse:
    """Response from the chat API, which may contain text and/or tool calls."""
    text: str = ""
    thinking: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    model: str = ""
    total_duration_ms: int = 0


class ThinkFilter:
    """Filters <think>...</think> blocks from streamed tokens.

    Qwen models embed chain-of-thought in <think> tags as regular content.
    This strips those blocks in real-time during streaming, capturing the
    thinking text separately while only yielding visible response text.
    """

    OPEN_TAG = "<think>"
    CLOSE_TAG = "</think>"

    def __init__(self):
        self.in_think = False
        self.buffer = ""
        self.thinking_text = ""

    def feed(self, token: str) -> str:
        """Feed a token, return text to display (may be empty)."""
        self.buffer += token
        output = ""

        while True:
            if self.in_think:
                idx = self.buffer.find(self.CLOSE_TAG)
                if idx >= 0:
                    self.thinking_text += self.buffer[:idx]
                    self.buffer = self.buffer[idx + len(self.CLOSE_TAG):]
                    self.in_think = False
                    continue
                else:
                    keep = len(self.CLOSE_TAG) - 1
                    if len(self.buffer) > keep:
                        self.thinking_text += self.buffer[:-keep]
                        self.buffer = self.buffer[-keep:]
                    break
            else:
                idx = self.buffer.find(self.OPEN_TAG)
                if idx >= 0:
                    output += self.buffer[:idx]
                    self.buffer = self.buffer[idx + len(self.OPEN_TAG):]
                    self.in_think = True
                    continue
                else:
                    keep = len(self.OPEN_TAG) - 1
                    if len(self.buffer) > keep:
                        output += self.buffer[:-keep]
                        self.buffer = self.buffer[-keep:]
                    break

        return output

    def flush(self) -> str:
        """Flush remaining buffer at end of stream."""
        if self.in_think:
            self.thinking_text += self.buffer
            self.buffer = ""
            return ""
        out = self.buffer
        self.buffer = ""
        return out


class OllamaClient:
    """Async Ollama HTTP client with multi-host support."""

    def __init__(self, hosts: dict[str, str] | None = None, model_host_map: dict[str, str] | None = None):
        self.hosts = hosts or {"local": "http://localhost:11434"}
        self.model_host_map = model_host_map or {}
        self._clients: dict[str, httpx.AsyncClient] = {}

    def _get_client(self, host_key: str) -> httpx.AsyncClient:
        if host_key not in self._clients:
            base_url = self.hosts[host_key]
            self._clients[host_key] = httpx.AsyncClient(
                base_url=base_url,
                timeout=httpx.Timeout(connect=10, read=120, write=10, pool=10),
            )
        return self._clients[host_key]

    def _resolve_host(self, model: str) -> str:
        return self.model_host_map.get(model, "local")

    def _request_timeout(self, timeout_seconds: float | None) -> httpx.Timeout | None:
        """Build a per-request timeout override, or None to use the client default."""
        if timeout_seconds is None:
            return None
        return httpx.Timeout(connect=10, read=timeout_seconds, write=10, pool=10)

    async def generate(
        self,
        model: str,
        prompt: str,
        system: str = "",
        temperature: float = 0.7,
        max_tokens: int = 1024,
        timeout_seconds: float | None = None,
    ) -> LLMResponse:
        host_key = self._resolve_host(model)
        client = self._get_client(host_key)

        payload: dict = {
            "model": model,
            "prompt": prompt,
            "stream": False,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
            },
        }
        if system:
            payload["system"] = system

        resp = await client.post(
            "/api/generate", json=payload, timeout=self._request_timeout(timeout_seconds),
        )
        resp.raise_for_status()
        data = resp.json()

        return LLMResponse(
            text=data.get("response", ""),
            model=model,
            total_duration_ms=data.get("total_duration", 0) // 1_000_000,
            prompt_tokens=data.get("prompt_eval_count", 0),
            completion_tokens=data.get("eval_count", 0),
        )

    async def generate_stream(
        self,
        model: str,
        prompt: str,
        system: str = "",
        temperature: float = 0.7,
        max_tokens: int = 1024,
    ) -> AsyncIterator[str]:
        host_key = self._resolve_host(model)
        client = self._get_client(host_key)

        payload: dict = {
            "model": model,
            "prompt": prompt,
            "stream": True,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
            },
        }
        if system:
            payload["system"] = system

        async with client.stream("POST", "/api/generate", json=payload) as resp:
            resp.raise_for_status()
            async for line in resp.aiter_lines():
                if not line:
                    continue
                import json
                chunk = json.loads(line)
                token = chunk.get("response", "")
                if token:
                    yield token
                if chunk.get("done", False):
                    break

    async def chat(
        self,
        model: str,
        messages: list[dict],
        tools: list[dict] | None = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
        timeout_seconds: float | None = None,
    ) -> ChatResponse:
        """Chat API with native tool-calling support (non-streaming)."""
        host_key = self._resolve_host(model)
        client = self._get_client(host_key)

        payload: dict = {
            "model": model,
            "messages": messages,
            "stream": False,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
            },
        }
        if tools:
            payload["tools"] = tools

        resp = await client.post(
            "/api/chat", json=payload, timeout=self._request_timeout(timeout_seconds),
        )
        resp.raise_for_status()
        data = resp.json()

        msg = data.get("message", {})
        text = msg.get("content", "")
        thinking = msg.get("thinking", "")

        tool_calls = []
        for tc in msg.get("tool_calls", []):
            fn = tc.get("function", {})
            tool_calls.append(ToolCall(
                name=fn.get("name", ""),
                arguments=fn.get("arguments", {}),
            ))

        return ChatResponse(
            text=text,
            thinking=thinking,
            tool_calls=tool_calls,
            model=model,
            total_duration_ms=data.get("total_duration", 0) // 1_000_000,
        )

    async def chat_stream(
        self,
        model: str,
        messages: list[dict],
        tools: list[dict] | None = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
        timeout_seconds: float | None = None,
    ) -> AsyncIterator[str]:
        """Chat API with streaming — shows tokens as they arrive.

        When tools are involved, the model typically doesn't stream text
        (it returns tool_calls in the final message). So this streams the
        text portion and collects tool calls at the end.
        """
        host_key = self._resolve_host(model)
        client = self._get_client(host_key)

        payload: dict = {
            "model": model,
            "messages": messages,
            "stream": True,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
            },
        }
        if tools:
            payload["tools"] = tools

        display_text = ""
        native_thinking = ""
        tool_calls: list[ToolCall] = []
        think_filter = ThinkFilter()

        logger.debug(
            "chat_stream payload: model=%s, messages=%d, tools=%d, temp=%.1f",
            model, len(messages), len(tools or []), temperature,
        )
        if tools:
            logger.debug("chat_stream tools: %s", [t["function"]["name"] for t in tools])

        timeout = self._request_timeout(timeout_seconds)
        async with client.stream("POST", "/api/chat", json=payload, timeout=timeout) as resp:
            resp.raise_for_status()
            async for line in resp.aiter_lines():
                if not line:
                    continue
                chunk = jsonlib.loads(line)
                msg = chunk.get("message", {})

                # Collect streaming text tokens — filter out <think> blocks
                token = msg.get("content", "")
                if token:
                    filtered = think_filter.feed(token)
                    if filtered:
                        display_text += filtered
                        yield filtered

                # Collect native thinking tokens (Ollama thinking field)
                thinking_token = msg.get("thinking", "")
                if thinking_token:
                    native_thinking += thinking_token

                # Collect tool calls (usually in the final chunk)
                for tc in msg.get("tool_calls", []):
                    fn = tc.get("function", {})
                    tool_calls.append(ToolCall(
                        name=fn.get("name", ""),
                        arguments=fn.get("arguments", {}),
                    ))

                if chunk.get("done", False):
                    break

        # Flush any remaining buffered text
        remaining = think_filter.flush()
        if remaining:
            display_text += remaining
            yield remaining

        # Combine thinking from native field + text-embedded <think> tags
        all_thinking = native_thinking
        if think_filter.thinking_text:
            if all_thinking:
                all_thinking += "\n"
            all_thinking += think_filter.thinking_text

        # Store the final result so the caller can access it after iteration
        logger.debug(
            "chat_stream done: text=%d chars, thinking=%d chars, tool_calls=%d",
            len(display_text), len(all_thinking), len(tool_calls),
        )
        self._last_stream_result = ChatResponse(
            text=display_text,
            thinking=all_thinking,
            tool_calls=tool_calls,
            model=model,
        )

    @property
    def last_stream_result(self) -> ChatResponse | None:
        """Access the full ChatResponse after streaming completes."""
        return getattr(self, "_last_stream_result", None)

    async def embed(self, model: str, text: str) -> list[float]:
        host_key = self._resolve_host(model)
        client = self._get_client(host_key)

        resp = await client.post("/api/embed", json={"model": model, "input": text})
        resp.raise_for_status()
        data = resp.json()
        return data["embeddings"][0]

    async def embed_batch(self, model: str, texts: list[str]) -> list[list[float]]:
        host_key = self._resolve_host(model)
        client = self._get_client(host_key)

        resp = await client.post("/api/embed", json={"model": model, "input": texts})
        resp.raise_for_status()
        data = resp.json()
        return data["embeddings"]

    async def list_models(self) -> list[dict]:
        client = self._get_client("local")
        resp = await client.get("/api/tags")
        resp.raise_for_status()
        return resp.json().get("models", [])

    async def close(self):
        for client in self._clients.values():
            await client.aclose()
        self._clients.clear()
