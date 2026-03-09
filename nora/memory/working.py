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
    loop_count: int = 0
    task_active: bool = False
    context_notes: list[str] = field(default_factory=list)
    started_at: datetime | None = None

    def start_task(self, user_input: str):
        self.current_input = user_input
        self.parsed_data = {}
        self.action_results = []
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

    def increment_loop(self):
        self.loop_count += 1

    def finish_task(self):
        self.task_active = False

    def to_context_string(self) -> str:
        """Serialize current working memory into a string for prompt injection."""
        parts = []
        if self.current_input:
            parts.append(f"Current input: {self.current_input}")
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
