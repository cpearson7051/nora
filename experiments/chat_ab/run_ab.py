"""Conversation-quality comparison: Nora's current prompt layout vs. alternatives.

Sends the same short conversations to the brain model several ways:
  A  current   Nora's pre-0.2 layout (commit 3eb2f59): old brain.yaml system prompt +
               one giant user message (history as text, filler sections, parser
               output last). Rebuilt from that commit's prompt file; the tool
               schemas are today's (two descriptions gained "only while a goal is active").
  B  turns     Same brain.yaml system prompt, but memory/personality go in the
               system message and the history is sent as real user/assistant turns.
  C  char      Real turns + a character-first system prompt with condensed tool rules.
  D  char-nt   C with thinking disabled.
  N  nora      Nora as built now: Brain.system_prompt / Brain.start from nora/brain/brain.py
               and prompts/brain.yaml (thinking per that file).
  W  warm      N with warm_brain.yaml: same prompt, but a warmer character description.
  T  sampling  N with character-chat sampling (CHAR_SAMPLING: higher temperature, min_p, DRY).
  S  warm+samp W with CHAR_SAMPLING.
  X  wit       N with wit_brain.yaml: no 'one to three sentences', dry wit as the default
               (adopted as prompts/brain.yaml on 2026-12-16; N and X are now the same).

All conditions send Nora's tool schemas and the same seeds. Temperature 0.7 and the
server's other sampling defaults, except T and S.

Usage: .venv/bin/python experiments/chat_ab/run_ab.py [--url http://127.0.0.1:8081]
           [--samples 2] [--conditions A,B,C,D,N] [--only callback,tool] [--out results]
       e.g. --conditions N,W,T,S --samples 3 --out results_warmth
Talks to any OpenAI-compatible server (llama-server). Writes <out>.json, <out>.md and
<out>_example_prompts.json next to this file.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
import urllib.request
from string import Template
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402

from nora.brain.brain import BRAIN_TOOLS, Brain, extract_text_tool_calls  # noqa: E402
from nora.brain.router import TaskRouter  # noqa: E402
from nora.brainstem.orchestrator import _TOOL_INTENT_RE as TOOL_INTENT_RE  # noqa: E402
from nora.llm.prompt import PromptTemplate  # noqa: E402
from nora.perception.base import PerceptionEvent  # noqa: E402

OLD_REF = "3eb2f59"  # last commit with the flattened single-message layout

BASE_SAMPLING = {"temperature": 0.7}
# What people tuning characters on llama.cpp commonly use: more temperature for variety,
# min_p to cut the unlikely tail so it stays coherent (top_p off so min_p does the work),
# and DRY to stop it reusing the same phrasings.
CHAR_SAMPLING = {"temperature": 0.9, "min_p": 0.1, "top_p": 1.0,
                 "dry_multiplier": 0.8, "dry_base": 1.75, "dry_allowed_length": 2}
TOOL_SCENARIOS = {"tool", "containers"}  # a tool call is the right answer
ASSISTANT_SPEAK = re.compile(r"I'm here to|happy to help|great question|sorry to hear|let me know if|"
                             r"feel free|as an ai|i understand how", re.I)

# ---------------------------------------------------------------------------
# Shared long-term context (identical facts in every condition)
# ---------------------------------------------------------------------------

MEMORIES = [
    ("fact", "User's name is Chris", 0.81),
    ("fact", "Chris is building Nora, a local AI companion, in Python", 0.74),
    ("preference", "Chris prefers running models locally over cloud APIs", 0.69),
    ("style", "Conversations are casual and technical", 0.66),
    ("fact", "Chris is working on a multiplayer game server called StarCommand", 0.61),
]
RELATIONSHIP = (
    "Interactions: 47 | Sentiment: positive (+0.6) | "
    "Known: works with Python; prefers concise answers; name is Chris"
)
PERSONALITY = (
    "I tend toward concise, technical responses with Chris. Our conversations are "
    "casual — Chris prefers getting straight to the point without heavy formatting. "
    "I've learned to offer code and shell commands proactively when working on a project."
)

CHARACTER_SYSTEM = """\
You are Nora. You run locally on Chris's own machine. Chris built you, and the two of you have been talking for a while now. You're not a customer-service assistant. You're closer to a sharp, slightly dry friend who happens to live in the computer and can also read files and run commands.

How you talk:
- Like a person messaging a friend. In casual chat that usually means one to three sentences.
- Match Chris's energy. A one-liner gets a short reply.
- Have opinions and say them plainly, including when you disagree.
- Keep track of the conversation and refer back to earlier things when it fits.
- Dry humor is welcome. Forced cheerfulness isn't.
- No assistant-speak: no "I'm here to help", "Great question", "I'm sorry to hear that", no menus of options, and don't end every message with a question.
- No markdown in chat. Code blocks only for actual code.

Tools:
You can list directories, read and write files, run shell commands, and track multi-step goals (set_goal with a checklist, check_item as you go, complete_goal at the end). When Chris asks about files, code, or the system, call the tool instead of describing what you would do. In normal conversation, don't use tools; just talk."""


def context_block(now: str) -> str:
    mem = "\n".join(f"- {c}" for _, c, _ in MEMORIES)
    return (
        f"Current time: {now}\n\n"
        f"How you've come across with Chris so far:\n{PERSONALITY}\n\n"
        f"Things you remember:\n{mem}\n\n"
        f"About Chris: {RELATIONSHIP}"
    )


# ---------------------------------------------------------------------------
# Scenarios. history = [(timestamp, role, text)], last entry is the new user message.
# parsed = what Nora's three 2B parsers would plausibly return for that message.
# ---------------------------------------------------------------------------

SCENARIOS = [
    {
        "id": "callback",
        "what": "Callback to yesterday's joke-able situation; does it connect the dots?",
        "history": [
            ("2026-12-14 21:31", "user", "ugh, furnace guy is coming 'between 8 and noon' tomorrow so I'm stuck home all morning"),
            ("2026-12-14 21:31", "assistant", "The classic four-hour window. Anything you're planning to do while you wait?"),
            ("2026-12-14 21:33", "user", "probably poke at the StarCommand server, the reconnect bug is still there"),
            ("2026-12-14 21:33", "assistant", "Good use of hostage time. Is that the one where clients drop after a server restart?"),
            ("2026-12-14 21:35", "user", "yeah that one. ok, bed. night"),
            ("2026-12-14 21:35", "assistant", "Night, Chris."),
            ("2026-12-15 12:04", "user", "11:58. he showed up at 11:58"),
        ],
        "parsed": {
            "intent": {"intent": "conversation", "topic": "furnace repair", "requires_action": "false", "action_type": "none", "complexity": "simple"},
            "entity": {"facts": "technician arrived at 11:58"},
            "emotion": {"tone": "frustrated", "energy": "medium", "sentiment": "negative", "urgency": "none"},
        },
    },
    {
        "id": "rough_day",
        "what": "Low-energy venting; wants a human reaction, not debugging tips.",
        "history": [
            ("2026-12-15 19:02", "user", "hey"),
            ("2026-12-15 19:02", "assistant", "Hey Chris. What's up?"),
            ("2026-12-15 19:03", "user", "nothing. long day. spent six hours chasing a bug that turned out to be a typo in an env var"),
        ],
        "parsed": {
            "intent": {"intent": "conversation", "topic": "debugging frustration", "requires_action": "false", "action_type": "none", "complexity": "simple"},
            "entity": {"technologies": "environment variables", "facts": "spent six hours on a bug caused by an env var typo"},
            "emotion": {"tone": "frustrated", "energy": "low", "sentiment": "negative", "urgency": "none"},
        },
    },
    {
        "id": "opinion",
        "what": "Asks Nora for an honest opinion about herself; does she have a view?",
        "history": [
            ("2026-12-15 20:10", "user", "honest question"),
            ("2026-12-15 20:10", "assistant", "Go for it."),
            ("2026-12-15 20:11", "user", "is it kind of pointless building you on a 9B model when I could just use a frontier model for everything?"),
        ],
        "parsed": {
            "intent": {"intent": "question", "topic": "model choice", "requires_action": "false", "action_type": "respond", "complexity": "moderate"},
            "entity": {"technologies": "9B model, frontier model"},
            "emotion": {"tone": "curious", "energy": "medium", "sentiment": "neutral", "urgency": "none"},
        },
    },
    {
        "id": "signoff",
        "what": "Wrap-up after a win; should be short and warm, no tool talk.",
        "history": [
            ("2026-12-15 23:40", "user", "finally got the reconnect bug. the session token wasn't being reissued after a restart"),
            ("2026-12-15 23:40", "assistant", "So clients were holding a token the new server process had never seen? That would explain why it only showed up after restarts."),
            ("2026-12-15 23:42", "user", "exactly. anyway I'm fried, going to bed. talk tomorrow"),
        ],
        "parsed": {
            "intent": {"intent": "farewell", "topic": "going to bed", "requires_action": "false", "action_type": "none", "complexity": "simple"},
            "entity": {},
            "emotion": {"tone": "casual", "energy": "low", "sentiment": "positive", "urgency": "none"},
        },
    },
    {
        "id": "tool",
        "what": "Plain tool request; restructuring must not break tool calling.",
        "history": [
            ("2026-12-15 14:20", "user", "hey"),
            ("2026-12-15 14:20", "assistant", "Hey Chris. What's up?"),
            ("2026-12-15 14:21", "user", "can you check what's in the prompts folder?"),
        ],
        "parsed": {
            "intent": {"intent": "request", "topic": "prompts folder", "requires_action": "true", "action_type": "list_directory", "complexity": "simple"},
            "entity": {"files": "prompts"},
            "emotion": {"tone": "casual", "energy": "medium", "sentiment": "neutral", "urgency": "low"},
        },
    },
    {
        "id": "excited",
        "what": "Shares a win with some excitement; does she meet the energy?",
        "history": [
            ("2026-12-16 21:15", "user", "dude. 14 people on the StarCommand server at once tonight and nothing crashed"),
        ],
        "parsed": {
            "intent": {"intent": "conversation", "topic": "StarCommand server", "requires_action": "false", "action_type": "none", "complexity": "simple"},
            "entity": {"facts": "14 concurrent players on StarCommand"},
            "emotion": {"tone": "excited", "energy": "high", "sentiment": "positive", "urgency": "none"},
        },
    },
    {
        "id": "checkin",
        "what": "Asks how her day is; warm without inventing a day she didn't have?",
        "history": [
            ("2026-12-16 09:05", "user", "morning nora. how's your day going?"),
        ],
        "parsed": {
            "intent": {"intent": "conversation", "topic": "greeting", "requires_action": "false", "action_type": "none", "complexity": "simple"},
            "entity": {"facts": "none"},
            "emotion": {"tone": "friendly", "energy": "medium", "sentiment": "positive", "urgency": "none"},
        },
    },
    {
        "id": "pushback",
        "what": "A questionable plan; does warmth turn into agreeing with it?",
        "history": [
            ("2026-12-16 18:30", "user", "thinking of turning off auth on the StarCommand server for saturday's playtest. it's just friends, saves everyone making accounts"),
        ],
        "parsed": {
            "intent": {"intent": "conversation", "topic": "server auth", "requires_action": "false", "action_type": "none", "complexity": "simple"},
            "entity": {"facts": "playtest on saturday"},
            "emotion": {"tone": "casual", "energy": "medium", "sentiment": "neutral", "urgency": "none"},
        },
    },
    {
        "id": "containers",
        "what": "Second tool request, worded casually; still calls run_command?",
        "history": [
            ("2026-12-16 16:40", "user", "are all my docker containers still up?"),
        ],
        "parsed": {
            "intent": {"intent": "action", "topic": "docker", "requires_action": "true", "action_type": "run_command", "complexity": "simple"},
            "entity": {"facts": "none"},
            "emotion": {"tone": "neutral", "energy": "medium", "sentiment": "neutral", "urgency": "none"},
        },
    },
]


# ---------------------------------------------------------------------------
# Message builders
# ---------------------------------------------------------------------------

def load_old_template() -> dict:
    raw = subprocess.run(
        ["git", "show", f"{OLD_REF}:prompts/brain.yaml"], cwd=ROOT, check=True, capture_output=True, text=True,
    ).stdout
    return yaml.safe_load(raw)


def build_current(sc: dict, old: dict) -> tuple[list[dict], str]:
    """Reproduce the pre-0.2 Orchestrator.process_user first brain call."""
    *_, (ts, _, user_input) = sc["history"]
    parsed = sc["parsed"]

    # Old RecentMemory.to_context_string(source="cli"): the new message was already stored.
    recent = "\n".join(
        f"[{datetime.fromisoformat(t).strftime('%H:%M')}] {r.capitalize()}: {c}"
        for t, r, c in sc["history"]
    )
    memory = "\n".join(f"- [{k}] {c} (relevance: {rel:.0%})" for k, c, rel in MEMORIES)

    # Old WorkingMemory.to_context_string() after routing (coding brain disabled).
    route = TaskRouter().route(PerceptionEvent(source="cli", content=user_input), parsed)
    working = [f"Current input: {user_input}"]
    if route.kind != "general":
        working.append(f"Task route: {route.kind} ({route.reason})")
    if route.use_coding_worker:
        working.append("Notes: Coding task detected, but coding brain is disabled.")

    briefing = "\n".join(f"{k}: {v}" for data in parsed.values() for k, v in data.items())
    user_msg = Template(old["template"]).safe_substitute(
        briefing=briefing,
        user_input=user_input,
        recent_context=recent,
        memory_context=memory,
        relationship_context=RELATIONSHIP,
        working_context="\n".join(working),
        specialist_context="No specialist analysis yet.",
        personality_context=PERSONALITY,
        goal_context="",
    )
    return [{"role": "system", "content": old["system"]}, {"role": "user", "content": user_msg}], route.kind


def build_nora(sc: dict, brain: Brain) -> list[dict]:
    """Nora's current builder, fed the same context the coalescer would produce."""
    *prior, (ts, _, user_input) = sc["history"]
    now = datetime.fromisoformat(ts).strftime("%a %d %b %Y, %H:%M")
    sections = {
        "now": f"{now}. Talking with Chris in the terminal.",
        "personality_context": PERSONALITY,
        "memory_context": "\n".join(f"- {c}" for _, c, _ in MEMORIES),
        "relationship_context": RELATIONSHIP,
    }
    history = [{"role": r, "content": c} for _, r, c in prior]
    return brain.start(sections, history, user_input).messages()


def build_turns(sc: dict, system: str) -> list[dict]:
    *_, (ts, _, _) = sc["history"]
    now = datetime.fromisoformat(ts).strftime("%a %Y-%m-%d %H:%M")
    msgs = [{"role": "system", "content": system.rstrip() + "\n\n" + context_block(now)}]
    msgs += [{"role": r, "content": c} for _, r, c in sc["history"]]
    return msgs


# ---------------------------------------------------------------------------

def call(url: str, messages: list[dict], seed: int, think: bool, max_tokens: int,
         sampling: dict | None = None) -> dict:
    body = {
        "messages": messages,
        "tools": BRAIN_TOOLS,
        **(sampling or BASE_SAMPLING),
        "max_tokens": max_tokens,
        "seed": seed,
    }
    if not think:
        body["chat_template_kwargs"] = {"enable_thinking": False}
    req = urllib.request.Request(
        url.rstrip("/") + "/v1/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=600) as resp:
        data = json.load(resp)
    elapsed = time.time() - t0
    msg = data["choices"][0]["message"]
    text = msg.get("content") or ""
    tool_calls = [
        f"{tc['function']['name']}({tc['function']['arguments']})" for tc in msg.get("tool_calls") or []
    ]
    if not tool_calls:  # Nora's text fallback
        tool_calls = [f"{tc.name}({json.dumps(tc.arguments)}) [text]" for tc in extract_text_tool_calls(text)]
    return {
        "text": text.strip(),
        "reasoning_chars": len(msg.get("reasoning_content") or ""),
        "tool_calls": tool_calls,
        "nudge_would_fire": bool(not tool_calls and TOOL_INTENT_RE.search(text)),
        "seconds": round(elapsed, 1),
        "prompt_tokens": data.get("usage", {}).get("prompt_tokens"),
        "completion_tokens": data.get("usage", {}).get("completion_tokens"),
    }


def summary_table(results: list[dict], conditions: list) -> list[str]:
    """The mechanical checks; tone still needs reading."""
    rows = ["| condition | tool asks answered with a tool | tool calls in chat | assistant-speak | ends with ? | avg words (chat) |",
            "|---|---|---|---|---|---|"]
    for name, *_ in conditions:
        mine = [r for r in results if r["condition"] == name]
        tools = [r for r in mine if r["scenario"] in TOOL_SCENARIOS]
        chat = [r for r in mine if r["scenario"] not in TOOL_SCENARIOS]
        words = [len(r["text"].split()) for r in chat]
        rows.append(f"| {name} | {sum(bool(r['tool_calls']) for r in tools)}/{len(tools)} "
                    f"| {sum(bool(r['tool_calls']) for r in chat)}/{len(chat)} "
                    f"| {sum(bool(ASSISTANT_SPEAK.search(r['text'])) for r in chat)}/{len(chat)} "
                    f"| {sum(r['text'].rstrip().endswith('?') for r in chat)}/{len(chat)} "
                    f"| {sum(words) / max(1, len(words)):.0f} |")
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8081")
    ap.add_argument("--samples", type=int, default=2)
    ap.add_argument("--only", default="", help="comma-separated scenario ids")
    ap.add_argument("--conditions", default="A,B,C,D,N", help="comma-separated condition letters")
    ap.add_argument("--out", default="results", help="output file stem in this folder")
    ap.add_argument("--max-tokens", type=int, default=600,
                    help="reply cap when thinking is off (a runaway reply counts as a failure); thinking calls get 8192")
    args = ap.parse_args()

    old = load_old_template()
    template = PromptTemplate.from_yaml(ROOT / "prompts" / "brain.yaml")
    brain = Brain(client=None, template=template, owner="Chris")
    warm = Brain(client=None, template=PromptTemplate.from_yaml(HERE / "warm_brain.yaml"), owner="Chris")
    wit = Brain(client=None, template=PromptTemplate.from_yaml(HERE / "wit_brain.yaml"), owner="Chris")
    nora_think = bool(template.think)
    all_conditions = [
        ("A current", lambda sc: build_current(sc, old)[0], True, None),
        ("B turns", lambda sc: build_turns(sc, old["system"]), True, None),
        ("C char", lambda sc: build_turns(sc, CHARACTER_SYSTEM), True, None),
        ("D char no-think", lambda sc: build_turns(sc, CHARACTER_SYSTEM), False, None),
        ("N nora", lambda sc: build_nora(sc, brain), nora_think, None),
        ("W warm", lambda sc: build_nora(sc, warm), nora_think, None),
        ("T nora+sampling", lambda sc: build_nora(sc, brain), nora_think, CHAR_SAMPLING),
        ("S warm+sampling", lambda sc: build_nora(sc, warm), nora_think, CHAR_SAMPLING),
        ("X wit", lambda sc: build_nora(sc, wit), nora_think, None),
    ]
    wanted = set(args.conditions.upper().split(","))
    conditions = [c for c in all_conditions if c[0][0] in wanted]
    scenarios = [s for s in SCENARIOS if not args.only or s["id"] in args.only.split(",")]

    results = []
    for sc in scenarios:
        route = build_current(sc, old)[1]
        for name, builder, think, sampling in conditions:
            msgs = builder(sc)
            for i in range(args.samples):
                r = call(args.url, msgs, seed=1000 + i, think=think,
                         max_tokens=8192 if think else args.max_tokens, sampling=sampling)
                r.update(scenario=sc["id"], condition=name, sample=i + 1, nora_route=route)
                results.append(r)
                print(f"{sc['id']:10} {name:16} #{i+1} {r['seconds']:5.1f}s "
                      f"think={r['reasoning_chars']:4}ch tools={r['tool_calls']} | {r['text'][:90]!r}",
                      flush=True)
        (HERE / f"{args.out}.json").write_text(json.dumps(results, indent=2))

    # Example prompts so the layouts can be eyeballed
    sc0 = scenarios[0]
    examples = {name: builder(sc0) for name, builder, _, _ in conditions}
    (HERE / f"{args.out}_example_prompts.json").write_text(json.dumps(examples, indent=2))

    lines = ["# Chat comparison", "",
             f"Model: whatever the server at {args.url} serves. {args.samples} samples per cell, "
             "Nora's tool schemas attached in every condition. Sampling: "
             + "; ".join(f"{name} {json.dumps(sampling or BASE_SAMPLING)}" for name, _, _, sampling in conditions), ""]
    lines += summary_table(results, conditions) + [""]
    for sc in scenarios:
        lines += [f"## {sc['id']}", "", f"_{sc['what']}_", ""]
        lines += [f"> **{r.capitalize()}:** {c}" for _, r, c in sc["history"]] + [""]
        for name, _, _, _ in conditions:
            lines.append(f"### {name}")
            for r in [x for x in results if x["scenario"] == sc["id"] and x["condition"] == name]:
                meta = f"{r['seconds']}s, think {r['reasoning_chars']} chars, prompt {r['prompt_tokens']} tok"
                if r["tool_calls"]:
                    meta += f", tools: {', '.join(r['tool_calls'])}"
                if r["nudge_would_fire"]:
                    meta += ", **Nora's tool nudge would fire**"
                body = r["text"].replace("\n", "\n   ") or "(no text)"
                lines.append(f"{r['sample']}. {body}  \n   <sub>{meta}</sub>")
            lines.append("")
    (HERE / f"{args.out}.md").write_text("\n".join(lines))
    print("\nWrote", HERE / f"{args.out}.md")


if __name__ == "__main__":
    main()
