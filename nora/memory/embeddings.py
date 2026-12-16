from __future__ import annotations

import hashlib
import logging
import math
from array import array

from nora.llm.client import LLMClient

logger = logging.getLogger(__name__)

_MAX_CACHE = 200


def normalize(vec: list[float]) -> array:
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return array("f", (x / norm for x in vec))


def dot(a: array, b: array) -> float:
    return sum(x * y for x, y in zip(a, b))


class EmbeddingService:
    """Optional embeddings from an OpenAI-compatible /v1/embeddings server.

    Defaults suit nomic-embed-text, which expects task prefixes on its input.
    Vectors come back L2-normalized, so cosine similarity is a dot product.
    """

    def __init__(
        self,
        client: LLMClient,
        model_tag: str = "nomic-embed-text-v1.5",
        query_prefix: str = "search_query: ",
        document_prefix: str = "search_document: ",
    ):
        self.client = client
        self.model_tag = model_tag
        self.query_prefix = query_prefix
        self.document_prefix = document_prefix
        self._cache: dict[str, array] = {}

    @property
    def available(self) -> bool:
        return self.client.has_embeddings

    async def embed_query(self, text: str) -> array:
        key = hashlib.md5(text.encode()).hexdigest()
        if key in self._cache:
            return self._cache[key]
        [vec] = await self.client.embed([self.query_prefix + text])
        result = normalize(vec)
        if len(self._cache) >= _MAX_CACHE:
            del self._cache[next(iter(self._cache))]
        self._cache[key] = result
        return result

    async def embed_documents(self, texts: list[str]) -> list[array]:
        if not texts:
            return []
        vecs = await self.client.embed([self.document_prefix + t for t in texts])
        return [normalize(v) for v in vecs]
