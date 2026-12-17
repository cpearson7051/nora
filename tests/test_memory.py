from __future__ import annotations

from nora.memory.consolidation import MemoryConsolidator, WATERMARK_KEY, parse_verdicts
from nora.memory.longterm import LongTermMemory, keywords
from nora.memory.personality import PersonalitySynthesizer

from tests.conftest import BagOfWordsEmbeddings

MEMORIES = [
    ("fact", "Chris had a furnace technician visit scheduled for the morning"),
    ("fact", "Chris is working on a multiplayer game server called StarCommand"),
    ("preference", "Chris prefers running models locally over cloud APIs"),
    ("event", "Chris fixed the StarCommand reconnect bug caused by session tokens"),
]


async def filled(store, embeddings=None) -> LongTermMemory:
    lt = LongTermMemory(store, embeddings, top_k=6, min_similarity=0.3)
    for kind, text in MEMORIES:
        await lt.add(text, kind)
    return lt


def test_keywords_drop_stopwords_and_duplicates():
    assert keywords("Yeah I think the furnace guy, the FURNACE guy, showed up at 11:58") == [
        "furnace", "guy", "showed",
    ]


async def test_keyword_search_finds_topic(store):
    lt = await filled(store)
    hits = await lt.search("did the furnace technician ever show?")
    assert [h["content"] for h in hits] == [MEMORIES[0][1]]


async def test_keyword_search_stemming_and_short_query(store):
    lt = await filled(store)
    hits = await lt.search("starcommand")
    assert {h["content"] for h in hits} == {MEMORIES[1][1], MEMORIES[3][1]}


async def test_keyword_search_needs_two_shared_words_for_long_messages(store):
    lt = await filled(store)
    # Shares only "server" with a memory: not relevant enough.
    assert await lt.search("my web server at work crashed during the quarterly review meeting") == []
    # Stopword-only chat finds nothing.
    assert await lt.search("hey, how are you doing?") == []


async def test_search_touches_memories(store):
    lt = await filled(store)
    await lt.search("furnace technician")
    [row] = [m for m in await store.get_longterm_memories(limit=10) if "furnace" in m["content"]]
    assert row["access_count"] == 1


async def test_keyword_duplicate_detection(store):
    lt = await filled(store)
    assert await lt.is_duplicate("Chris prefers running models locally instead of cloud APIs")
    assert not await lt.is_duplicate("Chris has a dog named Pixel")


async def test_embedding_search_and_backfill(store):
    # Two memories stored before embeddings were turned on...
    plain = LongTermMemory(store, None)
    await plain.add(MEMORIES[0][1], "fact")
    await plain.add(MEMORIES[2][1], "preference")

    emb = BagOfWordsEmbeddings()
    lt = LongTermMemory(store, emb, top_k=6, min_similarity=0.3)
    assert lt.mode == "embeddings"
    assert await lt.search("furnace technician") == []      # no vectors yet
    assert await lt.backfill_vectors() == 2
    assert await lt.backfill_vectors() == 0
    await lt.add(MEMORIES[1][1], "fact")                     # embedded on write

    hits = await lt.search("when is the furnace technician visit")
    assert hits[0]["content"] == MEMORIES[0][1]
    assert all(h["score"] >= 0.3 for h in hits)
    assert await lt.is_duplicate(MEMORIES[1][1])


async def test_consolidation_parses_dedupes_and_keeps_watermark(store, scripted_chat):
    lt = await filled(store)
    await store.add_conversation("user", "my dog Pixel ate my headphones", "cli")
    await store.add_conversation("assistant", "Pixel has taste.", "cli")
    chat = scripted_chat(generate_text="\n".join([
        "fact: Chris has a dog named Pixel",
        "- event: Pixel ate Chris's headphones in December 2026",
        "preference: Chris prefers running models locally over cloud APIs",  # duplicate
        "mood: cheerful",                                                     # unknown type
        "style: short",                                                       # too short
        "Here you go!",
    ]))
    consolidator = MemoryConsolidator(store, lt, chat, owner="Chris", verify=False)

    assert await consolidator.consolidate() == 2
    assert "Chris: my dog Pixel ate my headphones" in chat.generate_calls[0]
    assert "Nora: Pixel has taste." in chat.generate_calls[0]
    assert await store.get_meta(WATERMARK_KEY) != "0"

    assert await consolidator.consolidate() == 0             # nothing new: no model call
    assert len(chat.generate_calls) == 1


async def test_personality_only_resynthesizes_after_enough_new_memories(store, scripted_chat, tmp_path):
    lt = LongTermMemory(store, None)
    chat = scripted_chat(generate_text="I keep it short and dry with Chris, and it works.")
    p = PersonalitySynthesizer(store, chat, brief_path=tmp_path / "p.txt", owner="Chris", min_new_memories=5)

    for i in range(2):
        await lt.add(f"Chris likes short replies, observation {i}", "style")
    assert not await p.maybe_synthesize()                    # fewer than 3

    await lt.add("Chris enjoys dry humor in conversation", "style")
    assert await p.maybe_synthesize()
    assert p.get_brief().startswith("I keep it short")
    assert not await p.maybe_synthesize()                    # nothing new

    for i in range(4):
        await lt.add(f"Chris swears when debugging, observation {i}", "insight")
    assert not await p.maybe_synthesize()                    # 4 new < 5
    await lt.add("Chris prefers plain text over markdown", "preference")
    assert await p.maybe_synthesize()
    assert len(chat.generate_calls) == 2
    assert "update it rather than starting over" in chat.generate_calls[1]


async def test_verification_drops_unsupported_and_unanswered(store, scripted_chat):
    lt = LongTermMemory(store, None)
    await store.add_conversation("user", "my dog pixel knocked my coffee over", "cli")
    await store.add_conversation("assistant", "Probably a terrier thing. Did you write those prompt files?", "cli")
    chat = scripted_chat(generate_text=[
        "fact: Chris has a dog named Pixel\n"
        "fact: Pixel is a terrier\n"
        "fact: Chris wrote the prompt files\n"
        "event: Pixel knocked Chris's coffee over on 15 December 2026",
        "1: SUPPORTED: Chris said it\n"
        "2: UNSUPPORTED: only Nora guessed the breed\n"
        "3. **UNSUPPORTED** - Nora asked, Chris never answered",
        # no verdict for 4: dropped
    ])
    consolidator = MemoryConsolidator(store, lt, chat, owner="Chris")

    assert await consolidator.consolidate() == 1
    assert [m["content"] for m in await store.get_longterm_memories(limit=10)] == ["Chris has a dog named Pixel"]
    verify_prompt = chat.generate_calls[1]
    assert "1. fact: Chris has a dog named Pixel" in verify_prompt
    assert "4. event: Pixel knocked Chris's coffee over" in verify_prompt
    assert "Nora: Probably a terrier thing." in verify_prompt


async def test_verification_failure_stores_nothing_but_advances(store, scripted_chat):
    lt = LongTermMemory(store, None)
    await store.add_conversation("user", "my dog pixel knocked my coffee over", "cli")
    await store.add_conversation("assistant", "Rough.", "cli")
    chat = scripted_chat(generate_text=["fact: Chris has a dog named Pixel", "Looks good to me!"])
    consolidator = MemoryConsolidator(store, lt, chat, owner="Chris")
    assert await consolidator.consolidate() == 0
    assert await store.get_meta(WATERMARK_KEY) != "0"


async def test_no_candidates_skips_verification_call(store, scripted_chat):
    lt = LongTermMemory(store, None)
    await store.add_conversation("user", "hey", "cli")
    await store.add_conversation("assistant", "Hey.", "cli")
    chat = scripted_chat(generate_text=["NONE"])
    assert await MemoryConsolidator(store, lt, chat, owner="Chris").consolidate() == 0
    assert len(chat.generate_calls) == 1


def test_parse_verdicts_formats():
    text = "1: SUPPORTED: ok\n2. **UNSUPPORTED** - guess\n(3) supported\n4 - fact: x — UNSUPPORTED\nnoise SUPPORTED"
    assert parse_verdicts(text) == {1: True, 2: False, 3: True, 4: False}


async def test_old_database_gets_the_tools_column(tmp_path):
    import sqlite3
    from nora.memory.store import MemoryStore
    path = tmp_path / "old.db"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE conversations (id INTEGER PRIMARY KEY AUTOINCREMENT, role TEXT NOT NULL, "
               "content TEXT NOT NULL, source TEXT DEFAULT 'cli', timestamp TEXT NOT NULL)")
    db.execute("INSERT INTO conversations (role, content, source, timestamp) VALUES ('user', 'hi', 'app', 't')")
    db.commit()
    db.close()
    store = MemoryStore(path)
    await store.initialize()
    try:
        rows = await store.get_recent_conversations(5)
        assert rows[0]["content"] == "hi" and rows[0]["tools"] is None
        await store.add_conversation("assistant", "hello", "app")
    finally:
        await store.close()


async def test_attached_tool_output_is_shortened_for_history(store):
    from nora.memory.recent import HISTORY_TOOL_OUTPUT_CHARS, RecentMemory
    recent = RecentMemory(store, 10)
    await recent.add("user", "show me the log", "app")
    reply = await recent.add("assistant", "Mostly heartbeats.", "app")
    await recent.attach_tools(reply, [{"name": "run_command", "arguments": {"command": "cat x.log"}, "output": "y" * 5000}])
    turns = await recent.get_turns(source="app")
    assert [t["role"] for t in turns] == ["user", "assistant", "tool", "assistant"]
    assert len(turns[2]["content"]) < HISTORY_TOOL_OUTPUT_CHARS + 20 and turns[2]["content"].endswith("(cut)")


def test_rejection_reason_drops_nora_and_machine_readings():
    from nora.memory.consolidation import rejection_reason
    assert rejection_reason("event", "Nora emptied Chris's Trash folder on 2026-12-17") == "about Nora"
    assert rejection_reason("event", "On 2026-12-17, Nora reported CPU2 at 100%") == "about Nora"
    assert rejection_reason("fact", "Chris's root filesystem has 499G free out of 533G total") == "a machine reading"
    assert rejection_reason("event", "Chris's GPU reached 73 degrees Celsius on 2026-12-16") == "a machine reading"
    assert rejection_reason("event", "Chris checked CPU usage, showing 28.4% total") == "a machine reading"
    # Kept: commands Chris wants used, preferences with numbers, model names, Nora mentioned mid-sentence.
    assert rejection_reason("fact", 'Chris wants Nora to run "free -h | awk ... %.1f%%" for RAM') == ""
    assert rejection_reason("preference", "Chris wants the GPU kept under 80°C") == ""
    assert rejection_reason("fact", "Chris runs Qwen3.5-9B and an 8 GB GTX 1070") == ""
    assert rejection_reason("event", "Chris checked an image Nora made and said the mug handle was backwards") == ""


async def test_consolidation_sees_existing_memories_and_replaces_stale_ones(store, scripted_chat):
    lt = await filled(store)
    stale = await lt.add("Chris decided to keep the Qwen3.5-9B as Nora's brain", "fact")
    style = await lt.add("Chris writes in lowercase", "style")
    await store.add_conversation("user", "nora's brain is the qwen4 35b now, we retired the qwen3.5 9b", "app")
    await store.add_conversation("assistant", "Bigger brain, same attitude.", "app")
    await store.add_conversation("user", "check the cpu for me", "app")
    await store.add_conversation("assistant", "Total: 28.4%", "app")
    chat = scripted_chat(generate_text="\n".join([
        f"fact: Chris switched Nora's brain to Qwen4-35B-A3B on 2026-12-17 [replaces {stale}]",
        "event: Chris checked CPU usage, showing 28.4% total",           # a reading: dropped
        "event: Nora said she has a bigger brain now",                  # about Nora: dropped
        "fact: Chris keeps backups of his models on an external drive [replaces 9999]",  # unknown id: tag ignored
    ]))
    consolidator = MemoryConsolidator(store, lt, chat, owner="Chris", verify=False)

    assert await consolidator.consolidate() == 2
    prompt = chat.generate_calls[0]
    assert f"{stale}. fact: Chris decided to keep the Qwen3.5-9B as Nora's brain" in prompt
    assert f"{style}. style: Chris writes in lowercase" in prompt
    contents = [m["content"] for m in await store.get_longterm_memories(limit=50)]
    assert "Chris switched Nora's brain to Qwen4-35B-A3B on 2026-12-17" in contents
    assert "Chris keeps backups of his models on an external drive" in contents
    assert not any("Qwen3.5-9B as Nora's brain" in c or "28.4%" in c or c.startswith("Nora") for c in contents)
    # Looking at memories for the prompt doesn't count as using them.
    rows = await store.get_longterm_by_ids([style])
    assert rows[style]["access_count"] == 0
