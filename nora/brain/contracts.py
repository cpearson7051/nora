from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ToolRecommendation:
    """A candidate tool action suggested by a specialist brain."""

    tool: str
    args: dict[str, Any] = field(default_factory=dict)
    reason: str = ""


@dataclass
class CodingAnalysis:
    """Structured output from the coding/sysadmin specialist."""

    task_kind: str = "coding"
    summary: str = ""
    facts: list[str] = field(default_factory=list)
    recommended_actions: list[ToolRecommendation] = field(default_factory=list)
    risks: list[str] = field(default_factory=list)
    reply_points: list[str] = field(default_factory=list)
    done: bool = False
    raw_response: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any], raw_response: str = "") -> "CodingAnalysis":
        actions = []
        for item in data.get("recommended_actions", []):
            if not isinstance(item, dict):
                continue
            tool = str(item.get("tool", "")).strip()
            if not tool:
                continue
            actions.append(ToolRecommendation(
                tool=tool,
                args=item.get("args", {}) if isinstance(item.get("args", {}), dict) else {},
                reason=str(item.get("reason", "")).strip(),
            ))

        return cls(
            task_kind=str(data.get("task_kind", "coding")).strip() or "coding",
            summary=str(data.get("summary", "")).strip(),
            facts=[str(x).strip() for x in data.get("facts", []) if str(x).strip()],
            recommended_actions=actions,
            risks=[str(x).strip() for x in data.get("risks", []) if str(x).strip()],
            reply_points=[str(x).strip() for x in data.get("reply_points", []) if str(x).strip()],
            done=bool(data.get("done", False)),
            raw_response=raw_response,
        )

    def to_context_string(self) -> str:
        parts = []
        if self.summary:
            parts.append(f"Summary: {self.summary}")
        if self.facts:
            parts.append("Facts:")
            parts.extend(f"- {fact}" for fact in self.facts)
        if self.recommended_actions:
            parts.append("Recommended actions:")
            for action in self.recommended_actions:
                parts.append(f"- {action.tool}: {action.reason or action.args}")
        if self.risks:
            parts.append("Risks:")
            parts.extend(f"- {risk}" for risk in self.risks)
        if self.reply_points:
            parts.append("Reply points:")
            parts.extend(f"- {point}" for point in self.reply_points)
        parts.append(f"Done: {'yes' if self.done else 'no'}")
        return "\n".join(parts).strip()
