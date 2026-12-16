from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import AsyncIterator


# Sources where the person talking is the owner: the terminal, and the Nora app
# (which authenticates with the owner's token).
OWNER_SOURCES = frozenset({"cli", "app"})


def is_owner_source(source: str) -> bool:
    return source in OWNER_SOURCES


@dataclass
class PerceptionEvent:
    """Unified format for all inputs into the system."""

    source: str                     # 'cli', 'file', 'action_result', 'api', etc.
    content: str                    # Raw text content
    content_type: str = "text"      # 'text', 'image', 'audio', 'command_output'
    metadata: dict = field(default_factory=dict)
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


class InputPlugin(ABC):
    """Base class for all input sources."""

    name: str = "base"

    @abstractmethod
    async def listen(self) -> AsyncIterator[PerceptionEvent]:
        """Yield perception events as they arrive."""
        ...

    async def start(self):
        """Optional setup hook."""
        pass

    async def stop(self):
        """Optional teardown hook."""
        pass
