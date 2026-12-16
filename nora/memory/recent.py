from __future__ import annotations

from datetime import datetime

from nora.memory.store import MemoryStore


class RecentMemory:
    """Manages the recent conversation buffer."""

    def __init__(self, store: MemoryStore, max_turns: int = 20):
        self.store = store
        self.max_turns = max_turns

    async def add(self, role: str, content: str, source: str = "cli") -> int:
        return await self.store.add_conversation(role, content, source)

    async def get_recent(self, limit: int | None = None, source: str | None = None) -> list[dict]:
        return await self.store.get_recent_conversations(limit or self.max_turns, source=source)

    async def get_turns(self, limit: int | None = None, source: str | None = None) -> list[dict]:
        """Recent turns as chat messages ({role, content}), oldest first."""
        turns = await self.get_recent(limit, source=source)
        return [{"role": t["role"], "content": t["content"]} for t in turns]

    async def to_context_string(self, limit: int | None = None, source: str | None = None) -> str:
        """Format recent conversations for prompt injection with timestamps.

        Args:
            source: If set, only return conversations from this source (e.g. 'cli',
                    'terrarium:general'). If None, returns all sources.
        """
        turns = await self.get_recent(limit, source=source)
        lines = []
        for turn in turns:
            role = turn["role"].capitalize()
            source_tag = turn.get("source", "")
            ts = turn.get("timestamp", "")

            # Add source prefix for non-CLI conversations
            prefix = ""
            if source_tag and source_tag not in ("cli", "app") and not source:
                prefix = f"({source_tag}) "

            if ts:
                try:
                    dt = datetime.fromisoformat(ts)
                    time_str = dt.strftime("%H:%M")
                    lines.append(f"[{time_str}] {prefix}{role}: {turn['content']}")
                except ValueError:
                    lines.append(f"{prefix}{role}: {turn['content']}")
            else:
                lines.append(f"{prefix}{role}: {turn['content']}")
        return "\n".join(lines)
