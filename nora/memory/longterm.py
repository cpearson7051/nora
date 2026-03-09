from __future__ import annotations

import logging
import chromadb
from pathlib import Path

from nora.memory.store import MemoryStore
from nora.memory.embeddings import EmbeddingService

logger = logging.getLogger(__name__)


class LongTermMemory:
    """Long-term memory with embedding-based semantic search."""

    def __init__(
        self,
        store: MemoryStore,
        embeddings: EmbeddingService,
        chroma_path: str | Path = "data/chroma",
        top_k: int = 5,
    ):
        self.store = store
        self.embeddings = embeddings
        self.top_k = top_k

        self._chroma_client = chromadb.PersistentClient(path=str(chroma_path))
        self._collection = self._chroma_client.get_or_create_collection(
            name="longterm_memories",
            metadata={"hnsw:space": "cosine"},
        )

    async def add(self, content: str, memory_type: str, importance: float = 0.5) -> int:
        memory_id = await self.store.add_longterm_memory(content, memory_type, importance)

        embedding = await self.embeddings.embed(content)
        self._collection.add(
            ids=[str(memory_id)],
            embeddings=[embedding],
            metadatas=[{"memory_type": memory_type, "importance": importance}],
            documents=[content],
        )

        logger.debug("Stored long-term memory #%d: %s", memory_id, content[:80])
        return memory_id

    async def search(self, query: str, top_k: int | None = None, memory_type: str | None = None) -> list[dict]:
        k = top_k or self.top_k

        query_embedding = await self.embeddings.embed(query)

        where = {"memory_type": memory_type} if memory_type else None
        results = self._collection.query(
            query_embeddings=[query_embedding],
            n_results=k,
            where=where,
        )

        memories = []
        if results["ids"] and results["ids"][0]:
            for i, doc_id in enumerate(results["ids"][0]):
                # Touch the memory in SQLite to reinforce it
                try:
                    await self.store.touch_memory(int(doc_id))
                except Exception:
                    pass

                memories.append({
                    "id": doc_id,
                    "content": results["documents"][0][i],
                    "distance": results["distances"][0][i] if results.get("distances") else None,
                    "metadata": results["metadatas"][0][i] if results.get("metadatas") else {},
                })

        return memories

    async def to_context_string(self, query: str, top_k: int | None = None) -> str:
        """Search and format relevant memories for prompt injection."""
        memories = await self.search(query, top_k)
        if not memories:
            return ""

        lines = []
        for m in memories:
            mtype = m["metadata"].get("memory_type", "unknown")
            distance = m.get("distance")
            relevance = f" (relevance: {1.0 - distance:.0%})" if distance is not None else ""
            lines.append(f"- [{mtype}] {m['content']}{relevance}")
        return "\n".join(lines)
