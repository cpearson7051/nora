from __future__ import annotations

import logging
from pathlib import Path

from nora.memory.store import MemoryStore
from nora.llm.client import LLMClient

logger = logging.getLogger(__name__)

PERSONALITY_TYPES = ("style", "preference", "insight")
COUNT_KEY = "personality_memory_count"

SYNTHESIS_PROMPT = """You are Nora, an AI that lives on {owner}'s machine. Below are things you've noticed about how your conversations go.

{memories}
{current}
Write a short note to yourself (2-4 sentences, first person) about how you are with the people you talk to, mostly {owner}: tone, length, humor, what lands and what doesn't. Be specific and grounded in the observations; don't invent traits. If there isn't much to go on, one sentence is fine.

Output only the note."""


class PersonalitySynthesizer:
    """Keeps data/personality.txt: a short self-description built from style,
    preference and insight memories. Regenerated with one model call, only after
    enough new observations have piled up."""

    def __init__(
        self,
        store: MemoryStore,
        client: LLMClient,
        brief_path: str | Path = "data/personality.txt",
        owner: str = "the user",
        min_new_memories: int = 5,
        timeout_seconds: float | None = 120,
        events=None,
    ):
        self.events = events
        self.store = store
        self.client = client
        self.brief_path = Path(brief_path)
        self.owner = owner
        self.min_new_memories = min_new_memories
        self.timeout_seconds = timeout_seconds

    async def maybe_synthesize(self) -> bool:
        """Regenerate the brief if enough new observations exist. Returns True if it did."""
        total = await self.store.count_longterm(PERSONALITY_TYPES)
        if total < 3:
            return False
        last = int(await self.store.get_meta(COUNT_KEY, "0"))
        if self.brief_path.exists() and total - last < self.min_new_memories:
            return False

        memories = []
        for memory_type, limit in (("style", 30), ("preference", 20), ("insight", 20)):
            memories += await self.store.get_longterm_memories(memory_type=memory_type, limit=limit)
        current = self.get_brief()
        prompt = SYNTHESIS_PROMPT.format(
            owner=self.owner,
            memories="\n".join(f"- {m['content']}" for m in memories),
            current=f"\nYour current note (update it rather than starting over):\n{current}\n" if current else "",
        )

        logger.info("Synthesizing personality brief from %d memories", len(memories))
        if self.events:
            self.events.emit("state", state="reflecting", source="background", detail="updating her self-description")
        try:
            response = await self.client.generate(
                prompt,
                system="You write brief, honest self-descriptions grounded in observations.",
                temperature=0.4,
                max_tokens=300,
                timeout_seconds=self.timeout_seconds,
                think=False,
            )
        finally:
            if self.events:
                self.events.emit("state", state="idle", source="background", detail="")
        brief = response.text.strip()
        if len(brief) <= 20:
            return False
        self.brief_path.parent.mkdir(parents=True, exist_ok=True)
        self.brief_path.write_text(brief, encoding="utf-8")
        await self.store.set_meta(COUNT_KEY, str(total))
        logger.info("Personality brief updated: %s", brief[:100])
        return True

    def get_brief(self) -> str:
        if self.brief_path.exists():
            return self.brief_path.read_text(encoding="utf-8").strip()
        return ""
