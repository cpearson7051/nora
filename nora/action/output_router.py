"""Generic output router — sends responses to the correct destination.

Any communication channel (CLI, Terrarium, Discord, Slack, etc.) can be
plugged in by registering a Responder with a source prefix.

CLI console output is always shown regardless — the router handles
*additional* delivery to external platforms.
"""
from __future__ import annotations

import logging
from typing import Protocol, runtime_checkable

logger = logging.getLogger(__name__)


@runtime_checkable
class Responder(Protocol):
    """Interface for any output destination.

    Implementations just need an async send() method.
    The `destination` is the source-specific part after the prefix,
    e.g. for source "terrarium:general", destination is "general".
    """

    async def send(self, destination: str, content: str) -> bool: ...


class OutputRouter:
    """Routes responses to external platforms based on event source.

    Register responders with a prefix:
        router.register("terrarium", terrarium_responder)
        router.register("discord", discord_responder)

    When routing, the source string is split on ":" —
    the prefix selects the responder, and the remainder
    becomes the destination:
        "terrarium:general"  → terrarium_responder.send("general", content)
        "discord:12345"      → discord_responder.send("12345", content)
        "cli"                → no external send (console already handled)
    """

    def __init__(self):
        self._responders: dict[str, Responder] = {}

    def register(self, prefix: str, responder: Responder):
        """Register a responder for a source prefix."""
        self._responders[prefix] = responder
        logger.info("Output router: registered '%s' responder", prefix)

    async def send(self, source: str, content: str) -> bool:
        """Route content to the appropriate responder.

        Returns True if content was sent externally, False if no
        responder matched (i.e. CLI-only).
        """
        if not content or not content.strip():
            return False

        prefix, _, destination = source.partition(":")
        responder = self._responders.get(prefix)

        if responder is None:
            return False

        try:
            return await responder.send(destination, content)
        except Exception as e:
            logger.error("Router send failed for %s: %s", source, e)
            return False

    def has_responder(self, source: str) -> bool:
        """Check if an external responder exists for this source."""
        prefix = source.split(":")[0]
        return prefix in self._responders
