from __future__ import annotations

import asyncio
from typing import AsyncIterator

from prompt_toolkit import PromptSession
from prompt_toolkit.patch_stdout import patch_stdout

from nora.perception.base import InputPlugin, PerceptionEvent
from nora import ui


def _enable_vt_processing():
    """Re-enable ANSI/VT processing on Windows after prompt_toolkit init."""
    import sys
    if sys.platform != "win32":
        return
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        mode = ctypes.c_ulong()
        kernel32.GetConsoleMode(handle, ctypes.byref(mode))
        # Set ENABLE_VIRTUAL_TERMINAL_PROCESSING (0x0004)
        kernel32.SetConsoleMode(handle, mode.value | 0x0004)
    except Exception:
        pass


class CLIInput(InputPlugin):
    """Interactive CLI chat input using prompt_toolkit."""

    name = "cli"

    def __init__(self):
        self._session = PromptSession()
        self._running = True
        # prompt_toolkit can disable VT processing on Windows — re-enable it
        _enable_vt_processing()

    async def listen(self) -> AsyncIterator[PerceptionEvent]:
        ui.styled((ui.BOLD_CYAN, "Nora"), (ui.PLAIN, " ready. Type your message (Ctrl+C to quit).\n"))

        # Keep patch_stdout active for the entire session so concurrent
        # coroutines (consumer, terrarium, scheduler) can write to stdout
        # without corrupting prompt_toolkit's input line.
        with patch_stdout():
            while self._running:
                try:
                    user_input = await self._session.prompt_async("You: ")

                    user_input = user_input.strip()
                    if not user_input:
                        continue

                    if user_input.lower() in ("/quit", "/exit"):
                        self._running = False
                        ui.styled((ui.DIM, "\nGoodbye."))
                        break

                    yield PerceptionEvent(
                        source="cli",
                        content=user_input,
                        content_type="text",
                    )

                except (KeyboardInterrupt, EOFError):
                    self._running = False
                    ui.styled((ui.DIM, "\nGoodbye."))
                    break

    async def stop(self):
        self._running = False
