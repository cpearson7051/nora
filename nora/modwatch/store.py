"""What was flagged and what moderators did about it: data/modwatch.db (SQLite, a few small writes)."""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS flags (
    id INTEGER PRIMARY KEY,
    ts REAL NOT NULL,
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    user_name TEXT,
    kind TEXT NOT NULL,
    severity INTEGER NOT NULL,
    reason TEXT,
    channel_id INTEGER,
    message_id INTEGER,
    content TEXT
);
CREATE INDEX IF NOT EXISTS flags_user ON flags (guild_id, user_id, ts);
CREATE TABLE IF NOT EXISTS actions (
    id INTEGER PRIMARY KEY,
    ts REAL NOT NULL,
    guild_id INTEGER NOT NULL,
    user_id INTEGER,
    action TEXT NOT NULL,
    by_id INTEGER,
    by_name TEXT,
    ok INTEGER NOT NULL,
    detail TEXT
);
"""


class ModStore:
    def __init__(self, path: str | Path = ":memory:"):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.executescript(SCHEMA)

    def add_flag(self, guild_id: int, user_id: int, user_name: str, kind: str, severity: int, reason: str,
                 channel_id: int = 0, message_id: int = 0, content: str = "", ts: float | None = None) -> None:
        self.db.execute(
            "INSERT INTO flags (ts, guild_id, user_id, user_name, kind, severity, reason, channel_id, message_id, content)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (ts or time.time(), guild_id, user_id, user_name, kind, severity, reason,
             channel_id, message_id, content[:500]),
        )
        self.db.commit()

    def count_flags(self, guild_id: int, user_id: int, days: float = 30, min_severity: int = 2,
                    now: float | None = None) -> int:
        """Incidents, not flags: two flags on one message count once."""
        since = (now or time.time()) - days * 86400
        row = self.db.execute(
            "SELECT COUNT(DISTINCT CASE WHEN message_id > 0 THEN 'm' || message_id ELSE 'f' || id END)"
            " FROM flags WHERE guild_id = ? AND user_id = ? AND severity >= ? AND ts >= ?",
            (guild_id, user_id, min_severity, since),
        ).fetchone()
        return row[0]

    def add_action(self, guild_id: int, user_id: int, action: str, by_id: int, by_name: str,
                   ok: bool, detail: str = "") -> None:
        self.db.execute(
            "INSERT INTO actions (ts, guild_id, user_id, action, by_id, by_name, ok, detail) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (time.time(), guild_id, user_id, action, by_id, by_name, int(ok), detail),
        )
        self.db.commit()

    def close(self) -> None:
        self.db.close()
