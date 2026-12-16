from __future__ import annotations

import json
import logging

from nora.memory.store import MemoryStore

logger = logging.getLogger(__name__)


class RelationshipMemory:
    """Per-entity relationship tracking."""

    def __init__(self, store: MemoryStore):
        self.store = store

    async def get_or_create(self, entity: str, relation_type: str = "user") -> dict:
        rel = await self.store.get_or_create_relationship(entity, relation_type)
        rel["facts"] = json.loads(rel["facts"]) if isinstance(rel["facts"], str) else rel["facts"]
        return rel

    async def record_interaction(self, entity: str):
        """Count one more message from this entity (creates the record if new)."""
        await self.get_or_create(entity)
        await self.store.update_relationship(entity)

    async def add_fact(self, entity: str, fact: str):
        rel = await self.get_or_create(entity)
        facts = rel["facts"]
        if fact not in facts:
            facts.append(fact)
            await self.store.update_relationship(entity, facts=json.dumps(facts))
            logger.debug("Added fact for %s: %s", entity, fact)

    async def update_sentiment(self, entity: str, sentiment: float):
        await self.store.update_relationship(entity, sentiment=max(-1.0, min(1.0, sentiment)))

    async def to_context_string(self, entity: str) -> str:
        """Format relationship data for prompt injection."""
        rel = await self.get_or_create(entity)

        # Skip for brand-new users with no history
        if rel["interaction_count"] == 0 and not rel["facts"]:
            return ""

        parts = []
        if rel["interaction_count"] > 0:
            parts.append(f"Interactions: {rel['interaction_count']}")

        sentiment = rel["sentiment"]
        if sentiment != 0.0:
            label = "positive" if sentiment > 0.3 else ("negative" if sentiment < -0.3 else "neutral")
            parts.append(f"Sentiment: {label} ({sentiment:+.1f})")

        if rel["facts"]:
            facts_str = "; ".join(rel["facts"])
            parts.append(f"Known: {facts_str}")

        return " | ".join(parts) if parts else ""
