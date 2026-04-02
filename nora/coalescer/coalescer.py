from __future__ import annotations

import logging

from nora.memory.working import WorkingMemory
from nora.memory.recent import RecentMemory
from nora.memory.longterm import LongTermMemory
from nora.memory.relationship import RelationshipMemory
from nora.memory.personality import PersonalitySynthesizer

logger = logging.getLogger(__name__)


class Coalescer:
    """Deterministic context assembler — no LLM, just smart Python.

    Gathers parsed data, memory, and conversation history into a structured
    context block for the brain. Manages what gets included based on
    available content (no padding with empty sections).
    """

    def __init__(
        self,
        recent: RecentMemory,
        longterm: LongTermMemory,
        relationships: RelationshipMemory,
        personality: PersonalitySynthesizer | None = None,
    ):
        self.recent = recent
        self.longterm = longterm
        self.relationships = relationships
        self.personality = personality

    async def coalesce(
        self,
        user_input: str,
        parsed_data: dict[str, dict[str, str]],
        working: WorkingMemory,
        entity: str = "user",
        source: str | None = None,
    ) -> dict[str, str]:
        """Gather all context and return as a dict of named sections.

        Args:
            source: If set, filter recent memory to this source only
                    (e.g. 'cli', 'terrarium:general').
        """

        # Format parsed data compactly
        parsed_lines = []
        for parser_name, data in parsed_data.items():
            if "error" in data:
                continue
            for k, v in data.items():
                parsed_lines.append(f"{k}: {v}")
        parsed_str = "\n".join(parsed_lines) if parsed_lines else ""

        # Gather memory context — filter by source to prevent context bleed
        recent_context = await self.recent.to_context_string(source=source)

        # Expand the memory query using parsed entities/topics
        memory_query = self._build_memory_query(user_input, parsed_data)
        memory_context = await self.longterm.to_context_string(memory_query)

        # Deduplicate memories that already appear in recent history
        if recent_context and memory_context:
            memory_context = self._deduplicate(recent_context, memory_context)

        relationship_context = await self.relationships.to_context_string(entity)
        working_context = working.to_context_string()
        specialist_context = working.specialist_context_string()

        # Personality brief — synthesized from accumulated style/preference memories
        personality_context = ""
        if self.personality:
            personality_context = self.personality.get_brief()

        context = {
            "parsed_data": parsed_str,
            "recent_context": recent_context,
            "memory_context": memory_context,
            "relationship_context": relationship_context,
            "working_context": working_context,
            "specialist_context": specialist_context,
            "personality_context": personality_context,
        }

        logger.debug(
            "Coalesced context: %d chars total, sections: %s",
            sum(len(v) for v in context.values()),
            {k: len(v) for k, v in context.items() if v},
        )

        return context

    def _build_memory_query(
        self, user_input: str, parsed_data: dict[str, dict[str, str]]
    ) -> str:
        """Build an expanded query for longterm memory search using parsed data."""
        query_parts = [user_input]

        # Add entities from the entity parser for broader recall
        entity_data = parsed_data.get("entity", {})
        for key in ("people", "technologies", "facts", "references"):
            val = entity_data.get(key, "")
            if val and val.lower() not in ("none", "n/a", ""):
                query_parts.append(val)

        # Add topic from intent parser
        intent_data = parsed_data.get("intent", {})
        topic = intent_data.get("topic", "")
        if topic and topic.lower() not in ("none", "general", ""):
            query_parts.append(topic)

        return " ".join(query_parts)

    def _deduplicate(self, recent: str, memories: str) -> str:
        """Remove memory lines whose content appears verbatim in recent history."""
        recent_lower = recent.lower()
        kept = []
        for line in memories.splitlines():
            # Extract content after the [type] marker
            bracket_end = line.find("]")
            if bracket_end >= 0:
                content = line[bracket_end + 1:].strip().lower()
            else:
                content = line.strip().lower()

            # Keep if the core content isn't found verbatim in recent history
            if content and content not in recent_lower:
                kept.append(line)

        return "\n".join(kept)
