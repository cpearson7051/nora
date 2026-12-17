from __future__ import annotations

from nora.brain.brain import Brain, Conversation, normalize_turns
from nora.llm.client import ChatResponse, ToolCall
from nora.llm.prompt import PromptTemplate

TEMPLATE = PromptTemplate(
    name="brain", model="m", temperature=0.7, max_tokens=100,
    system="You are Nora, built by $owner.", think=False,
)


def test_normalize_turns_merges_and_starts_with_user():
    turns = [
        {"role": "assistant", "content": "orphan"},
        {"role": "user", "content": "hey"},
        {"role": "user", "content": "you there?"},
        {"role": "assistant", "content": ""},
        {"role": "assistant", "content": "Yep."},
    ]
    assert normalize_turns(turns) == [
        {"role": "user", "content": "hey\nyou there?"},
        {"role": "assistant", "content": "Yep."},
    ]


def test_system_prompt_fills_owner_and_skips_empty_sections():
    brain = Brain(client=None, template=TEMPLATE, owner="Chris")
    text = brain.system_prompt({"now": "Tue 12:04", "memory_context": "", "goal_context": "Goal: x"})
    assert text.startswith("You are Nora, built by Chris.")
    assert "## Right now\nTue 12:04" in text
    assert "## Active goal\nGoal: x" in text
    assert "remember" not in text


def test_messages_end_with_new_user_message():
    brain = Brain(client=None, template=TEMPLATE, owner="Chris")
    convo = brain.start({}, [{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}], "c")
    assert [(m["role"], m["content"]) for m in convo.messages()[1:]] == [
        ("user", "a"), ("assistant", "b"), ("user", "c"),
    ]


def test_trimming_drops_oldest_history_first():
    history = []
    for i in range(40):
        history += [{"role": "user", "content": f"question {i} " + "x" * 200},
                    {"role": "assistant", "content": f"answer {i} " + "y" * 200}]
    convo = Conversation(system="sys", history=history,
                         current=[{"role": "user", "content": "newest"}], max_prompt_tokens=3000)
    msgs = convo.messages()
    assert msgs[0]["content"] == "sys"
    assert msgs[-1]["content"] == "newest"
    assert msgs[1]["role"] == "user"
    kept = [m["content"].split()[1] for m in msgs[1:-1]]
    assert kept[-1] == "39" and "0" not in kept  # newest kept, oldest dropped
    assert len(msgs) < 82


def test_trimming_shortens_old_tool_outputs():
    convo = Conversation(system="sys", history=[], current=[{"role": "user", "content": "read both"}],
                         max_prompt_tokens=2500)
    convo.add_assistant("", [ToolCall("read_file", {"path": "a"}, "c1")])
    convo.add_tool_result("c1", "A" * 6000)
    convo.add_assistant("", [ToolCall("read_file", {"path": "b"}, "c2")])
    convo.add_tool_result("c2", "B" * 600)
    tool_msgs = [m for m in convo.messages() if m["role"] == "tool"]
    assert tool_msgs[0]["content"].startswith("A" * 400) and "trimmed" in tool_msgs[0]["content"]
    assert tool_msgs[1]["content"] == "B" * 600
    assert len(convo.current[2]["content"]) == 6000  # the stored conversation is untouched


async def test_stream_returns_tool_actions_and_records_openai_format(scripted_chat):
    client = scripted_chat([ChatResponse(text="On it.", tool_calls=[ToolCall("list_directory", {"path": "prompts"}, "call_9")])])
    brain = Brain(client=client, template=TEMPLATE, owner="Chris")
    convo = brain.start({}, [], "what's in prompts?")
    tokens = []

    async def on_token(t):
        tokens.append(t)

    actions, resp = await brain.stream(convo, on_token)
    assert tokens == ["On it."]
    assert [(a.action, a.path, a.call_id) for a in actions] == [
        ("list_directory", "prompts", "call_9"), ("_streamed_respond", "", ""),
    ]
    assistant = convo.current[-1]
    assert assistant["role"] == "assistant" and assistant["content"] == "On it."
    assert assistant["tool_calls"] == [{
        "id": "call_9", "type": "function",
        "function": {"name": "list_directory", "arguments": '{"path": "prompts"}'},
    }]


async def test_stream_falls_back_to_text_tool_calls(scripted_chat):
    text = 'Checking.\n<tool_call>{"name": "read_file", "arguments": {"path": "x.py"}}</tool_call>'
    brain = Brain(client=scripted_chat([ChatResponse(text=text)]), template=TEMPLATE)
    convo = brain.start({}, [], "read x.py")
    actions, _ = await brain.stream(convo)
    assert actions[0].action == "read_file" and actions[0].path == "x.py" and actions[0].call_id
    assert actions[1].content == "Checking."


def test_normalize_turns_keeps_past_tool_calls_in_order():
    call = {"id": "past7_0", "type": "function", "function": {"name": "run_command", "arguments": '{"command": "free -h"}'}}
    turns = [
        {"role": "tool", "tool_call_id": "orphan", "content": "no call before me"},
        {"role": "user", "content": "check the ram"},
        {"role": "assistant", "content": "On it."},
        {"role": "assistant", "content": "", "tool_calls": [call]},
        {"role": "tool", "tool_call_id": "past7_0", "content": "Mem: 38Gi / 60Gi"},
        {"role": "assistant", "content": "38 of 60. Breathing easy."},
    ]
    assert normalize_turns(turns) == [
        {"role": "user", "content": "check the ram"},
        {"role": "assistant", "content": "On it.", "tool_calls": [call]},
        {"role": "tool", "tool_call_id": "past7_0", "content": "Mem: 38Gi / 60Gi"},
        {"role": "assistant", "content": "38 of 60. Breathing easy."},
    ]
