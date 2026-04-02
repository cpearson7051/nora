from __future__ import annotations

import json as jsonlib
import logging
import re
from dataclasses import dataclass
from typing import AsyncIterator

from nora.llm.ollama_client import OllamaClient, ChatResponse, ToolCall
from nora.parsers.base import PromptTemplate

logger = logging.getLogger(__name__)

# Tool definitions for the Ollama chat API (OpenAI-compatible format)
BRAIN_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read the contents of a file from the local filesystem",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Path to the file to read",
                    }
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_directory",
            "description": "List the contents of a directory on the local filesystem",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Path to the directory to list. Use '.' for current directory.",
                    }
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Write content to a file on the local filesystem",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Path to the file to write",
                    },
                    "content": {
                        "type": "string",
                        "description": "Content to write to the file",
                    },
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_command",
            "description": "Run a shell command on the local system",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "The shell command to execute",
                    }
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_goal",
            "description": "Set an autonomous goal to work on step-by-step between user messages. Use for multi-step tasks. Include a checklist of concrete steps to track progress.",
            "parameters": {
                "type": "object",
                "properties": {
                    "description": {
                        "type": "string",
                        "description": "Clear description of what you want to accomplish",
                    },
                    "checklist": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "List of concrete steps to complete the goal, e.g. ['List project files', 'Read main.py', 'Read utils.py', 'Write summary']",
                    },
                    "max_steps": {
                        "type": "integer",
                        "description": "Maximum steps to take (default 50)",
                    },
                },
                "required": ["description", "checklist"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_item",
            "description": "Mark a checklist item as done or skipped. Call this after completing a step from your checklist.",
            "parameters": {
                "type": "object",
                "properties": {
                    "index": {
                        "type": "integer",
                        "description": "The checklist item index (0-based) to mark",
                    },
                    "skip": {
                        "type": "boolean",
                        "description": "Set true to skip this item instead of marking it done",
                    },
                },
                "required": ["index"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "complete_goal",
            "description": "Mark the current goal as completed. Call this when all checklist items are done.",
            "parameters": {
                "type": "object",
                "properties": {
                    "summary": {
                        "type": "string",
                        "description": "Brief summary of what was accomplished",
                    },
                },
                "required": ["summary"],
            },
        },
    },
]


@dataclass
class BrainAction:
    """A single action from the brain's output."""

    action: str                 # 'respond', 'write_file', 'run_command', 'read_file', etc.
    content: str = ""           # Response text or file contents
    path: str = ""              # File path (for file operations)
    command: str = ""           # Shell command (for run_command)
    raw_args: dict = None       # Raw tool call arguments (for non-standard actions)

    def __post_init__(self):
        if self.raw_args is None:
            self.raw_args = {}


def chat_response_to_actions(response: ChatResponse) -> list[BrainAction]:
    """Convert a ChatResponse (text + tool_calls) into BrainActions."""
    actions: list[BrainAction] = []

    # If the model produced text, show it to the user first
    if response.text and response.text.strip():
        actions.append(BrainAction(
            action="respond",
            content=response.text.strip(),
        ))

    # Then execute any tool calls
    for tc in response.tool_calls:
        args = tc.arguments
        actions.append(BrainAction(
            action=tc.name,
            content=args.get("content", "") or args.get("description", "") or args.get("summary", ""),
            path=args.get("path", ""),
            command=args.get("command", ""),
            raw_args=args,
        ))

    # Fallback: if nothing came back at all
    if not actions:
        logger.warning("Brain produced no text and no tool calls")
        actions.append(BrainAction(
            action="respond",
            content="I'm not sure how to respond to that.",
        ))

    return actions


def extract_text_tool_calls(text: str) -> list[ToolCall]:
    """Fallback: extract tool calls embedded in model text.

    Some models (especially community/abliterated variants) don't use
    Ollama's native tool-calling API but instead output tool calls as text.
    This catches common patterns:
      - Qwen-style: <tool_call>{"name": "...", "arguments": {...}}</tool_call>
      - Code blocks: ```tool_call\n{...}\n```
      - Bare JSON with function name/arguments keys
    """
    tool_calls: list[ToolCall] = []

    # Pattern 1: <tool_call> tags (Qwen3.5 format)
    for match in re.finditer(
        r'<tool_call>\s*(\{.*?\})\s*</tool_call>', text, re.DOTALL
    ):
        try:
            data = jsonlib.loads(match.group(1))
            tool_calls.append(ToolCall(
                name=data.get("name", ""),
                arguments=data.get("arguments", {}),
            ))
        except (jsonlib.JSONDecodeError, AttributeError):
            continue

    # Pattern 2: ```tool_call code blocks
    for match in re.finditer(
        r'```tool_call\s*\n(\{.*?\})\s*\n```', text, re.DOTALL
    ):
        try:
            data = jsonlib.loads(match.group(1))
            tool_calls.append(ToolCall(
                name=data.get("name", ""),
                arguments=data.get("arguments", {}),
            ))
        except (jsonlib.JSONDecodeError, AttributeError):
            continue

    # Pattern 3: {"name": "tool_name", "arguments": {...}} anywhere in text
    if not tool_calls:
        for match in re.finditer(
            r'\{\s*"name"\s*:\s*"(\w+)"\s*,\s*"arguments"\s*:\s*(\{[^}]*\})\s*\}',
            text,
        ):
            try:
                name = match.group(1)
                args = jsonlib.loads(match.group(2))
                tool_calls.append(ToolCall(name=name, arguments=args))
            except (jsonlib.JSONDecodeError, AttributeError):
                continue

    return tool_calls


def strip_tool_call_tags(text: str) -> str:
    """Remove <tool_call>...</tool_call> and code-block tool calls from text."""
    text = re.sub(r'<tool_call>\s*\{.*?\}\s*</tool_call>', '', text, flags=re.DOTALL)
    text = re.sub(r'```tool_call\s*\n\{.*?\}\s*\n```', '', text, flags=re.DOTALL)
    return text.strip()


class Brain:
    """Main brain — uses Ollama chat API with native tool calling."""

    def __init__(
        self,
        client: OllamaClient,
        template: PromptTemplate,
        timeout_seconds: float | None = None,
    ):
        self.client = client
        self.template = template
        self.timeout_seconds = timeout_seconds

    def build_messages(
        self,
        briefing: str,
        user_input: str,
        recent_context: str = "",
        memory_context: str = "",
        relationship_context: str = "",
        working_context: str = "",
        specialist_context: str = "",
        personality_context: str = "",
        goal_context: str = "",
    ) -> list[dict]:
        """Build the initial chat message list from context."""
        context = self.template.render(
            briefing=briefing,
            user_input=user_input,
            recent_context=recent_context or "No conversation history yet.",
            memory_context=memory_context or "No long-term memories yet.",
            relationship_context=relationship_context or "New user, no relationship data yet.",
            working_context=working_context or "No active task context.",
            specialist_context=specialist_context or "No specialist analysis yet.",
            personality_context=personality_context or "No personality developed yet — be yourself.",
            goal_context=goal_context or "",
        )

        return [
            {"role": "system", "content": self.template.system},
            {"role": "user", "content": context},
        ]

    async def think(self, **kwargs) -> list[BrainAction]:
        """Generate a response using the chat API (non-streaming)."""
        messages = self.build_messages(**kwargs)

        response = await self.client.chat(
            model=self.template.model,
            messages=messages,
            tools=BRAIN_TOOLS,
            temperature=self.template.temperature,
            max_tokens=self.template.max_tokens,
            timeout_seconds=self.timeout_seconds,
        )

        logger.debug(
            "Brain response: text=%s, tool_calls=%d",
            (response.text[:200] if response.text else "(none)"),
            len(response.tool_calls),
        )

        return chat_response_to_actions(response)

    async def think_stream(self, on_token=None, **kwargs) -> list[BrainAction]:
        """Generate a response with streaming text output (initial turn).

        Args:
            on_token: async callback called with each text token for real-time display.
        """
        messages = self.build_messages(**kwargs)
        return await self._stream_from_messages(messages, on_token)

    async def continue_stream(
        self, messages: list[dict], on_token=None,
    ) -> list[BrainAction]:
        """Continue a multi-turn conversation with streaming (after tool results).

        Args:
            messages: The accumulated message history including tool results.
            on_token: async callback for real-time display.
        """
        return await self._stream_from_messages(messages, on_token)

    async def _stream_from_messages(
        self, messages: list[dict], on_token=None,
    ) -> list[BrainAction]:
        """Stream a response from a message list. Shared by think_stream and continue_stream."""
        async for token in self.client.chat_stream(
            model=self.template.model,
            messages=messages,
            tools=BRAIN_TOOLS,
            temperature=self.template.temperature,
            max_tokens=self.template.max_tokens,
            timeout_seconds=self.timeout_seconds,
        ):
            if on_token:
                await on_token(token)

        # Get the full response after streaming completes
        response = self.client.last_stream_result
        if response is None:
            return [BrainAction(action="respond", content="")]

        # Collect native tool calls
        tool_calls = list(response.tool_calls)

        # Fallback: if no native tool calls, check if the model embedded them in text
        clean_text = response.text or ""
        if not tool_calls and response.text:
            text_tool_calls = extract_text_tool_calls(response.text)
            if text_tool_calls:
                logger.info(
                    "No native tool_calls, but extracted %d from text (fallback)",
                    len(text_tool_calls),
                )
                tool_calls = text_tool_calls
                # Strip tool call markup from the text saved to memory
                clean_text = strip_tool_call_tags(response.text)
            else:
                logger.debug(
                    "Brain produced text only, no tool calls (native or text). "
                    "Text: %s", response.text[:200],
                )

        # For streaming, the text was already displayed token-by-token.
        # Only return tool call actions (text is already shown).
        actions: list[BrainAction] = []

        for tc in tool_calls:
            args = tc.arguments
            actions.append(BrainAction(
                action=tc.name,
                content=args.get("content", "") or args.get("description", "") or args.get("summary", ""),
                path=args.get("path", ""),
                command=args.get("command", ""),
                raw_args=args,
            ))

        # Record the clean text as a respond action (for memory, but skip display)
        if clean_text and clean_text.strip():
            actions.append(BrainAction(
                action="_streamed_respond",  # Special: already displayed, just save to memory
                content=clean_text.strip(),
            ))

        if not actions:
            actions.append(BrainAction(action="respond", content=""))

        return actions
