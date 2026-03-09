"""Token budget management for context window packing."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

# Rough chars-per-token for English text with code/technical content.
CHARS_PER_TOKEN = 3.5

# Priority order: higher priority sections get space first.
# (section_key, max_share_of_budget, min_tokens)
DEFAULT_PRIORITIES: list[tuple[str, float, int]] = [
    ("personality_context",   0.05,  50),
    ("working_context",       0.15, 100),
    ("recent_context",        0.35, 200),
    ("parsed_data",           0.15, 100),
    ("memory_context",        0.20, 100),
    ("relationship_context",  0.05,  50),
]


@dataclass
class ContextBudget:
    """Manages token allocation across context sections."""

    max_context_tokens: int = 6000
    system_prompt_tokens: int = 200

    def allocate(self, sections: dict[str, str]) -> dict[str, str]:
        """Trim sections to fit within the token budget.

        Returns a new dict with values truncated if needed.
        """
        available = self.max_context_tokens - self.system_prompt_tokens

        total_needed = sum(self._estimate_tokens(v) for v in sections.values())
        if total_needed <= available:
            return sections  # Everything fits

        logger.info(
            "Context exceeds budget: ~%d tokens needed, %d available. Trimming.",
            total_needed, available,
        )

        allocated: dict[str, str] = {}
        remaining = available

        for key, max_share, min_tokens in DEFAULT_PRIORITIES:
            content = sections.get(key, "")
            if not content:
                allocated[key] = ""
                continue

            content_tokens = self._estimate_tokens(content)
            budget_for_section = int(available * max_share)
            allowed = min(content_tokens, max(min_tokens, budget_for_section), remaining)

            if content_tokens <= allowed:
                allocated[key] = content
            else:
                allocated[key] = self._truncate(content, allowed)

            remaining -= self._estimate_tokens(allocated[key])

        # Pass through any sections not in the priority list
        for key in sections:
            if key not in allocated:
                allocated[key] = sections[key]

        return allocated

    def _estimate_tokens(self, text: str) -> int:
        if not text:
            return 0
        return int(len(text) / CHARS_PER_TOKEN)

    def _truncate(self, text: str, max_tokens: int) -> str:
        """Truncate text to ~max_tokens, keeping the most recent lines (tail)."""
        max_chars = int(max_tokens * CHARS_PER_TOKEN)
        if len(text) <= max_chars:
            return text

        lines = text.splitlines()
        kept: list[str] = []
        chars = 0
        for line in reversed(lines):
            if chars + len(line) + 1 > max_chars:
                break
            kept.append(line)
            chars += len(line) + 1

        if kept:
            return "[...earlier context trimmed...]\n" + "\n".join(reversed(kept))
        return text[:max_chars] + "\n[...trimmed...]"
