from __future__ import annotations

import logging
import os
from datetime import datetime

from nora.memory.working import WorkingMemory
from nora.memory.recent import RecentMemory
from nora.memory.longterm import LongTermMemory
from nora.memory.relationship import RelationshipMemory
from nora.memory.personality import PersonalitySynthesizer

logger = logging.getLogger(__name__)


def describe_source(source: str) -> str:
    if source == "cli":
        return "in the terminal"
    if source == "app":
        return "in the Nora app"
    platform, _, channel = source.partition(":")
    return f"on {platform}" + (f" #{channel}" if channel else "")


class Coalescer:
    """Deterministic context assembler (no LLM).

    Produces the brain's context sections and the prior conversation turns for
    one source, so platforms don't bleed into each other.
    """

    def __init__(
        self,
        recent: RecentMemory,
        longterm: LongTermMemory,
        relationships: RelationshipMemory,
        personality: PersonalitySynthesizer | None = None,
        owner: str = "your user",
    ):
        self.recent = recent
        self.longterm = longterm
        self.relationships = relationships
        self.personality = personality
        self.owner = owner

    async def gather(
        self,
        user_input: str,
        working: WorkingMemory,
        entity: str,
        source: str = "cli",
        goal_context: str = "",
    ) -> tuple[dict[str, str], list[dict]]:
        """Return (context sections, prior turns as role/content dicts).

        Call this before storing the new message, so it isn't in the history twice.
        """
        history = await self.recent.get_turns(source=source)

        # Search memory with the new message plus the previous user turn, so
        # short follow-ups ("he showed up at 11:58") still find their topic.
        last_user = next((t["content"] for t in reversed(history) if t["role"] == "user"), "")
        memory_context = await self.longterm.to_context_string(f"{user_input}\n{last_user}".strip())

        who = self.owner if entity == "user" else entity
        now = datetime.now().strftime("%a %d %b %Y, %H:%M")
        sections = {
            "now": f"{now}. Talking with {who} {describe_source(source)}.\nWorking directory: {os.getcwd()}",
            "personality_context": self.personality.get_brief() if self.personality else "",
            "memory_context": memory_context,
            "relationship_context": await self.relationships.to_context_string(entity),
            "goal_context": goal_context,
            "specialist_context": working.specialist_context_string(),
            "working_context": working.notes_string(),
        }

        logger.debug(
            "Gathered context: %d prior turns, sections %s",
            len(history), {k: len(v) for k, v in sections.items() if v},
        )
        return sections, history
