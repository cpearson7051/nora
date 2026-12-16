from __future__ import annotations

import hashlib
import math
from array import array

import pytest

from nora.llm.client import ChatResponse, LLMResponse
from nora.memory.store import MemoryStore


@pytest.fixture
async def store(tmp_path):
    s = MemoryStore(tmp_path / "memory.db")
    await s.initialize()
    yield s
    await s.close()


class ScriptedChat:
    """Stands in for LLMClient: replays canned ChatResponses and records requests."""

    def __init__(self, responses: list[ChatResponse] | None = None, generate_text: str | list[str] = ""):
        self.responses = list(responses or [])
        self.generate_text = generate_text
        self.requests: list[list[dict]] = []
        self.generate_calls: list[str] = []
        self.last_stream_result: ChatResponse | None = None
        self.has_embeddings = False

    async def chat_stream(self, messages, tools=None, **kwargs):
        self.requests.append([dict(m) for m in messages])
        resp = self.responses.pop(0)
        self.last_stream_result = resp
        if resp.text:
            yield resp.text

    async def generate(self, prompt, system="", **kwargs):
        self.generate_calls.append(prompt)
        if isinstance(self.generate_text, list):
            return LLMResponse(text=self.generate_text.pop(0))
        return LLMResponse(text=self.generate_text)


class BagOfWordsEmbeddings:
    """Deterministic fake embeddings: hashed word counts, L2-normalized."""

    available = True
    model_tag = "fake-bow"

    def __init__(self):
        self.calls = 0

    def _vec(self, text: str) -> array:
        v = [0.0] * 64
        for w in text.lower().split():
            w = w.strip(".,!?'\"")
            if len(w) > 2:
                v[int(hashlib.md5(w.encode()).hexdigest(), 16) % 64] += 1.0
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return array("f", (x / n for x in v))

    async def embed_query(self, text: str) -> array:
        self.calls += 1
        return self._vec(text)

    async def embed_documents(self, texts: list[str]) -> list[array]:
        self.calls += 1
        return [self._vec(t) for t in texts]


@pytest.fixture
def scripted_chat():
    return ScriptedChat
