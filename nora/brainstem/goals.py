from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


@dataclass
class GoalStep:
    """A single step taken toward a goal."""

    action: str
    result_summary: str
    success: bool
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass
class ChecklistItem:
    """A single item in a goal's checklist."""

    label: str
    done: bool = False
    skipped: bool = False


@dataclass
class Goal:
    """An autonomous multi-step goal that Nora works on between user messages."""

    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    description: str = ""
    status: str = "active"  # active, paused, completed, stuck
    steps: list[GoalStep] = field(default_factory=list)
    checklist: list[ChecklistItem] = field(default_factory=list)
    max_steps: int = 50
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    last_step_at: datetime | None = None
    stuck_reason: str = ""

    def set_checklist(self, items: list[str]):
        """Set the checklist from a list of step descriptions."""
        self.checklist = [ChecklistItem(label=item) for item in items]
        logger.info("Goal %s checklist: %d items", self.id, len(self.checklist))

    def check_item(self, index: int) -> bool:
        """Mark a checklist item as done by index (0-based)."""
        if 0 <= index < len(self.checklist):
            self.checklist[index].done = True
            logger.debug("Goal %s: checked item %d: %s", self.id, index, self.checklist[index].label)
            return True
        return False

    def skip_item(self, index: int) -> bool:
        """Mark a checklist item as skipped."""
        if 0 <= index < len(self.checklist):
            self.checklist[index].skipped = True
            logger.debug("Goal %s: skipped item %d: %s", self.id, index, self.checklist[index].label)
            return True
        return False

    def next_checklist_item(self) -> tuple[int, ChecklistItem] | None:
        """Get the next unchecked, unskipped item."""
        for i, item in enumerate(self.checklist):
            if not item.done and not item.skipped:
                return i, item
        return None

    def checklist_progress(self) -> str:
        """Compact progress string like '3/7 done'."""
        if not self.checklist:
            return ""
        done = sum(1 for c in self.checklist if c.done)
        skipped = sum(1 for c in self.checklist if c.skipped)
        total = len(self.checklist)
        parts = [f"{done}/{total} done"]
        if skipped:
            parts.append(f"{skipped} skipped")
        return ", ".join(parts)

    def record_step(self, action: str, result: str, success: bool = True):
        """Record a step taken toward this goal."""
        self.steps.append(GoalStep(
            action=action,
            result_summary=result[:300],
            success=success,
        ))
        self.last_step_at = datetime.now(timezone.utc)

    def is_stuck(self) -> bool:
        """Detect if we're spinning — same action+result repeating."""
        if len(self.steps) < 3:
            return False

        # Check last 5 steps for repetition
        recent = self.steps[-5:]
        signatures = [(s.action, s.result_summary[:100]) for s in recent]

        # If 3+ of the last 5 are identical, we're stuck
        from collections import Counter
        counts = Counter(signatures)
        if counts.most_common(1)[0][1] >= 3:
            self.status = "stuck"
            self.stuck_reason = f"Repeated '{recent[-1].action}' {counts.most_common(1)[0][1]} times"
            logger.warning("Goal %s is stuck: %s", self.id, self.stuck_reason)
            return True

        # Also stuck if we've hit max steps
        if len(self.steps) >= self.max_steps:
            self.status = "stuck"
            self.stuck_reason = f"Reached max steps ({self.max_steps})"
            logger.warning("Goal %s hit step limit", self.id)
            return True

        return False

    def complete(self):
        self.status = "completed"
        logger.info("Goal %s completed after %d steps", self.id, len(self.steps))

    def pause(self, reason: str = ""):
        self.status = "paused"
        self.stuck_reason = reason
        logger.info("Goal %s paused: %s", self.id, reason)

    def to_context_string(self) -> str:
        """Serialize goal state for the brain prompt."""
        parts = [f"Goal: {self.description}"]
        progress = self.checklist_progress()
        status_line = f"Status: {self.status} | Steps taken: {len(self.steps)}/{self.max_steps}"
        if progress:
            status_line += f" | Checklist: {progress}"
        parts.append(status_line)

        if self.checklist:
            parts.append("Checklist:")
            for i, item in enumerate(self.checklist):
                if item.done:
                    mark = "x"
                elif item.skipped:
                    mark = "-"
                else:
                    mark = " "
                parts.append(f"  [{mark}] {i}. {item.label}")

        if self.steps:
            parts.append("Recent progress:")
            for step in self.steps[-5:]:
                status = "OK" if step.success else "FAILED"
                parts.append(f"  [{status}] {step.action}: {step.result_summary[:150]}")

        if self.stuck_reason:
            parts.append(f"Warning: {self.stuck_reason}")

        return "\n".join(parts)


class GoalTracker:
    """Manages autonomous goals for Nora."""

    def __init__(self):
        self._goals: dict[str, Goal] = {}
        self._active_goal_id: str | None = None

    def create_goal(
        self, description: str, max_steps: int = 50, checklist: list[str] | None = None,
    ) -> Goal:
        """Create a new goal and make it active."""
        goal = Goal(description=description, max_steps=max_steps)
        if checklist:
            goal.set_checklist(checklist)
        self._goals[goal.id] = goal
        self._active_goal_id = goal.id
        logger.info("Created goal %s: %s", goal.id, description[:80])
        return goal

    def get_goal(self, goal_id: str) -> Goal | None:
        return self._goals.get(goal_id)

    @property
    def active_goal(self) -> Goal | None:
        if self._active_goal_id:
            goal = self._goals.get(self._active_goal_id)
            if goal and goal.status == "active":
                return goal
            self._active_goal_id = None
        return None

    def has_active_goal(self) -> bool:
        return self.active_goal is not None

    def complete_active_goal(self):
        """Mark the active goal as completed."""
        goal = self.active_goal
        if goal:
            goal.complete()
            self._active_goal_id = None

    def pause_active_goal(self, reason: str = ""):
        """Pause the active goal (e.g., when stuck or user interrupts)."""
        goal = self.active_goal
        if goal:
            goal.pause(reason)

    def get_active_context(self) -> str:
        """Get context string for the active goal, or empty if none."""
        goal = self.active_goal
        return goal.to_context_string() if goal else ""
