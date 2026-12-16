# Nora's Memory System

Nora's memory loosely follows how people remember things. There's a scratch space for the task at hand and a log of recent conversation. A long-term store grows through consolidation, and she keeps per-person records. During quiet periods a background job promotes what matters from the log into long-term memory, and memories that are never recalled slowly fade.

Everything persistent lives in one SQLite database, `data/memory.db`. There's no separate vector database: embeddings, when enabled, are stored in SQLite too.

```
  Working memory      in-process, per task
        │
  Recent memory       SQLite conversation log, per source
        │  consolidation (background, one model call, after quiet time)
        ▼
  Long-term memory    SQLite + FTS5 keyword index (+ optional vectors)
        │
  Relationships       SQLite, per person
  Personality note    data/personality.txt, rebuilt from style/preference/insight memories
```

## Working memory

**File:** `nora/memory/working.py` · **Lifetime:** one task

Holds the current input, the route chosen for the optional coding worker, specialist output, notes, and the results of tools run during this task. Tool results reach the model as real tool messages in the conversation. Working memory only adds short notes and specialist analysis to the prompt.

## Recent memory

**File:** `nora/memory/recent.py` · **Table:** `conversations`

Every user message and Nora reply is stored with role, content, source (`cli`, `terrarium:general`, …) and timestamp. For each new message the coalescer loads the last `memory.recent_turns` turns *from the same source* and the brain receives them as real user/assistant chat turns. That's how the model sees an actual conversation, and it stops one platform's chat from bleeding into another.

If the prompt would exceed `llm.max_prompt_tokens`, the oldest turns are dropped first (`Conversation.messages()` in `nora/brain/brain.py`).

## Long-term memory

**File:** `nora/memory/longterm.py` · **Tables:** `longterm_memories`, `longterm_fts`, `memory_vectors`

Each memory is a self-contained statement with:

- **memory_type**: `fact`, `preference`, `event`, `insight` or `style`
- **importance**: 0.0–1.0 (consolidation uses 0.6)
- **decay_score**: starts at 1.0, drops hourly, gets a boost each time the memory is recalled
- **access_count**, **created_at**, **last_accessed**

### Search

The query is the new message plus the previous user message, so short follow-ups still find their topic. Only memories that pass a relevance check are added to the prompt, at most `memory.longterm_top_k` (default 6). They appear under "Things you remember (use only if they relate to what's being discussed)". Testing showed a 9B model will work any memory it's shown into the reply, so irrelevant memories are worse than none.

There are two modes:

- **Keywords (default, no extra model).** Topic words are pulled from the query (stopwords dropped) and matched with SQLite FTS5 (BM25, Porter stemming). A long message must share at least two topic words with a memory to count; a short one needs one.
- **Embeddings (optional).** Set `llm.embed_url` to an OpenAI-compatible `/v1/embeddings` server, e.g. llama-server running `nomic-embed-text-v1.5`. The query and memories are embedded with nomic's `search_query:` / `search_document:` prefixes, and anything with cosine similarity at or above `memory.min_similarity` counts as relevant. Vectors are L2-normalized float32 blobs in `memory_vectors`, tagged with `llm.embed_model`, and searched by brute force, which is plenty for a personal store. Memories written while embeddings were off are embedded in the background. If the server stops answering, search falls back to keywords.

Each recalled memory is "touched": its access count goes up and its decay score gets +0.1.

### Decay

Once an hour every memory's `decay_score` drops by 0.005, so one that's never recalled fades from 1.0 to 0 in about 8 days. `importance × decay_score` orders the lists used for personality synthesis.

## Relationships

**File:** `nora/memory/relationship.py` · **Table:** `relationships`

One record per person (the owner on the CLI is `user`; Terrarium uses the author name): interaction count, sentiment, and a list of facts. Each incoming message increments the count. Brand-new people get no relationship section.

## Consolidation

**File:** `nora/memory/consolidation.py`

Runs once Nora has been idle for `background.consolidate_after_idle_seconds` (default 300) and at least two new turns exist:

1. Reads turns after the stored watermark (`meta.consolidated_through_id`, so restarts don't redo work), up to 40 at a time.
2. One call to the chat model (thinking off) asks for up to 8 lines of `TYPE: memory`. It's told to name people instead of saying "the user" and to turn "tomorrow" into a real date.
3. Drops lines with unknown types or under 10 characters.
4. **Verification** (`background.verify_memories`, on by default): a second call shows the model the transcript and the numbered candidates. It marks each one SUPPORTED or UNSUPPORTED, and only SUPPORTED candidates are kept. A candidate with no verdict is dropped too, since a wrong memory keeps resurfacing in later prompts while a missed one costs little. This catches guesses (a dog's breed nobody mentioned), things only Nora said or asked, and details from the extraction prompt's own examples. On a hand-made test set of 11 candidates × 3 runs, Qwen3.5-9B got all 33 verdicts right.
5. Skips duplicates. With embeddings, that's cosine similarity ≥ 0.92. With keywords, it's ≥ 60% topic-word overlap with an existing memory.
6. Stores the rest and advances the watermark.

## Personality note

**File:** `nora/memory/personality.py` · **Output:** `data/personality.txt`

Once there are at least 3 style/preference/insight memories, and then whenever 5 more have accumulated (`background.personality_min_new_memories`), one model call rewrites a 2–4 sentence first-person note about how Nora comes across. It's given the current note and asked to update it rather than start over. The note appears in the brain prompt under "How you've come across so far".

Nora's baseline character lives in `prompts/brain.yaml`. The note adapts that character to her actual conversations; it doesn't replace it.

## Model calls at a glance

| What | Calls |
|---|---|
| Chat message | 1 |
| Message with tools | 1 + 1 per round of tool results |
| Goal step | 1 |
| Consolidation | 2 per quiet period with new turns (extract + verify; 1 if nothing was extracted) |
| Personality note | 1 per 5 new observations |
| Embeddings | only with an embeddings server: 1 per search, 1 per new memory |

## Storage

| Path | Contents |
|---|---|
| `data/memory.db` | conversations, long-term memories + FTS index + vectors, relationships, meta |
| `data/personality.txt` | current personality note |
| `data/nora.log` | application log |

## Configuration

| Key | Default | Meaning |
|---|---|---|
| `memory.recent_turns` | 25 | prior turns sent as chat history |
| `memory.longterm_top_k` | 6 | most memories per prompt |
| `memory.min_similarity` | 0.55 | embeddings-mode relevance cutoff |
| `memory.db_path` | data/memory.db | database file |
| `llm.embed_url` | "" | embeddings server; blank means keyword search |
| `llm.embed_model` | nomic-embed-text-v1.5 | tag stored with vectors |
| `llm.max_prompt_tokens` | 6000 | prompt budget before trimming |
| `background.consolidate_after_idle_seconds` | 300 | quiet time before consolidation |
| `background.verify_memories` | true | check each extracted memory against the transcript |
| `background.personality_min_new_memories` | 5 | new observations before re-synthesis |
| `background.decay_interval_seconds` | 3600 | decay cadence |
