"""In-process event stream: what Nora is doing, for the app (and anything else that listens).

Events are plain dicts: {"type": ..., "ts": unix_seconds, ...data}. Subscribers get
their own queue; a slow subscriber loses events rather than slowing Nora down.

Event types emitted by the orchestrator and background jobs:
  state      {state: idle|thinking|talking|tool|approval|reflecting|error, source, detail}
  user       {source, text}                     a message Nora received
  token      {source, text}                     streamed reply text
  reply      {source, text}                     one finished reply (the authoritative text)
  tool       {source, name, description, success, output}
  memories   {source, items: [str]}             long-term memories added to this prompt
  done       {source, wait_ms, total_ms, model_calls}
  approval_request  {id, source, action, description}
  approval_resolved {id, approved, reason}
  error      {source, message}
  status     {...}                               see nora.server.status
"""
from __future__ import annotations

import asyncio
import logging
import time

logger = logging.getLogger(__name__)


class EventBus:
    def __init__(self, queue_size: int = 2000):
        self.queue_size = queue_size
        self._subscribers: set[asyncio.Queue] = set()

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=self.queue_size)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subscribers.discard(q)

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)

    def emit(self, type: str, **data) -> dict:
        event = {"type": type, "ts": time.time(), **data}
        for q in list(self._subscribers):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                logger.warning("Event subscriber is full; dropping %s event", type)
        return event
