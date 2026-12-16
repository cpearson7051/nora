from __future__ import annotations

import logging
from pathlib import Path

from nora.action.base import ActionHandler, ActionResult

logger = logging.getLogger(__name__)

MAX_READ_SIZE = 8192


class WriteFileAction(ActionHandler):
    """Write content to a file."""

    action_type = "write_file"

    async def execute(self, path: str = "", content: str = "", **kwargs) -> ActionResult:
        if not path:
            return ActionResult(action_type="write_file", success=False, output="No path provided")

        try:
            p = Path(path).expanduser()
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
            logger.info("Wrote %d chars to %s", len(content), path)
            return ActionResult(
                action_type="write_file",
                success=True,
                output=f"Wrote {len(content)} chars to {path}",
            )
        except Exception as e:
            return ActionResult(action_type="write_file", success=False, output=f"Error: {e}")


class ReadFileAction(ActionHandler):
    """Read content from a file."""

    action_type = "read_file"

    async def execute(self, path: str = "", **kwargs) -> ActionResult:
        if not path:
            return ActionResult(action_type="read_file", success=False, output="No path provided")

        try:
            p = Path(path).expanduser()
            if not p.exists():
                return ActionResult(action_type="read_file", success=False, output=f"File not found: {path}")

            content = p.read_text(encoding="utf-8")
            if len(content) > MAX_READ_SIZE:
                content = content[:MAX_READ_SIZE] + f"\n... (truncated, {len(content)} chars total)"

            return ActionResult(
                action_type="read_file",
                success=True,
                output=content,
            )
        except Exception as e:
            return ActionResult(action_type="read_file", success=False, output=f"Error: {e}")


class ListDirectoryAction(ActionHandler):
    """List contents of a directory."""

    action_type = "list_directory"

    async def execute(self, path: str = ".", **kwargs) -> ActionResult:
        try:
            p = Path(path).expanduser()
            if not p.is_dir():
                return ActionResult(action_type="list_directory", success=False, output=f"Not a directory: {path}")

            entries = sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name))
            lines = []
            for entry in entries[:100]:
                prefix = "d" if entry.is_dir() else "f"
                lines.append(f"[{prefix}] {entry.name}")

            return ActionResult(
                action_type="list_directory",
                success=True,
                output="\n".join(lines),
            )
        except Exception as e:
            return ActionResult(action_type="list_directory", success=False, output=f"Error: {e}")
