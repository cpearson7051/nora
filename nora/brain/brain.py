from __future__ import annotations

import json as jsonlib
import logging
import re
from dataclasses import dataclass, field

from nora.llm.client import LLMClient, ChatResponse, ToolCall
from nora.llm.prompt import PromptTemplate

logger = logging.getLogger(__name__)

# Tool definitions (OpenAI function-calling format)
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
            "description": "Mark a checklist item of the active goal as done or skipped. Only use while a goal is active.",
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
            "description": "Mark the active goal as completed. Only use while a goal is active and its checklist is done.",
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

GOAL_TOOLS = {"set_goal", "check_item", "complete_goal"}

# Rough chars-per-token for mixed English/code; deliberately conservative.
CHARS_PER_TOKEN = 3.2
_TOOLS_TOKENS = int(len(jsonlib.dumps(BRAIN_TOOLS)) / CHARS_PER_TOKEN)
# Room kept free in the first request for tool results in later loop iterations.
_LOOP_RESERVE_TOKENS = 1000
_TRIMMED_NOTE = "\n[...output trimmed to fit the context window...]"


def estimate_tokens(messages: list[dict]) -> int:
    return int(len(jsonlib.dumps(messages, ensure_ascii=False)) / CHARS_PER_TOKEN) + _TOOLS_TOKENS


@dataclass
class BrainAction:
    """A single action from the brain's output."""

    action: str                 # 'respond', 'write_file', 'run_command', 'read_file', etc.
    content: str = ""           # Response text or file contents
    path: str = ""              # File path (for file operations)
    command: str = ""           # Shell command (for run_command)
    raw_args: dict = field(default_factory=dict)
    call_id: str = ""           # Tool-call id, echoed back with the tool result


def tool_call_to_action(tc: ToolCall) -> BrainAction:
    args = tc.arguments
    return BrainAction(
        action=tc.name,
        content=args.get("content", "") or args.get("description", "") or args.get("summary", ""),
        path=args.get("path", ""),
        command=args.get("command", ""),
        raw_args=args,
        call_id=tc.id,
    )


def extract_text_tool_calls(text: str) -> list[ToolCall]:
    """Fallback: extract tool calls embedded in model text.

    Some models or server templates don't use native tool calls and print them
    as text instead. This catches common patterns:
      - Qwen-style: <tool_call>{"name": "...", "arguments": {...}}</tool_call>
      - Code blocks: ```tool_call\n{...}\n```
      - Bare JSON with function name/arguments keys
    """
    tool_calls: list[ToolCall] = []

    for match in re.finditer(r'<tool_call>\s*(\{.*?\})\s*</tool_call>', text, re.DOTALL):
        try:
            data = jsonlib.loads(match.group(1))
            tool_calls.append(ToolCall(name=data.get("name", ""), arguments=data.get("arguments", {})))
        except (jsonlib.JSONDecodeError, AttributeError):
            continue

    for match in re.finditer(r'```tool_call\s*\n(\{.*?\})\s*\n```', text, re.DOTALL):
        try:
            data = jsonlib.loads(match.group(1))
            tool_calls.append(ToolCall(name=data.get("name", ""), arguments=data.get("arguments", {})))
        except (jsonlib.JSONDecodeError, AttributeError):
            continue

    if not tool_calls:
        for match in re.finditer(
            r'\{\s*"name"\s*:\s*"(\w+)"\s*,\s*"arguments"\s*:\s*(\{[^}]*\})\s*\}', text,
        ):
            try:
                tool_calls.append(ToolCall(name=match.group(1), arguments=jsonlib.loads(match.group(2))))
            except (jsonlib.JSONDecodeError, AttributeError):
                continue

    for i, tc in enumerate(tool_calls):
        tc.id = tc.id or f"text_call_{i}"
    return tool_calls


def strip_tool_call_tags(text: str) -> str:
    """Remove <tool_call>...</tool_call> and code-block tool calls from text."""
    text = re.sub(r'<tool_call>\s*\{.*?\}\s*</tool_call>', '', text, flags=re.DOTALL)
    text = re.sub(r'```tool_call\s*\n\{.*?\}\s*\n```', '', text, flags=re.DOTALL)
    return text.strip()


def normalize_turns(turns: list[dict]) -> list[dict]:
    """Merge consecutive same-role text turns and drop empty ones, so the history
    alternates user/assistant and starts with a user turn. Past tool calls stay as
    an assistant tool-call message followed by its tool results; text Nora said
    just before the call becomes that message's content."""
    out: list[dict] = []
    for t in turns:
        role = t.get("role")
        if role == "tool":
            if out and (out[-1].get("tool_calls") or out[-1]["role"] == "tool"):
                out.append({"role": "tool", "tool_call_id": t.get("tool_call_id", ""), "content": t.get("content") or ""})
            continue
        if role not in ("user", "assistant"):
            continue
        content = (t.get("content") or "").strip()
        if role == "assistant" and t.get("tool_calls"):
            msg = {"role": "assistant", "content": content, "tool_calls": t["tool_calls"]}
            if not content and out and out[-1]["role"] == "assistant" and not out[-1].get("tool_calls"):
                msg["content"] = out.pop()["content"]
            out.append(msg)
            continue
        if not content:
            continue
        if out and out[-1]["role"] == role and not out[-1].get("tool_calls"):
            out[-1]["content"] += "\n" + content
        else:
            out.append({"role": role, "content": content})
    while out and out[0]["role"] != "user":
        out.pop(0)
    return out


@dataclass
class Conversation:
    """Messages for one brain task: system prompt, prior turns, and the current
    exchange (the new user message plus any tool-call loop that follows)."""

    system: str
    history: list[dict]
    current: list[dict]
    max_prompt_tokens: int = 6000

    def add_assistant(self, text: str, tool_calls: list[ToolCall]):
        msg: dict = {"role": "assistant", "content": text or ""}
        if tool_calls:
            msg["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.name, "arguments": jsonlib.dumps(tc.arguments)},
                }
                for tc in tool_calls
            ]
        self.current.append(msg)

    def add_tool_result(self, call_id: str, output: str):
        self.current.append({"role": "tool", "tool_call_id": call_id, "content": output})

    def add_user(self, content: str):
        self.current.append({"role": "user", "content": content})

    def messages(self) -> list[dict]:
        """Assemble the request, trimming to fit max_prompt_tokens.

        Oldest history turns go first; then older tool outputs in the current
        exchange are shortened. The system prompt and the new message are kept."""
        history = list(self.history)
        current = [dict(m) for m in self.current]
        sys_msg = {"role": "system", "content": self.system}

        def total() -> int:
            return estimate_tokens([sys_msg, *history, *current])

        budget = self.max_prompt_tokens
        if len(current) == 1:  # first request: leave room for the tool loop
            budget -= _LOOP_RESERVE_TOKENS
        while history and total() > budget:
            history.pop(0)
            while history and history[0]["role"] != "user":
                history.pop(0)

        if total() > self.max_prompt_tokens:
            # Oldest tool outputs first; the newest is shortened only as a last resort.
            for i in [i for i, m in enumerate(current) if m["role"] == "tool"]:
                if total() <= self.max_prompt_tokens:
                    break
                content = current[i]["content"]
                if not content.endswith(_TRIMMED_NOTE):
                    current[i]["content"] = content[:400] + _TRIMMED_NOTE

        if total() > self.max_prompt_tokens:
            logger.warning("Prompt still ~%d tokens after trimming (budget %d)", total(), self.max_prompt_tokens)
        return [sys_msg, *history, *current]


class Brain:
    """Nora's main model: real chat turns, native tool calling, streamed output."""

    def __init__(
        self,
        client: LLMClient,
        template: PromptTemplate,
        owner: str = "your user",
        timeout_seconds: float | None = None,
        max_prompt_tokens: int = 6000,
    ):
        self.client = client
        self.template = template
        self.owner = owner
        self.timeout_seconds = timeout_seconds
        self.max_prompt_tokens = max_prompt_tokens

    def system_prompt(self, sections: dict[str, str]) -> str:
        """Character prompt followed by the non-empty context sections."""
        parts = [self.template.render_system(owner=self.owner).strip()]
        headings = [
            ("now", "Right now"),
            ("personality_context", "How you've come across so far"),
            ("memory_context", "Things you remember (use only if they relate to what's being discussed)"),
            ("relationship_context", "About the person you're talking with"),
            ("goal_context", "Active goal"),
            ("specialist_context", "Specialist analysis (treat as reliable; don't redo it)"),
            ("working_context", "This task so far"),
        ]
        for key, heading in headings:
            text = (sections.get(key) or "").strip()
            if text:
                parts.append(f"## {heading}\n{text}")
        return "\n\n".join(parts)

    def start(self, sections: dict[str, str], history: list[dict], user_message: str) -> Conversation:
        return Conversation(
            system=self.system_prompt(sections),
            history=normalize_turns(history),
            current=[{"role": "user", "content": user_message}],
            max_prompt_tokens=self.max_prompt_tokens,
        )

    async def stream(
        self, convo: Conversation, on_token=None,
    ) -> tuple[list[BrainAction], ChatResponse | None]:
        """Run one model call. Text streams to on_token as it arrives.

        Returns the actions to execute (tool calls, then a '_streamed_respond'
        carrying the already-displayed text for memory) and the raw response.
        The assistant message is appended to the conversation."""
        async for token in self.client.chat_stream(
            messages=convo.messages(),
            tools=BRAIN_TOOLS,
            temperature=self.template.temperature,
            max_tokens=self.template.max_tokens,
            timeout_seconds=self.timeout_seconds,
            think=self.template.think,
        ):
            if on_token:
                await on_token(token)

        response = self.client.last_stream_result
        if response is None:
            return [], None

        tool_calls = list(response.tool_calls)
        clean_text = response.text or ""
        if not tool_calls and clean_text:
            text_calls = extract_text_tool_calls(clean_text)
            if text_calls:
                logger.info("No native tool calls; extracted %d from text", len(text_calls))
                tool_calls = text_calls
                clean_text = strip_tool_call_tags(clean_text)

        convo.add_assistant(clean_text.strip(), tool_calls)

        actions = [tool_call_to_action(tc) for tc in tool_calls]
        if clean_text.strip():
            # Already shown token-by-token; the orchestrator only saves and routes it.
            actions.append(BrainAction(action="_streamed_respond", content=clean_text.strip()))
        return actions, response
