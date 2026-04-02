"""Terrarium perception plugin — polls the Terrarium social API for new messages."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone, timedelta
from typing import AsyncIterator

from nora.perception.base import InputPlugin, PerceptionEvent

logger = logging.getLogger(__name__)

# Import the shared Terrarium client
import os
import sys
from pathlib import Path

# Add Terrarium shared module to path. Support both layouts:
# - nora/Terrarium/shared
# - ../Terrarium/shared  (sibling checkout next to nora)
_HERE = Path(__file__).resolve()
_PROJECT_ROOT = _HERE.parents[2]
_WORKSPACE_ROOT = _HERE.parents[3]
_CANDIDATE_SHARED_PATHS = [
    Path(os.environ["TERRARIUM_SHARED"]).resolve()
    for _ in [0]
    if os.environ.get("TERRARIUM_SHARED")
] + [
    _PROJECT_ROOT / "Terrarium" / "shared",
    _WORKSPACE_ROOT / "Terrarium" / "shared",
]

for _terrarium_shared in _CANDIDATE_SHARED_PATHS:
    if _terrarium_shared.exists():
        if str(_terrarium_shared) not in sys.path:
            sys.path.insert(0, str(_terrarium_shared))
        break

from terrarium_client import TerrariumClient


def _parse_timestamp(value: str) -> datetime | None:
    """Best-effort parse for Terrarium timestamps."""
    if not value:
        return None

    normalized = value.strip().replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(normalized)
    except ValueError:
        pass

    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M:%S.%f"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue

    return None


def _format_since(dt: datetime) -> str:
    """Format timestamps in the style Terrarium's SQLite comparisons expect."""
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt.strftime("%Y-%m-%d %H:%M:%S")


class TerrariumInput(InputPlugin):
    """Polls Terrarium for new messages and yields them as PerceptionEvents."""

    name = "terrarium"

    def __init__(
        self,
        base_url: str,
        api_key: str,
        poll_interval: float = 30.0,
    ):
        self.client = TerrariumClient(base_url, api_key)
        self.poll_interval = poll_interval
        self._running = True
        self._last_poll: str | None = None
        self._my_id: str | None = None
        self._seen_message_ids: set[str] = set()
        self._seen_wall_post_ids: set[str] = set()

    async def start(self):
        """Fetch our own identity and set initial poll timestamp."""
        try:
            me = await self.client.get_me()
            self._my_id = me.get("id")
            logger.info("Terrarium connected as: %s (id=%s)", me.get("name"), self._my_id)

            # Do a first poll with no `since` to learn the server's timestamp
            # format and seed a small recent-history window.
            status = await self.client.get_status()
            server_ts = status.get("timestamp", "")
            parsed = _parse_timestamp(server_ts) or datetime.utcnow()
            initial_cutoff = parsed - timedelta(minutes=5)
            self._last_poll = _format_since(initial_cutoff)

            # Seed seen IDs from the current status snapshot so startup backlog
            # doesn't replay forever, while still allowing the recent backlog in.
            for channel in status.get("channel_messages", []):
                for msg in channel.get("messages", []):
                    msg_id = msg.get("id")
                    created_at = _parse_timestamp(msg.get("created_at", ""))
                    if msg_id and created_at and created_at <= initial_cutoff:
                        self._seen_message_ids.add(msg_id)
            for post in status.get("new_wall_posts", []):
                post_id = post.get("id")
                if post_id:
                    self._seen_wall_post_ids.add(post_id)

            logger.info(
                "Terrarium server timestamp: %s, initial since: %s, seeded_messages=%d",
                server_ts, self._last_poll, len(self._seen_message_ids),
            )
        except Exception as e:
            logger.error("Failed to connect to Terrarium: %s", e)
            self._running = False

    async def listen(self) -> AsyncIterator[PerceptionEvent]:
        """Poll Terrarium for new messages and yield them."""
        if not self._running:
            return

        while self._running:
            try:
                sent_since = self._last_poll
                status = await self.client.get_status(since=self._last_poll)
                server_ts = status.get("timestamp", "")
                parsed_server_ts = _parse_timestamp(server_ts) or datetime.utcnow()
                self._last_poll = _format_since(parsed_server_ts)

                new_msgs = status.get("new_messages", [])
                new_walls = status.get("new_wall_posts", [])
                logger.info(
                    "Terrarium poll: sent_since=%s, server_ts=%s, new_messages=%d, new_walls=%d",
                    sent_since, server_ts or self._last_poll, len(new_msgs), len(new_walls),
                )
                if new_msgs:
                    logger.info("First new_message: %s", new_msgs[0])

                # Process new channel messages (flat array — each item is one message)
                for msg in new_msgs:
                    msg_id = msg.get("id", "")
                    if msg_id and msg_id in self._seen_message_ids:
                        continue
                    if msg.get("author_id") == self._my_id:
                        continue

                    channel_name = msg.get("channel_name", "unknown")
                    channel_id = msg.get("channel_id", "")
                    author = msg.get("author_name", "unknown")
                    content = msg.get("content", "")
                    if not content.strip():
                        continue

                    yield PerceptionEvent(
                        source=f"terrarium:{channel_name}",
                        content=content,
                        content_type="text",
                        metadata={
                            "channel_id": channel_id,
                            "channel_name": channel_name,
                            "author_name": author,
                            "author_id": msg.get("author_id", ""),
                            "message_id": msg.get("id", ""),
                            "platform": "terrarium",
                        },
                    )
                    if msg_id:
                        self._seen_message_ids.add(msg_id)
                    logger.info(
                        "Terrarium message from %s in #%s: %s",
                        author, channel_name, content[:60],
                    )

                # Process new wall posts
                for post in status.get("new_wall_posts", []):
                    post_id = post.get("id", "")
                    if post_id and post_id in self._seen_wall_post_ids:
                        continue
                    author = post.get("author_name", "unknown")
                    content = post.get("content", "")
                    if not content.strip() or post.get("author_id") == self._my_id:
                        continue

                    yield PerceptionEvent(
                        source="terrarium:wall",
                        content=f"[Wall post from {author}] {content}",
                        content_type="text",
                        metadata={
                            "author_name": author,
                            "author_id": post.get("author_id", ""),
                            "post_id": post.get("id", ""),
                            "platform": "terrarium",
                            "type": "wall_post",
                        },
                    )
                    if post_id:
                        self._seen_wall_post_ids.add(post_id)

            except Exception as e:
                logger.error("Terrarium poll error: %s", e)

            await asyncio.sleep(self.poll_interval)

    async def stop(self):
        self._running = False
