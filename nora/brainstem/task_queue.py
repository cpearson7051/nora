from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from nora.perception.base import PerceptionEvent

logger = logging.getLogger(__name__)


@dataclass(order=True)
class Task:
    """A prioritized unit of work for the orchestrator."""

    priority: int
    created_at: float = field(compare=True)  # tiebreaker: earlier tasks first
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8], compare=False)
    type: str = field(default="user_message", compare=False)
    event: PerceptionEvent | None = field(default=None, compare=False, repr=False)
    goal_id: str | None = field(default=None, compare=False)

    # Priority constants
    PRIORITY_USER = 0
    PRIORITY_AUTONOMOUS = 5
    PRIORITY_IDLE = 10


class TaskQueue:
    """Priority async queue — user messages always jump ahead of background work."""

    def __init__(self):
        self._queue: asyncio.PriorityQueue[Task] = asyncio.PriorityQueue()
        self._running = True

    async def put_user_message(self, event: PerceptionEvent):
        """Add a user message at highest priority."""
        task = Task(
            priority=Task.PRIORITY_USER,
            created_at=datetime.utcnow().timestamp(),
            type="user_message",
            event=event,
        )
        await self._queue.put(task)
        logger.debug("Queued user message: %s", event.content[:60])

    async def put_autonomous_step(self, goal_id: str):
        """Add an autonomous goal step at medium priority."""
        task = Task(
            priority=Task.PRIORITY_AUTONOMOUS,
            created_at=datetime.utcnow().timestamp(),
            type="autonomous_step",
            goal_id=goal_id,
        )
        await self._queue.put(task)
        logger.debug("Queued autonomous step for goal: %s", goal_id)

    async def put_idle(self):
        """Add an idle task run at lowest priority."""
        task = Task(
            priority=Task.PRIORITY_IDLE,
            created_at=datetime.utcnow().timestamp(),
            type="idle",
        )
        await self._queue.put(task)

    async def get(self) -> Task:
        """Get the next highest-priority task. Blocks until one is available."""
        return await self._queue.get()

    def empty(self) -> bool:
        return self._queue.empty()

    def has_user_messages(self) -> bool:
        """Check if there are pending user messages (without consuming them)."""
        # PriorityQueue doesn't support peeking, so we check the internal heap
        for item in self._queue._queue:  # type: ignore[attr-defined]
            if item.type == "user_message":
                return True
        return False

    def stop(self):
        self._running = False
