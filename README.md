# Nora

**Neural Operations and Reasoning Assistant** — a local AI companion with persistent memory and emergent personality.

Nora runs entirely on your hardware using local LLMs via [Ollama](https://ollama.com). She uses a multi-model pipeline to make small models punch above their weight: parallel 2B parsers handle understanding, a coalescer assembles context, and a larger brain model generates responses with tool use. Between conversations, Nora consolidates what she's learned into long-term memory and gradually develops a personality shaped by your interactions.

## Architecture

```
                         ┌──────────────┐
                         │  Perception  │  CLI, Terrarium, (future: Discord, etc.)
                         └──────┬───────┘
                                │
                         ┌──────▼───────┐
                         │  Task Queue  │  Priority: user > goals > idle
                         └──────┬───────┘
                                │
              ┌─────────────────▼─────────────────┐
              │          3x Parsers (2B)           │  Intent, Entity, Emotion
              │          (run in parallel)         │  → key:value output
              └─────────────────┬─────────────────┘
                                │
                         ┌──────▼───────┐
                         │  Coalescer   │  Assembles context from parsers,
                         │ (no LLM)    │  memory, relationships, personality
                         └──────┬───────┘
                                │
                         ┌──────▼───────┐
                         │    Brain     │  Larger model with tool calling
                         │  (streaming) │  → actions + responses
                         └──────┬───────┘
                                │
              ┌─────────────────▼─────────────────┐
              │           Action Layer             │
              │  respond │ shell │ file ops │ goals │
              └─────────────────┬─────────────────┘
                                │
                         ┌──────▼───────┐
                         │ Output Router │  CLI console + external platforms
                         └──────────────┘
```

### Pipeline in Detail

1. **Perception** — Input plugins yield `PerceptionEvent` objects from any source. Currently: interactive CLI (prompt_toolkit) and Terrarium (social platform polling). The plugin interface is simple to extend.

2. **Task Queue** — An `asyncio.PriorityQueue` that ensures user messages always interrupt background work. Three priority levels: user messages (0), autonomous goal steps (5), idle tasks (10).

3. **Parsers** — Three 2B models run in parallel to extract structured data:
   - **Intent** — classifies what the user wants (question, command, conversation, etc.)
   - **Entity** — extracts people, files, technologies, facts mentioned
   - **Emotion** — detects tone, energy, sentiment, urgency

4. **Coalescer** — Pure Python (no LLM). Gathers parser output, recent conversation history, long-term memories, relationship data, and personality brief into a structured context block. Filters by source to prevent context bleed between platforms. Deduplicates memories that already appear in recent history.

5. **Brain** — The main model with streaming output and tool calling. Has access to `read_file`, `write_file`, `list_directory`, `run_command`, and goal management tools (`set_goal`, `check_item`, `complete_goal`). Runs in a loop: generate response, execute tools, feed results back, repeat until done.

6. **Action Layer** — Executes tool calls with a configurable safety gate (auto/confirm/deny per action type). Results feed back into the brain for the next turn.

7. **Output Router** — Generic routing layer. CLI output always goes to the console. External platforms (Terrarium, future Discord/Slack) receive responses via registered `Responder` implementations, selected by source prefix.

### Autonomous Goals

Nora can work on multi-step tasks between user messages. When she identifies a complex request, she creates a goal with a checklist and works through it one step at a time. User messages always interrupt and take priority. Stall detection catches when she's spinning (same action repeated 3+ times) and pauses the goal.

### Background Processing

During idle time (no user messages, no active goals), the scheduler runs:
- **Memory consolidation** — a 2B model reviews recent conversations and extracts important facts, preferences, events, and style observations into long-term memory
- **Memory decay** — unused memories gradually lose relevance
- **Personality synthesis** — periodically regenerates a personality brief from accumulated style/preference/insight memories

## Memory System

See [memory.md](memory.md) for a detailed explanation of the memory architecture.

**TL;DR:** Four tiers — working memory (in-process, per-task), recent memory (SQLite conversation log), long-term memory (SQLite + ChromaDB with semantic search), and relationship memory (per-entity facts and sentiment). Background consolidation promotes important information from recent to long-term. Personality emerges from accumulated observations, not hardcoded rules.

## Configuration

Everything is configured in `config.yaml`:

```yaml
ollama:
  hosts:
    local: http://localhost:11434
    # remote: http://192.168.1.x:11434
  model_host_map:
    qwen3.5:2b: local
    qwen3.5:9b: local
    nomic-embed-text: local

memory:
  recent_turns: 25
  longterm_top_k: 15
  embedding_model: nomic-embed-text
  db_path: data/memory.db
  chroma_path: data/chroma
  max_context_tokens: 16384

pipeline:
  max_loops: 12
  loop_timeout_seconds: 320
  parser_timeout_seconds: 120
  brain_timeout_seconds: 180

terrarium:
  enabled: false
  base_url: http://localhost:3000/api
  api_key: your-api-key
  poll_interval: 30.0

action_permissions:
  respond: auto
  read_file: auto
  list_directory: auto
  write_file: confirm
  run_command: confirm
  delete_file: deny
```

Prompt templates live in `prompts/*.yaml` and include model spec, temperature, and template variables.

## Models

| Role | Default Model | Size | Purpose |
|------|--------------|------|---------|
| Parsers (x3) | qwen3.5:2b | 2B | Intent, entity, emotion extraction |
| Coalescer | — | — | Pure Python, no LLM |
| Brain | qwen3.5:9b+ | 9-27B | Main reasoning and tool use |
| Consolidation | qwen3.5:2b | 2B | Memory extraction from conversations |
| Personality | qwen3.5:2b | 2B | Personality brief synthesis |
| Embeddings | nomic-embed-text | — | Semantic search for long-term memory |

Multi-host support lets you run smaller models locally and offload the brain to a more powerful remote machine.

## Project Structure

```
nora/
├── main.py                  # Entry point, wires everything together
├── config.py                # NoraConfig dataclass + YAML loader
├── perception/
│   ├── base.py              # PerceptionEvent + InputPlugin protocol
│   ├── cli.py               # Interactive CLI input (prompt_toolkit)
│   └── terrarium.py         # Terrarium social platform polling
├── parsers/
│   ├── base.py              # Parser base class + key:value output parsing
│   ├── intent.py            # Intent classification
│   ├── entity.py            # Entity/fact extraction
│   └── emotion.py           # Tone/sentiment detection
├── coalescer/
│   └── coalescer.py         # Deterministic context assembly
├── brain/
│   └── brain.py             # Main brain with streaming + tool calling
├── brainstem/
│   ├── orchestrator.py      # Main pipeline loop
│   ├── task_queue.py        # Priority async task queue
│   ├── goals.py             # Autonomous goal tracking + stall detection
│   ├── budget.py            # Loop/time budget enforcement
│   ├── context_budget.py    # Token budget for context sections
│   └── scheduler.py         # Background idle task scheduler
├── memory/
│   ├── store.py             # SQLite storage layer
│   ├── working.py           # In-process working memory
│   ├── recent.py            # Recent conversation buffer
│   ├── longterm.py          # Long-term memory with ChromaDB
│   ├── relationship.py      # Per-entity relationship tracking
│   ├── consolidation.py     # Background memory extraction
│   ├── personality.py       # Personality brief synthesis
│   └── embeddings.py        # Embedding service (nomic-embed-text)
├── action/
│   ├── base.py              # ActionHandler protocol + ActionResult
│   ├── respond.py           # Text response display
│   ├── shell.py             # Shell command execution
│   ├── file_ops.py          # Read/write/list file operations
│   ├── safety.py            # Per-action permission gate
│   ├── output_router.py     # Generic output routing to platforms
│   └── terrarium_respond.py # Terrarium message sender
├── llm/
│   └── ollama_client.py     # Async Ollama HTTP client (multi-host)
prompts/
├── brain.yaml               # Brain prompt template
├── coalescer.yaml           # Coalescer prompt template
├── parser_intent.yaml       # Intent parser prompt
├── parser_entity.yaml       # Entity parser prompt
└── parser_emotion.yaml      # Emotion parser prompt
config.yaml                  # Global configuration
```

## Requirements

- Python 3.11+
- [Ollama](https://ollama.com) running locally (or on a remote host)
- Required models pulled: `qwen3.5:2b`, your chosen brain model, `nomic-embed-text`

### Python Dependencies

```
httpx, aiosqlite, chromadb, pyyaml, prompt_toolkit, rich
```

## Running

```bash
# Pull required models
ollama pull qwen3.5:2b
ollama pull qwen3.5:9b      # or your preferred brain model
ollama pull nomic-embed-text

# Install dependencies
pip install -e .

# Run
python -m nora.main
```

Logs go to `data/nora.log`. Watch them live with:
```bash
tail -f data/nora.log              # Linux/Mac/Git Bash
Get-Content data/nora.log -Wait    # PowerShell
```

## Extending

### Adding an Input Source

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

### Adding an Output Destination

Implement the `Responder` protocol and register with the router:

```python
class DiscordResponder:
    async def send(self, destination: str, content: str) -> bool:
        channel = self.get_channel(destination)
        await channel.send(content)
        return True

router.register("discord", DiscordResponder())
```

The source prefix (`discord:channel-name`) automatically routes responses to the right place.
