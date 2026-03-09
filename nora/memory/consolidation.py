from __future__ import annotations

import logging
from nora.memory.store import MemoryStore
from nora.memory.longterm import LongTermMemory
from nora.llm.ollama_client import OllamaClient

logger = logging.getLogger(__name__)

CONSOLIDATION_PROMPT = """Review these recent conversation turns and extract any important information worth remembering long-term.

For each memory worth saving, output one line in this format:
TYPE: content

Where TYPE is one of:
- fact: Something learned about the user or their world (e.g., "User works at Acme Corp")
- preference: A stated or implied preference (e.g., "User prefers Python over JavaScript")
- event: Something that happened (e.g., "User deployed v2.0 of their app")
- insight: A pattern or understanding about the user (e.g., "User tends to work late at night")
- style: How we communicate — tone, format preferences, interaction patterns (e.g., "User prefers concise responses without heavy formatting", "Conversations are casual and technical", "User doesn't use emojis")

Rules:
- Only extract genuinely important or useful information
- Each memory should be a self-contained statement that makes sense without context
- Do not extract trivial greetings or small talk
- Pay attention to HOW the user communicates, not just WHAT they say — style observations help shape future interactions
- If nothing is worth saving, output: NONE

Recent conversation:
{conversation}"""


class MemoryConsolidator:
    """Background process that consolidates recent memories into long-term storage."""

    def __init__(
        self,
        store: MemoryStore,
        longterm: LongTermMemory,
        client: OllamaClient,
        model: str = "qwen3.5:2b",
    ):
        self.store = store
        self.longterm = longterm
        self.client = client
        self.model = model
        self._last_consolidated_id: int = 0

    async def consolidate(self):
        """Review recent conversations and extract important memories."""
        recent = await self.store.get_recent_conversations(limit=20)
        if len(recent) < 2:
            return

        # Only process turns after the last consolidation watermark
        new_turns = [t for t in recent if t["id"] > self._last_consolidated_id]
        if len(new_turns) < 2:
            return

        # Format only new turns
        conv_lines = []
        for turn in new_turns:
            conv_lines.append(f"{turn['role']}: {turn['content']}")
        conversation = "\n".join(conv_lines)

        prompt = CONSOLIDATION_PROMPT.format(conversation=conversation)

        try:
            response = await self.client.generate(
                model=self.model,
                prompt=prompt,
                system="You extract important facts and memories from conversations. Be selective — only save what matters.",
                temperature=0.3,
                max_tokens=300,
            )

            text = response.text.strip()
            if text.upper() == "NONE":
                self._last_consolidated_id = max(t["id"] for t in new_turns)
                return

            for line in text.splitlines():
                line = line.strip()
                if ":" not in line:
                    continue
                memory_type, _, content = line.partition(":")
                memory_type = memory_type.strip().lower()
                content = content.strip()

                if memory_type not in ("fact", "event", "preference", "insight", "style"):
                    continue
                if not content or len(content) < 10:
                    continue

                # Check for duplicates against existing memories
                existing = await self.longterm.search(content, top_k=1)
                if existing and existing[0].get("distance", 1.0) < 0.15:
                    logger.debug("Skipping duplicate memory: %s", content[:60])
                    continue

                await self.longterm.add(content, memory_type, importance=0.6)
                logger.info("Consolidated memory [%s]: %s", memory_type, content[:80])

            # Update watermark after successful consolidation
            self._last_consolidated_id = max(t["id"] for t in new_turns)

        except Exception as e:
            logger.error("Consolidation failed: %s", e)

    async def apply_decay(self):
        """Apply decay to all long-term memories."""
        await self.store.apply_decay(decay_rate=0.005)
        logger.debug("Applied memory decay")
