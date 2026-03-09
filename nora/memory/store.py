from __future__ import annotations

import aiosqlite
import logging
from pathlib import Path
from datetime import datetime

logger = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    role TEXT NOT NULL,           -- 'user' or 'assistant'
    content TEXT NOT NULL,
    source TEXT DEFAULT 'cli',    -- input source
    timestamp TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS longterm_memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    content TEXT NOT NULL,
    memory_type TEXT NOT NULL,    -- 'fact', 'event', 'preference', 'insight'
    importance REAL DEFAULT 0.5,  -- 0.0 to 1.0
    access_count INTEGER DEFAULT 0,
    created_at TEXT NOT NULL,
    last_accessed TEXT NOT NULL,
    decay_score REAL DEFAULT 1.0  -- decays over time if not reinforced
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

CREATE INDEX IF NOT EXISTS idx_conv_timestamp ON conversations(timestamp);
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
        await self._db.executescript(SCHEMA)
        await self._db.commit()
        logger.info("Memory store initialized at %s", self.db_path)

    @property
    def db(self) -> aiosqlite.Connection:
        if self._db is None:
            raise RuntimeError("MemoryStore not initialized — call initialize() first")
        return self._db

    # --- Conversations ---

    async def add_conversation(self, role: str, content: str, source: str = "cli") -> int:
        now = datetime.utcnow().isoformat()
        cursor = await self.db.execute(
            "INSERT INTO conversations (role, content, source, timestamp) VALUES (?, ?, ?, ?)",
            (role, content, source, now),
        )
        await self.db.commit()
        return cursor.lastrowid

    async def get_recent_conversations(
        self, limit: int = 20, source: str | None = None,
    ) -> list[dict]:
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

    # --- Long-term memories ---

    async def add_longterm_memory(
        self, content: str, memory_type: str, importance: float = 0.5
    ) -> int:
        now = datetime.utcnow().isoformat()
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

    async def touch_memory(self, memory_id: int):
        now = datetime.utcnow().isoformat()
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

    # --- Relationships ---

    async def get_or_create_relationship(self, entity: str, relation_type: str = "user") -> dict:
        cursor = await self.db.execute(
            "SELECT * FROM relationships WHERE entity = ?", (entity,)
        )
        row = await cursor.fetchone()
        if row:
            return dict(row)

        now = datetime.utcnow().isoformat()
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
        now = datetime.utcnow().isoformat()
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
