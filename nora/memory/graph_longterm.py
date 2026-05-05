from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import chromadb

from nora.memory.embeddings import EmbeddingService
from nora.memory.graph import (
    GraphMemory,
    RECALL_HIDE_THRESHOLD,
    normalize_subject,
)

logger = logging.getLogger(__name__)


# Fan-out caps from the plan.
DEFAULT_TOP_K = 8
DEFAULT_MAX_SEEDS = 8
DEFAULT_HOP1_PER_SEED = 8
DEFAULT_HOP2_PER_NODE = 4
DEFAULT_RELATION_CAP = 40

# Scoring constants.
NEIGHBOR_SCORE_FACTOR = 0.5      # neighbors rank below seeds
QUERY_MENTION_BOOST = 0.15
LOW_CONF_RELATION_THRESHOLD = 0.7
RELATED_TO_PENALTY = 0.6         # demote vague `related_to` edges


# ---------------------------------------------------------------------------
# Document composition
# ---------------------------------------------------------------------------

def compose_entity_document(entity: dict) -> str:
    """Build the indexed text for an entity.

    Structured field labels keep small embedding models grounded — the model
    sees the field names alongside the values, which improves recall for
    queries like "person named Chris" or "project called Nora".
    """
    parts: list[str] = [
        f"Type: {entity['entity_type']}",
        f"Subject: {entity['subject']}",
    ]
    description = entity.get("description") or ""
    if description:
        parts.append(f"Description: {description}")
    aliases = entity.get("aliases") or []
    if aliases:
        parts.append(f"Aliases: {', '.join(aliases)}")
    tags = entity.get("tags") or []
    if tags:
        parts.append(f"Tags: {', '.join(tags)}")
    properties = entity.get("properties") or {}
    if properties:
        parts.append(f"Properties: {json.dumps(properties, sort_keys=True)}")
    return "\n".join(parts)


def compose_entity_metadata(entity: dict) -> dict:
    return {
        "entity_type": entity["entity_type"],
        "subject": entity["subject"],
        "importance": float(entity.get("importance", 0.5)),
        "source": entity.get("source", "live"),
    }


# ---------------------------------------------------------------------------
# GraphLongTermMemory
# ---------------------------------------------------------------------------

class GraphLongTermMemory:
    """Vector-indexed recall layer over `GraphMemory`.

    Wires itself in as `GraphMemory`'s indexer on construction so save/update/
    delete propagate automatically. Recall-only operations (touch, decay) do
    not re-embed.
    """

    def __init__(
        self,
        graph: GraphMemory,
        embeddings: EmbeddingService,
        chroma_path: str | Path = "data/chroma",
        *,
        collection_name: str = "memory_entities",
        top_k: int = DEFAULT_TOP_K,
        attach: bool = True,
    ):
        self.graph = graph
        self.embeddings = embeddings
        self.top_k = top_k
        self.collection_name = collection_name

        Path(chroma_path).mkdir(parents=True, exist_ok=True)
        self._client = chromadb.PersistentClient(path=str(chroma_path))
        self._collection = self._client.get_or_create_collection(
            name=collection_name,
            metadata={"hnsw:space": "cosine"},
        )

        if attach:
            graph.set_indexer(self)

    # ------------------------------------------------------------------
    # Indexer protocol
    # ------------------------------------------------------------------

    async def index_entity(self, entity: dict) -> None:
        document = compose_entity_document(entity)
        embedding = await self.embeddings.embed(document)
        self._collection.upsert(
            ids=[str(entity["id"])],
            embeddings=[embedding],
            metadatas=[compose_entity_metadata(entity)],
            documents=[document],
        )
        logger.debug("Indexed entity #%d (%s)", entity["id"], entity["subject"])

    async def delete_entity_doc(self, entity_id: int) -> None:
        try:
            self._collection.delete(ids=[str(entity_id)])
        except Exception as e:
            logger.warning("Chroma delete failed for #%d: %s", entity_id, e)

    # ------------------------------------------------------------------
    # Bulk reindex
    # ------------------------------------------------------------------

    async def reindex_all(self, *, batch: int = 64) -> int:
        """Rebuild the Chroma collection from SQLite. Returns count indexed.

        Used for migration and recovery from a corrupted vector store.
        Re-embeds every entity, so it is expensive — call sparingly.
        """
        cursor = await self.graph.store.db.execute(
            "SELECT id FROM entities ORDER BY id"
        )
        rows = await cursor.fetchall()
        ids = [r["id"] for r in rows]
        if not ids:
            return 0

        # Wipe and reinsert. Avoids stale docs for entities that were
        # deleted from SQLite while the indexer was offline.
        try:
            self._client.delete_collection(self.collection_name)
        except Exception:
            pass
        self._collection = self._client.get_or_create_collection(
            name=self.collection_name,
            metadata={"hnsw:space": "cosine"},
        )

        indexed = 0
        for start in range(0, len(ids), batch):
            chunk = ids[start:start + batch]
            entities = []
            for eid in chunk:
                ent = await self.graph.get_entity(eid)
                if ent is not None:
                    entities.append(ent)
            if not entities:
                continue
            documents = [compose_entity_document(e) for e in entities]
            embeddings = await self.embeddings.embed_batch(documents)
            self._collection.upsert(
                ids=[str(e["id"]) for e in entities],
                embeddings=embeddings,
                metadatas=[compose_entity_metadata(e) for e in entities],
                documents=documents,
            )
            indexed += len(entities)

        logger.info("Reindexed %d entities into %s", indexed, self.collection_name)
        return indexed

    # ------------------------------------------------------------------
    # Recall
    # ------------------------------------------------------------------

    async def search(
        self,
        query: str,
        *,
        top_k: int | None = None,
        hops: int = 1,
        max_seeds: int = DEFAULT_MAX_SEEDS,
        hop1_per_seed: int = DEFAULT_HOP1_PER_SEED,
        hop2_per_node: int = DEFAULT_HOP2_PER_NODE,
        relation_cap: int = DEFAULT_RELATION_CAP,
        entity_type: str | None = None,
        touch: bool = True,
    ) -> dict:
        """Semantic seed lookup + bounded graph expansion.

        Returns: {seeds, neighbors, relations, context}.
        """
        if not query or not query.strip():
            return {"seeds": [], "neighbors": [], "relations": [], "context": ""}

        k = max(top_k or self.top_k, max_seeds)
        query_embedding = await self.embeddings.embed(query)
        where = {"entity_type": entity_type} if entity_type else None
        results = self._collection.query(
            query_embeddings=[query_embedding],
            n_results=k,
            where=where,
        )

        seeds = await self._collect_seeds(query, results, max_seeds)
        seen_entity_ids = {s["id"] for s in seeds}
        neighbors: list[dict] = []
        relations: list[dict] = []
        seen_relation_ids: set[int] = set()

        if hops >= 1:
            await self._expand_hop1(
                seeds, query, hop1_per_seed,
                neighbors, relations,
                seen_entity_ids, seen_relation_ids,
            )

        if hops >= 2 and neighbors:
            hop1_snapshot = list(neighbors)
            await self._expand_hop2(
                hop1_snapshot, query, hop2_per_node,
                neighbors, relations,
                seen_entity_ids, seen_relation_ids,
            )

        if len(relations) > relation_cap:
            relations = sorted(
                relations, key=lambda r: r.get("_rank", 0.0), reverse=True
            )[:relation_cap]

        if touch:
            touched = list(seen_entity_ids)
            if touched:
                await self.graph.touch_entities(touched)

        context = self._format_context(seeds, neighbors, relations)

        return {
            "seeds": seeds,
            "neighbors": neighbors,
            "relations": relations,
            "context": context,
        }

    async def to_context_string(
        self, query: str, *, hops: int = 1, **kwargs: Any
    ) -> str:
        result = await self.search(query, hops=hops, **kwargs)
        return result["context"]

    # ------------------------------------------------------------------
    # Internal: seed collection
    # ------------------------------------------------------------------

    async def _collect_seeds(
        self, query: str, results: dict, max_seeds: int
    ) -> list[dict]:
        seeds: list[dict] = []
        if not results.get("ids") or not results["ids"][0]:
            return seeds

        ids = results["ids"][0]
        distances = results.get("distances", [[]])[0] or [None] * len(ids)
        query_norm = normalize_subject(query)

        for raw_id, distance in zip(ids, distances):
            if len(seeds) >= max_seeds:
                break
            try:
                eid = int(raw_id)
            except (TypeError, ValueError):
                continue
            entity = await self.graph.get_entity(eid)
            if entity is None:
                # SQLite entity gone but Chroma still has it — clean up lazily.
                try:
                    self._collection.delete(ids=[str(eid)])
                except Exception:
                    pass
                continue

            mentioned = self._mentions_query(entity, query_norm)
            if entity["decay_score"] < RECALL_HIDE_THRESHOLD and not mentioned:
                continue

            similarity = 1.0 - distance if distance is not None else 0.5
            score = similarity * entity["decay_score"]
            if mentioned:
                score += QUERY_MENTION_BOOST

            entity["_score"] = score
            entity["_similarity"] = similarity
            entity["_mentioned"] = mentioned
            seeds.append(entity)

        return seeds

    # ------------------------------------------------------------------
    # Internal: hop expansion
    # ------------------------------------------------------------------

    async def _expand_hop1(
        self,
        seeds: list[dict],
        query: str,
        per_seed: int,
        neighbors: list[dict],
        relations: list[dict],
        seen_entity_ids: set[int],
        seen_relation_ids: set[int],
    ) -> None:
        query_norm = normalize_subject(query)
        for seed in seeds:
            edges = await self.graph.get_neighbors(
                seed["id"], hops=1, limit=per_seed
            )
            seed_score = seed.get("_score", 0.5)
            for edge in edges:
                rank = self._rank_edge(seed_score, edge, query_norm)
                edge_out = dict(edge)
                edge_out["_rank"] = rank
                edge_out["_seed_id"] = seed["id"]

                if edge["id"] not in seen_relation_ids:
                    seen_relation_ids.add(edge["id"])
                    relations.append(edge_out)

                neighbor = edge["neighbor"]
                if neighbor["id"] not in seen_entity_ids:
                    seen_entity_ids.add(neighbor["id"])
                    neighbor["_score"] = rank
                    neighbor["_hop"] = 1
                    neighbors.append(neighbor)

    async def _expand_hop2(
        self,
        hop1_neighbors: list[dict],
        query: str,
        per_node: int,
        neighbors: list[dict],
        relations: list[dict],
        seen_entity_ids: set[int],
        seen_relation_ids: set[int],
    ) -> None:
        query_norm = normalize_subject(query)
        for hop1 in hop1_neighbors:
            edges = await self.graph.get_neighbors(
                hop1["id"], hops=1, limit=per_node
            )
            base = hop1.get("_score", 0.3)
            for edge in edges:
                rank = self._rank_edge(base, edge, query_norm) * NEIGHBOR_SCORE_FACTOR
                edge_out = dict(edge)
                edge_out["_rank"] = rank
                edge_out["_seed_id"] = hop1["id"]

                if edge["id"] not in seen_relation_ids:
                    seen_relation_ids.add(edge["id"])
                    relations.append(edge_out)

                neighbor = edge["neighbor"]
                if neighbor["id"] not in seen_entity_ids:
                    seen_entity_ids.add(neighbor["id"])
                    neighbor["_score"] = rank
                    neighbor["_hop"] = 2
                    neighbors.append(neighbor)

    @staticmethod
    def _rank_edge(base: float, edge: dict, query_norm: str) -> float:
        neighbor = edge["neighbor"]
        rank = base * NEIGHBOR_SCORE_FACTOR
        rank *= edge.get("confidence", 0.8)
        rank *= neighbor.get("decay_score", 1.0)
        if edge.get("relation_label") == "related_to":
            rank *= RELATED_TO_PENALTY
        # Importance bumps neighbor relevance.
        rank *= 0.5 + 0.5 * neighbor.get("importance", 0.5)
        # Query-mention boost.
        if GraphLongTermMemory._mentions_query(neighbor, query_norm):
            rank += QUERY_MENTION_BOOST
        return rank

    @staticmethod
    def _mentions_query(entity: dict, query_norm: str) -> bool:
        if not query_norm:
            return False
        candidates = [entity.get("subject_norm", "")]
        for alias in entity.get("aliases") or []:
            candidates.append(normalize_subject(alias))
        return any(c and c in query_norm for c in candidates)

    # ------------------------------------------------------------------
    # Internal: prompt formatting
    # ------------------------------------------------------------------

    def _format_context(
        self,
        seeds: list[dict],
        neighbors: list[dict],
        relations: list[dict],
    ) -> str:
        if not seeds:
            return ""

        subject_by_id: dict[int, str] = {}
        for ent in seeds:
            subject_by_id[ent["id"]] = ent["subject"]
        for ent in neighbors:
            subject_by_id.setdefault(ent["id"], ent["subject"])
        # Edges may also reference entities reached only via the neighbor field.
        for r in relations:
            nb = r.get("neighbor") or {}
            if "id" in nb and "subject" in nb:
                subject_by_id.setdefault(nb["id"], nb["subject"])

        def label(entity_id: int) -> str:
            return subject_by_id.get(entity_id, f"#{entity_id}")

        lines = ["Relevant memory graph:"]
        for seed in seeds:
            description = seed.get("description") or ""
            header = f"- [{seed['entity_type']}] {seed['subject']}"
            if description:
                header += f": {description}"
            lines.append(header)

            seed_relations = [
                r for r in relations
                if r["source_id"] == seed["id"] or r["target_id"] == seed["id"]
            ]
            if seed_relations:
                lines.append("  Connections:")
                for r in seed_relations:
                    lines.append(f"  - {self._format_relation(r, label)}")
            lines.append("")

        return "\n".join(lines).rstrip()

    @staticmethod
    def _format_relation(relation: dict, label_fn) -> str:
        source = label_fn(relation["source_id"])
        target = label_fn(relation["target_id"])
        line = f"{source} --[{relation['relation_label']}]--> {target}"
        if relation.get("confidence", 1.0) < LOW_CONF_RELATION_THRESHOLD:
            line += " [uncertain]"
        return line
