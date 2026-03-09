# Nora's Memory System

Nora's memory is designed to mimic how human memory works: a fast, volatile working space for the current task; a short-term buffer of recent conversation; a long-term store that grows through consolidation; and relationship-specific knowledge about the people she interacts with. A background process periodically promotes important information from short-term to long-term, while unused memories gradually fade.

## Architecture Overview

```
                    ┌─────────────────────┐
                    │   Working Memory    │  In-process, per-task
                    │  (Python dataclass) │  Cleared after each task
                    └─────────┬───────────┘
                              │
                    ┌─────────▼───────────┐
                    │   Recent Memory     │  Last 25 turns
                    │     (SQLite)        │  Source-filtered
                    └─────────┬───────────┘
                              │ consolidation (background, 2B model)
                    ┌─────────▼───────────┐
                    │  Long-Term Memory   │  Facts, preferences, events,
                    │ (SQLite + ChromaDB) │  insights, style observations
                    └─────────┬───────────┘
                              │
                    ┌─────────▼───────────┐
                    │ Relationship Memory │  Per-entity facts, sentiment,
                    │     (SQLite)        │  interaction count
                    └─────────────────────┘

                    ┌─────────────────────┐
                    │ Personality Brief   │  Synthesized from memory
                    │   (text file)       │  Updated during idle time
                    └─────────────────────┘
```

All persistent storage uses a single SQLite database (`data/memory.db`) plus a ChromaDB vector store (`data/chroma/`) for semantic search. Working memory is purely in-process.

## Tier 1: Working Memory

**File:** `nora/memory/working.py`
**Lifetime:** Single task (cleared when the orchestrator finishes processing a message)
**Storage:** Python dataclass in memory

Working memory holds everything about the current processing task:

- **current_input** — the user's message being processed
- **parsed_data** — output from the 3 parallel parsers (intent, entity, emotion)
- **action_results** — results from tool executions in the current brain loop (action type, output, success/fail, which loop iteration)
- **loop_count** — how many brain iterations have happened for this task
- **context_notes** — ad-hoc notes added during processing
- **task_active** — whether a task is currently being processed
- **started_at** — when the current task began

The orchestrator calls `start_task(user_input)` at the beginning of each user message and `finish_task()` when done. During the brain's multi-turn loop, each tool result is recorded via `add_action_result()` so subsequent brain turns can see what already happened.

`to_context_string()` serializes everything into a text block that gets injected into the brain prompt under `=== CURRENT TASK STATE ===`. This gives the brain awareness of its own processing history within the current task.

## Tier 2: Recent Memory

**File:** `nora/memory/recent.py`
**Lifetime:** Persistent (SQLite)
**Storage:** `conversations` table in SQLite

Recent memory is a straightforward conversation log. Every user message and assistant response is stored with:

- **role** — `user` or `assistant`
- **content** — the message text
- **source** — where the message came from (`cli`, `terrarium:general`, etc.)
- **timestamp** — when it was recorded

The coalescer retrieves the last N turns (default 25, configurable via `memory.recent_turns`) and formats them with timestamps for the brain prompt. Conversations are **filtered by source** — when Nora is responding to a CLI message, she only sees CLI history; when responding to a Terrarium message, she only sees that channel's history. This prevents context bleed between platforms.

The formatted output looks like:

```
[14:32] User: Can you read my config file?
[14:32] Assistant: Sure, let me take a look at that.
[14:33] User: Thanks, looks good.
```

Recent memory serves two purposes:
1. Gives the brain conversational context (what was just discussed)
2. Provides the raw material for background consolidation into long-term memory

## Tier 3: Long-Term Memory

**File:** `nora/memory/longterm.py`
**Lifetime:** Persistent (SQLite + ChromaDB)
**Storage:** `longterm_memories` table in SQLite + `longterm_memories` collection in ChromaDB

Long-term memory stores extracted knowledge that's been deemed important enough to persist. Each memory has:

- **content** — the memory text (a self-contained statement)
- **memory_type** — one of:
  - `fact` — something learned about the user or their world ("User works at Acme Corp")
  - `preference` — a stated or implied preference ("User prefers Python over JavaScript")
  - `event` — something that happened ("User deployed v2.0 of their app")
  - `insight` — a pattern or understanding ("User tends to work late at night")
  - `style` — communication preferences and interaction patterns ("User prefers concise responses", "Conversations are casual and technical")
- **importance** — 0.0 to 1.0, set during consolidation (default 0.6)
- **decay_score** — 1.0 initially, decreases over time if the memory isn't accessed
- **access_count** — incremented each time the memory is retrieved via search
- **created_at / last_accessed** — timestamps

### Dual Storage

Every long-term memory is stored in two places:

1. **SQLite** — the authoritative record with all metadata (importance, decay, access count, timestamps)
2. **ChromaDB** — the vector store for semantic similarity search, indexed by embeddings from `nomic-embed-text`

When a memory is stored, it's written to SQLite first (getting an ID), then embedded and added to ChromaDB with the same ID.

### Semantic Search

When the brain needs context, the coalescer queries long-term memory using the user's message expanded with parsed entities and topics. The query flow:

1. Build expanded query: user input + extracted entities + topic
2. Embed the query via `nomic-embed-text`
3. Search ChromaDB for the top K most similar memories (default 15, configurable via `memory.longterm_top_k`)
4. For each matched memory, "touch" it in SQLite (increment access count, refresh last_accessed, boost decay_score by 0.1)
5. Format results with type labels and relevance scores

The formatted output in the brain prompt:

```
- [fact] User's name is Chris (relevance: 92%)
- [preference] User prefers local models over cloud APIs (relevance: 78%)
- [style] Conversations are casual and technical (relevance: 71%)
```

### Relevance Ranking

Effective relevance is `importance * decay_score`. High-importance memories that are frequently accessed stay prominent. Memories that are never retrieved gradually fade as their decay score drops, making room for more relevant information.

### Deduplication

The coalescer removes memory lines whose content already appears verbatim in the recent conversation history, avoiding redundant context in the brain prompt.

## Tier 4: Relationship Memory

**File:** `nora/memory/relationship.py`
**Lifetime:** Persistent (SQLite)
**Storage:** `relationships` table in SQLite

Relationship memory tracks per-entity information:

- **entity** — the name or identifier (e.g., "user", "Chris", a Terrarium username)
- **relation_type** — `user`, `person`, `system`, etc.
- **facts** — JSON array of known facts about this entity
- **sentiment** — -1.0 to 1.0, tracking overall relationship quality
- **interaction_count** — how many times Nora has interacted with this entity
- **created_at / last_interaction** — timestamps

Facts are distinct from long-term memories — they're entity-specific observations stored as a simple list. A relationship record is auto-created on first interaction.

The formatted output in the brain prompt:

```
Interactions: 47 | Sentiment: positive (+0.6) | Known: works with Python; prefers concise answers; name is Chris
```

For new users with no history, the relationship section is omitted entirely to avoid noise.

## Background Consolidation

**File:** `nora/memory/consolidation.py`
**Runs:** During idle time (when no user messages and no active goals)

The `MemoryConsolidator` is the process that promotes information from recent conversation into long-term memory. It runs a 2B model (qwen3.5:2b) to review recent conversation turns and extract anything worth remembering.

### How It Works

1. **Watermark tracking** — maintains `_last_consolidated_id` to only process new conversation turns since the last consolidation run
2. **Minimum threshold** — needs at least 2 new turns to bother running
3. **LLM extraction** — sends the new turns to a 2B model with a prompt asking it to extract memories in `TYPE: content` format
4. **Type filtering** — only accepts the five valid types (fact, preference, event, insight, style)
5. **Quality gate** — rejects memories shorter than 10 characters
6. **Duplicate detection** — searches existing long-term memory for each candidate; if a similar memory exists (cosine distance < 0.15), it's skipped
7. **Storage** — accepted memories are added to long-term memory with importance 0.6

The consolidation prompt specifically asks the model to pay attention to communication style, not just content — this feeds the personality synthesis system.

### Memory Decay

Also run during idle time, `apply_decay()` reduces every long-term memory's decay_score by 0.005 per cycle. Memories that are frequently retrieved get their decay_score boosted (by 0.1 per access), so active memories stay relevant while forgotten ones gradually fade toward 0.

The effective relevance of a memory is `importance * decay_score`. A memory with importance 0.6 and decay_score 0.3 has effective relevance 0.18 — it'll rank below a memory with importance 0.5 and decay_score 1.0 (effective 0.5).

## Personality Synthesis

**File:** `nora/memory/personality.py`
**Runs:** During idle time, periodically
**Output:** `data/personality.txt`

The personality synthesizer reads accumulated style, preference, and insight memories and generates a short self-description (2-4 sentences, first person). This brief is injected into the brain prompt under `=== WHO YOU ARE ===`.

### How It Works

1. Gathers all `style`, `preference`, and `insight` memories from long-term storage (up to 70 total)
2. Requires at least 3 memories to synthesize anything meaningful
3. Only re-synthesizes when new memories have been added or enough interactions have passed (default: every 10 interactions)
4. Sends the memories to a 2B model asking it to write Nora's personality brief
5. Saves the result to `data/personality.txt`

This is how Nora's personality emerges organically from her interactions rather than being hardcoded. The brief might say something like:

> I tend toward concise, technical responses with Chris. Our conversations are casual — he prefers getting straight to the point without heavy formatting. I've learned to offer code and shell commands proactively when he's working on a project.

The brain sees this and adapts its communication style accordingly. As more interactions happen and more style observations accumulate, the personality brief evolves.

## Embeddings

**File:** `nora/memory/embeddings.py`
**Model:** `nomic-embed-text` via Ollama

The embedding service wraps Ollama's `/api/embed` endpoint with an in-memory LRU cache (200 entries, keyed by MD5 hash of input text). Supports both single and batch embedding.

Embeddings are used for:
- Indexing long-term memories in ChromaDB
- Querying ChromaDB for semantically similar memories

## Context Budget

**File:** `nora/brainstem/context_budget.py`

Before the assembled context reaches the brain, it passes through a token budget allocator. This ensures the total context doesn't exceed the model's effective window (`memory.max_context_tokens`, default 16384). Sections are allocated proportionally with priority: recent context and parsed data get the most space, then memories and personality, with working context and relationship info getting smaller allocations.

## Data Flow Summary

```
User sends message
    │
    ▼
Recent Memory ← stores user message with source tag
    │
    ▼
Parsers extract intent, entities, emotion
    │
    ▼
Coalescer gathers:
    ├── Recent turns (filtered by source)
    ├── Long-term memories (semantic search, expanded query)
    ├── Relationship data (for this entity)
    ├── Working memory (current task state)
    └── Personality brief (from file)
    │
    ▼
Context budget trims to fit
    │
    ▼
Brain generates response + tool calls
    │
    ▼
Recent Memory ← stores assistant response with source tag
    │
    ▼
... (idle time) ...
    │
    ▼
Consolidator reviews new turns → extracts memories → Long-Term Memory
Decay reduces unused memory scores
Personality synthesizer regenerates brief if needed
```

## Storage Files

| File | Purpose |
|------|---------|
| `data/memory.db` | SQLite database — conversations, long-term memories, relationships |
| `data/chroma/` | ChromaDB vector store — embeddings for semantic search |
| `data/personality.txt` | Current personality brief (plain text, regenerated periodically) |
| `data/nora.log` | Application logs |

## Configuration Reference

In `config.yaml` under `memory:`:

| Key | Default | Description |
|-----|---------|-------------|
| `recent_turns` | 25 | How many recent conversation turns to include in context |
| `longterm_top_k` | 15 | How many long-term memories to retrieve per query |
| `embedding_model` | nomic-embed-text | Ollama model for generating embeddings |
| `db_path` | data/memory.db | Path to SQLite database |
| `chroma_path` | data/chroma | Path to ChromaDB storage |
| `max_context_tokens` | 16384 | Token budget for assembled context |
