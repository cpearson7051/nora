from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class WorkingMemory:
    """In-process working memory for the current task/loop.

    Holds transient state that the brainstem uses to track multi-step
    operations. Cleared when a task completes.
    """

    current_input: str = ""
    parsed_data: dict[str, dict[str, str]] = field(default_factory=dict)
    action_results: list[dict] = field(default_factory=list)
    route_kind: str = "general"
    route_reason: str = ""
    specialist_contexts: dict[str, str] = field(default_factory=dict)
    loop_count: int = 0
    task_active: bool = False
    context_notes: list[str] = field(default_factory=list)
    started_at: datetime | None = None

    def start_task(self, user_input: str):
        self.current_input = user_input
        self.parsed_data = {}
        self.action_results = []
        self.route_kind = "general"
        self.route_reason = ""
        self.specialist_contexts = {}
        self.loop_count = 0
        self.task_active = True
        self.context_notes = []
        self.started_at = datetime.utcnow()

    def add_parse_result(self, parser_name: str, data: dict[str, str]):
        self.parsed_data[parser_name] = data

    def add_action_result(self, action_type: str, result: str, success: bool = True):
        self.action_results.append({
            "action": action_type,
            "result": result,
            "success": success,
            "loop": self.loop_count,
        })

    def set_route(self, kind: str, reason: str = ""):
        self.route_kind = kind
        self.route_reason = reason

    def set_specialist_context(self, name: str, context: str):
        if context:
            self.specialist_contexts[name] = context
        elif name in self.specialist_contexts:
            del self.specialist_contexts[name]

    def increment_loop(self):
        self.loop_count += 1

    def finish_task(self):
        self.task_active = False

    def specialist_context_string(self) -> str:
        parts = []
        for name, context in self.specialist_contexts.items():
            if not context:
                continue
            parts.append(f"{name.upper()} ANALYSIS:")
            parts.append(context)
        return "\n".join(parts)

    def to_context_string(self) -> str:
        """Serialize current working memory into a string for prompt injection."""
        parts = []
        if self.current_input:
            parts.append(f"Current input: {self.current_input}")
        if self.route_kind and self.route_kind != "general":
            route = f"Task route: {self.route_kind}"
            if self.route_reason:
                route += f" ({self.route_reason})"
            parts.append(route)
        if self.context_notes:
            parts.append("Notes: " + "; ".join(self.context_notes))
        if self.action_results:
            parts.append("Previous actions this task:")
            for ar in self.action_results:
                status = "OK" if ar["success"] else "FAILED"
                parts.append(f"  [{status}] {ar['action']}: {ar['result'][:200]}")
        if self.loop_count > 0:
            parts.append(f"Loop iteration: {self.loop_count}")
        return "\n".join(parts)
