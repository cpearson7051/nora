"""Responder plugin for Terrarium channels.

Implements the Responder protocol so it can be registered with OutputRouter.
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


class TerrariumResponder:
    """Sends responses back to Terrarium channels.

    Conforms to the Responder protocol used by OutputRouter.
    The `destination` is a channel name (e.g. "general"),
    resolved to a channel_id via the cached channel map.
    """

    def __init__(self, client):
        self.client = client  # TerrariumClient instance
        self._channel_map: dict[str, str] = {}  # name → id

    async def load_channels(self):
        """Cache channel name → id mapping."""
        try:
            channels = await self.client.get_channels()
            self._channel_map = {ch["name"]: ch["id"] for ch in channels}
            logger.info("Terrarium channels loaded: %s", list(self._channel_map.keys()))
        except Exception as e:
            logger.error("Failed to load Terrarium channels: %s", e)

    async def send(self, destination: str, content: str) -> bool:
        """Send a message to a Terrarium channel.

        Args:
            destination: Channel name (from source string, e.g. "general")
                         or raw channel ID.
            content: Message text to send.
        """
        if not content.strip():
            return False

        # Resolve name → id, or use destination as-is if it looks like an ID
        channel_id = self._channel_map.get(destination, destination)

        try:
            await self.client.send_message(channel_id, content)
            logger.info("Sent to Terrarium %s: %s", destination, content[:60])
            return True
        except Exception as e:
            logger.error("Failed to send to Terrarium %s: %s", destination, e)
            return False
