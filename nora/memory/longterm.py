from __future__ import annotations

import logging
import re
from array import array

from nora.memory.store import MemoryStore
from nora.memory.embeddings import EmbeddingService, dot

logger = logging.getLogger(__name__)

# Words that carry no topic on their own; dropped from keyword queries.
STOPWORDS = frozenset("""
a about above after again all also am an and any are aren't as at be because been before being
below between both but by can can't could did didn't do does doesn't doing don't down during each
few for from further get gets getting got had hadn't has hasn't have haven't having he he'd he'll
he's her here here's hers herself him himself his how how's i i'd i'll i'm i've if in into is isn't
it it's its itself just let let's like me more most much my myself no nor not now of off on once
only or other ought our ours ourselves out over own really same she she'd she'll she's should so
some such than that that's the their theirs them themselves then there there's these they they'd
they'll they're they've this those through to too under until up very was wasn't we we'd we'll
we're we've were weren't what what's when when's where where's which while who who's whom why
why's will with won't would wouldn't you you'd you'll you're you've your yours yourself
yourselves yeah yes yep nope okay ok lol haha hey hi hello thanks thank please sure maybe still
think know going gonna want wanna thing things stuff kind sort pretty bit lot actually anyway
probably right well good bad nora
""".split())

_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9_'-]*")


def keywords(text: str, limit: int = 16) -> list[str]:
    """Distinct topic words from text, in order of appearance."""
    seen: list[str] = []
    for tok in _TOKEN_RE.findall(text.lower()):
        tok = tok.strip("'-_")
        if len(tok) < 3 or tok in STOPWORDS or tok in seen:
            continue
        seen.append(tok)
        if len(seen) >= limit:
            break
    return seen


def fts_query(words: list[str]) -> str:
    """FTS5 OR-query; each word is quoted so punctuation can't break the syntax."""
    return " OR ".join(f'"{w}"' for w in words)


def _overlap(query_words: list[str], content: str) -> int:
    """How many query words appear in content (prefix match approximates stemming)."""
    content_words = set(keywords(content, limit=200))
    stems = {w[:5] for w in content_words}
    return sum(1 for w in query_words if w in content_words or w[:5] in stems)


class LongTermMemory:
    """Long-term memories in SQLite, searched by meaning when an embeddings
    server is configured and by keywords (FTS5) otherwise."""

    def __init__(
        self,
        store: MemoryStore,
        embeddings: EmbeddingService | None = None,
        top_k: int = 6,
        min_similarity: float = 0.55,
    ):
        self.store = store
        self.embeddings = embeddings if embeddings and embeddings.available else None
        self.top_k = top_k
        self.min_similarity = min_similarity
        self._vectors: dict[int, array] | None = None   # lazy cache of stored vectors

    @property
    def mode(self) -> str:
        return "embeddings" if self.embeddings else "keywords"

    async def add(self, content: str, memory_type: str, importance: float = 0.5) -> int:
        memory_id = await self.store.add_longterm_memory(content, memory_type, importance)
        if self.embeddings:
            try:
                [vec] = await self.embeddings.embed_documents([content])
                await self._save_vector(memory_id, vec)
            except Exception as e:  # backfill_vectors retries later
                logger.warning("Embedding memory #%d failed: %s", memory_id, e)
        logger.debug("Stored long-term memory #%d: %s", memory_id, content[:80])
        return memory_id

    async def _save_vector(self, memory_id: int, vec: array):
        await self.store.set_vector(memory_id, self.embeddings.model_tag, vec.tobytes())
        if self._vectors is not None:
            self._vectors[memory_id] = vec

    async def _load_vectors(self) -> dict[int, array]:
        if self._vectors is None:
            self._vectors = {}
            for memory_id, blob in await self.store.get_vectors(self.embeddings.model_tag):
                vec = array("f")
                vec.frombytes(blob)
                self._vectors[memory_id] = vec
        return self._vectors

    async def search(self, query: str, top_k: int | None = None, touch: bool = True) -> list[dict]:
        """Relevant memories, best first. Each has id, content, memory_type, score.
        touch=False looks without counting it as a use (no access count, no decay reset)."""
        k = top_k or self.top_k
        results: list[dict] = []
        if self.embeddings:
            try:
                results = await self._search_vectors(query, k)
            except Exception as e:
                logger.warning("Embedding search failed, using keywords: %s", e)
                results = await self._search_keywords(query, k)
        else:
            results = await self._search_keywords(query, k)

        if touch:
            for m in results:
                await self.store.touch_memory(m["id"])
        return results

    async def _search_vectors(self, query: str, k: int) -> list[dict]:
        vectors = await self._load_vectors()
        if not vectors:
            return []
        q = await self.embeddings.embed_query(query)
        scored = sorted(
            ((dot(q, v), mid) for mid, v in vectors.items() if len(v) == len(q)),
            reverse=True,
        )
        hits = [(s, mid) for s, mid in scored[:k] if s >= self.min_similarity]
        rows = await self.store.get_longterm_by_ids([mid for _, mid in hits])
        return [
            {"id": mid, "content": rows[mid]["content"], "memory_type": rows[mid]["memory_type"], "score": s}
            for s, mid in hits if mid in rows
        ]

    async def _search_keywords(self, query: str, k: int) -> list[dict]:
        words = keywords(query)
        if not words:
            return []
        # A short query needs one shared topic word; a longer one needs two,
        # so a single common word ("server", "work") can't drag in a memory.
        required = 1 if len(words) <= 5 else 2
        rows = await self.store.search_longterm_fts(fts_query(words), limit=k * 3)
        hits = []
        for row in rows:
            overlap = _overlap(words, row["content"])
            if overlap >= required:
                hits.append({
                    "id": row["id"], "content": row["content"],
                    "memory_type": row["memory_type"], "score": float(overlap),
                })
            if len(hits) >= k:
                break
        return hits

    async def is_duplicate(self, content: str) -> bool:
        """Whether an equivalent memory is already stored."""
        if self.embeddings:
            try:
                vectors = await self._load_vectors()
                [vec] = await self.embeddings.embed_documents([content])
                return any(dot(vec, v) >= 0.92 for v in vectors.values() if len(v) == len(vec))
            except Exception as e:
                logger.warning("Embedding duplicate check failed, using keywords: %s", e)
        words = set(keywords(content, limit=200))
        if not words:
            return False
        for row in await self.store.search_longterm_fts(fts_query(sorted(words)[:16]), limit=5):
            other = set(keywords(row["content"], limit=200))
            if other and len(words & other) / len(words | other) >= 0.6:
                return True
        return False

    async def backfill_vectors(self, batch: int = 16) -> int:
        """Embed memories stored while the embeddings server was off. Returns how many."""
        if not self.embeddings:
            return 0
        rows = await self.store.memories_without_vector(self.embeddings.model_tag, limit=batch)
        if not rows:
            return 0
        vecs = await self.embeddings.embed_documents([r["content"] for r in rows])
        for row, vec in zip(rows, vecs):
            await self._save_vector(row["id"], vec)
        logger.info("Backfilled embeddings for %d memories", len(rows))
        return len(rows)

    async def to_context_string(self, query: str, top_k: int | None = None) -> str:
        """Relevant memories as bullet lines for the brain prompt (empty if none)."""
        memories = await self.search(query, top_k)
        return "\n".join(f"- {m['content']}" for m in memories)
