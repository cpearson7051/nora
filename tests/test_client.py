from __future__ import annotations

import json

import httpx
import pytest

from nora.llm.client import LLMClient, LLMError


def sse(*chunks: dict) -> bytes:
    lines = [f"data: {json.dumps(c)}\n\n" for c in chunks] + ["data: [DONE]\n\n"]
    return "".join(lines).encode()


def make_client(handler) -> LLMClient:
    return LLMClient("http://llm.test", transport=httpx.MockTransport(handler))


async def test_stream_text_and_split_tool_call():
    seen = {}

    def handler(request: httpx.Request):
        seen["payload"] = json.loads(request.content)
        body = sse(
            {"choices": [{"delta": {"reasoning_content": "hmm"}}]},
            {"choices": [{"delta": {"content": "Sure, "}}]},
            {"choices": [{"delta": {"content": "one sec."}}]},
            {"choices": [{"delta": {"tool_calls": [
                {"index": 0, "id": "c1", "function": {"name": "read_file", "arguments": '{"pa'}}]}}]},
            {"choices": [{"delta": {"tool_calls": [
                {"index": 0, "function": {"arguments": 'th": "a.txt"}'}}]}}]},
            {"choices": [], "usage": {"prompt_tokens": 50, "completion_tokens": 9}},
        )
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})

    client = make_client(handler)
    tokens = [t async for t in client.chat_stream([{"role": "user", "content": "hi"}], tools=[{"x": 1}])]
    r = client.last_stream_result

    assert "".join(tokens) == "Sure, one sec."
    assert r.text == "Sure, one sec."
    assert r.thinking == "hmm"
    assert [(tc.id, tc.name, tc.arguments) for tc in r.tool_calls] == [("c1", "read_file", {"path": "a.txt"})]
    assert (r.prompt_tokens, r.completion_tokens) == (50, 9)
    assert seen["payload"]["chat_template_kwargs"] == {"enable_thinking": False}
    assert seen["payload"]["stream"] is True and seen["payload"]["tools"] == [{"x": 1}]
    await client.close()


async def test_stream_strips_think_tags_in_content():
    def handler(request):
        return httpx.Response(200, content=sse(
            {"choices": [{"delta": {"content": "<think>plan</think>Hel"}}]},
            {"choices": [{"delta": {"content": "lo"}}]},
        ))

    client = make_client(handler)
    tokens = [t async for t in client.chat_stream([{"role": "user", "content": "hi"}])]
    assert "".join(tokens) == "Hello"
    assert client.last_stream_result.thinking == "plan"
    await client.close()


async def test_generate_and_think_override():
    seen = {}

    def handler(request):
        seen["payload"] = json.loads(request.content)
        return httpx.Response(200, json={
            "choices": [{"message": {"content": "ok"}}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 1},
        })

    client = make_client(handler)
    r = await client.generate("say ok", system="terse", think=True)
    assert r.text == "ok"
    assert seen["payload"]["messages"] == [
        {"role": "system", "content": "terse"}, {"role": "user", "content": "say ok"},
    ]
    assert seen["payload"]["chat_template_kwargs"] == {"enable_thinking": True}
    await client.close()


async def test_error_body_is_reported():
    def handler(request):
        return httpx.Response(400, json={"error": {"message": "context size exceeded"}})

    client = make_client(handler)
    with pytest.raises(LLMError, match="context size exceeded"):
        await client.chat([{"role": "user", "content": "hi"}])
    with pytest.raises(LLMError, match="context size exceeded"):
        async for _ in client.chat_stream([{"role": "user", "content": "hi"}]):
            pass
    await client.close()


async def test_embed_keeps_input_order():
    def handler(request):
        return httpx.Response(200, json={"data": [
            {"index": 1, "embedding": [0.0, 1.0]},
            {"index": 0, "embedding": [1.0, 0.0]},
        ]})

    client = LLMClient("http://llm.test", embed_url="http://embed.test", transport=httpx.MockTransport(handler))
    assert await client.embed(["a", "b"]) == [[1.0, 0.0], [0.0, 1.0]]
    await client.close()
