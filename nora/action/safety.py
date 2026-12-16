from __future__ import annotations

import logging
from typing import Awaitable, Callable

from nora import ui

logger = logging.getLogger(__name__)

# (action_type, description, source) -> approved?
Approver = Callable[[str, str, str], Awaitable[bool]]


class SafetyGate:
    """Enforces per-action permission configuration.

    "confirm" actions are approved by whoever is on the other end of the
    conversation: the Nora app asks in the chat (registered as an approver for
    its source), the terminal asks y/n. With no way to ask (service mode, a
    social platform), a confirm action is denied.
    """

    def __init__(self, permissions: dict[str, str], interactive: bool = True):
        self.permissions = permissions
        self.interactive = interactive
        self._approvers: dict[str, Approver] = {}
        self._session = None

    def get_permission(self, action_type: str) -> str:
        return self.permissions.get(action_type, "confirm")

    def register_approver(self, source_prefix: str, approver: Approver):
        self._approvers[source_prefix] = approver

    async def check(self, action_type: str, description: str, source: str = "cli") -> bool:
        """Check if an action is allowed. Returns True if approved."""
        permission = self.get_permission(action_type)

        if permission == "auto":
            return True

        if permission == "deny":
            ui.safety_denied(action_type)
            return False

        # permission == "confirm"
        approver = self._approvers.get(source.split(":")[0])
        if approver:
            return await approver(action_type, description, source)

        if not self.interactive:
            logger.info("Denied %s from %s: no one to ask for approval", action_type, source)
            return False

        ui.safety_prompt(action_type, description)
        try:
            if self._session is None:
                from prompt_toolkit import PromptSession
                self._session = PromptSession()
            answer = await self._session.prompt_async("Allow? [y/n]: ")
            return answer.strip().lower() in ("y", "yes")
        except (KeyboardInterrupt, EOFError):
            return False
