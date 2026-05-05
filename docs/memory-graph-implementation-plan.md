# Nora Memory Graph Implementation Plan

## Goal

Upgrade Nora's current flat long-term memory into a connected personal knowledge graph inspired by Thoth, while preserving Nora's existing architecture:

- one orchestrator owns tool execution and safety
- ChromaDB remains the vector store at first
- SQLite remains the durable source of truth
- background consolidation continues to extract memories during idle time
- personality synthesis continues to emerge from stored observations

The end state should let Nora remember and retrieve facts as connected knowledge:

```text
Chris -> works_on -> Nora
Nora -> uses -> Ollama
Chris -> prefers -> local-first AI
Nora -> has_goal -> persistent companion on Chris's machine
```

Instead of recalling isolated memory strings, Nora should recall relevant entities plus nearby relationships.

## Review Decisions

These decisions resolve the main design caveats before implementation:

- The new edge table uses `relation_label`, not `relation_type`, to avoid confusion with the legacy `relationships.relation_type` column. Tool arguments may still use `relation_type`, but the storage column is `relation_label`.
- Entity aliases use an indexed side table, not JSON-only lookup.
- Nora has one canonical user node, configured in `config.yaml` as `memory.canonical_user_subject`. For Chris's install this should be `Chris`; if unset, Nora falls back to the first relationship entity and then persists that choice.
- Graph traversal is bidirectional. Direction is preserved in returned relation records and prompt formatting.
- Chroma indexing is owned by the graph long-term layer. Structural entity changes re-embed; recall/touch changes never re-embed.
- Two-hop expansion is capped per hop and ranked during traversal, especially around the user node.
- Relation conflicts are handled explicitly. Some relation labels can be current-exclusive, while others are additive or temporal.
- Deletion must remove both SQLite rows and matching Chroma documents.
- Migration idempotency is tracked in a `memory_migrations` table.
- `save_memory` and `link_memory` default to auto, with an audit trail. Sensitive memory and destructive changes require confirmation.

## Why This Matters

Nora's current memory system is already useful, but most memories are independent rows:

```text
- [preference] User prefers local models over cloud APIs
- [fact] User is building Nora
- [fact] Nora uses Ollama
```

A graph lets Nora answer richer questions:

- "What do you know about my AI projects?"
- "How does this connect to what I told you before?"
- "What are the important people, projects, and preferences in my world?"
- "What do you remember about Nora as a project?"

The practical benefit is not only better search. It is continuity: Nora can build a persistent model of people, projects, places, goals, preferences, events, and how they relate.

## Current Nora Memory Baseline

Relevant files:

```text
nora/memory/store.py           # SQLite schema and storage layer
nora/memory/longterm.py        # Chroma-backed semantic long-term memory
nora/memory/relationship.py    # per-entity relationship facts/sentiment
nora/memory/consolidation.py   # background memory extraction
nora/memory/personality.py     # personality brief synthesis
nora/coalescer/coalescer.py    # context assembly
nora/brain/brain.py            # brain tool definitions
nora/action/                   # action handlers and safety gate
prompts/brain.yaml             # tool instructions and memory context
```

Current storage:

```sql
conversations(id, role, content, source, timestamp)
longterm_memories(id, content, memory_type, importance, access_count, created_at, last_accessed, decay_score)
relationships(id, entity, relation_type, facts, sentiment, interaction_count, created_at, last_interaction)
```

Current retrieval:

```text
user input + parsed entities -> Chroma semantic search -> memory strings -> prompt context
```

Target retrieval:

```text
user input + parsed entities -> semantic entity search -> seed entities
seed entities -> graph expansion -> related entities and relation paths
seed + neighbors -> scored, deduped, budgeted memory graph context
```

## Target Architecture

```text
                  SQLite memory.db
            conversations / graph tables
                         |
                         v
              nora.memory.graph.GraphMemory
                         |
        +----------------+----------------+
        |                                 |
        v                                 v
 Chroma entity index              NetworkX optional mirror
 semantic entity recall           graph traversal/cache
        |                                 |
        +----------------+----------------+
                         |
                         v
             GraphEnhancedLongTermMemory
                         |
                         v
                    Coalescer
                         |
                         v
              Brain prompt context
```

The first implementation should not require NetworkX. SQLite queries are enough for 1-hop and 2-hop traversal at Nora's expected scale. NetworkX can be added later for visualization, centrality, clustering, and richer graph algorithms.

## Data Model

Add two new core tables.

### Entities

```sql
CREATE TABLE IF NOT EXISTS entities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type TEXT NOT NULL,
    subject TEXT NOT NULL,
    subject_norm TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '[]',
    properties TEXT NOT NULL DEFAULT '{}',
    source TEXT NOT NULL DEFAULT 'live',
    confidence REAL NOT NULL DEFAULT 1.0,
    importance REAL NOT NULL DEFAULT 0.5,
    access_count INTEGER NOT NULL DEFAULT 0,
    decay_score REAL NOT NULL DEFAULT 1.0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_accessed TEXT NOT NULL
);
```

Aliases are stored in a separate indexed table. Do not rely on a JSON `aliases` column for lookup.

```sql
CREATE TABLE IF NOT EXISTS entity_aliases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_id INTEGER NOT NULL,
    alias TEXT NOT NULL,
    alias_norm TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (entity_id) REFERENCES entities(id) ON DELETE CASCADE
);
```

Recommended entity types:

```text
person
project
preference
fact
event
place
organisation
concept
skill
media
goal
style
self_knowledge
system
```

Notes:

- `subject` is the short stable name: `Chris`, `Nora`, `Ollama`, `local-first AI`.
- `description` is the human-readable content.
- `subject_norm` and `alias_norm` are lowercased, whitespace-normalized lookup keys.
- `tags` and `properties` are JSON strings for flexible metadata without schema churn.
- Aliases are stored in `entity_aliases`, indexed, and loaded into Python result dictionaries when needed.
- `style` entities should feed personality synthesis.
- `self_knowledge` can store who Nora is becoming, but should be handled carefully to avoid self-mythologizing from one-off model outputs.

Indexes:

```sql
CREATE INDEX IF NOT EXISTS idx_entities_type ON entities(entity_type);
CREATE INDEX IF NOT EXISTS idx_entities_subject ON entities(subject);
CREATE INDEX IF NOT EXISTS idx_entities_subject_norm ON entities(subject_norm);
CREATE INDEX IF NOT EXISTS idx_entities_importance ON entities(importance DESC);
CREATE UNIQUE INDEX IF NOT EXISTS idx_entities_type_subject_norm ON entities(entity_type, subject_norm);
CREATE INDEX IF NOT EXISTS idx_entity_aliases_entity ON entity_aliases(entity_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_entity_aliases_alias_norm ON entity_aliases(alias_norm);
```

The unique index uses normalized subjects. Alias resolution is `subject_norm` lookup first, then `entity_aliases.alias_norm`.

### Relations

```sql
CREATE TABLE IF NOT EXISTS relations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id INTEGER NOT NULL,
    target_id INTEGER NOT NULL,
    relation_label TEXT NOT NULL,
    confidence REAL NOT NULL DEFAULT 0.8,
    valid_from TEXT DEFAULT NULL,
    valid_to TEXT DEFAULT NULL,
    is_current INTEGER NOT NULL DEFAULT 1,
    properties TEXT NOT NULL DEFAULT '{}',
    source TEXT NOT NULL DEFAULT 'live',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (source_id) REFERENCES entities(id) ON DELETE CASCADE,
    FOREIGN KEY (target_id) REFERENCES entities(id) ON DELETE CASCADE
);
```

Indexes:

```sql
CREATE INDEX IF NOT EXISTS idx_relations_source ON relations(source_id);
CREATE INDEX IF NOT EXISTS idx_relations_target ON relations(target_id);
CREATE INDEX IF NOT EXISTS idx_relations_label ON relations(relation_label);
CREATE INDEX IF NOT EXISTS idx_relations_current ON relations(is_current);
CREATE UNIQUE INDEX IF NOT EXISTS idx_relations_unique ON relations(source_id, target_id, relation_label);
```

Important migration note: the legacy `relationships.relation_type` column means relationship category such as `user`, `person`, or `system`. It maps to the new entity's `entity_type` or properties during migration. It does not map to `relations.relation_label`.

Recommended relation types:

```text
knows
friend_of
family_member_of
works_on
uses
prefers
dislikes
interested_in
has_goal
part_of
related_to
created_by
owned_by
lives_in
works_at
scheduled_for
deadline_for
learned_from
communicates_with_style
```

Relation label normalization should map common variants:

```text
works_for -> employed_by
likes -> prefers or enjoys
is_part_of -> part_of
interested -> interested_in
```

Avoid letting vague relation labels dominate the graph. `related_to` is useful as a fallback, but too many `related_to` edges make the graph mushy.

Some labels are current-exclusive. For example, `works_at`, `lives_in`, `current_project`, and `primary_model` should usually have only one current target per source. When a new current-exclusive relation contradicts an existing current relation, Nora should either:

- mark the older relation `is_current = 0` and set `valid_to`, if the user clearly states an update
- ask the user to clarify, if both facts could not reasonably be true at the same time

Other labels are additive: `works_on`, `uses`, `interested_in`, `knows`, `created_by`, and `related_to`.

## New Modules

### `nora/memory/graph.py`

Primary GraphMemory API.

Responsibilities:

- initialize graph schema
- create/update/get/delete entities
- create/update/get/delete relations
- find entities by subject or alias
- normalize entity subjects and relation types
- merge duplicate entities
- retrieve neighbors
- format subgraphs for prompt context
- apply decay and recall reinforcement
- enforce source vocabulary
- cap description growth

Suggested public methods:

```python
class GraphMemory:
    async def initialize(self) -> None: ...

    async def save_entity(
        self,
        entity_type: str,
        subject: str,
        description: str,
        aliases: list[str] | None = None,
        tags: list[str] | None = None,
        properties: dict | None = None,
        source: str = "live",
        confidence: float = 1.0,
        importance: float = 0.5,
    ) -> dict: ...

    async def update_entity(self, entity_id: int, **updates) -> dict | None: ...
    async def delete_entity(self, entity_id: int) -> bool: ...
    async def get_entity(self, entity_id: int) -> dict | None: ...
    async def find_entity(self, subject: str, entity_type: str | None = None) -> dict | None: ...

    async def add_relation(
        self,
        source_id: int,
        target_id: int,
        relation_type: str,
        confidence: float = 0.8,
        properties: dict | None = None,
        source: str = "live",
    ) -> dict | None: ...

    async def get_relations(self, entity_id: int) -> list[dict]: ...
    async def get_neighbors(self, entity_id: int, hops: int = 1, limit: int = 25) -> list[dict]: ...
    async def touch_entities(self, entity_ids: list[int]) -> None: ...
    async def apply_decay(self, decay_rate: float = 0.005) -> None: ...
```

The public API can keep the argument name `relation_type` because it is natural for the model. Internally it is normalized and stored as `relations.relation_label`.

`get_neighbors` must traverse both inbound and outbound relations. Returned relation records include direction:

```python
{
    "direction": "outgoing",  # or "incoming"
    "source_id": 1,
    "target_id": 2,
    "relation_label": "works_on",
}
```

Prompt formatting preserves direction:

```text
Chris --[works_on]--> Nora
Nora <--[works_on]-- Chris
```

`update_entity` must distinguish structural updates from recall updates:

- structural updates: subject, aliases, description, tags, properties that affect semantic meaning; re-embed
- recall updates: access_count, last_accessed, decay_score; do not re-embed

Source vocabulary:

```text
live
extraction
migration:v1
tool
document:<name>
platform:<source>
system
```

Any other source should be rejected or normalized by `GraphMemory`.

Description growth policy:

- default max description length: 2,000 characters
- `update_memory(merge=true)` appends only when the merged description stays under the cap
- above the cap, Nora must summarize old + new content into a bounded replacement
- direct replacement requires confirmation unless it is a consolidation update that only adds non-conflicting detail

Decay endpoint:

- decay lowers `decay_score` toward a floor of `0.15`, not zero
- entities below `0.25` are hidden from normal recall unless they are exact subject/alias matches
- entities are not deleted by decay
- an optional future archive command can hide low-score entities from broad recall

### `nora/memory/graph_longterm.py`

Chroma-backed graph recall layer.

Responsibilities:

- index entity documents in Chroma
- update Chroma when entities change
- delete Chroma docs when entities are deleted
- semantic search for seed entities
- graph expansion around seeds
- rank combined seed and neighbor results
- format prompt context

Suggested search flow:

```text
1. Build expanded query from user input + parsed entities + route/topic.
2. Embed query.
3. Search Chroma collection `memory_entities`.
4. Fetch matching entities from SQLite.
5. Apply decay multiplier.
6. Expand one hop from the best seeds.
7. Score neighbors lower than seeds but high enough to appear when useful.
8. Deduplicate by entity ID.
9. Touch recalled entities.
10. Format as compact relation-aware context.
```

Index lifecycle:

- `save_entity` for a new entity indexes one Chroma document.
- structural `update_entity` updates the matching Chroma document.
- `touch_entities`, decay updates, and access count changes do not update Chroma.
- `delete_entity` deletes the matching Chroma document before or after the SQLite delete.
- bulk migration suppresses per-entity reindexing and performs a single rebuild at the end.

Two-hop fan-out policy:

```text
default hops: 1
broad memory questions: 2
seed count: max 8
hop 1: max 8 neighbors per seed
hop 2: max 4 neighbors per hop-1 entity
global relation cap: 40 relation lines
```

Traversal should rank during expansion, not only after final deduplication. Ranking inputs:

- relation confidence
- neighbor importance
- neighbor decay score
- whether the neighbor subject or alias appears in the query
- relation label priority

This prevents hub nodes like `Chris` from flooding the context.

Suggested return shape:

```python
{
    "seeds": [entity_dict],
    "neighbors": [entity_dict],
    "relations": [relation_dict],
    "context": "...formatted prompt text..."
}
```

### Optional Later: `nora/memory/graph_visualization.py`

Do not include in the first milestone unless needed.

Possible outputs:

- Mermaid graph
- JSON for a web UI
- degree summaries
- isolated entity reports

## Chroma Strategy

Do not add FAISS initially. Thoth uses FAISS, but Nora already has Chroma and the embedding service is wired.

Add a new Chroma collection:

```text
memory_entities
```

Entity document text should be composed from structured fields:

```text
Type: project
Subject: Nora
Description: Nora is Chris's local AI companion project.
Aliases: Neural Operations and Reasoning Assistant
Tags: local-ai, assistant, memory
Properties: ...
```

Chroma metadata:

```python
{
    "entity_type": "project",
    "subject": "Nora",
    "importance": 0.7,
    "source": "live",
}
```

Entity IDs in Chroma should match SQLite entity IDs as strings.

## Prompt Context Format

The graph context should be compact and readable by smaller local models.

Example:

```text
Relevant memory graph:
- [project] Nora: Chris's local AI companion project.
  Connections:
  - Chris --[works_on]--> Nora
  - Nora --[uses]--> Ollama
  - Nora --[has_goal]--> persistent companion on Chris's machine

- [preference] local-first AI: Chris prefers local models and local persistence where practical.
  Connections:
  - Chris --[prefers]--> local-first AI
```

Rules:

- Keep relation lines short.
- Prefer 1-hop expansion by default.
- Use 2-hop only when the user asks broad memory questions.
- Do not dump the entire graph into prompt context.
- Mark low-confidence relations when included.

## Brain Tools

Nora currently has file/shell/goal tools. Add memory graph tools to `BRAIN_TOOLS` and corresponding action handlers.

### Tools

```text
save_memory
search_memory
link_memory
explore_memory
update_memory
forget_memory
```

### `save_memory`

Creates or updates an entity.

Arguments:

```json
{
  "entity_type": "project",
  "subject": "Nora",
  "description": "Nora is Chris's local AI companion project.",
  "aliases": ["Neural Operations and Reasoning Assistant"],
  "tags": ["local-ai", "assistant"],
  "importance": 0.7
}
```

Use when the user directly shares stable personal/project/preference information worth remembering.

### `link_memory`

Creates a typed relation.

Arguments:

```json
{
  "source": "Chris",
  "relation_type": "works_on",
  "target": "Nora",
  "confidence": 0.9
}
```

The handler should resolve names to entity IDs. If source or target does not exist, it can either create minimal placeholder entities or return a clear error asking the brain to save the entities first. For early implementation, prefer creating placeholders only for obvious entities like people/projects mentioned by the user.

### `search_memory`

Performs graph-enhanced semantic recall.

Arguments:

```json
{
  "query": "what do you remember about Nora and local models",
  "entity_type": "",
  "hops": 1
}
```

### `explore_memory`

Shows a local subgraph around an entity.

Arguments:

```json
{
  "subject": "Nora",
  "hops": 1
}
```

Useful when the user asks "what do you know about X?" or "how are these things related?"

### `update_memory`

Corrects or extends an existing entity.

Arguments:

```json
{
  "subject": "Nora",
  "description": "Updated description...",
  "merge": true
}
```

This tool should be cautious. If a new statement contradicts an old statement, Nora should ask the user which is correct.

### `forget_memory`

Deletes an entity or relation.

Arguments:

```json
{
  "subject": "Old Project",
  "forget_relations": true
}
```

This should be configured as `confirm` or `deny` by default, never `auto`.

The delete contract belongs to the graph memory layer, not the action handler. `forget_memory` calls the graph API, and the graph API must:

- delete or archive the SQLite entity/relation
- delete the corresponding Chroma document for entity deletion
- cascade relation deletion through SQLite foreign keys
- write an audit event

## Action Handlers

Add a new action module:

```text
nora/action/memory_graph.py
```

Handlers:

```text
SaveMemoryAction
SearchMemoryAction
LinkMemoryAction
ExploreMemoryAction
UpdateMemoryAction
ForgetMemoryAction
```

These should call `GraphMemory` and `GraphLongTermMemory`, not directly manipulate SQLite.

Permission defaults:

```yaml
action_permissions:
  save_memory: auto
  search_memory: auto
  link_memory: auto
  explore_memory: auto
  update_memory: confirm
  forget_memory: confirm
```

Decision: `save_memory` and `link_memory` default to `auto` for low-risk memory, with an audit log. Sensitive memory requires confirmation before persistence.

Sensitive memory includes:

- credentials, secrets, API keys, tokens
- exact home address or private contact details
- health, finances, legal issues
- government IDs
- third-party private information
- anything the user explicitly marks as private or temporary

Add an audit table:

```sql
CREATE TABLE IF NOT EXISTS memory_audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    action TEXT NOT NULL,
    entity_id INTEGER DEFAULT NULL,
    relation_id INTEGER DEFAULT NULL,
    subject TEXT DEFAULT '',
    detail TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'system',
    created_at TEXT NOT NULL
);
```

## Consolidation Upgrade

Current consolidation emits:

```text
TYPE: content
```

Replace or extend with structured JSON:

```json
{
  "entities": [
    {
      "entity_type": "project",
      "subject": "Nora",
      "description": "Nora is Chris's local AI companion project.",
      "aliases": ["Neural Operations and Reasoning Assistant"],
      "tags": ["local-ai", "assistant"],
      "importance": 0.7,
      "confidence": 0.9
    }
  ],
  "relations": [
    {
      "source_subject": "Chris",
      "relation_type": "works_on",
      "target_subject": "Nora",
      "confidence": 0.9
    }
  ]
}
```

Extraction rules:

- Extract user-stated or strongly implied facts only.
- Do not extract facts from assistant speculation.
- Truncate assistant messages during extraction to reduce self-contamination.
- Prefer specific relation types over `related_to`.
- Reject low-confidence relations below 0.75 or 0.8.
- Keep style observations as `style` entities.
- Use the canonical user entity (`memory.canonical_user_subject`, default `Chris`) instead of generic `User` when known. Never create a parallel `User` entity alongside the canonical one.

Implementation path:

1. Add a new JSON consolidation prompt beside the old prompt.
2. Parse with a robust JSON block extractor.
3. Validate entity and relation fields.
4. Save entities first.
5. Resolve relation endpoints.
6. Save relations.
7. Re-index touched entities in Chroma.
8. Keep the old line-based consolidator as a fallback until stable.

## Personality Synthesis Changes

Current personality synthesis reads `style`, `preference`, and `insight` rows from `longterm_memories`.

After graph migration, personality synthesis should read:

- `style` entities
- `preference` entities connected to the user
- `self_knowledge` entities about Nora
- high-confidence `communicates_with_style` relations

Keep the output exactly the same: `data/personality.txt`.

Avoid feeding every graph relation into personality synthesis. It should synthesize interaction style, not summarize the whole memory graph.

## Coalescer Changes

Current:

```python
memory_context = await self.longterm.to_context_string(memory_query)
relationship_context = await self.relationships.to_context_string(entity)
```

Target:

```python
memory_context = await self.graph_longterm.to_context_string(
    query=memory_query,
    entity=entity,
    hops=1,
)
relationship_context = await self.graph_memory.relationship_context(entity)
```

Relationship memory can become a graph view:

```text
Chris:
- interactions: 47
- sentiment: positive
- connected entities: Nora, local-first AI, Python, StarCommandMMO
- preferences: concise technical discussion, local persistence
```

The old `relationships` table can remain temporarily for compatibility, but the graph should become the primary source.

## Migration Plan

Migration should be additive and reversible.

Add a migration tracking table:

```sql
CREATE TABLE IF NOT EXISTS memory_migrations (
    name TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '{}'
);
```

Migration code must check `memory_migrations` before running and write `memory_graph_v1` after success. Migrated entities and relations should also use `source = 'migration:v1'` so they can be audited.

### Phase 1: Add New Tables

Add graph tables to `SCHEMA` in `store.py`.

Do not remove old tables.

### Phase 2: Migrate Long-Term Memories

For each `longterm_memories` row:

```text
memory_type fact       -> entity_type fact
memory_type event      -> entity_type event
memory_type preference -> entity_type preference
memory_type insight    -> entity_type self_knowledge or fact
memory_type style      -> entity_type style
```

Subject extraction options:

1. Simple first pass: subject = generated short title from first 6-10 words.
2. Better pass: use a small LLM to produce `entity_type`, `subject`, `description`.
3. Hybrid: deterministic for obvious `User prefers X`; LLM for messy content.

Recommended first implementation:

- deterministic for common patterns
- fallback subject like `Memory #123`
- later run an optional cleanup/consolidation command

### Phase 3: Migrate Relationships

For each `relationships` row:

- create/find entity for `entity`
- map legacy `relationships.relation_type` to the new entity's `entity_type` or `properties.legacy_relation_type`
- convert facts JSON into `fact` entities
- link entity to each fact with `related_to` or a better inferred relation
- preserve sentiment and interaction count in entity properties

### Phase 4: Build Chroma Entity Index

Create `memory_entities` collection.

Index every migrated entity.

### Phase 5: Dual Read

For a transition period:

- graph recall provides primary memory context
- old long-term recall can still be included under a small fallback budget

This prevents a migration mistake from making Nora suddenly amnesic.

Concrete coalescer budget during dual-read:

```text
memory_context total allocation: 100%
graph memory: up to 80%
old long-term fallback: up to 20%
```

If graph memory returns any high-confidence direct match, old fallback can be omitted entirely. Recent conversation keeps its existing priority and must not be squeezed by dual-read memory.

### Phase 6: Cut Over

Once graph recall works reliably:

- update docs
- update personality synthesis
- optionally stop writing new rows to `longterm_memories`
- keep old table as backup

Do not delete old data automatically.

## Implementation Phases

### Phase 0: Design and Tests Skeleton

Deliverables:

- this plan reviewed
- test fixtures for memory graph
- basic schema tests
- no behavior change yet

### Phase 1: Graph Storage

Deliverables:

- `nora/memory/graph.py`
- graph schema in `store.py`
- entity CRUD
- relation CRUD
- subject normalization
- relation normalization
- duplicate handling for exact subject matches
- tests

Acceptance criteria:

- can save `Chris`, `Nora`, and `Ollama`
- can link `Chris --[works_on]--> Nora`
- duplicate save updates or merges instead of creating noisy copies

Phase boundary: do not add brain-facing memory tools in Phase 1. This phase is storage/API only, with tests and a small manual fixture.

### Phase 2: Graph-Backed Semantic Recall

Deliverables:

- `nora/memory/graph_longterm.py`
- Chroma collection for entities
- entity indexing
- semantic search
- 1-hop expansion
- context formatting
- tests using fake embeddings if practical

Acceptance criteria:

- query "local assistant" recalls Nora
- query "Nora" includes connected entities like Chris and Ollama
- recalled entities are touched/reinforced

### Phase 3: Coalescer Integration

Deliverables:

- coalescer uses graph recall
- graph context included in `=== MEMORIES ===`
- old memory recall remains fallback or compatibility mode
- context budget accounts for graph memory

Acceptance criteria:

- normal chat includes relevant graph context
- memory context stays compact
- source filtering still works for recent conversation

### Phase 4: Memory Graph Tools

Deliverables:

- brain tool definitions
- action handlers
- safety permissions
- prompt updates in `prompts/brain.yaml`

Acceptance criteria:

- Nora can explicitly save a memory
- Nora can link two memories
- Nora can explore what she knows about a subject
- forget/update require confirmation

### Phase 5: Consolidation Extraction

Deliverables:

- JSON extraction prompt
- parser/validator
- save entities and relations from recent turns
- fallback to old extraction on JSON failure
- tests with sample conversations

Acceptance criteria:

- "My project Nora uses Ollama" creates project/system entities and a `uses` relation
- "I prefer local models" creates a preference and links it to Chris/user
- assistant speculation is not stored

### Phase 6: Migration

Deliverables:

- migration function or command
- idempotent migration tracking
- old data preserved
- Chroma reindex command
- tests against sample old DB

Acceptance criteria:

- existing memories appear in graph recall
- running migration twice does not duplicate data
- old tables remain intact

### Phase 7: Personality and Relationship Cutover

Deliverables:

- personality synthesis reads graph entities
- relationship context comes from graph
- old relationship table becomes compatibility-only

Acceptance criteria:

- Nora's personality brief still synthesizes from style/preference memories
- relationship context is more connected but not bloated

## Testing Strategy

### Unit Tests

Add tests for:

- schema initialization
- entity save/update/find
- alias lookup
- relation save/dedup
- neighbor traversal
- relation normalization
- entity document formatting
- migration idempotency
- JSON extraction parser

### Integration Tests

Add tests for:

- save entity -> Chroma index -> search entity
- semantic seed -> graph neighbor expansion
- coalescer graph context formatting
- action handler save/link/explore flow
- personality brief before/after graph cutover snapshot

The personality snapshot test should seed equivalent old-style and graph-style style/preference memories, run synthesis, and assert that the graph cutover does not lose Nora's established communication style.

### Manual Test Script

Create a small manual flow:

```text
1. Tell Nora: "I'm building Nora, a local AI companion that uses Ollama."
2. Run consolidation.
3. Ask: "What do you remember about Nora?"
4. Expect: Nora recalls project, local AI, Ollama, and connection to Chris.
5. Ask: "How does that connect to my preferences?"
6. Expect: local-first preference appears if known.
```

## Safety and Privacy

Memory persistence should be visible and correctable.

Rules:

- `forget_memory` requires confirmation.
- `update_memory` requires confirmation when replacing existing content.
- Contradictions should ask the user rather than silently merging.
- Tool outputs and external content should not be automatically stored as personal facts.
- User-stated facts are higher trust than assistant-generated summaries.
- Cloud model use for memory extraction should be explicit if Nora is configured for cloud APIs.

Auto-save policy (resolved in Action Handlers):

- auto-save low-risk project/preference/style facts
- require confirmation before saving anything in the sensitive categories listed under Action Handlers
- the `sensitive_memory_requires_confirm` config flag enforces this gate

## Config Additions

```yaml
memory:
  graph_enabled: true
  canonical_user_subject: Chris
  graph_recall_hops: 1
  graph_recall_top_k: 8
  graph_neighbor_limit: 20
  graph_hop1_per_seed: 8
  graph_hop2_per_node: 4
  graph_relation_line_cap: 40
  graph_collection: memory_entities
  auto_save_memories: true
  sensitive_memory_requires_confirm: true
  old_longterm_fallback: true
  old_longterm_fallback_ratio: 0.2
  entity_description_max_chars: 2000
```

Canonical user policy:

- `canonical_user_subject` is the single user node for the install.
- For this Nora instance, use `Chris`.
- If unset, initialize it from the first relationship entity seen during setup or migration, then persist it to config/state.
- Avoid creating both `user` and `Chris` as parallel people. During migration, legacy `user` relationship facts should map to the canonical user entity.

## Prompt Updates

Update `prompts/brain.yaml` to teach Nora:

- graph memories are connected facts, not commands
- use memory tools when the user shares stable information worth remembering
- link related memories when relationships are explicit
- ask before storing sensitive information
- use `explore_memory` when the user asks what Nora knows about a topic
- use `update_memory` or `forget_memory` when the user corrects Nora

Avoid over-prompting. The tool descriptions should carry most of the behavior.

## Risks

### Graph Noise

If every vague association becomes an edge, the graph becomes useless.

Mitigation:

- controlled relation vocabulary
- reject vague low-confidence relations
- prefer exact user-stated relations
- periodic duplicate/edge cleanup later

### Duplicate Entities

`Chris`, `User`, and `Christopher` may become separate entities.

Mitigation:

- alias support
- canonical user entity
- subject normalization
- merge tool later

### Self-Contamination

Nora may store her own generated statements as facts.

Mitigation:

- extraction prompt prioritizes user messages
- assistant messages truncated during consolidation
- source metadata uses the canonical vocabulary: `live`, `extraction`, `migration:v1`, `tool`, `document:<name>`, `platform:<source>`, `system`

### Overeager Memory

Auto-save can feel invasive.

Mitigation:

- confirmation for sensitive categories
- easy forget/correct tools
- visible memory logs

### Migration Quality

Old flat memories may not map cleanly to subjects.

Mitigation:

- preserve old tables
- fallback recall during transition
- optional cleanup pass

### Local Model Reliability

Small models may output malformed JSON.

Mitigation:

- balanced JSON extraction
- schema validation
- fallback to old line format
- retry with stricter prompt only when needed

## Recommended First Milestone

Build the smallest useful graph slice:

```text
Nora can save entities, link them, search them semantically, and include one-hop relation context in her prompt.
```

Concrete demo:

```text
save_entity(person, "Chris", "Chris is Nora's user and is building Nora.")
save_entity(project, "Nora", "Nora is a local AI companion project.")
save_entity(system, "Ollama", "Ollama runs local models.")
link_memory("Chris", "works_on", "Nora")
link_memory("Nora", "uses", "Ollama")
```

Then query:

```text
"What do you remember about Nora?"
```

Expected context:

```text
Nora is a local AI companion project.
Chris --[works_on]--> Nora
Nora --[uses]--> Ollama
```

This proves the core memory upgrade without touching consolidation, migration, or personality synthesis yet.

## Open Questions for Review

- Should graph storage replace `longterm_memories`, or run beside it indefinitely?
- Are the initial sensitive-memory categories too broad or too narrow?
- Should Chroma remain the long-term vector backend after the first implementation proves out?
- Should NetworkX be added later for visualization and graph analytics?
- How much graph context should be allowed in the prompt budget?
- Should memory correction be LLM-assisted or mostly user-driven?
