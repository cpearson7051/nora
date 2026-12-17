"""Async client for OpenAI-compatible servers (llama.cpp's llama-server, Ollama's /v1, etc.).

Nora shares its chat server with other programs, so this client sends at most one
request at a time and keeps the number of calls per turn small.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, AsyncIterator

import httpx

logger = logging.getLogger(__name__)


class LLMError(RuntimeError):
    """The server returned an error response."""


@dataclass
class LLMResponse:
    text: str
    model: str = ""
    total_duration_ms: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0


@dataclass
class ToolCall:
    """A tool call returned by the chat API."""
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    id: str = ""


@dataclass
class ChatResponse:
    """Response from the chat API, which may contain text and/or tool calls."""
    text: str = ""
    thinking: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    model: str = ""
    total_duration_ms: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0


class ThinkFilter:
    """Filters <think>...</think> blocks from streamed tokens.

    llama-server normally returns reasoning separately (reasoning_content), but some
    servers and templates leave the tags in the content. This strips them in real time.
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
                keep = len(self.CLOSE_TAG) - 1
                if len(self.buffer) > keep:
                    self.thinking_text += self.buffer[:-keep]
                    self.buffer = self.buffer[-keep:]
                break
            idx = self.buffer.find(self.OPEN_TAG)
            if idx >= 0:
                output += self.buffer[:idx]
                self.buffer = self.buffer[idx + len(self.OPEN_TAG):]
                self.in_think = True
                continue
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


def _parse_arguments(raw: Any) -> dict[str, Any]:
    """Tool-call arguments arrive as a JSON string (OpenAI) or an object (some servers)."""
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        logger.warning("Could not parse tool-call arguments: %r", str(raw)[:200])
        return {}
    return value if isinstance(value, dict) else {}


class LLMClient:
    """OpenAI-compatible chat + embeddings client.

    chat_url:  base URL of the chat server, e.g. http://127.0.0.1:8081
    embed_url: base URL of an embeddings server; blank disables embeddings
    think:     default for the model's thinking mode (Qwen's enable_thinking)
    """

    def __init__(
        self,
        chat_url: str,
        embed_url: str = "",
        think: bool = False,
        chat_model: str = "",
        embed_model: str = "",
        timeout_seconds: float = 180,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.chat_url = chat_url.rstrip("/")
        self.embed_url = embed_url.rstrip("/")
        self.think = think
        self.chat_model = chat_model
        self.embed_model = embed_model
        self.timeout_seconds = timeout_seconds
        self._transport = transport
        self._clients: dict[str, httpx.AsyncClient] = {}
        # One request at a time: the chat server is shared and has a single slot.
        self._chat_lock = asyncio.Lock()
        self._last_stream_result: ChatResponse | None = None

    # -- plumbing -------------------------------------------------------------

    def _client(self, base_url: str) -> httpx.AsyncClient:
        if base_url not in self._clients:
            self._clients[base_url] = httpx.AsyncClient(
                base_url=base_url,
                timeout=httpx.Timeout(connect=10, read=self.timeout_seconds, write=10, pool=10),
                transport=self._transport,
            )
        return self._clients[base_url]

    def _timeout(self, timeout_seconds: float | None) -> httpx.Timeout | None:
        if timeout_seconds is None:
            return None
        return httpx.Timeout(connect=10, read=timeout_seconds, write=10, pool=10)

    def _chat_payload(
        self,
        messages: list[dict],
        tools: list[dict] | None,
        temperature: float,
        max_tokens: int,
        think: bool | None,
        stream: bool,
        response_format: dict | None = None,
    ) -> dict:
        payload: dict[str, Any] = {
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": stream,
        }
        if self.chat_model:
            payload["model"] = self.chat_model
        if tools:
            payload["tools"] = tools
        if response_format:
            payload["response_format"] = response_format
        think = self.think if think is None else think
        payload["chat_template_kwargs"] = {"enable_thinking": bool(think)}
        if stream:
            payload["stream_options"] = {"include_usage": True}
        return payload

    @staticmethod
    async def _raise_for_status(resp: httpx.Response):
        if resp.is_success:
            return
        body = (await resp.aread()).decode(errors="replace")
        raise LLMError(f"HTTP {resp.status_code} from {resp.request.url}: {body[:500]}")

    # -- chat -----------------------------------------------------------------

    async def generate(
        self,
        prompt: str,
        system: str = "",
        temperature: float = 0.7,
        max_tokens: int = 1024,
        timeout_seconds: float | None = None,
        think: bool | None = None,
    ) -> LLMResponse:
        """Single-shot completion: one system + one user message, no tools."""
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        resp = await self.chat(
            messages, temperature=temperature, max_tokens=max_tokens,
            timeout_seconds=timeout_seconds, think=think,
        )
        return LLMResponse(
            text=resp.text,
            model=resp.model,
            total_duration_ms=resp.total_duration_ms,
            prompt_tokens=resp.prompt_tokens,
            completion_tokens=resp.completion_tokens,
        )

    async def chat(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
        timeout_seconds: float | None = None,
        think: bool | None = None,
        response_format: dict | None = None,
    ) -> ChatResponse:
        """Non-streaming chat completion. `response_format` constrains the reply, e.g.
        {"type": "json_schema", "json_schema": {"name": ..., "schema": {...}}}."""
        payload = self._chat_payload(
            messages, tools, temperature, max_tokens, think, stream=False, response_format=response_format,
        )
        started = time.monotonic()
        async with self._chat_lock:
            resp = await self._client(self.chat_url).post(
                "/v1/chat/completions", json=payload, timeout=self._timeout(timeout_seconds),
            )
            await self._raise_for_status(resp)
            data = resp.json()

        msg = (data.get("choices") or [{}])[0].get("message", {}) or {}
        filt = ThinkFilter()
        text = filt.feed(msg.get("content") or "") + filt.flush()
        thinking = (msg.get("reasoning_content") or "") + filt.thinking_text
        usage = data.get("usage") or {}
        return ChatResponse(
            text=text,
            thinking=thinking,
            tool_calls=[
                ToolCall(
                    name=(tc.get("function") or {}).get("name", ""),
                    arguments=_parse_arguments((tc.get("function") or {}).get("arguments")),
                    id=tc.get("id", ""),
                )
                for tc in msg.get("tool_calls") or []
            ],
            model=data.get("model", ""),
            total_duration_ms=int((time.monotonic() - started) * 1000),
            prompt_tokens=usage.get("prompt_tokens", 0),
            completion_tokens=usage.get("completion_tokens", 0),
        )

    async def chat_stream(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
        timeout_seconds: float | None = None,
        think: bool | None = None,
    ) -> AsyncIterator[str]:
        """Streaming chat completion. Yields visible text; the full ChatResponse
        (text, thinking, tool calls) is available as last_stream_result afterwards."""
        payload = self._chat_payload(messages, tools, temperature, max_tokens, think, stream=True)
        logger.debug(
            "chat_stream: messages=%d tools=%d think=%s",
            len(messages), len(tools or []), payload["chat_template_kwargs"]["enable_thinking"],
        )

        self._last_stream_result = None
        display_text = ""
        reasoning = ""
        calls: dict[int, dict[str, str]] = {}
        usage: dict = {}
        model = ""
        filt = ThinkFilter()
        started = time.monotonic()

        async with self._chat_lock:
            async with self._client(self.chat_url).stream(
                "POST", "/v1/chat/completions", json=payload, timeout=self._timeout(timeout_seconds),
            ) as resp:
                await self._raise_for_status(resp)
                async for line in resp.aiter_lines():
                    line = line.strip()
                    if not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data_str)
                    except json.JSONDecodeError:
                        logger.debug("Skipping unparseable stream line: %r", data_str[:200])
                        continue
                    if chunk.get("error"):
                        raise LLMError(f"Stream error: {chunk['error']}")
                    model = chunk.get("model", model)
                    if chunk.get("usage"):
                        usage = chunk["usage"]
                    for choice in chunk.get("choices") or []:
                        delta = choice.get("delta") or {}
                        if delta.get("reasoning_content"):
                            reasoning += delta["reasoning_content"]
                        if delta.get("content"):
                            visible = filt.feed(delta["content"])
                            if visible:
                                display_text += visible
                                yield visible
                        for tc in delta.get("tool_calls") or []:
                            slot = calls.setdefault(tc.get("index", len(calls)), {"id": "", "name": "", "arguments": ""})
                            if tc.get("id"):
                                slot["id"] = tc["id"]
                            fn = tc.get("function") or {}
                            if fn.get("name"):
                                slot["name"] += fn["name"]
                            args = fn.get("arguments")
                            if isinstance(args, dict):
                                slot["arguments"] = json.dumps(args)
                            elif args:
                                slot["arguments"] += args

        remaining = filt.flush()
        if remaining:
            display_text += remaining
            yield remaining

        tool_calls = [
            ToolCall(name=c["name"], arguments=_parse_arguments(c["arguments"]), id=c["id"] or f"call_{i}")
            for i, c in sorted(calls.items())
            if c["name"]
        ]
        thinking = reasoning + filt.thinking_text
        self._last_stream_result = ChatResponse(
            text=display_text,
            thinking=thinking,
            tool_calls=tool_calls,
            model=model,
            total_duration_ms=int((time.monotonic() - started) * 1000),
            prompt_tokens=usage.get("prompt_tokens", 0),
            completion_tokens=usage.get("completion_tokens", 0),
        )
        logger.info(
            "chat_stream done in %.1fs: prompt=%s completion=%s text=%d thinking=%d tool_calls=%s",
            time.monotonic() - started, usage.get("prompt_tokens"), usage.get("completion_tokens"),
            len(display_text), len(thinking), [t.name for t in tool_calls],
        )

    @property
    def last_stream_result(self) -> ChatResponse | None:
        """The full ChatResponse of the most recent chat_stream call."""
        return self._last_stream_result

    # -- embeddings -----------------------------------------------------------

    @property
    def has_embeddings(self) -> bool:
        return bool(self.embed_url)

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not self.embed_url:
            raise LLMError("No embeddings server configured (llm.embed_url)")
        payload: dict[str, Any] = {"input": texts}
        if self.embed_model:
            payload["model"] = self.embed_model
        resp = await self._client(self.embed_url).post("/v1/embeddings", json=payload)
        await self._raise_for_status(resp)
        data = sorted(resp.json().get("data", []), key=lambda d: d.get("index", 0))
        return [d["embedding"] for d in data]

    async def probe(self, base_url: str) -> str:
        """Check a server is up; returns the model it reports (raises if unreachable)."""
        resp = await self._client(base_url).get("/v1/models", timeout=self._timeout(5))
        await self._raise_for_status(resp)
        models = resp.json().get("data") or []
        return models[0].get("id", "?") if models else "?"

    async def close(self):
        for client in self._clients.values():
            await client.aclose()
        self._clients.clear()
