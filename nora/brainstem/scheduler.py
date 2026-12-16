from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

logger = logging.getLogger(__name__)


@dataclass
class IdleTask:
    name: str
    callback: Callable[[], Awaitable[Any]]
    every_seconds: float               # minimum gap between runs
    min_idle_seconds: float = 0.0      # only run after this long without user activity
    last_run: float = field(default=-math.inf)


class BackgroundScheduler:
    """Runs background jobs when Nora is idle, each at its own cadence.

    The main loop calls run_idle_tasks() every few seconds; a task runs only if
    its interval has passed and nobody has talked to Nora for min_idle_seconds.
    That keeps model-backed jobs (consolidation, personality) off the shared
    chat server while a conversation is going.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._tasks: list[IdleTask] = []
        self._running = False
        self._clock = clock

    def register_idle_task(
        self,
        callback: Callable[[], Awaitable[Any]],
        every_seconds: float,
        min_idle_seconds: float = 0.0,
        name: str | None = None,
    ):
        self._tasks.append(IdleTask(
            name=name or getattr(callback, "__qualname__", "task"),
            callback=callback,
            every_seconds=every_seconds,
            min_idle_seconds=min_idle_seconds,
        ))

    async def start(self):
        self._running = True
        logger.info("Background scheduler started: %s", [t.name for t in self._tasks])

    async def run_idle_tasks(self, idle_seconds: float) -> list[str]:
        """Run every task that is due. Returns the names of tasks that ran."""
        ran = []
        for task in self._tasks:
            if not self._running:
                break
            now = self._clock()
            if idle_seconds < task.min_idle_seconds or now - task.last_run < task.every_seconds:
                continue
            task.last_run = now
            try:
                await task.callback()
                ran.append(task.name)
            except Exception as e:
                logger.error("Idle task %s failed: %s", task.name, e)
        return ran

    async def stop(self):
        self._running = False
        logger.info("Background scheduler stopped")
