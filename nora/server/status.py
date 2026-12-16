"""Health snapshot for the app's status bar: brain, GPU, watchdog, memory."""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path

import httpx

logger = logging.getLogger(__name__)


async def run_quiet(*cmd: str, timeout: float = 3.0) -> str | None:
    """Run a command and return its stdout, or None if it fails or is missing."""
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        )
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except (OSError, asyncio.TimeoutError):
        return None
    return out.decode(errors="replace").strip() if proc.returncode == 0 else None


class StatusProbe:
    def __init__(
        self,
        chat_url: str,
        store=None,
        longterm=None,
        watchdog_state_dir: str | Path = "~/.local/state/gpu-watchdog",
        model_name: str = "",
        http: httpx.AsyncClient | None = None,
    ):
        self.chat_url = chat_url.rstrip("/")
        self.store = store
        self.longterm = longterm
        self.watchdog_mark = Path(watchdog_state_dir).expanduser() / "stopped-by-watchdog"
        self.model_name = model_name
        self.http = http or httpx.AsyncClient(timeout=2.0)

    async def brain(self) -> str:
        """'up', 'loading' or 'down' (llama-server's /health: 200 ok, 503 while loading)."""
        try:
            r = await self.http.get(f"{self.chat_url}/health")
        except httpx.HTTPError:
            return "down"
        if r.status_code == 200:
            return "up"
        return "loading" if r.status_code == 503 else "down"

    async def gpu(self) -> dict | None:
        out = await run_quiet(
            "nvidia-smi", "--query-gpu=temperature.gpu,utilization.gpu",
            "--format=csv,noheader,nounits", "-i", "0",
        )
        if not out:
            return None
        try:
            temp, util = (int(x) for x in out.split(","))
        except ValueError:
            return None
        return {"temp": temp, "util": util}

    def cooling(self) -> str | None:
        """When the GPU watchdog has stopped the brain: its note ('<time> at 86C')."""
        try:
            return self.watchdog_mark.read_text().strip() or "yes"
        except OSError:
            return None

    async def snapshot(self) -> dict:
        brain, gpu = await asyncio.gather(self.brain(), self.gpu())
        snap = {
            "brain": brain,
            "model": self.model_name,
            "gpu": gpu,
            "cooling": self.cooling(),
            "memories": None,
            "memory_mode": getattr(self.longterm, "mode", None),
        }
        if self.store is not None:
            try:
                snap["memories"] = await self.store.count_longterm()
            except Exception as e:  # never let the status bar break the server
                logger.debug("Memory count failed: %s", e)
        return snap

    async def close(self):
        await self.http.aclose()
