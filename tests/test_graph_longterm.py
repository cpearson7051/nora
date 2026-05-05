from __future__ import annotations

import hashlib
import math
import re
from typing import List

import pytest
import pytest_asyncio

from nora.memory.graph import GraphMemory
from nora.memory.graph_longterm import (
    GraphLongTermMemory,
    compose_entity_document,
    compose_entity_metadata,
)
from nora.memory.store import MemoryStore


# ---------------------------------------------------------------------------
# Fake embedding service
# ---------------------------------------------------------------------------

class FakeEmbeddings:
    """Deterministic bag-of-words embeddings for tests.

    Each token hashes to a slot in a fixed-dimension vector. Documents that
    share more tokens land closer in cosine space — enough to drive seed
    selection without needing a real embedding model.
    """

    DIM = 512

    def __init__(self) -> None:
        self.embed_calls: list[str] = []

    def _vec(self, text: str) -> List[float]:
        tokens = [t for t in re.split(r"\W+", text.lower()) if t]
        v = [0.0] * self.DIM
        for tok in tokens:
            h = int(hashlib.md5(tok.encode()).hexdigest(), 16) % self.DIM
            v[h] += 1.0
        norm = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / norm for x in v]

    async def embed(self, text: str) -> List[float]:
        self.embed_calls.append(text)
        return self._vec(text)

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        for t in texts:
            self.embed_calls.append(t)
        return [self._vec(t) for t in texts]


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest_asyncio.fixture
async def store(tmp_path):
    s = MemoryStore(tmp_path / "memory.db")
    await s.initialize()
    try:
        yield s
    finally:
        await s.close()


@pytest_asyncio.fixture
async def graph(store):
    g = GraphMemory(store)
    await g.initialize()
    return g


@pytest_asyncio.fixture
async def embeddings():
    return FakeEmbeddings()


@pytest_asyncio.fixture
async def gltm(graph, embeddings, tmp_path):
    return GraphLongTermMemory(
        graph=graph,
        embeddings=embeddings,
        chroma_path=tmp_path / "chroma",
    )


@pytest_asyncio.fixture
async def seeded(gltm, graph):
    """A small graph: Chris works_on Nora, Nora uses Ollama."""
    chris = await graph.save_entity(
        "person", "Chris",
        "Chris is the user building Nora.",
        tags=["builder"],
    )
    nora = await graph.save_entity(
        "project", "Nora",
        "Nora is a local AI companion assistant project.",
        tags=["local-ai", "assistant"],
    )
    ollama = await graph.save_entity(
        "system", "Ollama",
        "Ollama runs local models on the user's machine.",
        tags=["local-models", "runtime"],
    )
    await graph.add_relation(chris["id"], nora["id"], "works_on")
    await graph.add_relation(nora["id"], ollama["id"], "uses")
    return {"chris": chris, "nora": nora, "ollama": ollama, "gltm": gltm, "graph": graph}


# ---------------------------------------------------------------------------
# Document composition
# ---------------------------------------------------------------------------

def test_compose_entity_document_includes_structured_fields():
    entity = {
        "entity_type": "project",
        "subject": "Nora",
        "description": "Nora is a local AI companion.",
        "aliases": ["Neural Operations and Reasoning Assistant"],
        "tags": ["local-ai", "assistant"],
        "properties": {"status": "active"},
    }
    doc = compose_entity_document(entity)
    assert "Type: project" in doc
    assert "Subject: Nora" in doc
    assert "Description: Nora is a local AI companion." in doc
    assert "Aliases: Neural Operations and Reasoning Assistant" in doc
    assert "Tags: local-ai, assistant" in doc
    assert "Properties:" in doc and "status" in doc


def test_compose_entity_document_omits_empty_fields():
    entity = {
        "entity_type": "person",
        "subject": "Chris",
        "description": "",
        "aliases": [],
        "tags": [],
        "properties": {},
    }
    doc = compose_entity_document(entity)
    assert "Description" not in doc
    assert "Aliases" not in doc
    assert "Tags" not in doc
    assert "Properties" not in doc


def test_compose_entity_metadata_uses_primitive_types():
    entity = {
        "entity_type": "project", "subject": "Nora",
        "importance": 0.7, "source": "live",
    }
    meta = compose_entity_metadata(entity)
    assert meta == {
        "entity_type": "project", "subject": "Nora",
        "importance": 0.7, "source": "live",
    }
    # Chroma rejects non-primitives; verify all values are JSON-primitive.
    for v in meta.values():
        assert isinstance(v, (str, int, float, bool))


# ---------------------------------------------------------------------------
# Indexer wiring: save / update / delete
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_save_entity_triggers_index(graph, gltm, embeddings):
    await graph.save_entity("person", "Chris", "Chris is Nora's user.")
    # The save should have produced one embed call.
    assert len(embeddings.embed_calls) == 1
    assert "Subject: Chris" in embeddings.embed_calls[0]


@pytest.mark.asyncio
async def test_structural_update_reindexes(graph, gltm, embeddings):
    chris = await graph.save_entity("person", "Chris", "old")
    embeddings.embed_calls.clear()
    await graph.update_entity(chris["id"], structural={"description": "new bio"})
    assert any("new bio" in c for c in embeddings.embed_calls), \
        "structural update should re-embed"


@pytest.mark.asyncio
async def test_recall_update_does_not_reindex(graph, gltm, embeddings):
    chris = await graph.save_entity("person", "Chris", "intact")
    embeddings.embed_calls.clear()
    await graph.update_entity(chris["id"], recall={"access_count": 5})
    assert embeddings.embed_calls == [], \
        "recall-only update must not re-embed"


@pytest.mark.asyncio
async def test_touch_does_not_reindex(graph, gltm, embeddings):
    chris = await graph.save_entity("person", "Chris", "intact")
    embeddings.embed_calls.clear()
    await graph.touch_entities([chris["id"]])
    assert embeddings.embed_calls == []


@pytest.mark.asyncio
async def test_delete_entity_removes_chroma_doc(graph, gltm):
    chris = await graph.save_entity("person", "Chris", "to be removed")
    # Confirm doc is present.
    got = gltm._collection.get(ids=[str(chris["id"])])
    assert got["ids"] == [str(chris["id"])]

    await graph.delete_entity(chris["id"])
    got = gltm._collection.get(ids=[str(chris["id"])])
    assert got["ids"] == []


@pytest.mark.asyncio
async def test_suspend_indexing_blocks_reindex(graph, gltm, embeddings):
    graph.suspend_indexing(True)
    await graph.save_entity("person", "Chris", "no embed expected")
    assert embeddings.embed_calls == []
    graph.suspend_indexing(False)


# ---------------------------------------------------------------------------
# Search: acceptance criteria
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_search_recalls_nora_for_local_assistant_query(seeded):
    """Acceptance: query 'local assistant' recalls Nora."""
    result = await seeded["gltm"].search("local assistant project", hops=0)
    seed_subjects = [s["subject"] for s in result["seeds"]]
    assert "Nora" in seed_subjects
    # Nora should outrank Ollama for this query.
    nora_idx = seed_subjects.index("Nora")
    if "Ollama" in seed_subjects:
        ollama_idx = seed_subjects.index("Ollama")
        assert nora_idx < ollama_idx


@pytest.mark.asyncio
async def test_search_nora_includes_connected_entities(seeded):
    """Acceptance: query 'Nora' includes Chris and Ollama as neighbors."""
    result = await seeded["gltm"].search("Nora", hops=1)
    seed_subjects = {s["subject"] for s in result["seeds"]}
    neighbor_subjects = {n["subject"] for n in result["neighbors"]}
    assert "Nora" in seed_subjects
    assert {"Chris", "Ollama"} <= neighbor_subjects | seed_subjects, \
        f"expected Chris and Ollama to be reachable; got seeds={seed_subjects}, neighbors={neighbor_subjects}"


@pytest.mark.asyncio
async def test_search_touches_recalled_entities(seeded, graph):
    """Acceptance: recalled entities are touched/reinforced."""
    nora_before = await graph.get_entity(seeded["nora"]["id"])
    await seeded["gltm"].search("Nora local AI", hops=1)
    nora_after = await graph.get_entity(seeded["nora"]["id"])
    assert nora_after["access_count"] > nora_before["access_count"]


@pytest.mark.asyncio
async def test_search_returns_empty_for_empty_query(seeded):
    result = await seeded["gltm"].search("")
    assert result == {"seeds": [], "neighbors": [], "relations": [], "context": ""}


@pytest.mark.asyncio
async def test_search_returns_empty_for_empty_index(gltm):
    result = await gltm.search("anything")
    assert result["seeds"] == []
    assert result["context"] == ""


# ---------------------------------------------------------------------------
# Hop expansion
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_hops_zero_returns_only_seeds(seeded):
    result = await seeded["gltm"].search("Nora", hops=0)
    assert len(result["seeds"]) >= 1
    assert result["neighbors"] == []
    assert result["relations"] == []


@pytest.mark.asyncio
async def test_hops_two_reaches_further(seeded, graph):
    # Pin max_seeds=1 so only Nora becomes a seed; rest must be reached via
    # graph expansion. Otherwise small graphs return every entity as a seed
    # and the neighbor concept doesn't apply.
    ls = await graph.save_entity("system", "LocalStack", "an ecosystem of local tools")
    await graph.add_relation(seeded["ollama"]["id"], ls["id"], "part_of")

    one_hop = await seeded["gltm"].search("Nora project", hops=1, max_seeds=1)
    one_hop_visible = (
        {s["subject"] for s in one_hop["seeds"]}
        | {n["subject"] for n in one_hop["neighbors"]}
    )
    assert "Nora" in one_hop_visible
    assert "LocalStack" not in one_hop_visible

    two_hop = await seeded["gltm"].search("Nora project", hops=2, max_seeds=1)
    two_hop_visible = (
        {s["subject"] for s in two_hop["seeds"]}
        | {n["subject"] for n in two_hop["neighbors"]}
    )
    assert "LocalStack" in two_hop_visible


@pytest.mark.asyncio
async def test_relation_cap_enforced(graph, gltm):
    chris = await graph.save_entity("person", "Chris", "user")
    for i in range(50):
        t = await graph.save_entity("project", f"Project{i}", f"project number {i}")
        await graph.add_relation(chris["id"], t["id"], "works_on")
    result = await gltm.search("Chris", hops=1, relation_cap=10)
    assert len(result["relations"]) <= 10


# ---------------------------------------------------------------------------
# Decay-aware visibility
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_low_decay_entity_hidden_from_broad_query(graph, gltm):
    chris = await graph.save_entity("person", "Chris", "the canonical user")
    await graph.update_entity(chris["id"], recall={"decay_score": 0.1})
    # Broad-ish query that doesn't mention "Chris".
    result = await gltm.search("hello there generic query", hops=0)
    seed_subjects = {s["subject"] for s in result["seeds"]}
    assert "Chris" not in seed_subjects


@pytest.mark.asyncio
async def test_low_decay_entity_recalled_when_subject_in_query(graph, gltm):
    chris = await graph.save_entity("person", "Chris", "the canonical user")
    await graph.update_entity(chris["id"], recall={"decay_score": 0.1})
    result = await gltm.search("tell me about Chris", hops=0)
    seed_subjects = {s["subject"] for s in result["seeds"]}
    assert "Chris" in seed_subjects


# ---------------------------------------------------------------------------
# Context formatting
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_context_format_uses_directional_arrows(seeded):
    result = await seeded["gltm"].search("Nora", hops=1)
    ctx = result["context"]
    assert "Relevant memory graph:" in ctx
    assert "[project] Nora" in ctx
    assert "Nora is a local AI companion" in ctx
    assert "Connections:" in ctx
    # Both edges should appear in canonical source-->target form.
    assert "Chris --[works_on]--> Nora" in ctx
    assert "Nora --[uses]--> Ollama" in ctx


@pytest.mark.asyncio
async def test_context_marks_low_confidence_relation(graph, gltm):
    chris = await graph.save_entity("person", "Chris", "user")
    nora = await graph.save_entity("project", "Nora", "the project")
    await graph.add_relation(chris["id"], nora["id"], "works_on", confidence=0.5)
    result = await gltm.search("Nora", hops=1)
    assert "[uncertain]" in result["context"]


@pytest.mark.asyncio
async def test_to_context_string_returns_just_text(seeded):
    text = await seeded["gltm"].to_context_string("Nora", hops=1)
    assert isinstance(text, str)
    assert "Nora" in text


# ---------------------------------------------------------------------------
# Bulk reindex
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_reindex_all_rebuilds_collection(graph, gltm, embeddings):
    chris = await graph.save_entity("person", "Chris", "user")
    nora = await graph.save_entity("project", "Nora", "the project")
    embeddings.embed_calls.clear()

    count = await gltm.reindex_all()
    assert count == 2
    # Both entities should be findable in the rebuilt index.
    got = gltm._collection.get(ids=[str(chris["id"]), str(nora["id"])])
    assert set(got["ids"]) == {str(chris["id"]), str(nora["id"])}


@pytest.mark.asyncio
async def test_reindex_after_suspended_writes(graph, gltm):
    graph.suspend_indexing(True)
    chris = await graph.save_entity("person", "Chris", "user")
    graph.suspend_indexing(False)

    # Initially Chroma has nothing.
    got = gltm._collection.get(ids=[str(chris["id"])])
    assert got["ids"] == []

    indexed = await gltm.reindex_all()
    assert indexed == 1
    got = gltm._collection.get(ids=[str(chris["id"])])
    assert got["ids"] == [str(chris["id"])]


# ---------------------------------------------------------------------------
# Stale-doc cleanup
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_stale_chroma_doc_is_cleaned_up_on_search(graph, gltm):
    chris = await graph.save_entity("person", "Chris", "user")
    # Bypass GraphMemory to simulate an out-of-band SQLite delete.
    await graph.store.db.execute("DELETE FROM entities WHERE id = ?", (chris["id"],))
    await graph.store.db.commit()
    # Chroma still has the doc.
    got = gltm._collection.get(ids=[str(chris["id"])])
    assert got["ids"] == [str(chris["id"])]

    # A search should silently skip the orphan and lazily clean it.
    result = await gltm.search("Chris user", hops=0)
    assert all(s["id"] != chris["id"] for s in result["seeds"])
    got = gltm._collection.get(ids=[str(chris["id"])])
    assert got["ids"] == []
