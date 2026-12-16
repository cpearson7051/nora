from __future__ import annotations

import logging
import re
from datetime import datetime

from nora.memory.store import MemoryStore
from nora.memory.longterm import LongTermMemory
from nora.llm.client import LLMClient

from nora.perception.base import is_owner_source

logger = logging.getLogger(__name__)

VALID_TYPES = ("fact", "event", "preference", "insight", "style")
WATERMARK_KEY = "consolidated_through_id"

CONSOLIDATION_PROMPT = """Below is a recent conversation between Nora (an AI) and the people she talks with. {owner} is the person who built her. Today is {today}.

Write down what is worth remembering later: people and pets, projects, plans and appointments, things that happened, preferences, and how {owner} likes to talk. One memory per line:
TYPE: memory

TYPE is one of: fact, preference, event, insight, style.

The format looks like this (these lines are only an illustration, not about {owner}):
fact: Dana has a cat named Miso
event: Dana had a job interview at a game studio on 2026-11-03
preference: Dana prefers short replies without markdown
style: Dana writes in lowercase and jokes a lot

Rules:
- Each memory must make sense on its own months from now. Use names instead of "the user" or "he", and turn relative dates like "tomorrow" into real dates.
- Only what {owner} or other people actually said. Never record what Nora said, especially about herself.
- Skip routine moments like saying hi or going to bed.
- At most 8 lines. If the conversation is only greetings or small talk with nothing lasting, output only: NONE

Conversation:
{conversation}"""

VERIFY_PROMPT = """Below is a conversation and some candidate memories that were extracted from it. Check each candidate against the conversation. Today is {today}.

SUPPORTED means a person in the conversation said it, or it is plainly visible in how they write (for style memories). Rewording, and turning "tomorrow" into a date, are fine.
UNSUPPORTED means it adds details nobody said, guesses at something nobody stated (for example who made or owns something), comes only from something Nora said or asked, or gets a fact wrong.

Conversation:
{conversation}

Candidates:
{candidates}

For each candidate write one line: its number, a colon, SUPPORTED or UNSUPPORTED, then a few words of reason."""

_VERDICT_NUMBER = re.compile(r"^\s*\W*(\d+)\W")
_VERDICT_WORD = re.compile(r"\b(UNSUPPORTED|SUPPORTED)\b", re.IGNORECASE)


def parse_verdicts(text: str) -> dict[int, bool]:
    """Map candidate number -> supported, from lines like '3: UNSUPPORTED: reason'."""
    verdicts: dict[int, bool] = {}
    for line in text.splitlines():
        number, word = _VERDICT_NUMBER.match(line), _VERDICT_WORD.search(line)
        if number and word:
            verdicts.setdefault(int(number.group(1)), word.group(1).upper() == "SUPPORTED")
    return verdicts


class MemoryConsolidator:
    """Turns new conversation into long-term memories.

    One model call extracts candidate memories; a second checks each candidate
    against the transcript and drops anything nobody actually said, because a
    wrong memory keeps coming back in later prompts. Progress is kept in the
    database, so a restart never re-reads old turns.
    """

    def __init__(
        self,
        store: MemoryStore,
        longterm: LongTermMemory,
        client: LLMClient,
        owner: str = "the user",
        min_new_turns: int = 2,
        max_turns_per_run: int = 40,
        timeout_seconds: float | None = 120,
        verify: bool = True,
        events=None,
    ):
        self.events = events
        self.store = store
        self.longterm = longterm
        self.client = client
        self.owner = owner
        self.min_new_turns = min_new_turns
        self.max_turns_per_run = max_turns_per_run
        self.timeout_seconds = timeout_seconds
        self.verify = verify

    async def consolidate(self) -> int:
        """Process turns since the last run. Returns the number of memories stored."""
        watermark = int(await self.store.get_meta(WATERMARK_KEY, "0"))
        turns = await self.store.get_conversations_after(watermark, limit=self.max_turns_per_run)
        if len(turns) < self.min_new_turns:
            return 0

        lines = []
        for t in turns:
            speaker = "Nora" if t["role"] == "assistant" else self.owner
            if t.get("source") and not is_owner_source(t["source"]):
                speaker = "Nora" if t["role"] == "assistant" else f"Someone on {t['source']}"
            lines.append(f"{speaker}: {t['content']}")

        if self.events:
            self.events.emit("state", state="reflecting", source="background", detail="sorting out what to remember")
        try:
            transcript = "\n".join(lines)
            today = datetime.now().strftime("%A %d %B %Y")
            response = await self.client.generate(
                CONSOLIDATION_PROMPT.format(owner=self.owner, today=today, conversation=transcript),
                system="You pick out what is worth remembering from conversations. Be literal; never guess.",
                temperature=0.2,
                max_tokens=400,
                timeout_seconds=self.timeout_seconds,
                think=False,
            )

            candidates: list[tuple[str, str]] = []
            for line in response.text.strip().splitlines():
                memory_type, sep, content = line.strip().lstrip("-* ").partition(":")
                memory_type = memory_type.strip().lower()
                content = content.strip()
                if sep and memory_type in VALID_TYPES and len(content) >= 10:
                    candidates.append((memory_type, content))

            if not candidates and response.text.strip().upper() != "NONE":
                logger.warning("Consolidation output had no usable lines: %r", response.text[:300])
            if candidates and self.verify:
                candidates = await self._verify(transcript, candidates, today)

        finally:
            if self.events:
                self.events.emit("state", state="idle", source="background", detail="")

        stored = 0
        for memory_type, content in candidates:
            if await self.longterm.is_duplicate(content):
                logger.debug("Skipping duplicate memory: %s", content[:60])
                continue
            await self.longterm.add(content, memory_type, importance=0.6)
            stored += 1
            logger.info("Consolidated memory [%s]: %s", memory_type, content[:80])

        await self.store.set_meta(WATERMARK_KEY, str(max(t["id"] for t in turns)))
        logger.info("Consolidated %d turns into %d memories", len(turns), stored)
        return stored

    async def _verify(
        self, transcript: str, candidates: list[tuple[str, str]], today: str,
    ) -> list[tuple[str, str]]:
        """Keep only candidates the model marks SUPPORTED. A candidate with no
        verdict is dropped: losing a memory is cheaper than keeping a wrong one."""
        numbered = "\n".join(f"{i}. {t}: {c}" for i, (t, c) in enumerate(candidates, 1))
        response = await self.client.generate(
            VERIFY_PROMPT.format(today=today, conversation=transcript, candidates=numbered),
            system="You check extracted memories against a conversation. Be strict: when in doubt, UNSUPPORTED.",
            temperature=0.1,
            max_tokens=500,
            timeout_seconds=self.timeout_seconds,
            think=False,
        )
        verdicts = parse_verdicts(response.text)
        if not verdicts:
            logger.warning("Memory verification gave no usable verdicts: %r", response.text[:300])

        kept = []
        for i, (memory_type, content) in enumerate(candidates, 1):
            if verdicts.get(i, False):
                kept.append((memory_type, content))
            else:
                logger.info("Rejected unsupported memory [%s]: %s", memory_type, content[:80])
        return kept

    async def apply_decay(self):
        """Fade memories that are never retrieved. Scheduled hourly: 0.005/hour
        takes an untouched memory from 1.0 to 0 in about 8 days."""
        await self.store.apply_decay(decay_rate=0.005)
        logger.debug("Applied memory decay")
