# Nora

**Neural Operations and Reasoning Assistant** — a local AI companion with persistent memory and a personality that develops over time.

Nora runs on your own hardware against any OpenAI-compatible server (llama.cpp's `llama-server`, Ollama's `/v1`, and so on). She's built to share one mid-sized model with other programs: a normal chat message is a single model call, background memory work waits until the conversation has gone quiet, and she never sends two requests at once. Between conversations she distills what she's learned into long-term memory and updates a short note about how she comes across.

## Architecture

```
  Perception (CLI, Terrarium, ...)
        │
  Task Queue           user messages > goal steps > idle work
        │
  Coalescer (no LLM)   prior turns for this source, relevant memories,
        │              personality note, relationship, active goal
        │
  Brain (1 call)       character prompt + context → real chat turns →
        │              streamed reply and/or native tool calls
        │
  Action Layer         list/read/write files, shell, goals (permission-gated)
        │   └── tool results go back to the brain for a follow-up reply
        │
  Output Router        console + external platforms
```

### One message, step by step

1. **Perception** — input plugins yield `PerceptionEvent`s (interactive CLI, Terrarium polling).
2. **Task queue** — an `asyncio.PriorityQueue`; user messages always jump ahead of goal steps and idle work.
3. **Coalescer** — pure Python. Loads the recent turns for this source (so platforms don't bleed into each other), searches long-term memory with the new message plus the previous one, and gathers the personality note, relationship record and active goal.
4. **Brain** — one streamed call. The system prompt is Nora's character (`prompts/brain.yaml`) followed by short context sections; the conversation goes in as real user/assistant turns, ending with the new message. Thinking mode is off by default. If the request would overflow the context window, the oldest turns are dropped first.
5. **Actions** — tool calls run through a safety gate (auto / confirm / deny per tool). Results go back as tool messages and the brain is called again to follow up, up to `pipeline.max_loops` calls.
6. **Output router** — the console always shows the reply; external platforms get it through registered responders chosen by source prefix.

A chat message costs one model call. A message that uses tools costs one call plus one per round of tool results.

### Autonomous goals

For multi-step work Nora can `set_goal` with a checklist, then take one step (one model call) at a time between your messages, checking items off as she goes. Your messages always take priority. Stall detection pauses a goal that repeats the same action.

### Background work

Run by `brainstem/scheduler.py`, each job on its own cadence:

| Job | Model call? | When |
|---|---|---|
| Memory consolidation | 2 calls (extract, then verify each memory against the transcript) | after `background.consolidate_after_idle_seconds` of quiet (default 5 min), when there are new turns |
| Personality note | 1 call | after quiet time, once `personality_min_new_memories` new observations exist |
| Memory decay | no | hourly |
| Embedding backfill | embeddings server only | every minute while idle, if embeddings are configured |

## Memory

See [memory.md](memory.md). In short: working memory for the current task, a SQLite conversation log, long-term memories in SQLite searched by keyword (FTS5) or, if you run an embeddings server, by meaning, and per-person relationship records. Consolidation promotes what matters from the log into long-term memory.

## Configuration

Copy `config.example.yaml` to `config.yaml` (gitignored) and set at least `nora.owner_name` and `llm.chat_url`. Every option is commented there. Prompts live in `prompts/*.yaml`.

## Models

Nora needs one chat model with tool calling. It was tuned on **Qwen3.5-9B** (Q4_K_XL) in llama-server on an 8GB GTX 1070, at about 28 tokens/s with a 1–2s reply time when thinking is off.

Embeddings are optional. `nomic-embed-text-v1.5` is small enough (~140MB at Q8) to run on the GPU next to the chat model:

```bash
llama-server -hf nomic-ai/nomic-embed-text-v1.5-GGUF:Q8_0 --embeddings --port 8082 -ngl 99
```

Then set `llm.embed_url: http://127.0.0.1:8082`. Memories stored before that are embedded in the background.

## Running

```bash
uv venv .venv && uv pip install --python .venv/bin/python -e '.[dev]'
cp config.example.yaml config.yaml   # then edit
.venv/bin/python -m nora.main
```

Logs go to `data/nora.log` (`tail -f data/nora.log`). Tests: `.venv/bin/pytest`.

Only one Nora runs at a time (`data/nora.lock`), since two would both run memory jobs on the same database.

## The Nora app

Nora can run without a terminal and be talked to from a chat window instead:

```bash
.venv/bin/nora serve      # or install it as a systemd user service: ops/nora/install.sh
.venv/bin/nora token      # the addresses and token the app needs
```

`nora serve` starts a small server (`server:` in the config): one WebSocket at `/api/ws` carries your messages, her streamed replies and live events (what she's doing, tools she ran, memories she used, approval requests, brain and GPU status). Every connection needs the token from `data/app-token`. With `"tailscale"` in `server.listen`, other devices on your tailnet can connect.

Three ways in, same UI (`ui/`):

- **Browser**: open the link `nora token` prints (`http://<address>:8790/#token=…`). Works on a phone too.
- **Windows app (.NET 10)**: `app-dotnet/` is a WinForms + WebView2 window with `ui/` built in. `dotnet publish -c Release` makes a single `Nora.exe`. See [app-dotnet/README.md](app-dotnet/README.md).
- **Desktop app (Tauri)**: `app/` is a Tauri 2 shell around `ui/`, for Windows and possibly Linux and macOS. See [app/README.md](app/README.md).

What the window shows (styled in Night Relay, the Violet Relay theme from `violet-relay-factory/board/src/styles/tokens.css`):

- **Portrait** (left) is the backdrop of the whole window: it fades into the page, with her name and what she's doing as a caption over it, and the chat floats beside her. Three avatars to choose from. The chip next to her name (e.g. **After Hours ›**) switches to the next one, and Settings has the same choice. The window remembers it. What she's doing also sets the window's accent colour (violet idle, green running a tool, amber waiting for approval, red on an error): the activity dot, the glow behind her, the streaming cursor, the typing dots and the message box all take it.
  - **After Hours**: a painted portrait in her room at night. WebGL 2 animates her head, shoulders, ponytail and face. She notices you typing, glances toward new messages, and speaks in time with streamed text. Her earpiece and collar lights show what she's doing and GPU heat. If WebGL 2 isn't available, the Desk avatar shows instead.
  - **Desk**: Night Relay pixel art of Nora at her desk (`ui/nora.png`), shown at whole-pixel zoom. She looks down to think and glances at you when she needs approval.
  - **Neon**: the small 80×100 sprite drawn in code (`ui/sprite-neon.js`), shown at whole-pixel zoom.
  
  All three follow the same states (thinking, talking, running a tool, waiting for approval, reflecting, asleep, error). After Hours and Desk respect reduced motion. `ui/avatar.js` switches between them and pauses the ones that aren't on screen. Open [the portrait preview](app/portrait.html) in a browser to try each avatar and state offline. Type in the preview and press Enter to play a simulated exchange. No messages leave the preview.
- **Chat** (right): your messages are plain text; her replies are rendered as Markdown (bold, italic, `code`, lists, quotes and fenced code blocks; no links or images, and raw HTML is shown as text). Three dots appear in the log while she's thinking about something you sent, day changes get a divider, hovering a message shows its time, and a button jumps back to the latest message when you've scrolled up. Replies stream in; each has how long until the first word (mostly time queued behind the game bots on the shared 9B), total time, brain calls, and which memories went into the prompt. Tool runs are collapsible cards; approval requests have Allow/Deny buttons. `run_command` and `write_file` ask in the window; unanswered requests are denied after `server.approval_timeout_seconds`, and they're denied outright if no window is connected.
- **Status strip** (top right): a connection dot (with words only when something is wrong), brain up/down, GPU temperature and load, number of long-term memories, settings.

Below 720px wide (a phone) the portrait becomes a header over the chat and the status strip only shows chips that need attention. Windows wider than about 1560px keep the portrait and chat together in the middle.

The app's conversation is its own thread (`app` source), separate from the terminal's. Both count as you, and long-term memory is shared.

## Discord moderation watch

Nora can watch your Discord servers for you and ask before acting (`nora/modwatch/`, `discord:` in the config). She posts an alert when:

- **someone joins**, with how old their account is. Accounts under a week old are flagged; under a day, you're pinged and get **Timeout** and **Kick** buttons. `alert_joins: false` keeps only the flagged ones.
- **a raid starts**: `raid_joins` joins within `raid_window_seconds`. You get one urgent alert, and join alerts pause for that window.
- **someone floods** the same message, mass-mentions, or posts an invite to another server within a day of joining. These are checked in code as each message arrives.
- **a message is abusive**: harassment, slurs, hate, threats, doxxing, scams. Messages pile up and are checked in batches by the 9B, one call per batch every `check_interval_seconds` (sooner when `check_batch_max` are waiting). The call has no tools, and llama-server constrains the reply to a JSON schema, so it always parses and can only give verdicts. Banter, swearing and trash talk about the game count as fine. Severity 1 ("rude") is logged without an alert. Edited messages are checked again.
- **someone may hurt themselves**: you get an alert that says they may need support, with no Kick button.
- **Discord's own AutoMod** blocks or flags something.

Message alerts quote the message, link to it, count the person's earlier alerts in the last 30 days, and have **Delete message**, **Timeout** (`timeout_minutes`), **Kick** and **Dismiss** buttons. Nothing happens until a moderator presses one. The alert then says who did what, and every action is logged in `data/modwatch.db`. Moderators are `moderator_ids`, or the server owner when that's empty. Their own messages aren't checked, and only they can press the buttons. Buttons keep working after Nora restarts.

Alerts go to `alert_channel_id`, pinging the moderators for anything flagged, or by DM when it's 0. They also show as a line in Nora's window.

Discord messages never reach Nora's chat brain or her tools; the batch check is the only model call made over them, and its prompt tells the model the messages are data, not instructions.

### Setting it up

1. Install the Discord library: `uv pip install --python .venv/bin/python -e '.[discord]'`.
2. At <https://discord.com/developers/applications>, create an application called Nora. Under **Bot**:
   - Reset the token and save it without it touching your shell history:
     ```bash
     read -rs T && printf '%s\n' "$T" > data/discord-token && chmod 600 data/discord-token && unset T
     ```
   - Turn on **Server Members Intent** and **Message Content Intent**.
   - Turn off **Public Bot**, so only you can add her to servers.
   - Upload `app/src-tauri/icons/icon.png` as her avatar if you like.
3. Under **OAuth2 → URL Generator**, tick the `bot` scope and these permissions: View Channels, Send Messages, Embed Links, Read Message History, Manage Messages, Kick Members, Moderate Members. Open the URL it gives and pick your server.
4. In the server, under **Server Settings → Roles**, drag Nora's role above the roles of the people she may need to kick or time out.
5. Optional: make a private `#mod-alerts` channel that only moderators and Nora can see. Turn on Developer Mode (User Settings → Advanced), right-click the channel, **Copy Channel ID**, and put it in `alert_channel_id`.
6. Add the `discord:` section to `config.yaml` (see `config.example.yaml`). At least set `enabled: true`; `rules:` is worth filling in. Then restart Nora: `systemctl --user restart nora`.

Also worth turning on: Discord's **AutoMod** (Server Settings → Safety Setup) blocks common slurs and spam before anyone sees them, at no cost to the GPU, and Nora reports what it catches.

## Project structure

```
nora/
├── main.py                  # Entry point; build() wires the components
├── config.py                # Config dataclasses + YAML loader
├── llm/
│   ├── client.py            # OpenAI-compatible client (chat, streaming, tools, embeddings)
│   └── prompt.py            # PromptTemplate (prompts/*.yaml)
├── events.py                # Event stream (what Nora is doing) for the app
├── server/
│   ├── app.py               # App server: WebSocket, token auth, approvals, static UI
│   └── status.py            # Brain / GPU / watchdog / memory status snapshot
├── perception/              # Input plugins: CLI, Terrarium
├── coalescer/coalescer.py   # Context gathering (no LLM)
├── brain/
│   ├── brain.py             # System prompt, chat turns, trimming, tool definitions
│   ├── router.py            # Keyword router for the optional coding worker
│   ├── contracts.py         # Structured specialist output
│   └── workers/coding.py    # Optional coding specialist (second call)
├── brainstem/
│   ├── orchestrator.py      # Message pipeline, tool loop, goal steps
│   ├── task_queue.py        # Priority queue
│   ├── goals.py             # Goals, checklists, stall detection
│   ├── budget.py            # Loop/time budget per message
│   └── scheduler.py         # Idle-time background jobs
├── memory/
│   ├── store.py             # SQLite schema and queries (incl. FTS5, vectors, meta)
│   ├── working.py           # Per-task state
│   ├── recent.py            # Conversation log
│   ├── longterm.py          # Long-term memory search (keywords or embeddings)
│   ├── embeddings.py        # Optional embeddings client wrapper
│   ├── relationship.py      # Per-person records
│   ├── consolidation.py     # Conversation → long-term memories (background)
│   └── personality.py       # Personality note (background)
├── modwatch/                # Discord moderation watch: joins, raids, floods, the batch abuse check, buttons
└── action/                  # Tool handlers, safety gate, output routing
prompts/
├── brain.yaml               # Nora's character and tool rules
└── coding_brain.yaml        # Coding specialist
experiments/chat_ab/         # Prompt-layout comparison harness and results
ui/                          # Chat window (HTML/CSS/JS, no build step) and the three avatars
app/                         # Tauri 2 desktop shell around ui/
app-dotnet/                  # .NET 10 WinForms + WebView2 Windows app around ui/
ops/
├── nora/                    # systemd user service for `nora serve`
└── gpu-watchdog/            # Stops the shared LLM server when the GPU runs hot
```

## Extending

### Adding an input source

Implement `InputPlugin` and register it in `main.py`:

```python
class DiscordInput(InputPlugin):
    name = "discord"

    async def listen(self) -> AsyncIterator[PerceptionEvent]:
        async for message in self.bot.messages():
            yield PerceptionEvent(
                source=f"discord:{message.channel.name}",
                content=message.content,
                content_type="text",
                metadata={"author_name": message.author.name},
            )
```

### Adding an output destination

Implement the `Responder` protocol and register it with the router:

```python
class DiscordResponder:
    async def send(self, destination: str, content: str) -> bool:
        channel = self.get_channel(destination)
        await channel.send(content)
        return True

router.register("discord", DiscordResponder())
```

The source prefix (`discord:channel-name`) routes replies to the right place.
