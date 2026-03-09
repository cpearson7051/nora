from __future__ import annotations

import asyncio
import logging

from nora.action.base import ActionHandler, ActionResult

logger = logging.getLogger(__name__)

MAX_OUTPUT_LENGTH = 4096


class ShellAction(ActionHandler):
    """Execute a shell command and capture output."""

    action_type = "run_command"

    def __init__(self, timeout: int = 30):
        self.timeout = timeout

    async def execute(self, command: str = "", **kwargs) -> ActionResult:
        if not command:
            return ActionResult(
                action_type="run_command",
                success=False,
                output="No command provided",
            )

        try:
            proc = await asyncio.create_subprocess_shell(
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=self.timeout
            )

            output = stdout.decode(errors="replace")
            if stderr:
                output += "\nSTDERR:\n" + stderr.decode(errors="replace")

            # Truncate very long outputs
            if len(output) > MAX_OUTPUT_LENGTH:
                output = output[:MAX_OUTPUT_LENGTH] + f"\n... (truncated, {len(output)} chars total)"

            success = proc.returncode == 0
            logger.info("Shell [%s] exit=%d: %s", command[:50], proc.returncode, output[:100])

            return ActionResult(
                action_type="run_command",
                success=success,
                output=output,
            )

        except asyncio.TimeoutError:
            return ActionResult(
                action_type="run_command",
                success=False,
                output=f"Command timed out after {self.timeout}s",
            )
        except Exception as e:
            return ActionResult(
                action_type="run_command",
                success=False,
                output=f"Error: {e}",
            )
