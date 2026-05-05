from __future__ import annotations

import pytest
import pytest_asyncio

from nora.action.memory_graph import (
    MEMORY_GRAPH_TOOLS,
    SAFE_ACTIONS,
    DESTRUCTIVE_ACTIONS,
    _detect_sensitive,
    create_memory_handlers,
)
from nora.config import MemoryConfig
from nora.memory.graph import GraphMemory
from nora.memory.graph_longterm import GraphLongTermMemory
from nora.memory.store import MemoryStore

from tests.test_graph_longterm import FakeEmbeddings


# ---------------------------------------------------------------------------
# Stub safety gate (avoids prompt_toolkit during tests)
# ---------------------------------------------------------------------------

class StubSafety:
    """Minimal SafetyGate stand-in. Each call records what was asked."""

    def __init__(self, answer: bool = True):
        self.answer = answer
        self.checks: list[tuple[str, str]] = []

    async def check(self, action_type: str, description: str) -> bool:
        self.checks.append((action_type, description))
        return self.answer

    def get_permission(self, action_type: str) -> str:
        return "auto"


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
async def gltm(graph, tmp_path):
    return GraphLongTermMemory(
        graph=graph,
        embeddings=FakeEmbeddings(),
        chroma_path=tmp_path / "chroma",
    )


@pytest_asyncio.fixture
async def memory_config():
    return MemoryConfig()


@pytest_asyncio.fixture
async def safety_yes():
    return StubSafety(answer=True)


@pytest_asyncio.fixture
async def safety_no():
    return StubSafety(answer=False)


@pytest_asyncio.fixture
async def handlers(graph, gltm, safety_yes, memory_config):
    return create_memory_handlers(graph, gltm, safety_yes, memory_config)


# ---------------------------------------------------------------------------
# Sensitivity detector
# ---------------------------------------------------------------------------

def test_detect_sensitive_picks_up_keywords():
    assert _detect_sensitive("My password is hunter2") == "password"
    assert _detect_sensitive("api key for the service") == "api key"
    assert _detect_sensitive("BANK ACCOUNT details") == "bank account"
    assert _detect_sensitive("home address: 123 Main St") == "home address"


def test_detect_sensitive_returns_none_for_innocuous():
    assert _detect_sensitive("Chris loves Python") is None
    assert _detect_sensitive("Nora is a project") is None
    # "address" alone is too broad to flag.
    assert _detect_sensitive("email address: x@y.com") is None


# ---------------------------------------------------------------------------
# Tool schemas
# ---------------------------------------------------------------------------

def test_memory_tools_have_required_shape():
    names = set()
    for tool in MEMORY_GRAPH_TOOLS:
        assert tool["type"] == "function"
        fn = tool["function"]
        assert "name" in fn and "description" in fn and "parameters" in fn
        params = fn["parameters"]
        assert params["type"] == "object"
        assert "properties" in params
        assert "required" in params
        names.add(fn["name"])
    assert names == {
        "save_memory", "link_memory", "search_memory",
        "explore_memory", "update_memory", "forget_memory",
    }


def test_action_classification_partitions_correctly():
    assert set(SAFE_ACTIONS) | set(DESTRUCTIVE_ACTIONS) == {
        t["function"]["name"] for t in MEMORY_GRAPH_TOOLS
    }
    assert set(SAFE_ACTIONS).isdisjoint(DESTRUCTIVE_ACTIONS)


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_create_memory_handlers_returns_all_six(handlers):
    assert set(handlers.keys()) == {
        "save_memory", "link_memory", "search_memory",
        "explore_memory", "update_memory", "forget_memory",
    }


# ---------------------------------------------------------------------------
# save_memory
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_save_memory_happy_path(handlers, graph):
    result = await handlers["save_memory"].execute(raw_args={
        "entity_type": "person",
        "subject": "Chris",
        "description": "Chris is the user.",
    })
    assert result.success
    assert "Saved [person] Chris" in result.output
    fetched = await graph.find_entity("Chris")
    assert fetched is not None
    assert fetched["entity_type"] == "person"


@pytest.mark.asyncio
async def test_save_memory_requires_subject_and_type(handlers):
    r1 = await handlers["save_memory"].execute(raw_args={"subject": "X"})
    assert not r1.success
    r2 = await handlers["save_memory"].execute(raw_args={"entity_type": "person"})
    assert not r2.success


@pytest.mark.asyncio
async def test_save_memory_blocks_sensitive_when_denied(graph, gltm, memory_config, safety_no):
    handlers = create_memory_handlers(graph, gltm, safety_no, memory_config)
    result = await handlers["save_memory"].execute(raw_args={
        "entity_type": "fact",
        "subject": "wifi password",
        "description": "the password is hunter2",
    })
    assert not result.success
    assert "sensitive" in result.output.lower()
    assert safety_no.checks, "safety should have been consulted"
    assert safety_no.checks[0][0] == "save_memory_sensitive"
    # And nothing should have been written.
    assert await graph.find_entity("wifi password") is None


@pytest.mark.asyncio
async def test_save_memory_allows_sensitive_when_confirmed(graph, gltm, memory_config, safety_yes):
    handlers = create_memory_handlers(graph, gltm, safety_yes, memory_config)
    result = await handlers["save_memory"].execute(raw_args={
        "entity_type": "fact",
        "subject": "wifi password",
        "description": "the password is hunter2",
    })
    assert result.success
    assert safety_yes.checks[0][0] == "save_memory_sensitive"


@pytest.mark.asyncio
async def test_save_memory_skips_confirm_when_config_disabled(graph, gltm, safety_no):
    config = MemoryConfig(sensitive_memory_requires_confirm=False)
    handlers = create_memory_handlers(graph, gltm, safety_no, config)
    result = await handlers["save_memory"].execute(raw_args={
        "entity_type": "fact",
        "subject": "wifi password",
        "description": "the password is hunter2",
    })
    assert result.success
    assert safety_no.checks == [], "safety must not be consulted when config disables it"


# ---------------------------------------------------------------------------
# link_memory
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_link_memory_between_existing(handlers, graph):
    await handlers["save_memory"].execute(raw_args={
        "entity_type": "person", "subject": "Chris",
    })
    await handlers["save_memory"].execute(raw_args={
        "entity_type": "project", "subject": "Nora",
    })
    result = await handlers["link_memory"].execute(raw_args={
        "source": "Chris", "relation_type": "works_on", "target": "Nora",
    })
    assert result.success
    assert "Chris --[works_on]--> Nora" in result.output


@pytest.mark.asyncio
async def test_link_memory_auto_creates_proper_noun_placeholders(handlers, graph):
    result = await handlers["link_memory"].execute(raw_args={
        "source": "Chris", "relation_type": "works_on", "target": "Nora",
    })
    assert result.success, result.output
    chris = await graph.find_entity("Chris")
    nora = await graph.find_entity("Nora")
    assert chris is not None and chris["entity_type"] == "concept"
    assert nora is not None and nora["entity_type"] == "concept"


@pytest.mark.asyncio
async def test_link_memory_rejects_non_proper_unknown(handlers):
    """Lowercase common words should not auto-create placeholders."""
    result = await handlers["link_memory"].execute(raw_args={
        "source": "thing", "relation_type": "uses", "target": "stuff",
    })
    assert not result.success
    assert "unknown" in result.output.lower()


@pytest.mark.asyncio
async def test_link_memory_requires_all_args(handlers):
    result = await handlers["link_memory"].execute(raw_args={
        "source": "Chris", "target": "Nora",
    })
    assert not result.success


# ---------------------------------------------------------------------------
# search_memory
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_search_memory_returns_formatted_context(handlers, graph):
    await handlers["save_memory"].execute(raw_args={
        "entity_type": "project",
        "subject": "Nora",
        "description": "A local AI companion assistant project.",
    })
    result = await handlers["search_memory"].execute(raw_args={
        "query": "local assistant",
    })
    assert result.success
    assert "Nora" in result.output


@pytest.mark.asyncio
async def test_search_memory_empty_says_no_match(handlers):
    result = await handlers["search_memory"].execute(raw_args={
        "query": "completely unknown thing",
    })
    assert result.success
    assert "No memories matching" in result.output


@pytest.mark.asyncio
async def test_search_memory_requires_query(handlers):
    result = await handlers["search_memory"].execute(raw_args={})
    assert not result.success


@pytest.mark.asyncio
async def test_search_memory_without_graph_longterm_errors(graph, safety_yes, memory_config):
    handlers = create_memory_handlers(graph, None, safety_yes, memory_config)
    result = await handlers["search_memory"].execute(raw_args={"query": "anything"})
    assert not result.success
    assert "not configured" in result.output.lower()


# ---------------------------------------------------------------------------
# explore_memory
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_explore_memory_unknown_subject(handlers):
    result = await handlers["explore_memory"].execute(raw_args={
        "subject": "Nobody",
    })
    assert result.success
    assert "don't have memory" in result.output


@pytest.mark.asyncio
async def test_explore_memory_known_subject_with_connections(handlers, graph):
    await handlers["save_memory"].execute(raw_args={
        "entity_type": "person", "subject": "Chris",
        "description": "the user",
    })
    await handlers["save_memory"].execute(raw_args={
        "entity_type": "project", "subject": "Nora",
        "description": "the project",
    })
    await handlers["link_memory"].execute(raw_args={
        "source": "Chris", "relation_type": "works_on", "target": "Nora",
    })
    result = await handlers["explore_memory"].execute(raw_args={
        "subject": "Nora",
    })
    assert result.success
    assert "Nora" in result.output
    assert "Chris --[works_on]--> Nora" in result.output


@pytest.mark.asyncio
async def test_explore_memory_no_connections(handlers, graph):
    await handlers["save_memory"].execute(raw_args={
        "entity_type": "person", "subject": "Chris",
        "description": "the user",
    })
    result = await handlers["explore_memory"].execute(raw_args={
        "subject": "Chris",
    })
    assert result.success
    assert "no connections yet" in result.output


@pytest.mark.asyncio
async def test_explore_memory_resolves_aliases(handlers, graph):
    await handlers["save_memory"].execute(raw_args={
        "entity_type": "person", "subject": "Chris",
        "aliases": ["Christopher"],
        "description": "the user",
    })
    result = await handlers["explore_memory"].execute(raw_args={
        "subject": "Christopher",
    })
    assert result.success
    assert "Chris" in result.output


# ---------------------------------------------------------------------------
# update_memory
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_update_memory_merge_appends_description(handlers, graph):
    await handlers["save_memory"].execute(raw_args={
        "entity_type": "person", "subject": "Chris",
        "description": "the user",
    })
    result = await handlers["update_memory"].execute(raw_args={
        "subject": "Chris",
        "description": "and a Python developer",
        "merge": True,
    })
    assert result.success, result.output
    fetched = await graph.find_entity("Chris")
    assert "the user" in fetched["description"]
    assert "Python developer" in fetched["description"]


@pytest.mark.asyncio
async def test_update_memory_replace_overwrites(handlers, graph):
    await handlers["save_memory"].execute(raw_args={
        "entity_type": "person", "subject": "Chris",
        "description": "old description",
    })
    result = await handlers["update_memory"].execute(raw_args={
        "subject": "Chris", "description": "fresh description", "merge": False,
    })
    assert result.success
    fetched = await graph.find_entity("Chris")
    assert fetched["description"] == "fresh description"


@pytest.mark.asyncio
async def test_update_memory_rejects_when_merge_exceeds_cap(graph, gltm, safety_yes):
    config = MemoryConfig(entity_description_max_chars=100)
    handlers = create_memory_handlers(graph, gltm, safety_yes, config)
    await handlers["save_memory"].execute(raw_args={
        "entity_type": "fact", "subject": "Big",
        "description": "x" * 90,
    })
    result = await handlers["update_memory"].execute(raw_args={
        "subject": "Big",
        "description": "y" * 50,
        "merge": True,
    })
    assert not result.success
    assert "exceed" in result.output.lower()


@pytest.mark.asyncio
async def test_update_memory_unknown_subject_errors(handlers):
    result = await handlers["update_memory"].execute(raw_args={
        "subject": "Nobody", "description": "x",
    })
    assert not result.success


@pytest.mark.asyncio
async def test_update_memory_merge_tags(handlers, graph):
    await handlers["save_memory"].execute(raw_args={
        "entity_type": "project", "subject": "Nora",
        "tags": ["local-ai"],
    })
    result = await handlers["update_memory"].execute(raw_args={
        "subject": "Nora", "tags": ["assistant", "local-ai"],
    })
    assert result.success
    fetched = await graph.find_entity("Nora")
    assert set(fetched["tags"]) == {"local-ai", "assistant"}


# ---------------------------------------------------------------------------
# forget_memory
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_forget_memory_removes_entity_and_reports_count(handlers, graph):
    await handlers["save_memory"].execute(raw_args={
        "entity_type": "person", "subject": "Chris",
    })
    await handlers["save_memory"].execute(raw_args={
        "entity_type": "project", "subject": "Nora",
    })
    await handlers["link_memory"].execute(raw_args={
        "source": "Chris", "relation_type": "works_on", "target": "Nora",
    })
    result = await handlers["forget_memory"].execute(raw_args={"subject": "Nora"})
    assert result.success
    assert "Nora" in result.output
    assert "1 relation" in result.output
    assert await graph.find_entity("Nora") is None


@pytest.mark.asyncio
async def test_forget_memory_unknown_subject_errors(handlers):
    result = await handlers["forget_memory"].execute(raw_args={"subject": "Nobody"})
    assert not result.success


@pytest.mark.asyncio
async def test_forget_memory_requires_subject(handlers):
    result = await handlers["forget_memory"].execute(raw_args={})
    assert not result.success
