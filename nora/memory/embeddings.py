from __future__ import annotations

import hashlib
import logging

from nora.llm.ollama_client import OllamaClient

logger = logging.getLogger(__name__)

_MAX_CACHE = 200


class EmbeddingService:
    """Generates embeddings via Ollama's nomic-embed-text, with caching."""

    def __init__(self, client: OllamaClient, model: str = "nomic-embed-text"):
        self.client = client
        self.model = model
        self._cache: dict[str, list[float]] = {}

    async def embed(self, text: str) -> list[float]:
        key = hashlib.md5(text.encode()).hexdigest()
        if key in self._cache:
            return self._cache[key]

        result = await self.client.embed(self.model, text)

        # Evict oldest entry if cache is full
        if len(self._cache) >= _MAX_CACHE:
            oldest = next(iter(self._cache))
            del self._cache[oldest]
        self._cache[key] = result
        return result

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        return await self.client.embed_batch(self.model, texts)
