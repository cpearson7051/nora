from __future__ import annotations

import aiosqlite
import logging
from pathlib import Path
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    role TEXT NOT NULL,           -- 'user' or 'assistant'
    content TEXT NOT NULL,
    source TEXT DEFAULT 'cli',    -- input source
    timestamp TEXT NOT NULL,
    tools TEXT                    -- JSON list of tool calls that produced this reply, or NULL
);

CREATE TABLE IF NOT EXISTS longterm_memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    content TEXT NOT NULL,
    memory_type TEXT NOT NULL,    -- 'fact', 'event', 'preference', 'insight', 'style'
    importance REAL DEFAULT 0.5,  -- 0.0 to 1.0
    access_count INTEGER DEFAULT 0,
    created_at TEXT NOT NULL,
    last_accessed TEXT NOT NULL,
    decay_score REAL DEFAULT 1.0  -- decays over time if not reinforced
);

-- Keyword index over long-term memories (kept in sync by the triggers below).
CREATE VIRTUAL TABLE IF NOT EXISTS longterm_fts USING fts5(
    content, content='longterm_memories', content_rowid='id', tokenize='porter unicode61'
);
CREATE TRIGGER IF NOT EXISTS longterm_ai AFTER INSERT ON longterm_memories BEGIN
    INSERT INTO longterm_fts(rowid, content) VALUES (new.id, new.content);
END;
CREATE TRIGGER IF NOT EXISTS longterm_ad AFTER DELETE ON longterm_memories BEGIN
    INSERT INTO longterm_fts(longterm_fts, rowid, content) VALUES ('delete', old.id, old.content);
END;
CREATE TRIGGER IF NOT EXISTS longterm_au AFTER UPDATE OF content ON longterm_memories BEGIN
    INSERT INTO longterm_fts(longterm_fts, rowid, content) VALUES ('delete', old.id, old.content);
    INSERT INTO longterm_fts(rowid, content) VALUES (new.id, new.content);
END;

-- Optional embedding vectors (float32, L2-normalized), tagged with the model that made them.
CREATE TABLE IF NOT EXISTS memory_vectors (
    memory_id INTEGER PRIMARY KEY REFERENCES longterm_memories(id) ON DELETE CASCADE,
    model TEXT NOT NULL,
    vector BLOB NOT NULL
);

CREATE TABLE IF NOT EXISTS relationships (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity TEXT NOT NULL,
    relation_type TEXT NOT NULL,  -- 'user', 'person', 'system', etc.
    facts TEXT DEFAULT '[]',      -- JSON array of known facts
    sentiment REAL DEFAULT 0.0,   -- -1.0 to 1.0
    interaction_count INTEGER DEFAULT 0,
    created_at TEXT NOT NULL,
    last_interaction TEXT NOT NULL
);

-- Small key/value state that must survive restarts (consolidation watermark etc.).
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_conv_timestamp ON conversations(timestamp);
CREATE INDEX IF NOT EXISTS idx_conv_source ON conversations(source, id);
CREATE INDEX IF NOT EXISTS idx_longterm_type ON longterm_memories(memory_type);
CREATE INDEX IF NOT EXISTS idx_longterm_importance ON longterm_memories(importance DESC);
CREATE INDEX IF NOT EXISTS idx_relationships_entity ON relationships(entity);
"""


class MemoryStore:
    """SQLite-backed storage for all memory tiers."""

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self._db: aiosqlite.Connection | None = None

    async def initialize(self):
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._db = await aiosqlite.connect(str(self.db_path))
        self._db.row_factory = aiosqlite.Row
        await self._db.execute("PRAGMA foreign_keys = ON")
        await self._db.executescript(SCHEMA)
        columns = {r[1] for r in await (await self._db.execute("PRAGMA table_info(conversations)")).fetchall()}
        if "tools" not in columns:  # databases from before tool calls were kept with replies
            await self._db.execute("ALTER TABLE conversations ADD COLUMN tools TEXT")
        # Index any memories written before the keyword index existed.
        await self._db.execute("INSERT INTO longterm_fts(longterm_fts) VALUES ('rebuild')")
        await self._db.commit()
        logger.info("Memory store initialized at %s", self.db_path)

    @property
    def db(self) -> aiosqlite.Connection:
        if self._db is None:
            raise RuntimeError("MemoryStore not initialized — call initialize() first")
        return self._db

    # --- Conversations ---

    async def add_conversation(self, role: str, content: str, source: str = "cli", tools: str | None = None) -> int:
        now = datetime.now(timezone.utc).isoformat()
        cursor = await self.db.execute(
            "INSERT INTO conversations (role, content, source, timestamp, tools) VALUES (?, ?, ?, ?, ?)",
            (role, content, source, now, tools),
        )
        await self.db.commit()
        return cursor.lastrowid

    async def delete_conversation(self, conversation_id: int):
        await self.db.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
        await self.db.commit()

    async def set_conversation_tools(self, conversation_id: int, tools: str | None):
        await self.db.execute("UPDATE conversations SET tools = ? WHERE id = ?", (tools, conversation_id))
        await self.db.commit()

    async def get_recent_conversations(
        self, limit: int = 20, source: str | None = None,
    ) -> list[dict]:
        """The last `limit` turns, oldest first."""
        if source:
            cursor = await self.db.execute(
                "SELECT * FROM conversations WHERE source = ? ORDER BY id DESC LIMIT ?",
                (source, limit),
            )
        else:
            cursor = await self.db.execute(
                "SELECT * FROM conversations ORDER BY id DESC LIMIT ?", (limit,)
            )
        rows = await cursor.fetchall()
        return [dict(r) for r in reversed(rows)]

    async def get_conversations_after(self, after_id: int, limit: int = 40) -> list[dict]:
        """Turns with id > after_id, oldest first."""
        cursor = await self.db.execute(
            "SELECT * FROM conversations WHERE id > ? ORDER BY id ASC LIMIT ?", (after_id, limit),
        )
        return [dict(r) for r in await cursor.fetchall()]

    # --- Long-term memories ---

    async def add_longterm_memory(
        self, content: str, memory_type: str, importance: float = 0.5
    ) -> int:
        now = datetime.now(timezone.utc).isoformat()
        cursor = await self.db.execute(
            """INSERT INTO longterm_memories
               (content, memory_type, importance, created_at, last_accessed)
               VALUES (?, ?, ?, ?, ?)""",
            (content, memory_type, importance, now, now),
        )
        await self.db.commit()
        return cursor.lastrowid

    async def get_longterm_memories(
        self, memory_type: str | None = None, limit: int = 10
    ) -> list[dict]:
        if memory_type:
            cursor = await self.db.execute(
                """SELECT * FROM longterm_memories
                   WHERE memory_type = ?
                   ORDER BY (importance * decay_score) DESC LIMIT ?""",
                (memory_type, limit),
            )
        else:
            cursor = await self.db.execute(
                """SELECT * FROM longterm_memories
                   ORDER BY (importance * decay_score) DESC LIMIT ?""",
                (limit,),
            )
        rows = await cursor.fetchall()
        return [dict(r) for r in rows]

    async def delete_longterm_memory(self, memory_id: int):
        """Delete a memory; the keyword index and its vector follow (trigger, cascade)."""
        await self.db.execute("DELETE FROM longterm_memories WHERE id = ?", (memory_id,))
        await self.db.commit()

    async def get_longterm_by_ids(self, ids: list[int]) -> dict[int, dict]:
        if not ids:
            return {}
        marks = ",".join("?" * len(ids))
        cursor = await self.db.execute(f"SELECT * FROM longterm_memories WHERE id IN ({marks})", ids)
        return {r["id"]: dict(r) for r in await cursor.fetchall()}

    async def count_longterm(self, memory_types: tuple[str, ...] | None = None) -> int:
        if memory_types:
            marks = ",".join("?" * len(memory_types))
            cursor = await self.db.execute(
                f"SELECT COUNT(*) FROM longterm_memories WHERE memory_type IN ({marks})", memory_types,
            )
        else:
            cursor = await self.db.execute("SELECT COUNT(*) FROM longterm_memories")
        return (await cursor.fetchone())[0]

    async def search_longterm_fts(self, match_query: str, limit: int = 10) -> list[dict]:
        """Keyword search (FTS5 MATCH syntax); best matches first."""
        cursor = await self.db.execute(
            """SELECT m.*, bm25(longterm_fts) AS rank
               FROM longterm_fts JOIN longterm_memories m ON m.id = longterm_fts.rowid
               WHERE longterm_fts MATCH ?
               ORDER BY rank LIMIT ?""",
            (match_query, limit),
        )
        return [dict(r) for r in await cursor.fetchall()]

    async def touch_memory(self, memory_id: int):
        now = datetime.now(timezone.utc).isoformat()
        await self.db.execute(
            """UPDATE longterm_memories
               SET access_count = access_count + 1,
                   last_accessed = ?,
                   decay_score = MIN(1.0, decay_score + 0.1)
               WHERE id = ?""",
            (now, memory_id),
        )
        await self.db.commit()

    async def apply_decay(self, decay_rate: float = 0.01):
        await self.db.execute(
            """UPDATE longterm_memories
               SET decay_score = MAX(0.0, decay_score - ?)
               WHERE decay_score > 0""",
            (decay_rate,),
        )
        await self.db.commit()

    # --- Embedding vectors ---

    async def set_vector(self, memory_id: int, model: str, vector: bytes):
        await self.db.execute(
            "INSERT OR REPLACE INTO memory_vectors (memory_id, model, vector) VALUES (?, ?, ?)",
            (memory_id, model, vector),
        )
        await self.db.commit()

    async def get_vectors(self, model: str) -> list[tuple[int, bytes]]:
        cursor = await self.db.execute(
            "SELECT memory_id, vector FROM memory_vectors WHERE model = ?", (model,),
        )
        return [(r[0], r[1]) for r in await cursor.fetchall()]

    async def memories_without_vector(self, model: str, limit: int = 16) -> list[dict]:
        cursor = await self.db.execute(
            """SELECT m.id, m.content FROM longterm_memories m
               LEFT JOIN memory_vectors v ON v.memory_id = m.id AND v.model = ?
               WHERE v.memory_id IS NULL ORDER BY m.id LIMIT ?""",
            (model, limit),
        )
        return [dict(r) for r in await cursor.fetchall()]

    # --- Meta ---

    async def get_meta(self, key: str, default: str = "") -> str:
        cursor = await self.db.execute("SELECT value FROM meta WHERE key = ?", (key,))
        row = await cursor.fetchone()
        return row[0] if row else default

    async def set_meta(self, key: str, value: str):
        await self.db.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, value))
        await self.db.commit()

    # --- Relationships ---

    async def get_or_create_relationship(self, entity: str, relation_type: str = "user") -> dict:
        cursor = await self.db.execute(
            "SELECT * FROM relationships WHERE entity = ?", (entity,)
        )
        row = await cursor.fetchone()
        if row:
            return dict(row)

        now = datetime.now(timezone.utc).isoformat()
        cursor = await self.db.execute(
            """INSERT INTO relationships
               (entity, relation_type, created_at, last_interaction)
               VALUES (?, ?, ?, ?)""",
            (entity, relation_type, now, now),
        )
        await self.db.commit()
        return {
            "id": cursor.lastrowid,
            "entity": entity,
            "relation_type": relation_type,
            "facts": "[]",
            "sentiment": 0.0,
            "interaction_count": 0,
            "created_at": now,
            "last_interaction": now,
        }

    async def update_relationship(self, entity: str, facts: str | None = None, sentiment: float | None = None):
        now = datetime.now(timezone.utc).isoformat()
        updates = ["interaction_count = interaction_count + 1", "last_interaction = ?"]
        params: list = [now]

        if facts is not None:
            updates.append("facts = ?")
            params.append(facts)
        if sentiment is not None:
            updates.append("sentiment = ?")
            params.append(sentiment)

        params.append(entity)
        await self.db.execute(
            f"UPDATE relationships SET {', '.join(updates)} WHERE entity = ?",
            params,
        )
        await self.db.commit()

    async def close(self):
        if self._db:
            await self._db.close()
            self._db = None
