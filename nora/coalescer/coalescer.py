from __future__ import annotations

import logging

from nora.memory.working import WorkingMemory
from nora.memory.recent import RecentMemory
from nora.memory.longterm import LongTermMemory
from nora.memory.relationship import RelationshipMemory
from nora.memory.personality import PersonalitySynthesizer
from nora.memory.graph import GraphMemory
from nora.memory.graph_longterm import GraphLongTermMemory

logger = logging.getLogger(__name__)


# Header used when appending the legacy long-term fallback to the graph context.
_FALLBACK_HEADER = "Other related notes:"


class Coalescer:
    """Deterministic context assembler — no LLM, just smart Python.

    Gathers parsed data, memory, and conversation history into a structured
    context block for the brain. Manages what gets included based on
    available content (no padding with empty sections).

    Phase 3 dual-read: if `graph_longterm` is provided, graph recall becomes
    the primary memory source. The legacy `longterm` recall is appended as a
    bounded fallback (≤ ``old_longterm_fallback_ratio`` of the combined memory
    block) unless graph returned a high-confidence direct match — in which
    case the fallback is skipped entirely. When `graph_longterm` is None, the
    coalescer falls back to legacy-only behavior so the rest of the system
    keeps working during migration.
    """

    def __init__(
        self,
        recent: RecentMemory,
        relationships: RelationshipMemory,
        longterm: LongTermMemory | None = None,
        graph_longterm: GraphLongTermMemory | None = None,
        graph: GraphMemory | None = None,
        personality: PersonalitySynthesizer | None = None,
        *,
        graph_recall_hops: int = 1,
        old_longterm_fallback: bool = True,
        old_longterm_fallback_ratio: float = 0.2,
        graph_high_conf_threshold: float = 0.6,
    ):
        self.recent = recent
        self.relationships = relationships
        self.longterm = longterm
        self.graph_longterm = graph_longterm
        self.graph = graph
        self.personality = personality

        self.graph_recall_hops = graph_recall_hops
        self.old_longterm_fallback = old_longterm_fallback
        self.old_longterm_fallback_ratio = max(0.0, min(0.5, old_longterm_fallback_ratio))
        self.graph_high_conf_threshold = graph_high_conf_threshold

    async def coalesce(
        self,
        user_input: str,
        parsed_data: dict[str, dict[str, str]],
        working: WorkingMemory,
        entity: str = "user",
        source: str | None = None,
    ) -> dict[str, str]:
        """Gather all context and return as a dict of named sections."""

        # Format parsed data compactly
        parsed_lines = []
        for parser_name, data in parsed_data.items():
            if "error" in data:
                continue
            for k, v in data.items():
                parsed_lines.append(f"{k}: {v}")
        parsed_str = "\n".join(parsed_lines) if parsed_lines else ""

        # Recent memory — filtered by source so e.g. CLI doesn't bleed into Terrarium.
        recent_context = await self.recent.to_context_string(source=source)

        memory_query = self._build_memory_query(user_input, parsed_data)
        memory_context = await self._build_memory_context(memory_query)

        if recent_context and memory_context:
            memory_context = self._deduplicate(recent_context, memory_context)

        relationship_context = await self.relationships.to_context_string(entity)
        working_context = working.to_context_string()
        specialist_context = working.specialist_context_string()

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

    # ------------------------------------------------------------------
    # Memory recall: graph (primary) + legacy (fallback)
    # ------------------------------------------------------------------

    async def _build_memory_context(self, query: str) -> str:
        graph_text = ""
        graph_hit = False
        graph_high_conf = False

        if self.graph_longterm is not None:
            try:
                result = await self.graph_longterm.search(
                    query, hops=self.graph_recall_hops
                )
            except Exception as e:
                logger.warning("graph recall failed: %s", e)
                result = None

            if result and result.get("seeds"):
                graph_hit = True
                graph_text = result.get("context", "") or ""
                top_score = result["seeds"][0].get("_score", 0.0)
                top_mentioned = result["seeds"][0].get("_mentioned", False)
                graph_high_conf = top_mentioned or top_score >= self.graph_high_conf_threshold

        if graph_hit and graph_high_conf:
            return graph_text

        old_text = ""
        should_fall_back = (
            self.longterm is not None
            and self.old_longterm_fallback
            and not graph_high_conf
        )
        if should_fall_back:
            try:
                old_text = await self.longterm.to_context_string(query) or ""
            except Exception as e:
                logger.warning("legacy longterm recall failed: %s", e)
                old_text = ""

        return self._merge_memory_texts(graph_text, old_text)

    def _merge_memory_texts(self, graph_text: str, old_text: str) -> str:
        graph_text = (graph_text or "").strip()
        old_text = (old_text or "").strip()

        if not graph_text and not old_text:
            return ""
        if not graph_text:
            return old_text
        if not old_text:
            return graph_text

        # Cap the legacy fallback to old_longterm_fallback_ratio of the
        # combined block. With ratio = 0.2 the cap is 25% of graph length,
        # which keeps the merged ratio at 0.2 exactly.
        ratio = self.old_longterm_fallback_ratio
        if ratio <= 0:
            return graph_text
        cap_chars = max(0, int((ratio / (1 - ratio)) * len(graph_text)))
        if cap_chars == 0:
            return graph_text

        truncated = self._truncate_lines(old_text, cap_chars)
        if not truncated:
            return graph_text
        return f"{graph_text}\n\n{_FALLBACK_HEADER}\n{truncated}"

    @staticmethod
    def _truncate_lines(text: str, max_chars: int) -> str:
        """Keep whole lines until the char budget is exhausted.

        If the budget is too tight to fit any full line, fall back to a hard
        char cut so the fallback section is still represented (instead of
        disappearing silently).
        """
        if len(text) <= max_chars:
            return text
        lines = text.splitlines()
        kept: list[str] = []
        running = 0
        for line in lines:
            extra = len(line) + 1  # \n
            if running + extra > max_chars:
                break
            kept.append(line)
            running += extra
        if kept:
            return "\n".join(kept)
        # No full line fits — preserve a hard prefix so the section isn't lost.
        return text[: max(0, max_chars - 1)].rstrip()

    # ------------------------------------------------------------------
    # Helpers (unchanged from prior version)
    # ------------------------------------------------------------------

    def _build_memory_query(
        self, user_input: str, parsed_data: dict[str, dict[str, str]]
    ) -> str:
        query_parts = [user_input]

        entity_data = parsed_data.get("entity", {})
        for key in ("people", "technologies", "facts", "references"):
            val = entity_data.get(key, "")
            if val and val.lower() not in ("none", "n/a", ""):
                query_parts.append(val)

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
            bracket_end = line.find("]")
            if bracket_end >= 0:
                content = line[bracket_end + 1:].strip().lower()
            else:
                content = line.strip().lower()

            if content and content not in recent_lower:
                kept.append(line)

        return "\n".join(kept)
