from __future__ import annotations

import json
import logging
from collections import deque
from datetime import datetime
from typing import Any, Iterable, Protocol, runtime_checkable

from nora.memory.store import MemoryStore


@runtime_checkable
class EntityIndexer(Protocol):
    """Vector-index callback contract attached to GraphMemory.

    Implementations (e.g. GraphLongTermMemory) receive structural changes only.
    Recall-only writes do not fire these callbacks.
    """

    async def index_entity(self, entity: dict) -> None: ...
    async def delete_entity_doc(self, entity_id: int) -> None: ...

logger = logging.getLogger(__name__)


# Source vocabulary -----------------------------------------------------------

_SOURCE_LITERALS = {"live", "extraction", "tool", "system"}
_SOURCE_PREFIXES = ("migration:", "document:", "platform:")


def _validate_source(source: str) -> str:
    if source in _SOURCE_LITERALS:
        return source
    if any(source.startswith(p) and len(source) > len(p) for p in _SOURCE_PREFIXES):
        return source
    raise ValueError(
        f"unknown source '{source}'. Allowed: {sorted(_SOURCE_LITERALS)} "
        f"or one of prefixes {_SOURCE_PREFIXES}"
    )


# Normalization ---------------------------------------------------------------

def normalize_subject(value: str) -> str:
    return " ".join(value.lower().strip().split())


_RELATION_LABEL_ALIASES = {
    "works_for": "employed_by",
    "likes": "prefers",
    "is_part_of": "part_of",
    "interested": "interested_in",
}


def normalize_relation_label(label: str) -> str:
    cleaned = label.strip().lower().replace("-", "_").replace(" ", "_")
    return _RELATION_LABEL_ALIASES.get(cleaned, cleaned)


# Labels that should have only one current edge per source.
CURRENT_EXCLUSIVE_LABELS = {
    "works_at",
    "lives_in",
    "current_project",
    "primary_model",
    "employed_by",
}


# Limits ----------------------------------------------------------------------

DESCRIPTION_MAX_CHARS = 2000
DECAY_FLOOR = 0.15
DECAY_CEIL = 1.0
RECALL_HIDE_THRESHOLD = 0.25  # entities below this are hidden from broad recall


# ----------------------------------------------------------------------------

def _now() -> str:
    return datetime.utcnow().isoformat()


def _row_to_dict(row) -> dict:
    return dict(row) if row is not None else None


class GraphMemory:
    """SQLite-backed personal knowledge graph.

    Phase 1: storage and API only. No vector index, no brain tools.
    """

    def __init__(self, store: MemoryStore):
        self.store = store
        self._indexer: "EntityIndexer | None" = None
        self._index_suspended: bool = False

    def set_indexer(self, indexer: "EntityIndexer | None") -> None:
        """Attach (or detach) a vector indexer.

        When set, structural changes (`save_entity`, structural `update_entity`,
        `delete_entity`) propagate to the indexer. Recall-only writes
        (`touch_entities`, `apply_decay`, recall-only `update_entity`) do not.
        """
        self._indexer = indexer

    def suspend_indexing(self, suspended: bool = True) -> None:
        """Temporarily skip indexer callbacks (used during bulk migration)."""
        self._index_suspended = suspended

    async def _notify_index_upsert(self, entity_id: int) -> None:
        if self._indexer is None or self._index_suspended:
            return
        entity = await self.get_entity(entity_id)
        if entity is None:
            return
        try:
            await self._indexer.index_entity(entity)
        except Exception as e:
            logger.warning("indexer.index_entity failed for #%d: %s", entity_id, e)

    async def _notify_index_delete(self, entity_id: int) -> None:
        if self._indexer is None or self._index_suspended:
            return
        try:
            await self._indexer.delete_entity_doc(entity_id)
        except Exception as e:
            logger.warning("indexer.delete_entity_doc failed for #%d: %s", entity_id, e)

    async def initialize(self) -> None:
        # Schema is owned by MemoryStore.initialize(); this hook exists so that
        # later phases (Chroma index, NetworkX mirror) can extend it without
        # changing the call sites.
        return None

    # ------------------------------------------------------------------
    # Entities
    # ------------------------------------------------------------------

    async def save_entity(
        self,
        entity_type: str,
        subject: str,
        description: str = "",
        *,
        aliases: list[str] | None = None,
        tags: list[str] | None = None,
        properties: dict | None = None,
        source: str = "live",
        confidence: float = 1.0,
        importance: float = 0.5,
    ) -> dict:
        """Create or update an entity.

        On (entity_type, subject_norm) conflict: updates description, importance,
        confidence, aliases, tags, properties — merging additive collections
        rather than overwriting. Returns the resulting entity dict.
        """
        if not entity_type or not subject:
            raise ValueError("entity_type and subject are required")

        _validate_source(source)
        description = description or ""
        if len(description) > DESCRIPTION_MAX_CHARS:
            raise ValueError(
                f"description exceeds {DESCRIPTION_MAX_CHARS} chars; "
                "summarize before saving"
            )

        subject_norm = normalize_subject(subject)
        tags_list = list(tags or [])
        properties_dict = dict(properties or {})
        aliases_list = [a for a in (aliases or []) if a and a.strip()]
        now = _now()

        existing = await self._fetch_entity_by_norm(entity_type, subject_norm)

        if existing is None:
            cursor = await self.store.db.execute(
                """INSERT INTO entities
                   (entity_type, subject, subject_norm, description, tags,
                    properties, source, confidence, importance,
                    created_at, updated_at, last_accessed)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    entity_type, subject, subject_norm, description,
                    json.dumps(tags_list), json.dumps(properties_dict),
                    source, confidence, importance, now, now, now,
                ),
            )
            entity_id = cursor.lastrowid
            for alias in aliases_list:
                await self._add_alias_row(entity_id, alias, commit=False)
            await self._audit(
                "save_entity.create", entity_id=entity_id, subject=subject,
                detail=json.dumps({"entity_type": entity_type, "source": source}),
                source=source, commit=False,
            )
            await self.store.db.commit()
            logger.debug("Created entity #%d [%s] %s", entity_id, entity_type, subject)
            await self._notify_index_upsert(entity_id)
            return await self.get_entity(entity_id)

        # Update path: merge fields without trashing existing structure.
        entity_id = existing["id"]
        merged_tags = _merge_unique(_decode_json_list(existing["tags"]), tags_list)
        merged_props = {**_decode_json_dict(existing["properties"]), **properties_dict}
        new_description = description if description else existing["description"]

        if len(new_description) > DESCRIPTION_MAX_CHARS:
            raise ValueError(
                f"description exceeds {DESCRIPTION_MAX_CHARS} chars after merge"
            )

        # importance/confidence move toward the higher value (memories reinforce).
        new_importance = max(existing["importance"], importance)
        new_confidence = max(existing["confidence"], confidence)

        await self.store.db.execute(
            """UPDATE entities
               SET subject = ?, description = ?, tags = ?, properties = ?,
                   confidence = ?, importance = ?, source = ?, updated_at = ?
               WHERE id = ?""",
            (
                subject, new_description, json.dumps(merged_tags),
                json.dumps(merged_props), new_confidence, new_importance,
                source, now, entity_id,
            ),
        )
        for alias in aliases_list:
            await self._add_alias_row(entity_id, alias, commit=False, on_existing="skip")
        await self._audit(
            "save_entity.update", entity_id=entity_id, subject=subject,
            detail=json.dumps({"merged_tags": merged_tags}),
            source=source, commit=False,
        )
        await self.store.db.commit()
        logger.debug("Merged entity #%d [%s] %s", entity_id, entity_type, subject)
        await self._notify_index_upsert(entity_id)
        return await self.get_entity(entity_id)

    async def get_entity(self, entity_id: int) -> dict | None:
        cursor = await self.store.db.execute(
            "SELECT * FROM entities WHERE id = ?", (entity_id,)
        )
        row = await cursor.fetchone()
        if row is None:
            return None
        return await self._hydrate_entity(row)

    async def find_entity(
        self, subject: str, entity_type: str | None = None
    ) -> dict | None:
        """Resolve subject (or alias) to an entity. Returns None if not found."""
        norm = normalize_subject(subject)
        if entity_type:
            cursor = await self.store.db.execute(
                "SELECT * FROM entities WHERE entity_type = ? AND subject_norm = ?",
                (entity_type, norm),
            )
        else:
            cursor = await self.store.db.execute(
                "SELECT * FROM entities WHERE subject_norm = ? LIMIT 1",
                (norm,),
            )
        row = await cursor.fetchone()
        if row is not None:
            return await self._hydrate_entity(row)

        # Fall back to aliases.
        cursor = await self.store.db.execute(
            """SELECT e.* FROM entities e
               JOIN entity_aliases a ON a.entity_id = e.id
               WHERE a.alias_norm = ?
               {type_filter}
               LIMIT 1""".format(
                type_filter="AND e.entity_type = ?" if entity_type else ""
            ),
            (norm, entity_type) if entity_type else (norm,),
        )
        row = await cursor.fetchone()
        if row is None:
            return None
        return await self._hydrate_entity(row)

    async def update_entity(
        self,
        entity_id: int,
        *,
        structural: dict | None = None,
        recall: dict | None = None,
    ) -> dict | None:
        """Update an entity, distinguishing structural vs recall changes.

        - structural fields (subject, description, tags, properties, importance,
          confidence, aliases) cause re-embedding in later phases.
        - recall fields (access_count, last_accessed, decay_score) do not.

        Pass at most one of `structural` or `recall` per call to keep the
        re-embedding policy unambiguous for the Chroma layer.
        """
        if structural is None and recall is None:
            return await self.get_entity(entity_id)
        if structural is not None and recall is not None:
            raise ValueError(
                "update_entity: pass either structural OR recall, not both"
            )

        existing = await self.get_entity(entity_id)
        if existing is None:
            return None

        now = _now()
        if structural is not None:
            sets: list[str] = ["updated_at = ?"]
            params: list[Any] = [now]

            if "subject" in structural:
                new_subject = structural["subject"]
                sets.append("subject = ?")
                sets.append("subject_norm = ?")
                params.append(new_subject)
                params.append(normalize_subject(new_subject))

            if "description" in structural:
                desc = structural["description"] or ""
                if len(desc) > DESCRIPTION_MAX_CHARS:
                    raise ValueError(
                        f"description exceeds {DESCRIPTION_MAX_CHARS} chars"
                    )
                sets.append("description = ?")
                params.append(desc)

            if "tags" in structural:
                sets.append("tags = ?")
                params.append(json.dumps(list(structural["tags"])))

            if "properties" in structural:
                sets.append("properties = ?")
                params.append(json.dumps(dict(structural["properties"])))

            if "importance" in structural:
                sets.append("importance = ?")
                params.append(float(structural["importance"]))

            if "confidence" in structural:
                sets.append("confidence = ?")
                params.append(float(structural["confidence"]))

            params.append(entity_id)
            await self.store.db.execute(
                f"UPDATE entities SET {', '.join(sets)} WHERE id = ?",
                params,
            )

            if "aliases" in structural:
                # Replace alias set wholesale when explicitly passed.
                await self.store.db.execute(
                    "DELETE FROM entity_aliases WHERE entity_id = ?", (entity_id,)
                )
                for alias in structural["aliases"]:
                    await self._add_alias_row(entity_id, alias, commit=False)

            await self._audit(
                "update_entity.structural", entity_id=entity_id,
                subject=existing["subject"],
                detail=json.dumps({"fields": sorted(structural.keys())}),
                commit=False,
            )

        if recall is not None:
            sets = []
            params = []
            if "access_count" in recall:
                sets.append("access_count = ?")
                params.append(int(recall["access_count"]))
            if "last_accessed" in recall:
                sets.append("last_accessed = ?")
                params.append(recall["last_accessed"])
            else:
                sets.append("last_accessed = ?")
                params.append(now)
            if "decay_score" in recall:
                score = max(DECAY_FLOOR, min(DECAY_CEIL, float(recall["decay_score"])))
                sets.append("decay_score = ?")
                params.append(score)
            params.append(entity_id)
            await self.store.db.execute(
                f"UPDATE entities SET {', '.join(sets)} WHERE id = ?",
                params,
            )

        await self.store.db.commit()
        if structural is not None:
            await self._notify_index_upsert(entity_id)
        return await self.get_entity(entity_id)

    async def delete_entity(self, entity_id: int) -> bool:
        existing = await self.get_entity(entity_id)
        if existing is None:
            return False
        await self.store.db.execute(
            "DELETE FROM entities WHERE id = ?", (entity_id,)
        )
        await self._audit(
            "delete_entity", entity_id=entity_id, subject=existing["subject"],
            commit=False,
        )
        await self.store.db.commit()
        logger.debug("Deleted entity #%d %s", entity_id, existing["subject"])
        await self._notify_index_delete(entity_id)
        return True

    async def touch_entities(self, entity_ids: Iterable[int]) -> None:
        """Reinforce recall: bump access_count, refresh last_accessed, nudge decay up."""
        ids = [int(i) for i in entity_ids]
        if not ids:
            return
        now = _now()
        placeholders = ",".join("?" * len(ids))
        await self.store.db.execute(
            f"""UPDATE entities
                SET access_count = access_count + 1,
                    last_accessed = ?,
                    decay_score = MIN({DECAY_CEIL}, decay_score + 0.1)
                WHERE id IN ({placeholders})""",
            [now, *ids],
        )
        await self.store.db.commit()

    # ------------------------------------------------------------------
    # Aliases
    # ------------------------------------------------------------------

    async def add_alias(self, entity_id: int, alias: str) -> bool:
        ok = await self._add_alias_row(entity_id, alias, commit=False, on_existing="raise")
        if ok:
            await self._audit(
                "add_alias", entity_id=entity_id, detail=alias, commit=False
            )
        await self.store.db.commit()
        return ok

    async def remove_alias(self, entity_id: int, alias: str) -> bool:
        norm = normalize_subject(alias)
        cursor = await self.store.db.execute(
            "DELETE FROM entity_aliases WHERE entity_id = ? AND alias_norm = ?",
            (entity_id, norm),
        )
        await self.store.db.commit()
        return cursor.rowcount > 0

    async def _add_alias_row(
        self,
        entity_id: int,
        alias: str,
        *,
        commit: bool = True,
        on_existing: str = "raise",
    ) -> bool:
        """Insert an alias row. Returns True on insert, False on idempotent skip.

        - Canonical-subject collision (alias matches another entity's subject_norm):
          always raises ValueError.
        - Alias already on this entity: returns False (idempotent).
        - Alias on a different entity: raises if on_existing='raise', returns False
          if on_existing='skip'.
        """
        if on_existing not in ("raise", "skip"):
            raise ValueError("on_existing must be 'raise' or 'skip'")

        alias = alias.strip()
        if not alias:
            return False
        norm = normalize_subject(alias)

        # 1. Canonical collision — always fatal.
        cursor = await self.store.db.execute(
            "SELECT id FROM entities WHERE subject_norm = ? AND id != ? LIMIT 1",
            (norm, entity_id),
        )
        clash = await cursor.fetchone()
        if clash is not None:
            raise ValueError(
                f"alias '{alias}' collides with existing entity #{clash['id']}"
            )

        # 2. Alias table duplicate.
        cursor = await self.store.db.execute(
            "SELECT entity_id FROM entity_aliases WHERE alias_norm = ? LIMIT 1",
            (norm,),
        )
        dup = await cursor.fetchone()
        if dup is not None:
            if dup["entity_id"] == entity_id:
                return False
            if on_existing == "skip":
                return False
            raise ValueError(
                f"alias '{alias}' is already used by entity #{dup['entity_id']}"
            )

        await self.store.db.execute(
            """INSERT INTO entity_aliases (entity_id, alias, alias_norm, created_at)
               VALUES (?, ?, ?, ?)""",
            (entity_id, alias, norm, _now()),
        )
        if commit:
            await self.store.db.commit()
        return True

    # ------------------------------------------------------------------
    # Relations
    # ------------------------------------------------------------------

    async def add_relation(
        self,
        source_id: int,
        target_id: int,
        relation_type: str,
        *,
        confidence: float = 0.8,
        properties: dict | None = None,
        source: str = "live",
        valid_from: str | None = None,
    ) -> dict:
        if source_id == target_id:
            raise ValueError("self-relations are not supported")
        _validate_source(source)
        label = normalize_relation_label(relation_type)
        if not label:
            raise ValueError("relation_type cannot be empty")

        # Both endpoints must exist (FK enforces this, but produce a clearer error).
        for eid in (source_id, target_id):
            if await self.get_entity(eid) is None:
                raise ValueError(f"entity #{eid} does not exist")

        now = _now()
        properties_dict = dict(properties or {})

        if label in CURRENT_EXCLUSIVE_LABELS:
            # Mark prior current edges of same label from source as superseded.
            cursor = await self.store.db.execute(
                """SELECT id, target_id FROM relations
                   WHERE source_id = ? AND relation_label = ? AND is_current = 1
                     AND target_id != ?""",
                (source_id, label, target_id),
            )
            prior = await cursor.fetchall()
            for r in prior:
                await self.store.db.execute(
                    """UPDATE relations
                       SET is_current = 0, valid_to = ?, updated_at = ?
                       WHERE id = ?""",
                    (now, now, r["id"]),
                )
                await self._audit(
                    "relation.superseded", relation_id=r["id"],
                    detail=json.dumps({
                        "label": label,
                        "source_id": source_id,
                        "old_target": r["target_id"],
                        "new_target": target_id,
                    }),
                    commit=False,
                )

        # Upsert (source_id, target_id, label).
        cursor = await self.store.db.execute(
            "SELECT * FROM relations WHERE source_id = ? AND target_id = ? AND relation_label = ?",
            (source_id, target_id, label),
        )
        existing = await cursor.fetchone()

        if existing is None:
            cursor = await self.store.db.execute(
                """INSERT INTO relations
                   (source_id, target_id, relation_label, confidence, valid_from,
                    is_current, properties, source, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?, ?)""",
                (
                    source_id, target_id, label, confidence, valid_from,
                    json.dumps(properties_dict), source, now, now,
                ),
            )
            relation_id = cursor.lastrowid
            await self._audit(
                "relation.create", relation_id=relation_id,
                detail=json.dumps({
                    "source_id": source_id, "target_id": target_id, "label": label,
                }),
                source=source, commit=False,
            )
        else:
            relation_id = existing["id"]
            merged_props = {**_decode_json_dict(existing["properties"]), **properties_dict}
            new_conf = max(existing["confidence"], confidence)
            await self.store.db.execute(
                """UPDATE relations
                   SET confidence = ?, properties = ?, source = ?, is_current = 1,
                       valid_to = NULL, updated_at = ?
                   WHERE id = ?""",
                (new_conf, json.dumps(merged_props), source, now, relation_id),
            )
            await self._audit(
                "relation.update", relation_id=relation_id,
                detail=json.dumps({"label": label}),
                source=source, commit=False,
            )

        await self.store.db.commit()
        return await self.get_relation(relation_id)

    async def get_relation(self, relation_id: int) -> dict | None:
        cursor = await self.store.db.execute(
            "SELECT * FROM relations WHERE id = ?", (relation_id,)
        )
        row = await cursor.fetchone()
        if row is None:
            return None
        return _decode_relation(row)

    async def get_relations(
        self, entity_id: int, *, current_only: bool = True
    ) -> list[dict]:
        """All relations touching this entity (in either direction)."""
        where_current = "AND is_current = 1" if current_only else ""
        cursor = await self.store.db.execute(
            f"""SELECT * FROM relations
                WHERE (source_id = ? OR target_id = ?) {where_current}
                ORDER BY id""",
            (entity_id, entity_id),
        )
        rows = await cursor.fetchall()
        out: list[dict] = []
        for row in rows:
            rel = _decode_relation(row)
            rel["direction"] = "outgoing" if rel["source_id"] == entity_id else "incoming"
            out.append(rel)
        return out

    async def delete_relation(self, relation_id: int) -> bool:
        existing = await self.get_relation(relation_id)
        if existing is None:
            return False
        await self.store.db.execute(
            "DELETE FROM relations WHERE id = ?", (relation_id,)
        )
        await self._audit(
            "relation.delete", relation_id=relation_id,
            detail=json.dumps({
                "source_id": existing["source_id"],
                "target_id": existing["target_id"],
                "label": existing["relation_label"],
            }),
            commit=False,
        )
        await self.store.db.commit()
        return True

    # ------------------------------------------------------------------
    # Traversal
    # ------------------------------------------------------------------

    async def get_neighbors(
        self,
        entity_id: int,
        *,
        hops: int = 1,
        limit: int = 25,
        current_only: bool = True,
    ) -> list[dict]:
        """BFS neighborhood. Returns relation dicts annotated with direction,
        hop distance, and the neighbor entity dict.

        Self is never returned. Each (relation_id) appears at most once.
        Entities visited at a shallower hop are not revisited at a deeper hop.
        """
        if hops <= 0:
            return []

        visited_entities: set[int] = {entity_id}
        seen_relations: set[int] = set()
        out: list[dict] = []
        frontier: deque[tuple[int, int]] = deque([(entity_id, 0)])

        while frontier and len(out) < limit:
            current_id, depth = frontier.popleft()
            if depth >= hops:
                continue

            relations = await self.get_relations(current_id, current_only=current_only)
            for rel in relations:
                if rel["id"] in seen_relations:
                    continue
                seen_relations.add(rel["id"])

                neighbor_id = (
                    rel["target_id"] if rel["direction"] == "outgoing"
                    else rel["source_id"]
                )
                neighbor = await self.get_entity(neighbor_id)
                if neighbor is None:
                    continue

                rel_out = dict(rel)
                rel_out["hop"] = depth + 1
                rel_out["neighbor"] = neighbor
                rel_out["neighbor_id"] = neighbor_id
                out.append(rel_out)

                if len(out) >= limit:
                    break

                if neighbor_id not in visited_entities:
                    visited_entities.add(neighbor_id)
                    frontier.append((neighbor_id, depth + 1))

        return out

    # ------------------------------------------------------------------
    # Decay
    # ------------------------------------------------------------------

    async def apply_decay(self, decay_rate: float = 0.005) -> None:
        await self.store.db.execute(
            f"""UPDATE entities
                SET decay_score = MAX({DECAY_FLOOR}, decay_score - ?)
                WHERE decay_score > {DECAY_FLOOR}""",
            (decay_rate,),
        )
        await self.store.db.commit()

    # ------------------------------------------------------------------
    # Audit
    # ------------------------------------------------------------------

    async def _audit(
        self,
        action: str,
        *,
        entity_id: int | None = None,
        relation_id: int | None = None,
        subject: str = "",
        detail: str = "",
        source: str = "system",
        commit: bool = True,
    ) -> None:
        await self.store.db.execute(
            """INSERT INTO memory_audit_log
               (action, entity_id, relation_id, subject, detail, source, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (action, entity_id, relation_id, subject, detail, source, _now()),
        )
        if commit:
            await self.store.db.commit()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    async def _fetch_entity_by_norm(
        self, entity_type: str, subject_norm: str
    ) -> dict | None:
        cursor = await self.store.db.execute(
            "SELECT * FROM entities WHERE entity_type = ? AND subject_norm = ?",
            (entity_type, subject_norm),
        )
        row = await cursor.fetchone()
        return _row_to_dict(row)

    async def _hydrate_entity(self, row) -> dict:
        ent = dict(row)
        ent["tags"] = _decode_json_list(ent.get("tags"))
        ent["properties"] = _decode_json_dict(ent.get("properties"))

        cursor = await self.store.db.execute(
            "SELECT alias FROM entity_aliases WHERE entity_id = ? ORDER BY id",
            (ent["id"],),
        )
        alias_rows = await cursor.fetchall()
        ent["aliases"] = [r["alias"] for r in alias_rows]
        return ent


# ----------------------------------------------------------------------------
# JSON helpers (module-level so they can be reused by tests)
# ----------------------------------------------------------------------------

def _decode_json_list(value) -> list:
    if not value:
        return []
    if isinstance(value, list):
        return value
    try:
        decoded = json.loads(value)
    except (TypeError, ValueError):
        return []
    return decoded if isinstance(decoded, list) else []


def _decode_json_dict(value) -> dict:
    if not value:
        return {}
    if isinstance(value, dict):
        return value
    try:
        decoded = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return decoded if isinstance(decoded, dict) else {}


def _decode_relation(row) -> dict:
    rel = dict(row)
    rel["properties"] = _decode_json_dict(rel.get("properties"))
    rel["is_current"] = bool(rel["is_current"])
    return rel


def _merge_unique(existing: list, incoming: list) -> list:
    out = list(existing)
    seen = {x for x in existing}
    for x in incoming:
        if x not in seen:
            out.append(x)
            seen.add(x)
    return out
