"""Plain records passed between the Discord side and the watch, so the watch never imports discord."""
from __future__ import annotations

from dataclasses import dataclass, field

from .rules import ALERT, URGENT


@dataclass
class Msg:
    guild_id: int
    guild_name: str
    channel_id: int
    channel_name: str
    message_id: int
    author_id: int
    author_name: str
    content: str
    ts: float
    mentions: int = 0
    new_member: bool = False     # joined the server less than a day ago
    jump_url: str = ""
    edited: bool = False


@dataclass
class Alert:
    kind: str                    # join | raid | abuse | self_harm | flood | mass_mention | invite | automod
    severity: int
    guild_id: int
    guild_name: str
    title: str
    lines: list[str] = field(default_factory=list)
    user_id: int = 0
    user_name: str = ""
    channel_id: int = 0
    message_id: int = 0
    quote: str = ""
    jump_url: str = ""
    actions: tuple[str, ...] = ()   # buttons, from: delete, timeout, kick, dismiss

    @property
    def ping(self) -> bool:
        return self.severity >= ALERT

    @property
    def urgent(self) -> bool:
        return self.severity >= URGENT

    def summary(self) -> str:
        """One line for Nora's own window."""
        text = self.title
        if self.lines:
            text += ": " + "; ".join(self.lines[:2])
        return f"{self.guild_name} · {text}"
