from __future__ import annotations

from typing import Any

import pytest

from nora.coalescer.coalescer import Coalescer
from nora.memory.working import WorkingMemory


# ---------------------------------------------------------------------------
# Stubs (lightweight async fakes — no SQLite, no Chroma, no LLM)
# ---------------------------------------------------------------------------

class StubRecent:
    def __init__(self, text: str = ""):
        self.text = text

    async def to_context_string(self, source: str | None = None) -> str:
        return self.text


class StubRelationships:
    def __init__(self, text: str = ""):
        self.text = text

    async def to_context_string(self, entity: str) -> str:
        return self.text


class StubLongTerm:
    def __init__(self, text: str = "", *, raise_exc: bool = False):
        self.text = text
        self.raise_exc = raise_exc
        self.calls: list[str] = []

    async def to_context_string(self, query: str) -> str:
        self.calls.append(query)
        if self.raise_exc:
            raise RuntimeError("legacy boom")
        return self.text


class StubGraphLongTerm:
    """Stub of GraphLongTermMemory.search.

    Returns whatever was preconfigured. Tracks search calls.
    """

    def __init__(self, result: dict | None = None, *, raise_exc: bool = False):
        self.result = result or {"seeds": [], "neighbors": [], "relations": [], "context": ""}
        self.raise_exc = raise_exc
        self.calls: list[tuple[str, int]] = []

    async def search(self, query: str, *, hops: int = 1, **_: Any) -> dict:
        self.calls.append((query, hops))
        if self.raise_exc:
            raise RuntimeError("graph boom")
        return self.result


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _graph_result(context: str, top_score: float = 0.5, mentioned: bool = False) -> dict:
    return {
        "seeds": [{"_score": top_score, "_mentioned": mentioned, "subject": "x"}],
        "neighbors": [],
        "relations": [],
        "context": context,
    }


async def _coalesce(c: Coalescer, user_input: str = "tell me about Nora") -> dict[str, str]:
    working = WorkingMemory()
    working.start_task(user_input)
    return await c.coalesce(
        user_input=user_input,
        parsed_data={},
        working=working,
    )


# ---------------------------------------------------------------------------
# Memory recall behavior
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_legacy_only_when_no_graph_provided():
    legacy = StubLongTerm("- legacy memory line")
    c = Coalescer(
        recent=StubRecent(),
        relationships=StubRelationships(),
        longterm=legacy,
    )
    out = await _coalesce(c)
    assert out["memory_context"] == "- legacy memory line"
    assert legacy.calls, "legacy longterm should be queried when no graph is wired"


@pytest.mark.asyncio
async def test_graph_only_when_legacy_disabled():
    graph_text = "Relevant memory graph:\n- [project] Nora: the project"
    glt = StubGraphLongTerm(_graph_result(graph_text, top_score=0.4))
    legacy = StubLongTerm("- legacy line")
    c = Coalescer(
        recent=StubRecent(),
        relationships=StubRelationships(),
        longterm=legacy,
        graph_longterm=glt,
        old_longterm_fallback=False,
    )
    out = await _coalesce(c)
    assert out["memory_context"] == graph_text
    assert legacy.calls == [], "legacy should not be queried when fallback is disabled"


@pytest.mark.asyncio
async def test_high_confidence_graph_hit_skips_legacy():
    glt = StubGraphLongTerm(_graph_result("graph hit", top_score=0.9))
    legacy = StubLongTerm("- legacy fallback")
    c = Coalescer(
        recent=StubRecent(),
        relationships=StubRelationships(),
        longterm=legacy,
        graph_longterm=glt,
        graph_high_conf_threshold=0.6,
    )
    out = await _coalesce(c)
    assert out["memory_context"] == "graph hit"
    assert legacy.calls == [], "high-confidence graph hit must skip legacy"


@pytest.mark.asyncio
async def test_mentioned_graph_seed_skips_legacy_even_at_low_score():
    glt = StubGraphLongTerm(_graph_result("named hit", top_score=0.2, mentioned=True))
    legacy = StubLongTerm("- fallback")
    c = Coalescer(
        recent=StubRecent(),
        relationships=StubRelationships(),
        longterm=legacy,
        graph_longterm=glt,
    )
    out = await _coalesce(c)
    assert out["memory_context"] == "named hit"
    assert legacy.calls == [], "subject mentioned in query implies high confidence"


@pytest.mark.asyncio
async def test_low_confidence_graph_hit_appends_legacy_fallback():
    graph_text = "G" * 800
    legacy_text = "\n".join(f"- [fact] legacy line number {i}" for i in range(40))
    glt = StubGraphLongTerm(_graph_result(graph_text, top_score=0.3))
    legacy = StubLongTerm(legacy_text)
    c = Coalescer(
        recent=StubRecent(),
        relationships=StubRelationships(),
        longterm=legacy,
        graph_longterm=glt,
        old_longterm_fallback_ratio=0.2,
    )
    out = await _coalesce(c)
    memory = out["memory_context"]

    assert memory.startswith(graph_text), "graph context should come first"
    assert "Other related notes:" in memory
    assert legacy.calls, "legacy should be queried when graph is low confidence"

    # Cap is ratio/(1-ratio) * len(graph) = 0.25 * 800 = 200 chars of legacy.
    legacy_slice = memory.split("Other related notes:\n", 1)[1]
    assert len(legacy_slice) <= 200, f"legacy slice too long: {len(legacy_slice)}"
    # The slice contains whole lines (no broken last line).
    for line in legacy_slice.splitlines():
        assert line.startswith("- [fact] legacy line number"), \
            f"truncation kept a partial line: {line!r}"


@pytest.mark.asyncio
async def test_legacy_fallback_handles_single_long_line():
    """If the legacy block is one giant unbroken line, we still emit something."""
    graph_text = "G" * 800
    legacy_text = "L" * 1000
    glt = StubGraphLongTerm(_graph_result(graph_text, top_score=0.3))
    legacy = StubLongTerm(legacy_text)
    c = Coalescer(
        recent=StubRecent(),
        relationships=StubRelationships(),
        longterm=legacy,
        graph_longterm=glt,
        old_longterm_fallback_ratio=0.2,
    )
    out = await _coalesce(c)
    memory = out["memory_context"]
    assert "Other related notes:" in memory
    legacy_slice = memory.split("Other related notes:\n", 1)[1]
    assert 0 < len(legacy_slice) <= 200


@pytest.mark.asyncio
async def test_empty_graph_falls_through_to_legacy():
    glt = StubGraphLongTerm({"seeds": [], "neighbors": [], "relations": [], "context": ""})
    legacy = StubLongTerm("- legacy line")
    c = Coalescer(
        recent=StubRecent(),
        relationships=StubRelationships(),
        longterm=legacy,
        graph_longterm=glt,
    )
    out = await _coalesce(c)
    assert out["memory_context"] == "- legacy line"
    assert legacy.calls, "no graph hit should fall back to legacy"


@pytest.mark.asyncio
async def test_both_empty_returns_empty_memory_context():
    glt = StubGraphLongTerm({"seeds": [], "neighbors": [], "relations": [], "context": ""})
    legacy = StubLongTerm("")
    c = Coalescer(
        recent=StubRecent(),
        relationships=StubRelationships(),
        longterm=legacy,
        graph_longterm=glt,
    )
    out = await _coalesce(c)
    assert out["memory_context"] == ""


@pytest.mark.asyncio
async def test_graph_error_falls_back_to_legacy():
    glt = StubGraphLongTerm(raise_exc=True)
    legacy = StubLongTerm("- recovered legacy")
    c = Coalescer(
        recent=StubRecent(),
        relationships=StubRelationships(),
        longterm=legacy,
        graph_longterm=glt,
    )
    out = await _coalesce(c)
    assert out["memory_context"] == "- recovered legacy"


@pytest.mark.asyncio
async def test_legacy_error_does_not_crash():
    glt = StubGraphLongTerm(_graph_result("graph still works", top_score=0.3))
    legacy = StubLongTerm(raise_exc=True)
    c = Coalescer(
        recent=StubRecent(),
        relationships=StubRelationships(),
        longterm=legacy,
        graph_longterm=glt,
    )
    out = await _coalesce(c)
    # graph context returned even if legacy raises
    assert "graph still works" in out["memory_context"]


# ---------------------------------------------------------------------------
# Other section sanity (recent_context priority isn't squeezed by memory)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_recent_context_unaffected_by_memory_section():
    """Recent conversation should pass through untouched regardless of memory."""
    recent_text = "user: hello\nassistant: hi"
    glt = StubGraphLongTerm(_graph_result("memory stuff", top_score=0.9))
    c = Coalescer(
        recent=StubRecent(recent_text),
        relationships=StubRelationships(),
        graph_longterm=glt,
    )
    out = await _coalesce(c)
    assert out["recent_context"] == recent_text


@pytest.mark.asyncio
async def test_relationship_section_uses_legacy_for_now():
    """Phase 3 keeps the legacy relationship view; graph cutover is Phase 7."""
    c = Coalescer(
        recent=StubRecent(),
        relationships=StubRelationships("Interactions: 3 | Sentiment: neutral"),
    )
    out = await _coalesce(c)
    assert out["relationship_context"] == "Interactions: 3 | Sentiment: neutral"


# ---------------------------------------------------------------------------
# Query construction
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_memory_query_includes_parsed_entities_and_topic():
    glt = StubGraphLongTerm(_graph_result("ctx", top_score=0.9))
    c = Coalescer(
        recent=StubRecent(),
        relationships=StubRelationships(),
        graph_longterm=glt,
    )
    working = WorkingMemory()
    working.start_task("hi")
    await c.coalesce(
        user_input="what about Nora",
        parsed_data={
            "entity": {"people": "Chris", "technologies": "Ollama", "facts": "none"},
            "intent": {"topic": "memory upgrade"},
        },
        working=working,
    )
    assert glt.calls, "graph search should have been invoked"
    query, hops = glt.calls[0]
    assert "what about Nora" in query
    assert "Chris" in query
    assert "Ollama" in query
    assert "memory upgrade" in query
    assert "none" not in query.lower(), "noisy 'none' parser values should be filtered"


@pytest.mark.asyncio
async def test_default_recall_hops_passed_through():
    glt = StubGraphLongTerm(_graph_result("ctx", top_score=0.9))
    c = Coalescer(
        recent=StubRecent(),
        relationships=StubRelationships(),
        graph_longterm=glt,
        graph_recall_hops=2,
    )
    await _coalesce(c)
    assert glt.calls[0][1] == 2


# ---------------------------------------------------------------------------
# Recent-context dedup (legacy behavior preserved)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_dedup_strips_memory_lines_already_in_recent():
    recent_text = "user: I love Python\nassistant: noted"
    glt = StubGraphLongTerm(_graph_result(
        "- [preference] I love Python\n- [fact] User runs Linux",
        top_score=0.9,
    ))
    c = Coalescer(
        recent=StubRecent(recent_text),
        relationships=StubRelationships(),
        graph_longterm=glt,
    )
    out = await _coalesce(c)
    memory = out["memory_context"]
    # The duplicate "I love Python" line should be stripped; the new fact stays.
    assert "User runs Linux" in memory
    assert "I love Python" not in memory
