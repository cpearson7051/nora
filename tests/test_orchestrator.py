from __future__ import annotations

import json

import pytest

from nora import ui
from nora.action.file_ops import ListDirectoryAction
from nora.brain.brain import Brain
from nora.brainstem.budget import BudgetManager
from nora.brainstem.orchestrator import MADE_UP_NUDGE, Orchestrator, _TOOL_INTENT_RE, looks_like_made_up_output
from nora.coalescer.coalescer import Coalescer
from nora.llm.client import ChatResponse, ToolCall
from nora.llm.prompt import PromptTemplate
from nora.memory.longterm import LongTermMemory
from nora.memory.recent import RecentMemory
from nora.memory.relationship import RelationshipMemory
from nora.memory.working import WorkingMemory
from nora.perception.base import PerceptionEvent


@pytest.mark.parametrize("text", [
    "Let me check the prompts folder.",
    "I'll read config.yaml for you",
    "let me look at the logs real quick",
    "I'll list what's in nora/brain",
    # The two misses from experiments/chat_ab/results_warmth.md
    "Let me check which containers you have running and if they're all still up.",
    "Let me check which containers are running for you.",
    "I'll check the GPU temperature.",
    "let me look at the docker status",
])
def test_nudge_fires_on_announced_file_actions(text):
    assert _TOOL_INTENT_RE.search(text)


@pytest.mark.parametrize("text", [
    "Ha, I'll see you tomorrow then!",
    "I'll check in tomorrow.",
    "That sounds rough. I'll look forward to hearing how it goes.",
    "Let me think about that... honestly I'll get back to you.",
    "Sleep tight, I'll be here if the server decides to wake up again.",
    "Hope the GPU holds up at the playtest, I'll be here.",
])
def test_nudge_ignores_ordinary_chat(text):
    assert not _TOOL_INTENT_RE.search(text)


class AllowAll:
    async def check(self, action_type, description, source="cli"):
        return True


@pytest.fixture(autouse=True)
def quiet_ui(monkeypatch):
    for name in ("nora_prefix", "nora_goal_prefix", "newline", "write_token", "tool_header",
                 "tool_output", "goal_created", "goal_completed", "checklist_pending",
                 "checklist_done", "checklist_skipped", "goal_paused", "error"):
        monkeypatch.setattr(ui, name, lambda *a, **k: None)


async def make_orchestrator(store, client, events=None, safety=None):
    template = PromptTemplate(name="brain", model="m", temperature=0.7, max_tokens=100,
                              system="You are Nora, built by $owner.", think=False)
    recent = RecentMemory(store, 25)
    longterm = LongTermMemory(store, None)
    relationships = RelationshipMemory(store)
    return Orchestrator(
        coalescer=Coalescer(recent, longterm, relationships, None, owner="Chris"),
        brain=Brain(client, template, owner="Chris"),
        action_handlers={"list_directory": ListDirectoryAction()},
        safety=safety or AllowAll(),
        working_memory=WorkingMemory(),
        recent_memory=recent,
        relationship_memory=relationships,
        budget=BudgetManager(max_loops=5, timeout_seconds=60),
        events=events,
    ), longterm


async def test_chat_message_is_one_call_with_real_turns(store, scripted_chat):
    await store.add_conversation("user", "the furnace guy comes tomorrow", "cli")
    await store.add_conversation("assistant", "The classic four-hour window.", "cli")
    await store.add_conversation("user", "elsewhere", "terrarium:general")
    client = scripted_chat([ChatResponse(text="Right on the edge. Classic.")])
    orch, longterm = await make_orchestrator(store, client)
    await longterm.add("Chris had a furnace technician visit scheduled", "fact")

    await orch.process_user(PerceptionEvent(source="cli", content="he showed up at 11:58, furnace guy"))

    assert len(client.requests) == 1
    msgs = client.requests[0]
    assert [(m["role"], m["content"]) for m in msgs[1:]] == [
        ("user", "the furnace guy comes tomorrow"),
        ("assistant", "The classic four-hour window."),
        ("user", "he showed up at 11:58, furnace guy"),
    ]
    system = msgs[0]["content"]
    assert system.startswith("You are Nora, built by Chris.")
    assert "Talking with Chris in the terminal" in system
    assert "Working directory: " in system
    assert "- Chris had a furnace technician visit scheduled" in system

    turns = await store.get_recent_conversations(10, source="cli")
    assert [t["content"] for t in turns[-2:]] == ["he showed up at 11:58, furnace guy", "Right on the edge. Classic."]
    rel = await store.get_or_create_relationship("user")
    assert rel["interaction_count"] == 1


async def test_tool_loop_sends_results_with_call_ids(store, scripted_chat, tmp_path):
    folder = tmp_path / "prompts"
    folder.mkdir()
    (folder / "brain.yaml").write_text("x")
    client = scripted_chat([
        ChatResponse(tool_calls=[ToolCall("list_directory", {"path": str(folder)}, "call_1")]),
        ChatResponse(text="Just brain.yaml in there."),
    ])
    orch, _ = await make_orchestrator(store, client)

    await orch.process_user(PerceptionEvent(source="cli", content="what's in that folder?"))

    assert len(client.requests) == 2
    follow_up = client.requests[1]
    assert follow_up[-2]["role"] == "assistant"
    assert follow_up[-2]["tool_calls"][0]["id"] == "call_1"
    assert follow_up[-1] == {"role": "tool", "tool_call_id": "call_1", "content": "[f] brain.yaml"}
    turns = await store.get_recent_conversations(10, source="cli")
    assert turns[-1]["content"] == "Just brain.yaml in there."


async def test_stray_complete_goal_is_ignored_without_extra_call(store, scripted_chat):
    client = scripted_chat([ChatResponse(
        text="Night.", tool_calls=[ToolCall("complete_goal", {"summary": "said goodnight"}, "g1")],
    )])
    orch, _ = await make_orchestrator(store, client)
    await orch.process_user(PerceptionEvent(source="cli", content="going to bed"))
    assert len(client.requests) == 1


async def test_announced_action_gets_one_nudge(store, scripted_chat):
    client = scripted_chat([
        ChatResponse(text="Let me check the prompts folder."),
        ChatResponse(text="Let me check the prompts folder."),
    ])
    orch, _ = await make_orchestrator(store, client)
    await orch.process_user(PerceptionEvent(source="cli", content="what's in prompts?"))
    assert len(client.requests) == 2
    assert client.requests[1][-1]["role"] == "user" and "didn't call a tool" in client.requests[1][-1]["content"]


async def test_file_tools_expand_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "notes.txt").write_text("hi")
    result = await ListDirectoryAction().execute(path="~")
    assert result.success and "[f] notes.txt" in result.output


async def test_goal_is_set_then_advanced_one_call_per_step(store, scripted_chat, tmp_path):
    client = scripted_chat([
        ChatResponse(text="On it.", tool_calls=[ToolCall(
            "set_goal", {"description": "Survey the folder", "checklist": ["List it", "Summarize"]}, "s1")]),
        ChatResponse(tool_calls=[
            ToolCall("list_directory", {"path": str(tmp_path)}, "s2"),
            ToolCall("check_item", {"index": 0}, "s3"),
        ]),
    ])
    orch, _ = await make_orchestrator(store, client)
    await orch.process_user(PerceptionEvent(source="cli", content="survey that folder"))
    goal = orch.goals.active_goal
    assert goal and goal.description == "Survey the folder"
    assert len(client.requests) == 1

    await orch.process_goal_step(goal.id)
    assert len(client.requests) == 2
    step_prompt = client.requests[1]
    assert "## Active goal\nGoal: Survey the folder" in step_prompt[0]["content"]
    assert step_prompt[-1]["content"].startswith("(Autonomous goal step")
    assert goal.checklist[0].done and not goal.checklist[1].done
    assert [s.action for s in goal.steps] == ["list_directory", "check_item"]


def drain(q) -> list[dict]:
    events = []
    while not q.empty():
        events.append(q.get_nowait())
    return events


async def test_events_trace_a_tool_reply(store, scripted_chat, tmp_path):
    from nora.events import EventBus
    (tmp_path / "notes.txt").write_text("hi")
    client = scripted_chat([
        ChatResponse(text="", tool_calls=[ToolCall("list_directory", {"path": str(tmp_path)}, "c1")]),
        ChatResponse(text="Just notes.txt in there."),
    ])
    bus = EventBus()
    q = bus.subscribe()
    orch, longterm = await make_orchestrator(store, client, events=bus)
    await longterm.add("Chris keeps his notes in plain text files", "preference")

    await orch.process_user(PerceptionEvent(source="app", content="what's in my notes folder? plain text files?"))

    events = drain(q)
    types = [e["type"] for e in events]
    states = [e["state"] for e in events if e["type"] == "state"]
    assert types[0] == "user" and events[0]["text"].startswith("what's in")
    assert states == ["thinking", "tool", "thinking", "talking", "idle"]
    memories = next(e for e in events if e["type"] == "memories")
    assert memories["items"] == ["Chris keeps his notes in plain text files"]
    tool = next(e for e in events if e["type"] == "tool")
    assert tool["name"] == "list_directory" and tool["success"] and "notes.txt" in tool["output"]
    assert "".join(e["text"] for e in events if e["type"] == "token") == "Just notes.txt in there."
    assert [e["text"] for e in events if e["type"] == "reply"] == ["Just notes.txt in there."]
    done = next(e for e in events if e["type"] == "done")
    assert done["model_calls"] == 2 and done["source"] == "app" and done["wait_ms"] is not None
    assert all(e.get("source") == "app" for e in events if "source" in e)


async def test_app_messages_count_as_the_owner(store, scripted_chat):
    client = scripted_chat([ChatResponse(text="Hey.")])
    orch, _ = await make_orchestrator(store, client)
    await orch.process_user(PerceptionEvent(source="app", content="hey"))
    system = client.requests[0][0]["content"]
    assert "Talking with Chris in the Nora app." in system


async def test_confirm_actions_ask_the_approver_for_their_source(store, scripted_chat, tmp_path):
    from nora.action.safety import SafetyGate
    asked = []

    async def deny(action_type, description, source):
        asked.append((action_type, source))
        return False

    gate = SafetyGate({"list_directory": "confirm"}, interactive=False)
    gate.register_approver("app", deny)
    client = scripted_chat([
        ChatResponse(text="", tool_calls=[ToolCall("list_directory", {"path": str(tmp_path)}, "c1")]),
        ChatResponse(text="Okay, I won't."),
    ])
    orch, _ = await make_orchestrator(store, client, safety=gate)
    await orch.process_user(PerceptionEvent(source="app", content="list my temp folder"))
    assert asked == [("list_directory", "app")]
    assert client.requests[1][-1] == {"role": "tool", "tool_call_id": "c1", "content": "The user denied this action."}

    # A source with no approver and no terminal is denied without asking anyone.
    client2 = scripted_chat([
        ChatResponse(text="", tool_calls=[ToolCall("list_directory", {"path": str(tmp_path)}, "c2")]),
        ChatResponse(text="Can't."),
    ])
    orch2, _ = await make_orchestrator(store, client2, safety=gate)
    await orch2.process_user(PerceptionEvent(source="terrarium:general", content="list it"))
    assert asked == [("list_directory", "app")]
    assert client2.requests[1][-1]["content"] == "The user denied this action."


async def test_tool_calls_are_kept_with_the_reply_and_replayed_next_turn(store, scripted_chat, tmp_path):
    # Without this the history shows Nora answering "what's in there?" with no tool
    # call, and the model learns to make answers up instead of running the tool.
    folder = tmp_path / "prompts"
    folder.mkdir()
    (folder / "brain.yaml").write_text("x")
    client = scripted_chat([
        ChatResponse(text="Let me look.", tool_calls=[ToolCall("list_directory", {"path": str(folder)}, "call_1")]),
        ChatResponse(text="Just brain.yaml in there."),
        ChatResponse(text="Still just the one."),
    ])
    orch, _ = await make_orchestrator(store, client)

    await orch.process_user(PerceptionEvent(source="cli", content="what's in that folder?"))
    await orch.process_user(PerceptionEvent(source="cli", content="and now?"))

    replay = client.requests[2][1:]
    assert [m["role"] for m in replay] == ["user", "assistant", "tool", "assistant", "user"]
    call = replay[1]
    assert call["content"] == "Let me look."
    assert call["tool_calls"][0]["function"]["name"] == "list_directory"
    assert json.loads(call["tool_calls"][0]["function"]["arguments"]) == {"path": str(folder)}
    assert replay[2] == {"role": "tool", "tool_call_id": call["tool_calls"][0]["id"], "content": "[f] brain.yaml"}
    assert replay[3] == {"role": "assistant", "content": "Just brain.yaml in there."}

    # The app's history and the stored text are unchanged.
    turns = await store.get_recent_conversations(10, source="cli")
    assert [t["content"] for t in turns] == [
        "what's in that folder?", "Let me look.", "Just brain.yaml in there.", "and now?", "Still just the one.",
    ]
    assert json.loads(turns[2]["tools"])[0]["output"] == "[f] brain.yaml"
    assert turns[1]["tools"] is None and turns[4]["tools"] is None


@pytest.mark.parametrize("text", [
    "Running it now:\n\nTotal: 28.4%\nCPU0: 0.0%",
    "RAM: 38Gi / 60Gi (63.3%)\n\nStill breathing easy.",
    "Alright, I actually ran it this time. Looks quiet.",
    "There it is, the actual tool call result this time: all idle.",
    "GPU temp: 64°C, comfortable.",
])
def test_made_up_output_is_detected(text):
    assert looks_like_made_up_output(text)


@pytest.mark.parametrize("text", [
    "I'm running it locally on purpose, privacy matters.",
    "Ran it by my sister first.",
    "CPU: mostly idle, by the sound of it.",
    "Total: 3 days of debugging for a typo.",
    "Memory: you said that last week.",
])
def test_made_up_output_ignores_chat(text):
    assert not looks_like_made_up_output(text)


async def test_made_up_output_is_dropped_and_nudged_to_run_the_tool(store, scripted_chat, tmp_path):
    from nora.events import EventBus
    client = scripted_chat([
        ChatResponse(text="Running it now:\n\nTotal: 28.4%\nCPU0: 0.0%"),
        ChatResponse(tool_calls=[ToolCall("list_directory", {"path": str(tmp_path)}, "c1")]),
        ChatResponse(text="Real numbers this time."),
    ])
    bus = EventBus()
    q = bus.subscribe()
    orch, _ = await make_orchestrator(store, client, events=bus)

    await orch.process_user(PerceptionEvent(source="app", content="check system cpu for me"))

    assert len(client.requests) == 3
    assert client.requests[1][-1] == {"role": "user", "content": MADE_UP_NUDGE}
    turns = await store.get_recent_conversations(10, source="app")
    assert [t["content"] for t in turns] == ["check system cpu for me", "Real numbers this time."]
    assert json.loads(turns[1]["tools"])[0]["name"] == "list_directory"
    notices = [e for e in drain(q) if e["type"] == "notice"]
    assert len(notices) == 1 and "didn't come from a command" in notices[0]["text"]


async def test_numbers_after_a_real_run_are_not_flagged(store, scripted_chat, tmp_path):
    client = scripted_chat([
        ChatResponse(tool_calls=[ToolCall("list_directory", {"path": str(tmp_path)}, "c1")]),
        ChatResponse(text="Total: 12.0%\nCPU0: 3.0%"),
    ])
    orch, _ = await make_orchestrator(store, client)
    await orch.process_user(PerceptionEvent(source="app", content="check system cpu for me"))
    assert len(client.requests) == 2
