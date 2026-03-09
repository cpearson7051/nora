from __future__ import annotations

import logging
from prompt_toolkit import PromptSession

from nora import ui

logger = logging.getLogger(__name__)


class SafetyGate:
    """Enforces per-action permission configuration."""

    def __init__(self, permissions: dict[str, str]):
        self.permissions = permissions
        self._session = PromptSession()

    def get_permission(self, action_type: str) -> str:
        return self.permissions.get(action_type, "confirm")

    async def check(self, action_type: str, description: str) -> bool:
        """Check if an action is allowed. Returns True if approved."""
        permission = self.get_permission(action_type)

        if permission == "auto":
            return True

        if permission == "deny":
            ui.safety_denied(action_type)
            return False

        # permission == "confirm"
        ui.safety_prompt(action_type, description)

        try:
            answer = await self._session.prompt_async("Allow? [y/n]: ")
            return answer.strip().lower() in ("y", "yes")
        except (KeyboardInterrupt, EOFError):
            return False
