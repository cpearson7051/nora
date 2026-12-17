"""Mechanical checks: counting and matching, no model call and no Discord library."""
from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass

# Severity, shared with the abuse check:
#   0 fine · 1 worth noting, not worth a ping · 2 alert · 3 urgent
NOTE, ALERT, URGENT = 1, 2, 3

INVITE_RE = re.compile(r"(?:discord(?:app)?\.com/invite|discord\.gg)/[\w-]+", re.IGNORECASE)


@dataclass
class Flag:
    kind: str       # new_account | raid | flood | mass_mention | invite
    severity: int
    reason: str


def describe_age(seconds: float) -> str:
    if seconds < 3600:
        return f"{max(1, int(seconds // 60))} min"
    if seconds < 86400:
        return f"{int(seconds // 3600)} h"
    return f"{int(seconds // 86400)} days"


class JoinWatch:
    """New accounts, and many joins at once (a raid)."""

    def __init__(self, new_account_days: float = 7, raid_joins: int = 5, raid_window_seconds: float = 60):
        self.new_account_seconds = new_account_days * 86400
        self.raid_joins = raid_joins
        self.raid_window = raid_window_seconds
        self._joins: dict[int, deque[float]] = {}
        self._raid_until: dict[int, float] = {}

    def check(self, guild_id: int, account_age_seconds: float, now: float) -> list[Flag]:
        flags = []
        if account_age_seconds < self.new_account_seconds:
            severity = ALERT if account_age_seconds < 86400 else NOTE
            flags.append(Flag("new_account", severity, f"account is {describe_age(account_age_seconds)} old"))

        joins = self._joins.setdefault(guild_id, deque())
        joins.append(now)
        while joins and joins[0] < now - self.raid_window:
            joins.popleft()
        # One raid alert per window, not one per joiner.
        if self.raid_joins > 0 and len(joins) >= self.raid_joins and now >= self._raid_until.get(guild_id, 0):
            self._raid_until[guild_id] = now + self.raid_window
            flags.append(Flag("raid", URGENT, f"{len(joins)} joins in the last {int(self.raid_window)} s"))
        return flags


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower()).strip()


class SpamWatch:
    """The same message over and over, mass mentions, and invite links from newcomers."""

    def __init__(self, flood_repeats: int = 4, flood_window_seconds: float = 30, mass_mentions: int = 5):
        self.flood_repeats = flood_repeats
        self.flood_window = flood_window_seconds
        self.mass_mentions = mass_mentions
        self._recent: dict[tuple[int, int], deque[tuple[float, str]]] = {}
        self._flood_until: dict[tuple[int, int], float] = {}

    def check(self, guild_id: int, user_id: int, content: str, mentions: int,
              now: float, new_member: bool = False) -> list[Flag]:
        flags = []
        if self.mass_mentions > 0 and mentions >= self.mass_mentions:
            flags.append(Flag("mass_mention", ALERT, f"mentioned {mentions} people or roles in one message"))

        if INVITE_RE.search(content):
            if new_member:
                flags.append(Flag("invite", ALERT, "posted an invite to another server within a day of joining"))
            else:
                flags.append(Flag("invite", NOTE, "posted an invite to another server"))

        key = (guild_id, user_id)
        if len(self._recent) > 5000:  # forget people who have gone quiet
            for k in [k for k, d in self._recent.items() if not d or d[-1][0] < now - self.flood_window]:
                del self._recent[k]
        recent = self._recent.setdefault(key, deque())
        text = _normalize(content)
        recent.append((now, text))
        while recent and recent[0][0] < now - self.flood_window:
            recent.popleft()
        if text and self.flood_repeats > 0 and now >= self._flood_until.get(key, 0):
            same = sum(1 for _, t in recent if t == text)
            if same >= self.flood_repeats:
                self._flood_until[key] = now + self.flood_window
                flags.append(Flag("flood", ALERT,
                                  f"sent the same message {same} times in {int(self.flood_window)} s"))
        return flags
