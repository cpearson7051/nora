"""Decides what becomes an alert. Knows nothing of Discord: bot.py hands it plain records."""
from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from dataclasses import dataclass
from typing import Awaitable, Callable

from .checker import AbuseChecker, CheckFailed
from .records import Alert, Msg
from .rules import ALERT, URGENT, JoinWatch, SpamWatch, describe_age
from .store import ModStore

logger = logging.getLogger(__name__)

MESSAGE_ACTIONS = ("delete", "timeout", "kick", "dismiss")
CONTEXT_LINES = 4
PENDING_MAX = 200
MAX_ATTEMPTS = 3


@dataclass
class _Pending:
    msg: Msg
    earlier: list[Msg]
    attempts: int = 0


class ModWatch:
    def __init__(self, cfg, store: ModStore, notify: Callable[[Alert], Awaitable[None]],
                 checker: AbuseChecker | None = None, clock: Callable[[], float] = time.time):
        self.cfg = cfg
        self.store = store
        self.notify = notify
        self.checker = checker
        self.clock = clock
        self.joins = JoinWatch(cfg.new_account_days, cfg.raid_joins, cfg.raid_window_seconds)
        self.spam = SpamWatch(cfg.flood_repeats, cfg.flood_window_seconds, cfg.mass_mentions)
        self.pending: deque[_Pending] = deque(maxlen=PENDING_MAX)
        self.context: dict[int, deque[Msg]] = {}
        self._wake = asyncio.Event()
        self._raid_until: dict[int, float] = {}

    # -- joins ------------------------------------------------------------------

    async def on_join(self, guild_id: int, guild_name: str, user_id: int, user_name: str,
                      account_age_seconds: float) -> None:
        now = self.clock()
        flags = self.joins.check(guild_id, account_age_seconds, now)
        for f in flags:
            if f.kind == "raid":
                self._raid_until[guild_id] = now + self.cfg.raid_window_seconds
                await self.notify(Alert(
                    "raid", URGENT, guild_id, guild_name, "Possible raid",
                    [f.reason, "Join alerts are paused for a minute. Discord's own raid protection is under"
                               " Server Settings → Safety Setup."],
                ))
            else:
                self.store.add_flag(guild_id, user_id, user_name, f.kind, f.severity, f.reason, ts=now)

        if now < self._raid_until.get(guild_id, 0):
            return
        worries = [f for f in flags if f.kind != "raid"]
        severity = max((f.severity for f in worries), default=0)
        if not self.cfg.alert_joins and severity < ALERT:
            return
        lines = [f.reason for f in worries] or [f"account is {describe_age(account_age_seconds)} old"]
        await self.notify(Alert(
            "join", severity, guild_id, guild_name, f"{user_name} joined", lines,
            user_id=user_id, user_name=user_name,
            actions=("timeout", "kick", "dismiss") if worries else (),
        ))

    # -- messages ---------------------------------------------------------------

    async def on_message(self, msg: Msg) -> None:
        earlier = self.context.setdefault(msg.channel_id, deque(maxlen=CONTEXT_LINES))
        flags = [] if msg.edited else self.spam.check(
            msg.guild_id, msg.author_id, msg.content, msg.mentions, msg.ts, msg.new_member,
        )
        for f in flags:
            self.store.add_flag(msg.guild_id, msg.author_id, msg.author_name, f.kind, f.severity, f.reason,
                                msg.channel_id, msg.message_id, msg.content, ts=msg.ts)
        loud = [f for f in flags if f.severity >= ALERT]
        if loud:
            await self._message_alert(msg, loud[0].kind, max(f.severity for f in loud), [f.reason for f in loud])
        elif self.checker and msg.content.strip() and not self._already_pending(msg):
            self.pending.append(_Pending(msg, list(earlier)))
            if len(self.pending) >= self.cfg.check_batch_max:
                self._wake.set()
        if not msg.edited:
            earlier.append(msg)

    def _already_pending(self, msg: Msg) -> bool:
        """A flood of the same text from one person needs checking once."""
        text = msg.content.strip().lower()
        return any(p.msg.author_id == msg.author_id and p.msg.content.strip().lower() == text
                   for p in self.pending)

    async def on_automod(self, guild_id: int, guild_name: str, user_id: int, user_name: str,
                         channel_name: str, content: str, matched: str, action: str) -> None:
        reason = f"AutoMod {action}" + (f" (matched “{matched}”)" if matched else "")
        self.store.add_flag(guild_id, user_id, user_name, "automod", ALERT, reason, content=content)
        where = f" in #{channel_name}" if channel_name else ""
        await self.notify(Alert(
            "automod", ALERT, guild_id, guild_name, f"AutoMod caught {user_name}{where}",
            [reason, self._strikes_line(guild_id, user_id)], user_id=user_id, user_name=user_name,
            quote=content, actions=("timeout", "kick", "dismiss"),
        ))

    async def _message_alert(self, msg: Msg, kind: str, severity: int, reasons: list[str]) -> None:
        lines = reasons + [self._strikes_line(msg.guild_id, msg.author_id)]
        if kind == "self_harm":
            lines.append("They may need support rather than moderation.")
        await self.notify(Alert(
            kind, severity, msg.guild_id, msg.guild_name, f"{msg.author_name} in #{msg.channel_name}",
            [line for line in lines if line], user_id=msg.author_id, user_name=msg.author_name,
            channel_id=msg.channel_id, message_id=msg.message_id, quote=msg.content, jump_url=msg.jump_url,
            actions=("dismiss",) if kind == "self_harm" else MESSAGE_ACTIONS,
        ))

    def _strikes_line(self, guild_id: int, user_id: int) -> str:
        """Earlier alerts about this person; the flag just recorded is the one being shown."""
        earlier = self.store.count_flags(guild_id, user_id, days=30, min_severity=ALERT, now=self.clock()) - 1
        if earlier <= 0:
            return ""
        return f"{earlier} earlier alert{'s' if earlier != 1 else ''} in the last 30 days"

    # -- the abuse check --------------------------------------------------------

    async def run(self, stop: asyncio.Event | None = None) -> None:
        """Check what has piled up: every check_interval_seconds, or sooner when a batch is full."""
        stop = stop or asyncio.Event()
        while not stop.is_set():
            try:
                await asyncio.wait_for(self._wake.wait(), self.cfg.check_interval_seconds)
            except asyncio.TimeoutError:
                pass
            self._wake.clear()
            try:
                await self.check_pending()
            except Exception:
                logger.exception("Abuse check pass failed")

    async def check_pending(self) -> None:
        while self.pending and self.checker:
            batch = [self.pending.popleft() for _ in range(min(self.cfg.check_batch_max, len(self.pending)))]
            try:
                verdicts = await self.checker.check([(p.msg, p.earlier) for p in batch])
            except CheckFailed as e:
                retry = [p for p in batch if p.attempts + 1 < MAX_ATTEMPTS]
                for p in retry:
                    p.attempts += 1
                logger.warning("Abuse check failed (%s); %d messages wait for the next pass, %d dropped",
                               e, len(retry), len(batch) - len(retry))
                # Oldest first; if the queue is full the oldest fall off.
                self.pending = deque(retry + list(self.pending), maxlen=PENDING_MAX)
                return
            for p, verdict in zip(batch, verdicts):
                if verdict is None or verdict.severity == 0:
                    continue
                msg = p.msg
                kind = "self_harm" if verdict.category == "self_harm" else "abuse"
                reason = f"{verdict.category.replace('_', ' ')}: {verdict.reason}"
                self.store.add_flag(msg.guild_id, msg.author_id, msg.author_name, kind, verdict.severity, reason,
                                    msg.channel_id, msg.message_id, msg.content, ts=msg.ts)
                if verdict.severity >= self.cfg.alert_min_severity:
                    await self._message_alert(msg, kind, verdict.severity, [reason])
