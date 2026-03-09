from __future__ import annotations

import asyncio
import logging
from typing import Callable, Coroutine, Any

logger = logging.getLogger(__name__)


class BackgroundScheduler:
    """Runs background tasks during idle time (memory consolidation, reflection, etc.)."""

    def __init__(self):
        self._tasks: list[asyncio.Task] = []
        self._idle_callbacks: list[Callable[[], Coroutine[Any, Any, None]]] = []
        self._running = False

    def register_idle_task(self, callback: Callable[[], Coroutine[Any, Any, None]]):
        """Register a coroutine to run during idle periods."""
        self._idle_callbacks.append(callback)

    async def start(self):
        self._running = True
        logger.info("Background scheduler started with %d idle tasks", len(self._idle_callbacks))

    async def run_idle_tasks(self):
        """Execute all registered idle tasks. Called by the orchestrator when not busy."""
        if not self._idle_callbacks:
            return

        for callback in self._idle_callbacks:
            if not self._running:
                break
            try:
                await callback()
            except Exception as e:
                logger.error("Idle task failed: %s", e)

    async def stop(self):
        self._running = False
        for task in self._tasks:
            task.cancel()
        self._tasks.clear()
        logger.info("Background scheduler stopped")
