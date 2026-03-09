from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class ActionResult:
    """Result of executing an action."""

    action_type: str
    success: bool
    output: str
    needs_feedback: bool = True     # Should this result be fed back to the brain?


class ActionHandler(ABC):
    """Base class for action handlers."""

    action_type: str = "base"

    @abstractmethod
    async def execute(self, **kwargs) -> ActionResult:
        ...
