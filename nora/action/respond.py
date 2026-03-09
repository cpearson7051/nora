from __future__ import annotations

from nora.action.base import ActionHandler, ActionResult
from nora import ui


class RespondAction(ActionHandler):
    """Display a text response to the user."""

    action_type = "respond"

    async def execute(self, content: str = "", **kwargs) -> ActionResult:
        ui.nora_prefix()
        ui.plain(content)

        return ActionResult(
            action_type="respond",
            success=True,
            output=content,
            needs_feedback=False,
        )
