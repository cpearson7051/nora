"""Chat server for the Nora app: one WebSocket for messages and events, plus the web UI.

    GET /api/health          no auth; {"ok": true}
    GET /api/ws?token=...    WebSocket (token also accepted as "Authorization: Bearer ...")
    GET /                    the web UI (static files from ui/)

Client → server messages:
    {"type": "message", "text": "..."}
    {"type": "approval", "id": "...", "approved": true|false}
    {"type": "ping"}
Server → client: a "hello" on connect (status, recent app history, pending approvals),
then every event from nora.events, plus "queued" when a message is accepted and "pong".
"""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
import secrets
import uuid
from pathlib import Path

from aiohttp import WSMsgType, web

from nora.events import EventBus
from nora.perception.base import PerceptionEvent
from nora.server.status import StatusProbe, run_quiet

logger = logging.getLogger(__name__)

APP_SOURCE = "app"
MAX_MESSAGE_CHARS = 8000


def load_or_create_token(configured: str, path: Path) -> str:
    """The configured token, else the one saved in `path`, else a new one saved there."""
    if configured:
        return configured
    try:
        token = path.read_text().strip()
        if token:
            return token
    except OSError:
        pass
    token = secrets.token_urlsafe(24)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(mode=0o600)
    path.write_text(token + "\n")
    path.chmod(0o600)
    return token


async def resolve_hosts(listen: list[str]) -> list[str]:
    """Expand "tailscale" to this machine's Tailscale IPv4; drop it if Tailscale isn't up."""
    hosts = []
    for entry in listen:
        if entry == "tailscale":
            ip = await run_quiet("tailscale", "ip", "-4")
            if ip:
                hosts.append(ip.splitlines()[0].strip())
            else:
                logger.warning("server.listen has 'tailscale' but `tailscale ip -4` gave nothing")
        else:
            hosts.append(entry)
    return list(dict.fromkeys(hosts))


class NoraServer:
    def __init__(
        self,
        *,
        bus: EventBus,
        enqueue,                      # async (PerceptionEvent) -> None
        recent,                       # RecentMemory, for the app's history on connect
        status: StatusProbe,
        token: str,
        static_dir: Path,
        owner: str = "",
        approval_timeout: float = 120,
        status_interval: float = 10,
    ):
        self.bus = bus
        self.enqueue = enqueue
        self.recent = recent
        self.status = status
        self.token = token
        self.static_dir = Path(static_dir).resolve()
        self.owner = owner
        self.approval_timeout = approval_timeout
        self.status_interval = status_interval
        self._clients: set[web.WebSocketResponse] = set()
        self._pending: dict[str, tuple[asyncio.Future, dict]] = {}
        self._last_status: dict | None = None
        self._runner: web.AppRunner | None = None
        self._tasks: list[asyncio.Task] = []
        self.bound: list[str] = []

    # ── HTTP app ──────────────────────────────────────────────────────

    def make_app(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/api/health", self._health)
        app.router.add_get("/api/ws", self._ws)
        app.router.add_get("/{path:.*}", self._static)
        return app

    def _authorized(self, request: web.Request) -> bool:
        supplied = request.query.get("token", "")
        auth = request.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            supplied = auth[7:]
        return bool(supplied) and hmac.compare_digest(supplied.encode(), self.token.encode())

    async def _health(self, request: web.Request) -> web.Response:
        return web.json_response({"ok": True, "name": "nora"})

    async def _static(self, request: web.Request) -> web.StreamResponse:
        rel = request.match_info["path"] or "index.html"
        path = (self.static_dir / rel).resolve()
        if not path.is_relative_to(self.static_dir) or not path.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(path, headers={"Cache-Control": "no-cache"})

    # ── WebSocket ─────────────────────────────────────────────────────

    async def _ws(self, request: web.Request) -> web.StreamResponse:
        if not self._authorized(request):
            logger.warning("Rejected app connection from %s: bad token", request.remote)
            return web.Response(status=401, text="bad token")

        ws = web.WebSocketResponse(heartbeat=30, max_msg_size=1 << 20)
        await ws.prepare(request)
        queue = self.bus.subscribe()
        self._clients.add(ws)
        logger.info("App connected from %s (%d connected)", request.remote, len(self._clients))
        pump = asyncio.create_task(self._pump(queue, ws))
        try:
            await ws.send_json(await self._hello())
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                try:
                    data = json.loads(msg.data)
                except json.JSONDecodeError:
                    continue
                if isinstance(data, dict):
                    await self._handle(data, ws)
        finally:
            pump.cancel()
            self.bus.unsubscribe(queue)
            self._clients.discard(ws)
            logger.info("App disconnected (%d connected)", len(self._clients))
        return ws

    async def _pump(self, queue: asyncio.Queue, ws: web.WebSocketResponse):
        try:
            while True:
                event = await queue.get()
                await ws.send_json(event)
        except (ConnectionResetError, asyncio.CancelledError):
            pass
        except Exception as e:
            logger.debug("Event pump stopped: %s", e)

    async def _hello(self) -> dict:
        if self._last_status is None:
            self._last_status = await self.status.snapshot()
        history = await self.recent.get_recent(50, source=APP_SOURCE)
        return {
            "type": "hello",
            "owner": self.owner,
            "status": self._last_status,
            "history": [{"role": t["role"], "content": t["content"], "timestamp": t.get("timestamp")} for t in history],
            "pending_approvals": [info for _, info in self._pending.values()],
        }

    async def _handle(self, data: dict, ws: web.WebSocketResponse):
        kind = data.get("type")
        if kind == "message":
            text = str(data.get("text", "")).strip()[:MAX_MESSAGE_CHARS]
            if text:
                self.bus.emit("queued", source=APP_SOURCE, text=text)
                await self.enqueue(PerceptionEvent(source=APP_SOURCE, content=text))
        elif kind == "approval":
            entry = self._pending.get(str(data.get("id")))
            if entry and not entry[0].done():
                entry[0].set_result(bool(data.get("approved")))
        elif kind == "ping":
            await ws.send_json({"type": "pong"})

    # ── Approvals (registered with the SafetyGate for the "app" source) ──

    async def approve(self, action_type: str, description: str, source: str) -> bool:
        if not self._clients:
            logger.info("Denied %s: no app connected to approve it", action_type)
            return False
        request_id = uuid.uuid4().hex[:12]
        info = {"id": request_id, "source": source, "action": action_type, "description": description}
        future = asyncio.get_running_loop().create_future()
        self._pending[request_id] = (future, info)
        self.bus.emit("approval_request", **info)
        self.bus.emit("state", state="approval", source=source, detail=description)
        approved, reason = False, "denied"
        try:
            approved = await asyncio.wait_for(future, self.approval_timeout)
            reason = "approved" if approved else "denied"
        except asyncio.TimeoutError:
            reason = "timed out"
        finally:
            self._pending.pop(request_id, None)
            self.bus.emit("approval_resolved", id=request_id, approved=approved, reason=reason)
        logger.info("Approval for %s: %s", description[:80], reason)
        return approved

    # ── Status ────────────────────────────────────────────────────────

    async def _status_loop(self):
        heartbeat = 0.0
        while True:
            await asyncio.sleep(self.status_interval)
            if not self._clients:
                continue
            try:
                snap = await self.status.snapshot()
            except Exception as e:
                logger.debug("Status snapshot failed: %s", e)
                continue
            heartbeat += self.status_interval
            if snap != self._last_status or heartbeat >= 60:
                self._last_status = snap
                heartbeat = 0.0
                self.bus.emit("status", **snap)

    # ── Lifecycle ─────────────────────────────────────────────────────

    async def start(self, hosts: list[str], port: int):
        self._runner = web.AppRunner(self.make_app(), access_log=None)
        await self._runner.setup()
        missing = []
        for host in hosts:
            if not await self._bind(host, port):
                missing.append(host)
        if missing:
            self._tasks.append(asyncio.create_task(self._retry_binds(missing, port)))
        self._tasks.append(asyncio.create_task(self._status_loop()))

    async def _bind(self, host: str, port: int) -> bool:
        try:
            await web.TCPSite(self._runner, host, port).start()
        except OSError as e:
            logger.warning("Can't listen on %s:%d yet: %s", host, port, e)
            return False
        self.bound.append(f"{host}:{port}")
        logger.info("App server listening on http://%s:%d", host, port)
        return True

    async def _retry_binds(self, hosts: list[str], port: int):
        # An address can be missing at boot (Tailscale not up yet): keep trying.
        while hosts:
            await asyncio.sleep(30)
            hosts = [h for h in hosts if not await self._bind(h, port)]

    async def stop(self):
        for task in self._tasks:
            task.cancel()
        for ws in list(self._clients):
            await ws.close()
        if self._runner:
            await self._runner.cleanup()
        await self.status.close()
