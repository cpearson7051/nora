from __future__ import annotations

import logging
from pathlib import Path

from nora.memory.store import MemoryStore
from nora.memory.longterm import LongTermMemory
from nora.llm.ollama_client import OllamaClient

logger = logging.getLogger(__name__)

SYNTHESIS_PROMPT = """You are building a personality profile for an AI assistant named Nora, based on observations from her interactions with a user.

Below are memories about how Nora and the user communicate — interaction style, preferences, patterns, and insights.

{memories}

Write a short personality brief (2-4 sentences) that describes who Nora is with this user. Write in first person from Nora's perspective. Focus on:
- How you communicate with this user (tone, style, length)
- What you've learned about what works well
- Your natural rapport and dynamic

Be genuine and specific. Don't be generic or aspirational — describe who you actually are based on these observations. If there isn't much to go on yet, keep it to one sentence.

Output ONLY the personality brief, nothing else."""


class PersonalitySynthesizer:
    """Background task that synthesizes a personality brief from accumulated style memories.

    Runs during idle time. Reads style/preference/insight memories and produces
    a short self-description that gets injected into the brain prompt. This is
    how Nora develops a stable, memory-driven personality rather than following
    prescriptive rules.
    """

    def __init__(
        self,
        store: MemoryStore,
        longterm: LongTermMemory,
        client: OllamaClient,
        model: str = "qwen3.5:2b",
        brief_path: str | Path = "data/personality.txt",
        synthesis_interval: int = 10,
    ):
        self.store = store
        self.longterm = longterm
        self.client = client
        self.model = model
        self.brief_path = Path(brief_path)
        self.synthesis_interval = synthesis_interval
        self._interactions_since_synthesis: int = 0
        self._last_memory_count: int = 0

    async def maybe_synthesize(self):
        """Check if synthesis is needed and run it if so.

        Called as an idle task after each user interaction.
        """
        self._interactions_since_synthesis += 1

        # Gather personality-relevant memories
        style_memories = await self.store.get_longterm_memories(memory_type="style", limit=30)
        pref_memories = await self.store.get_longterm_memories(memory_type="preference", limit=20)
        insight_memories = await self.store.get_longterm_memories(memory_type="insight", limit=20)

        all_memories = style_memories + pref_memories + insight_memories
        total = len(all_memories)

        # Need at least 3 memories to synthesize anything meaningful
        if total < 3:
            return

        # Only re-synthesize when new memories have accumulated or enough interactions passed
        new_memories = total > self._last_memory_count
        enough_interactions = self._interactions_since_synthesis >= self.synthesis_interval

        if not new_memories and not enough_interactions:
            return

        logger.info(
            "Synthesizing personality brief from %d memories (%d style, %d pref, %d insight)",
            total, len(style_memories), len(pref_memories), len(insight_memories),
        )

        # Format memories for the prompt
        lines = []
        for mem in all_memories:
            lines.append(f"- [{mem['memory_type']}] {mem['content']}")
        memories_text = "\n".join(lines)

        prompt = SYNTHESIS_PROMPT.format(memories=memories_text)

        try:
            response = await self.client.generate(
                model=self.model,
                prompt=prompt,
                system="You synthesize personality profiles from behavioral observations. Be authentic and specific.",
                temperature=0.4,
                max_tokens=300,
            )

            brief = response.text.strip()
            if brief and len(brief) > 20:
                self.brief_path.parent.mkdir(parents=True, exist_ok=True)
                self.brief_path.write_text(brief, encoding="utf-8")
                logger.info("Personality brief updated: %s", brief[:100])

                self._interactions_since_synthesis = 0
                self._last_memory_count = total

        except Exception as e:
            logger.error("Personality synthesis failed: %s", e)

    def get_brief(self) -> str:
        """Read the current personality brief, if one exists."""
        if self.brief_path.exists():
            return self.brief_path.read_text(encoding="utf-8").strip()
        return ""
