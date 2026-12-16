"""The app server: auth, hello, messages, approvals, static files."""
from __future__ import annotations

import asyncio
import stat

import pytest
from aiohttp import WSServerHandshakeError
from aiohttp.test_utils import TestClient, TestServer

from nora.events import EventBus
from nora.memory.recent import RecentMemory
from nora.server.app import NoraServer, load_or_create_token

TOKEN = "test-token"


class FakeStatus:
    async def snapshot(self):
        return {"brain": "up", "gpu": {"temp": 64, "util": 90}, "cooling": None}

    async def close(self):
        pass


@pytest.fixture
async def setup(store, tmp_path):
    static = tmp_path / "ui"
    static.mkdir()
    (static / "index.html").write_text("<h1>Nora</h1>")
    (tmp_path / "secret.txt").write_text("nope")
    received = []

    async def enqueue(event):
        received.append(event)

    bus = EventBus()
    server = NoraServer(
        bus=bus, enqueue=enqueue, recent=RecentMemory(store), status=FakeStatus(),
        token=TOKEN, static_dir=static, owner="Chris", approval_timeout=2,
    )
    client = TestClient(TestServer(server.make_app()))
    await client.start_server()
    yield server, client, bus, received
    await client.close()


async def next_of(ws, kind: str) -> dict:
    while True:
        msg = await asyncio.wait_for(ws.receive_json(), 2)
        if msg["type"] == kind:
            return msg


async def test_health_needs_no_token_but_ws_does(setup):
    _, client, _, _ = setup
    r = await client.get("/api/health")
    assert (await r.json())["ok"] is True
    with pytest.raises(WSServerHandshakeError):
        await client.ws_connect("/api/ws?token=wrong")
    with pytest.raises(WSServerHandshakeError):
        await client.ws_connect("/api/ws")


async def test_hello_then_message_is_queued_as_app(setup, store):
    server, client, bus, received = setup
    await store.add_conversation("user", "earlier in the app", "app")
    await store.add_conversation("assistant", "I remember.", "app")
    await store.add_conversation("user", "from the terminal", "cli")

    ws = await client.ws_connect(f"/api/ws?token={TOKEN}")
    hello = await next_of(ws, "hello")
    assert hello["owner"] == "Chris" and hello["status"]["brain"] == "up"
    assert [t["content"] for t in hello["history"]] == ["earlier in the app", "I remember."]

    await ws.send_json({"type": "message", "text": "  hey nora  "})
    queued = await next_of(ws, "queued")
    assert queued == {**queued, "source": "app", "text": "hey nora"}
    assert [(e.source, e.content) for e in received] == [("app", "hey nora")]

    bus.emit("token", source="app", text="Hi")
    assert (await next_of(ws, "token"))["text"] == "Hi"
    await ws.close()


async def test_bearer_header_also_works(setup):
    _, client, _, _ = setup
    ws = await client.ws_connect("/api/ws", headers={"Authorization": f"Bearer {TOKEN}"})
    assert (await next_of(ws, "hello"))["type"] == "hello"
    await ws.close()


async def test_approval_round_trip(setup):
    server, client, _, _ = setup
    ws = await client.ws_connect(f"/api/ws?token={TOKEN}")
    await next_of(ws, "hello")

    decision = asyncio.create_task(server.approve("run_command", "Run command: docker ps", "app"))
    request = await next_of(ws, "approval_request")
    assert request["description"] == "Run command: docker ps"
    await ws.send_json({"type": "approval", "id": request["id"], "approved": True})
    assert await decision is True
    resolved = await next_of(ws, "approval_resolved")
    assert resolved["approved"] is True and resolved["reason"] == "approved"

    # Unanswered requests time out as denied.
    server.approval_timeout = 0.2
    assert await server.approve("run_command", "Run command: rm -rf build", "app") is False
    assert (await next_of(ws, "approval_resolved"))["reason"] == "timed out"
    await ws.close()


async def test_approval_denied_when_no_app_is_connected(setup):
    server, _, _, _ = setup
    assert await server.approve("run_command", "Run command: ls", "app") is False


async def test_static_files_and_no_escape(setup):
    _, client, _, _ = setup
    assert await (await client.get("/")).text() == "<h1>Nora</h1>"
    assert (await client.get("/index.html")).status == 200
    assert (await client.get("/../secret.txt")).status == 404
    assert (await client.get("/%2e%2e/secret.txt")).status == 404
    assert (await client.get("/missing.js")).status == 404


def test_token_is_created_once_with_private_permissions(tmp_path):
    path = tmp_path / "data" / "app-token"
    token = load_or_create_token("", path)
    assert len(token) >= 24
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert load_or_create_token("", path) == token
    assert load_or_create_token("from-config", path) == "from-config"


def test_second_nora_is_refused(tmp_path, monkeypatch, capsys):
    import nora.main as m
    monkeypatch.setattr(m, "LOCK_PATH", tmp_path / "nora.lock")
    first = m.acquire_lock()
    try:
        with pytest.raises(SystemExit):
            m.acquire_lock()
        assert "already running" in capsys.readouterr().err
    finally:
        first.close()
    m.acquire_lock().close()   # free again once the first one exits
