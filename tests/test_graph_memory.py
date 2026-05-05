from __future__ import annotations

import pytest
import pytest_asyncio

from nora.memory.graph import (
    DECAY_FLOOR,
    DESCRIPTION_MAX_CHARS,
    GraphMemory,
    normalize_relation_label,
    normalize_subject,
)
from nora.memory.store import MemoryStore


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


# ---------------------------------------------------------------------------
# Schema / pragma sanity
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_foreign_keys_enabled(store):
    cursor = await store.db.execute("PRAGMA foreign_keys")
    row = await cursor.fetchone()
    assert row[0] == 1


@pytest.mark.asyncio
async def test_graph_tables_exist(store):
    cursor = await store.db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
    )
    rows = await cursor.fetchall()
    names = {r["name"] for r in rows}
    assert {
        "entities",
        "entity_aliases",
        "relations",
        "memory_audit_log",
        "memory_migrations",
    } <= names


# ---------------------------------------------------------------------------
# Normalization
# ---------------------------------------------------------------------------

def test_normalize_subject_lowercases_and_collapses():
    assert normalize_subject("  Chris  ") == "chris"
    assert normalize_subject("Local-First   AI") == "local-first ai"


def test_normalize_relation_label_aliases():
    assert normalize_relation_label("works_for") == "employed_by"
    assert normalize_relation_label("Likes") == "prefers"
    assert normalize_relation_label("is part of") == "part_of"
    assert normalize_relation_label("interested") == "interested_in"
    # Pass-through for unknowns.
    assert normalize_relation_label("uses") == "uses"


# ---------------------------------------------------------------------------
# Entities: CRUD + dedup
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_save_and_get_entity(graph):
    ent = await graph.save_entity(
        "person", "Chris", "Chris is Nora's user.",
        aliases=["Christopher"], tags=["builder"], importance=0.7,
    )
    assert ent["id"] > 0
    assert ent["entity_type"] == "person"
    assert ent["subject"] == "Chris"
    assert ent["subject_norm"] == "chris"
    assert ent["aliases"] == ["Christopher"]
    assert ent["tags"] == ["builder"]
    assert ent["importance"] == pytest.approx(0.7)

    fetched = await graph.get_entity(ent["id"])
    assert fetched == ent


@pytest.mark.asyncio
async def test_save_entity_dedup_on_subject_norm(graph):
    """Acceptance criterion: duplicate save updates instead of creating noisy copies."""
    e1 = await graph.save_entity("person", "Chris", "first description")
    e2 = await graph.save_entity(
        "person", "  chris  ", "second description",
        aliases=["Christopher"], tags=["builder"], importance=0.9,
    )
    assert e1["id"] == e2["id"], "same subject_norm must merge, not duplicate"
    assert e2["description"] == "second description"
    assert e2["importance"] == pytest.approx(0.9)
    assert "Christopher" in e2["aliases"]


@pytest.mark.asyncio
async def test_save_entity_merge_does_not_overwrite_with_blank_description(graph):
    e1 = await graph.save_entity("person", "Chris", "the original description")
    e2 = await graph.save_entity("person", "Chris", "", tags=["builder"])
    assert e2["description"] == "the original description"
    assert "builder" in e2["tags"]


@pytest.mark.asyncio
async def test_save_entity_merge_takes_max_importance(graph):
    e1 = await graph.save_entity("person", "Chris", "x", importance=0.4)
    e2 = await graph.save_entity("person", "Chris", "x", importance=0.2)
    assert e2["importance"] == pytest.approx(0.4)


@pytest.mark.asyncio
async def test_save_entity_rejects_oversized_description(graph):
    big = "x" * (DESCRIPTION_MAX_CHARS + 1)
    with pytest.raises(ValueError, match="description exceeds"):
        await graph.save_entity("project", "Big", big)


@pytest.mark.asyncio
async def test_save_entity_rejects_unknown_source(graph):
    with pytest.raises(ValueError, match="unknown source"):
        await graph.save_entity("person", "Chris", source="bogus")


@pytest.mark.asyncio
async def test_save_entity_accepts_source_prefixes(graph):
    e = await graph.save_entity(
        "fact", "v1 import", "imported", source="migration:v1"
    )
    assert e["source"] == "migration:v1"


@pytest.mark.asyncio
async def test_different_entity_types_share_subject(graph):
    """`Nora` (project) and `Nora` (person) should be separate rows."""
    p = await graph.save_entity("project", "Nora", "the project")
    q = await graph.save_entity("person", "Nora", "fictional namesake")
    assert p["id"] != q["id"]


# ---------------------------------------------------------------------------
# Aliases
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_find_entity_by_subject_or_alias(graph):
    chris = await graph.save_entity(
        "person", "Chris", aliases=["Christopher", "C."]
    )
    found_subject = await graph.find_entity("chris")
    assert found_subject["id"] == chris["id"]

    found_alias = await graph.find_entity("Christopher")
    assert found_alias["id"] == chris["id"]

    found_alias_norm = await graph.find_entity("CHRISTOPHER")
    assert found_alias_norm["id"] == chris["id"]


@pytest.mark.asyncio
async def test_alias_collision_with_existing_subject_is_rejected(graph):
    chris = await graph.save_entity("person", "Chris")
    await graph.save_entity("person", "Christopher")
    with pytest.raises(ValueError, match="collides"):
        await graph.add_alias(chris["id"], "Christopher")


@pytest.mark.asyncio
async def test_save_entity_silently_skips_alias_collision_during_merge(graph):
    """Merging shouldn't blow up if an alias already exists on the canonical entity."""
    chris = await graph.save_entity("person", "Chris", aliases=["Christopher"])
    again = await graph.save_entity("person", "Chris", aliases=["Christopher", "C."])
    assert chris["id"] == again["id"]
    assert "Christopher" in again["aliases"]
    assert "C." in again["aliases"]


@pytest.mark.asyncio
async def test_find_entity_returns_none_for_unknown(graph):
    assert await graph.find_entity("Nobody") is None


# ---------------------------------------------------------------------------
# update_entity: structural vs recall
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_update_entity_structural(graph):
    chris = await graph.save_entity("person", "Chris", "old")
    updated = await graph.update_entity(
        chris["id"],
        structural={"description": "new", "tags": ["builder"], "importance": 0.9},
    )
    assert updated["description"] == "new"
    assert updated["tags"] == ["builder"]
    assert updated["importance"] == pytest.approx(0.9)


@pytest.mark.asyncio
async def test_update_entity_recall_preserves_description(graph):
    chris = await graph.save_entity("person", "Chris", "intact")
    updated = await graph.update_entity(
        chris["id"], recall={"access_count": 5, "decay_score": 0.5}
    )
    assert updated["description"] == "intact"
    assert updated["access_count"] == 5
    assert updated["decay_score"] == pytest.approx(0.5)


@pytest.mark.asyncio
async def test_update_entity_rejects_mixed_payload(graph):
    chris = await graph.save_entity("person", "Chris")
    with pytest.raises(ValueError, match="structural OR recall"):
        await graph.update_entity(
            chris["id"], structural={"description": "x"}, recall={"access_count": 1}
        )


@pytest.mark.asyncio
async def test_update_entity_subject_rewrites_subject_norm(graph):
    chris = await graph.save_entity("person", "Chris")
    await graph.update_entity(chris["id"], structural={"subject": "Christopher P."})
    fetched = await graph.find_entity("christopher p.")
    assert fetched is not None
    assert fetched["id"] == chris["id"]


@pytest.mark.asyncio
async def test_touch_entities_bumps_access_count_and_caps_decay(graph):
    chris = await graph.save_entity("person", "Chris")
    # Force decay below cap.
    await graph.update_entity(chris["id"], recall={"decay_score": 0.5})
    await graph.touch_entities([chris["id"]])
    fetched = await graph.get_entity(chris["id"])
    assert fetched["access_count"] == 1
    assert fetched["decay_score"] == pytest.approx(0.6)
    # Touch many times — never above 1.0.
    for _ in range(20):
        await graph.touch_entities([chris["id"]])
    fetched = await graph.get_entity(chris["id"])
    assert fetched["decay_score"] <= 1.0


@pytest.mark.asyncio
async def test_apply_decay_respects_floor(graph):
    chris = await graph.save_entity("person", "Chris")
    for _ in range(500):
        await graph.apply_decay(decay_rate=0.05)
    fetched = await graph.get_entity(chris["id"])
    assert fetched["decay_score"] >= DECAY_FLOOR - 1e-9


# ---------------------------------------------------------------------------
# Relations
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_add_relation_basic(graph):
    """Acceptance criterion: link Chris --[works_on]--> Nora."""
    chris = await graph.save_entity("person", "Chris")
    nora = await graph.save_entity("project", "Nora")
    rel = await graph.add_relation(chris["id"], nora["id"], "works_on")
    assert rel["source_id"] == chris["id"]
    assert rel["target_id"] == nora["id"]
    assert rel["relation_label"] == "works_on"
    assert rel["is_current"] is True


@pytest.mark.asyncio
async def test_add_relation_normalizes_label(graph):
    chris = await graph.save_entity("person", "Chris")
    acme = await graph.save_entity("organisation", "Acme")
    rel = await graph.add_relation(chris["id"], acme["id"], "works_for")
    assert rel["relation_label"] == "employed_by"


@pytest.mark.asyncio
async def test_add_relation_dedup_on_unique_triple(graph):
    chris = await graph.save_entity("person", "Chris")
    nora = await graph.save_entity("project", "Nora")
    r1 = await graph.add_relation(chris["id"], nora["id"], "works_on", confidence=0.6)
    r2 = await graph.add_relation(chris["id"], nora["id"], "works_on", confidence=0.9)
    assert r1["id"] == r2["id"]
    assert r2["confidence"] == pytest.approx(0.9)


@pytest.mark.asyncio
async def test_add_relation_rejects_self_relation(graph):
    chris = await graph.save_entity("person", "Chris")
    with pytest.raises(ValueError, match="self-relations"):
        await graph.add_relation(chris["id"], chris["id"], "knows")


@pytest.mark.asyncio
async def test_add_relation_rejects_missing_endpoint(graph):
    chris = await graph.save_entity("person", "Chris")
    with pytest.raises(ValueError, match="does not exist"):
        await graph.add_relation(chris["id"], 9999, "works_on")


@pytest.mark.asyncio
async def test_current_exclusive_relation_supersedes_old(graph):
    chris = await graph.save_entity("person", "Chris")
    acme = await graph.save_entity("organisation", "Acme")
    beta = await graph.save_entity("organisation", "Beta")

    r1 = await graph.add_relation(chris["id"], acme["id"], "works_at")
    r2 = await graph.add_relation(chris["id"], beta["id"], "works_at")

    r1_after = await graph.get_relation(r1["id"])
    r2_after = await graph.get_relation(r2["id"])
    assert r1_after["is_current"] is False
    assert r1_after["valid_to"] is not None
    assert r2_after["is_current"] is True


@pytest.mark.asyncio
async def test_additive_relation_does_not_supersede(graph):
    chris = await graph.save_entity("person", "Chris")
    nora = await graph.save_entity("project", "Nora")
    other = await graph.save_entity("project", "Other Thing")
    r1 = await graph.add_relation(chris["id"], nora["id"], "works_on")
    r2 = await graph.add_relation(chris["id"], other["id"], "works_on")
    r1_after = await graph.get_relation(r1["id"])
    r2_after = await graph.get_relation(r2["id"])
    assert r1_after["is_current"] is True
    assert r2_after["is_current"] is True


@pytest.mark.asyncio
async def test_delete_entity_cascades_relations(graph):
    chris = await graph.save_entity("person", "Chris")
    nora = await graph.save_entity("project", "Nora")
    rel = await graph.add_relation(chris["id"], nora["id"], "works_on")
    await graph.delete_entity(nora["id"])
    assert await graph.get_relation(rel["id"]) is None


@pytest.mark.asyncio
async def test_delete_entity_cascades_aliases(graph):
    chris = await graph.save_entity("person", "Chris", aliases=["Christopher"])
    await graph.delete_entity(chris["id"])
    cursor = await graph.store.db.execute(
        "SELECT COUNT(*) AS n FROM entity_aliases WHERE entity_id = ?", (chris["id"],)
    )
    row = await cursor.fetchone()
    assert row["n"] == 0


# ---------------------------------------------------------------------------
# Traversal: bidirectional, hop-bounded, dedup
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_get_neighbors_outgoing(graph):
    chris = await graph.save_entity("person", "Chris")
    nora = await graph.save_entity("project", "Nora")
    await graph.add_relation(chris["id"], nora["id"], "works_on")
    neighbors = await graph.get_neighbors(chris["id"], hops=1)
    assert len(neighbors) == 1
    assert neighbors[0]["direction"] == "outgoing"
    assert neighbors[0]["neighbor"]["subject"] == "Nora"
    assert neighbors[0]["hop"] == 1


@pytest.mark.asyncio
async def test_get_neighbors_incoming(graph):
    chris = await graph.save_entity("person", "Chris")
    nora = await graph.save_entity("project", "Nora")
    await graph.add_relation(chris["id"], nora["id"], "works_on")
    # Querying from Nora's side should return Chris as an inbound neighbor.
    neighbors = await graph.get_neighbors(nora["id"], hops=1)
    assert len(neighbors) == 1
    assert neighbors[0]["direction"] == "incoming"
    assert neighbors[0]["neighbor"]["subject"] == "Chris"


@pytest.mark.asyncio
async def test_get_neighbors_two_hops(graph):
    chris = await graph.save_entity("person", "Chris")
    nora = await graph.save_entity("project", "Nora")
    ollama = await graph.save_entity("system", "Ollama")
    await graph.add_relation(chris["id"], nora["id"], "works_on")
    await graph.add_relation(nora["id"], ollama["id"], "uses")

    one_hop = await graph.get_neighbors(chris["id"], hops=1)
    assert {n["neighbor"]["subject"] for n in one_hop} == {"Nora"}

    two_hop = await graph.get_neighbors(chris["id"], hops=2)
    subjects = {n["neighbor"]["subject"] for n in two_hop}
    assert subjects == {"Nora", "Ollama"}
    hops_by_subject = {n["neighbor"]["subject"]: n["hop"] for n in two_hop}
    assert hops_by_subject["Nora"] == 1
    assert hops_by_subject["Ollama"] == 2


@pytest.mark.asyncio
async def test_get_neighbors_does_not_revisit_starting_entity(graph):
    """Triangle: A -> B -> C -> A. Two-hop from A should not return A again."""
    a = await graph.save_entity("concept", "A")
    b = await graph.save_entity("concept", "B")
    c = await graph.save_entity("concept", "C")
    await graph.add_relation(a["id"], b["id"], "related_to")
    await graph.add_relation(b["id"], c["id"], "related_to")
    await graph.add_relation(c["id"], a["id"], "related_to")

    two_hop = await graph.get_neighbors(a["id"], hops=2)
    neighbor_ids = {n["neighbor_id"] for n in two_hop}
    assert a["id"] not in neighbor_ids


@pytest.mark.asyncio
async def test_get_neighbors_respects_limit(graph):
    chris = await graph.save_entity("person", "Chris")
    targets = []
    for i in range(10):
        t = await graph.save_entity("project", f"P{i}")
        targets.append(t)
        await graph.add_relation(chris["id"], t["id"], "works_on")

    neighbors = await graph.get_neighbors(chris["id"], hops=1, limit=4)
    assert len(neighbors) == 4


@pytest.mark.asyncio
async def test_get_neighbors_excludes_superseded_by_default(graph):
    chris = await graph.save_entity("person", "Chris")
    acme = await graph.save_entity("organisation", "Acme")
    beta = await graph.save_entity("organisation", "Beta")
    await graph.add_relation(chris["id"], acme["id"], "works_at")
    await graph.add_relation(chris["id"], beta["id"], "works_at")

    current = await graph.get_neighbors(chris["id"], hops=1)
    assert {n["neighbor"]["subject"] for n in current} == {"Beta"}

    all_edges = await graph.get_neighbors(chris["id"], hops=1, current_only=False)
    assert {n["neighbor"]["subject"] for n in all_edges} == {"Acme", "Beta"}


# ---------------------------------------------------------------------------
# Audit log
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_audit_log_records_create_and_supersession(graph):
    chris = await graph.save_entity("person", "Chris")
    acme = await graph.save_entity("organisation", "Acme")
    beta = await graph.save_entity("organisation", "Beta")
    await graph.add_relation(chris["id"], acme["id"], "works_at")
    await graph.add_relation(chris["id"], beta["id"], "works_at")

    cursor = await graph.store.db.execute(
        "SELECT action FROM memory_audit_log ORDER BY id"
    )
    actions = [r["action"] for r in await cursor.fetchall()]
    assert "save_entity.create" in actions
    assert "relation.create" in actions
    assert "relation.superseded" in actions


# ---------------------------------------------------------------------------
# Phase 1 acceptance: save Chris/Nora/Ollama and link them.
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_phase1_acceptance_demo(graph):
    chris = await graph.save_entity(
        "person", "Chris", "Chris is Nora's user and is building Nora."
    )
    nora = await graph.save_entity(
        "project", "Nora", "Nora is a local AI companion project."
    )
    ollama = await graph.save_entity(
        "system", "Ollama", "Ollama runs local models."
    )
    await graph.add_relation(chris["id"], nora["id"], "works_on")
    await graph.add_relation(nora["id"], ollama["id"], "uses")

    # From Nora, we should see both Chris (incoming) and Ollama (outgoing).
    neighbors = await graph.get_neighbors(nora["id"], hops=1)
    by_subject = {n["neighbor"]["subject"]: n for n in neighbors}
    assert set(by_subject.keys()) == {"Chris", "Ollama"}
    assert by_subject["Chris"]["direction"] == "incoming"
    assert by_subject["Ollama"]["direction"] == "outgoing"

    # Duplicate save merges, doesn't create noise.
    again = await graph.save_entity("project", "nora", "Same Nora.")
    assert again["id"] == nora["id"]
