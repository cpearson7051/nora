from __future__ import annotations

import json
import logging
from datetime import datetime

from nora.memory.store import MemoryStore

logger = logging.getLogger(__name__)

# How much of each tool output is kept with a past reply. Enough for the model to see
# that the answer came from a tool; the full output was shown when it ran.
HISTORY_TOOL_OUTPUT_CHARS = 600


class RecentMemory:
    """Manages the recent conversation buffer."""

    def __init__(self, store: MemoryStore, max_turns: int = 20):
        self.store = store
        self.max_turns = max_turns

    async def add(self, role: str, content: str, source: str = "cli") -> int:
        return await self.store.add_conversation(role, content, source)

    async def forget(self, conversation_id: int):
        """Drop a stored turn, e.g. a reply that made up command output."""
        await self.store.delete_conversation(conversation_id)

    async def attach_tools(self, conversation_id: int, tools: list[dict]):
        """Record the tool calls ({name, arguments, output}) behind a stored reply.

        Without them the history shows Nora answering "check the cpu" with numbers
        and no tool call, and the model copies that: it makes numbers up instead
        of running the command."""
        kept = []
        for t in tools:
            output = t.get("output") or ""
            if len(output) > HISTORY_TOOL_OUTPUT_CHARS:
                output = output[:HISTORY_TOOL_OUTPUT_CHARS] + "\n… (cut)"
            kept.append({"name": t.get("name", ""), "arguments": t.get("arguments") or {}, "output": output})
        await self.store.set_conversation_tools(conversation_id, json.dumps(kept) if kept else None)

    async def get_recent(self, limit: int | None = None, source: str | None = None) -> list[dict]:
        return await self.store.get_recent_conversations(limit or self.max_turns, source=source)

    async def get_turns(self, limit: int | None = None, source: str | None = None) -> list[dict]:
        """Recent turns as chat messages, oldest first. A reply that used tools comes
        after its tool calls and their (shortened) results, as it happened."""
        messages: list[dict] = []
        for t in await self.get_recent(limit, source=source):
            for i, tool in enumerate(_parse_tools(t)):
                call_id = f"past{t.get('id', 0)}_{i}"
                messages.append({
                    "role": "assistant", "content": "",
                    "tool_calls": [{"id": call_id, "type": "function", "function": {
                        "name": tool["name"], "arguments": json.dumps(tool["arguments"])}}],
                })
                messages.append({"role": "tool", "tool_call_id": call_id, "content": tool["output"]})
            messages.append({"role": t["role"], "content": t["content"]})
        return messages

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


def _parse_tools(turn: dict) -> list[dict]:
    raw = turn.get("tools")
    if not raw or turn.get("role") != "assistant":
        return []
    try:
        tools = json.loads(raw)
    except ValueError:
        logger.warning("Ignoring unreadable tools on conversation %s", turn.get("id"))
        return []
    return [t for t in tools if isinstance(t, dict) and t.get("name")]
