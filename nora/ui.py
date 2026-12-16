"""Styled terminal output compatible with prompt_toolkit's patch_stdout.

Rich Console writes raw ANSI escape codes to stdout.  On Windows, when
prompt_toolkit's ``patch_stdout`` is active, those escape bytes are not
interpreted — they show up as ``?[1;36m`` garbage.

This module uses prompt_toolkit's own ``print_formatted_text`` which renders
through the platform-native backend (Win32 console API on Windows, ANSI on
Unix) so styling always works correctly regardless of VT processing state.

For plain streaming tokens, ``sys.stdout.write()`` goes through the
patched proxy and gets coordinated with the prompt line automatically.
"""
from __future__ import annotations

import sys

from prompt_toolkit import print_formatted_text
from prompt_toolkit.formatted_text import FormattedText

# ── Style constants (prompt_toolkit format) ──────────────────────────

BOLD_CYAN = "bold fg:ansicyan"
BOLD_YELLOW = "bold fg:ansiyellow"
BOLD_GREEN = "bold fg:ansigreen"
BOLD_RED = "bold fg:ansired"
RED = "fg:ansired"
YELLOW = "fg:ansiyellow"
GREEN = "fg:ansigreen"
DIM = "fg:ansibrightblack"
DIM_CYAN = "fg:ansicyan"
DIM_RED = "fg:ansired"
DIM_YELLOW = "fg:ansiyellow"
PLAIN = ""


# ── Core helpers ─────────────────────────────────────────────────────

_enabled = True


def set_enabled(enabled: bool):
    """Turn terminal output off (service mode: there is no terminal)."""
    global _enabled
    _enabled = enabled


def styled(*parts: tuple[str, str], end: str = "\n"):
    """Print styled text.  Each part is ``(style, text)``.

    Example::

        styled(("bold fg:ansicyan", "Nora:"), ("", " hello"))
    """
    if not _enabled:
        return
    print_formatted_text(FormattedText(list(parts)), end=end)


def plain(text: str, end: str = "\n"):
    """Print unstyled text through prompt_toolkit's output."""
    if not _enabled:
        return
    print_formatted_text(FormattedText([("", text)]), end=end)


def write_token(text: str):
    """Write a plain-text streaming token directly to stdout."""
    if not _enabled:
        return
    sys.stdout.write(text)
    sys.stdout.flush()


# ── Semantic helpers (used by the orchestrator & actions) ────────────

def nora_prefix():
    """Print ``Nora:`` in bold cyan, no newline — ready for streaming."""
    styled((PLAIN, "\n"), (BOLD_CYAN, "Nora:"), (PLAIN, " "), end="")


def nora_goal_prefix():
    """Print ``Nora (working on goal):`` in dim cyan."""
    styled((PLAIN, "\n"), (DIM_CYAN, "Nora (working on goal):"), (PLAIN, " "), end="")


def newline():
    plain("", end="\n")


# ── Status messages ──────────────────────────────────────────────────

def error(msg: str):
    styled((RED, f"\n{msg}"))


def tool_header(label: str, is_error: bool = False):
    if is_error:
        styled((DIM_RED, f"\n── {label} (error) ──"))
    else:
        styled((DIM, f"\n── {label} ──"))


def tool_output(text: str):
    plain(text)


# ── Goal display ─────────────────────────────────────────────────────

def goal_created(description: str):
    styled((BOLD_YELLOW, "\nGoal created:"), (PLAIN, f" {description}"))


def goal_completed(summary: str):
    styled((BOLD_GREEN, "\nGoal completed:"), (PLAIN, f" {summary}"))


def goal_paused(reason: str):
    styled((YELLOW, f"\nGoal paused: {reason}"))
    styled((DIM, "Ask me to continue or give me more direction."))


def checklist_pending(index: int, label: str):
    styled((DIM, f"  [ ] {index}. {label}"))


def checklist_done(index: int, label: str):
    styled((GREEN, f"  [x] {index}. {label}"))


def checklist_skipped(index: int, label: str):
    styled((DIM_YELLOW, f"  [-] {index}. {label}"))


# ── Safety gate ──────────────────────────────────────────────────────

def safety_denied(action_type: str):
    styled((RED, "Action denied by policy:"), (PLAIN, f" {action_type}"))


def safety_prompt(action_type: str, description: str):
    styled((YELLOW, f"\nNora wants to:"), (PLAIN, f" {action_type}"))
    styled((DIM, description))
