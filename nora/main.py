from __future__ import annotations

import asyncio
from dataclasses import replace
import logging
import sys
from pathlib import Path

from rich.console import Console

from nora.config import load_config, NoraConfig
from nora.llm.ollama_client import OllamaClient
from nora.memory.store import MemoryStore
from nora.memory.embeddings import EmbeddingService
from nora.memory.working import WorkingMemory
from nora.memory.recent import RecentMemory
from nora.memory.longterm import LongTermMemory
from nora.memory.relationship import RelationshipMemory
from nora.memory.consolidation import MemoryConsolidator
from nora.memory.personality import PersonalitySynthesizer
from nora.memory.graph import GraphMemory
from nora.memory.graph_longterm import GraphLongTermMemory
from nora.parsers.base import PromptTemplate
from nora.parsers.intent import IntentParser
from nora.parsers.entity import EntityParser
from nora.parsers.emotion import EmotionParser
from nora.coalescer.coalescer import Coalescer
from nora.brain.brain import Brain
from nora.brain.router import TaskRouter
from nora.brain.workers import CodingWorker
from nora.action.respond import RespondAction
from nora.action.shell import ShellAction
from nora.action.file_ops import WriteFileAction, ReadFileAction, ListDirectoryAction
from nora.action.memory_graph import create_memory_handlers, MEMORY_GRAPH_TOOLS
from nora.action.safety import SafetyGate
from nora.brainstem.orchestrator import Orchestrator
from nora.brainstem.budget import BudgetManager
from nora.brainstem.scheduler import BackgroundScheduler
from nora.brainstem.task_queue import TaskQueue
from nora.action.output_router import OutputRouter
from nora.perception.cli import CLIInput

console = Console()

# Resolve project root (where config.yaml lives)
PROJECT_ROOT = Path(__file__).parent.parent


def setup_logging(level: str = "INFO"):
    # Send all logs to a file so the terminal stays clean for chat.
    # Watch logs live with: tail -f data/nora.log  (or Get-Content -Wait on PS)
    log_path = PROJECT_ROOT / "data" / "nora.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)

    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setFormatter(logging.Formatter(
        "[%(asctime)s] %(levelname)-7s %(name)s — %(message)s",
        datefmt="%H:%M:%S",
    ))

    root = logging.getLogger()
    root.setLevel(level)
    root.addHandler(file_handler)

    # Suppress noisy HTTP client logs
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def load_prompt(name: str, model_override: str = "") -> PromptTemplate:
    template = PromptTemplate.from_yaml(PROJECT_ROOT / "prompts" / f"{name}.yaml")
    if model_override:
        return replace(template, model=model_override)
    return template


async def run():
    config = load_config(PROJECT_ROOT / "config.yaml")

    # --- LLM Client ---
    client = OllamaClient(
        hosts=config.ollama.hosts,
        model_host_map=config.ollama.model_host_map,
    )

    # --- Memory ---
    db_path = PROJECT_ROOT / config.memory.db_path
    chroma_path = PROJECT_ROOT / config.memory.chroma_path

    store = MemoryStore(db_path)
    await store.initialize()

    embeddings = EmbeddingService(client, config.memory.embedding_model)
    working = WorkingMemory()
    recent = RecentMemory(store, config.memory.recent_turns)
    longterm = LongTermMemory(store, embeddings, chroma_path, config.memory.longterm_top_k)
    relationships = RelationshipMemory(store)

    # Memory graph (Phase 3+) — graph-backed recall is primary; legacy longterm
    # remains as a bounded fallback during migration.
    graph_memory: GraphMemory | None = None
    graph_longterm: GraphLongTermMemory | None = None
    if config.memory.graph_enabled:
        graph_memory = GraphMemory(store)
        await graph_memory.initialize()
        graph_longterm = GraphLongTermMemory(
            graph=graph_memory,
            embeddings=embeddings,
            chroma_path=chroma_path,
            collection_name=config.memory.graph_collection,
            top_k=config.memory.graph_recall_top_k,
        )

    # --- Parsers ---
    parser_timeout = config.pipeline.parser_timeout_seconds
    parsers = [
        IntentParser(client, load_prompt("parser_intent"), timeout_seconds=parser_timeout),
        EntityParser(client, load_prompt("parser_entity"), timeout_seconds=parser_timeout),
        EmotionParser(client, load_prompt("parser_emotion"), timeout_seconds=parser_timeout),
    ]

    # --- Personality ---
    personality = PersonalitySynthesizer(
        store=store,
        longterm=longterm,
        client=client,
        brief_path=PROJECT_ROOT / "data" / "personality.txt",
    )

    # --- Coalescer (deterministic, no LLM) ---
    coalescer = Coalescer(
        recent=recent,
        longterm=longterm,
        graph_longterm=graph_longterm,
        graph=graph_memory,
        relationships=relationships,
        personality=personality,
        graph_recall_hops=config.memory.graph_recall_hops,
        old_longterm_fallback=config.memory.old_longterm_fallback,
        old_longterm_fallback_ratio=config.memory.old_longterm_fallback_ratio,
        graph_high_conf_threshold=config.memory.graph_high_conf_threshold,
    )

    # --- Brain ---
    brain = Brain(
        client,
        load_prompt("brain", model_override=config.brains.companion_model),
        timeout_seconds=config.pipeline.brain_timeout_seconds,
    )

    coding_worker = None
    if config.brains.enable_coding_brain:
        coding_worker = CodingWorker(
            client,
            load_prompt("coding_brain", model_override=config.brains.coding_model),
            timeout_seconds=config.brains.coding_timeout_seconds,
        )

    # --- Actions ---
    action_handlers = {
        "respond": RespondAction(),
        "run_command": ShellAction(),
        "write_file": WriteFileAction(),
        "read_file": ReadFileAction(),
        "list_directory": ListDirectoryAction(),
    }

    # Memory graph permissions: low-risk save/search/link/explore default to
    # auto; destructive update/forget always confirm.
    if config.memory.graph_enabled:
        for name in ("save_memory", "search_memory", "link_memory", "explore_memory"):
            config.action_permissions.setdefault(name, "auto")
        for name in ("update_memory", "forget_memory"):
            config.action_permissions.setdefault(name, "confirm")
        # Synthetic gates for content-based sensitivity escalation.
        for name in ("save_memory_sensitive", "link_memory_sensitive"):
            config.action_permissions.setdefault(name, "confirm")

    safety = SafetyGate(config.action_permissions)

    # Memory graph tools — wire handlers and extend the brain tool list.
    if config.memory.graph_enabled and graph_memory is not None:
        memory_handlers = create_memory_handlers(
            graph=graph_memory,
            graph_longterm=graph_longterm,
            safety=safety,
            config=config.memory,
        )
        action_handlers.update(memory_handlers)
        from nora.brain.brain import BRAIN_TOOLS
        BRAIN_TOOLS.extend(MEMORY_GRAPH_TOOLS)

    # --- Budget & Scheduler ---
    budget = BudgetManager(
        max_loops=config.pipeline.max_loops,
        timeout_seconds=config.pipeline.loop_timeout_seconds,
    )

    scheduler = BackgroundScheduler()
    consolidator = MemoryConsolidator(store, longterm, client)
    scheduler.register_idle_task(consolidator.consolidate)
    scheduler.register_idle_task(consolidator.apply_decay)
    scheduler.register_idle_task(personality.maybe_synthesize)
    await scheduler.start()

    # --- Output Router ---
    router = OutputRouter()

    # --- StarCommandMMO (optional) ---
    game_input = None
    if config.game.enabled:
        from nora.game.client import StarCommandClient
        from nora.game.actions import GameContext, create_game_handlers, GAME_TOOLS
        from nora.perception.browser_game import BrowserGameInput

        game_client = StarCommandClient(
            config.game.base_url,
            data_dir=PROJECT_ROOT / "data",
        )
        game_ctx = GameContext(game_client)

        # Register game action handlers alongside existing ones
        game_handlers = create_game_handlers(game_ctx)
        action_handlers.update(game_handlers)

        # Add game tools to the brain's tool set
        from nora.brain.brain import BRAIN_TOOLS
        BRAIN_TOOLS.extend(GAME_TOOLS)

        # Set up game safety permissions (read-only tools auto, mutations confirm)
        for tool_name in ("game_overview", "planet_detail", "fleet_detail"):
            config.action_permissions.setdefault(tool_name, "auto")
        for tool_name in (
            "build_structure", "start_production", "move_fleet",
            "supply_fleet", "create_route", "pause_route", "resume_route",
        ):
            config.action_permissions.setdefault(tool_name, "auto")

        # Use a small model for empire identity generation (one-time, creative task)
        identity_model = config.game.model or config.brains.companion_model

        game_input = BrowserGameInput(
            client=game_client,
            game_ctx=game_ctx,
            llm_client=client,
            llm_model=identity_model,
            poll_interval=config.game.poll_interval,
            strategic_review_interval=config.game.strategic_review_interval,
        )
        await game_input.start()

        # Print credentials so the user can observe
        creds = game_client._load_credentials()
        if creds:
            console.print(f"[bold green]StarCommandMMO[/bold green] — brain: {config.game.model or 'default'}")
            console.print(f"  [dim]Login:[/dim]    {creds['email']}")
            console.print(f"  [dim]Password:[/dim] {creds['password']}")
            empire = creds.get("empire", {})
            if empire:
                console.print(
                    f"  [dim]Empire:[/dim]   {empire.get('empire_icon', '')} "
                    f"{empire.get('empire_name', '?')} [{empire.get('empire_tag', '?')}]"
                )
            console.print(f"  [dim]Saved to:[/dim] data/game_credentials.json")

    # --- Terrarium (optional) ---
    terrarium_input = None
    if config.terrarium.enabled:
        from nora.perception.terrarium import TerrariumInput
        from nora.action.terrarium_respond import TerrariumResponder

        terrarium_input = TerrariumInput(
            base_url=config.terrarium.base_url,
            api_key=config.terrarium.api_key,
            poll_interval=config.terrarium.poll_interval,
        )
        await terrarium_input.start()

        terrarium_responder = TerrariumResponder(terrarium_input.client)
        await terrarium_responder.load_channels()
        router.register("terrarium", terrarium_responder)
        console.print("[dim]Terrarium connected[/dim]")

    # --- Game Brain (separate model for StarCommandMMO) ---
    game_brain_instance = None
    if config.game.enabled and config.game.model:
        game_brain_instance = Brain(
            client,
            load_prompt("game_brain", model_override=config.game.model),
            timeout_seconds=config.pipeline.brain_timeout_seconds,
        )

    # --- Orchestrator ---
    orchestrator = Orchestrator(
        parsers=parsers,
        coalescer=coalescer,
        brain=brain,
        action_handlers=action_handlers,
        safety=safety,
        working_memory=working,
        recent_memory=recent,
        longterm_memory=longterm,
        relationship_memory=relationships,
        budget=budget,
        scheduler=scheduler,
        max_context_tokens=config.memory.max_context_tokens,
        output_router=router,
        task_router=TaskRouter(),
        coding_worker=coding_worker,
        game_brain=game_brain_instance,
    )

    # --- Task Queue ---
    queue = TaskQueue()
    running = True
    cli_turn_complete = asyncio.Event()
    cli_turn_complete.set()

    async def cli_producer():
        """Feed CLI input into the task queue."""
        cli = CLIInput()
        async for event in cli.listen():
            cli_turn_complete.clear()
            await queue.put_user_message(event)
            await cli_turn_complete.wait()
        nonlocal running
        running = False

    async def terrarium_producer():
        """Feed Terrarium messages into the task queue."""
        if not terrarium_input:
            return
        async for event in terrarium_input.listen():
            await queue.put_user_message(event)

    async def game_producer():
        """Feed StarCommandMMO game events into the task queue."""
        if not game_input:
            return
        async for event in game_input.listen():
            await queue.put_user_message(event)

    async def autonomous_producer():
        """Queue autonomous goal steps when idle."""
        while running:
            goal = orchestrator.goals.active_goal
            if goal and not queue.has_user_messages():
                await queue.put_autonomous_step(goal.id)
            await asyncio.sleep(0.5)

    async def idle_producer():
        """Queue idle tasks when nothing else is happening."""
        while running:
            if (
                not orchestrator.goals.has_active_goal()
                and queue.empty()
            ):
                await queue.put_idle()
            await asyncio.sleep(5.0)

    async def consumer():
        """Process tasks from the queue in priority order."""
        while running or not queue.empty():
            try:
                task = await asyncio.wait_for(queue.get(), timeout=1.0)
            except asyncio.TimeoutError:
                continue

            if task.type == "user_message" and task.event:
                await orchestrator.process_user(task.event)
                if task.event.source == "cli":
                    cli_turn_complete.set()
            elif task.type == "autonomous_step" and task.goal_id:
                # Skip if a user message arrived while we were waiting
                if queue.has_user_messages():
                    continue
                await orchestrator.process_goal_step(task.goal_id)
            elif task.type == "idle":
                await scheduler.run_idle_tasks()

    # --- Run ---
    console.print("[bold]Nora v0.1[/bold] — Neural Operations and Reasoning Assistant")
    console.print("[dim]Pipeline: 3x parsers → context assembly → brain (streaming) → actions[/dim]")
    sources = ["CLI"]
    if terrarium_input:
        sources.append("Terrarium")
    if game_input:
        sources.append("StarCommandMMO")
    console.print(f"[dim]Sources: {', '.join(sources)} — goals run autonomously between messages[/dim]")
    console.print(f"[dim]Logs: data/nora.log[/dim]")
    console.print()

    try:
        await asyncio.gather(
            cli_producer(),
            terrarium_producer(),
            game_producer(),
            autonomous_producer(),
            idle_producer(),
            consumer(),
        )
    finally:
        running = False
        if terrarium_input:
            await terrarium_input.stop()
        if game_input:
            await game_input.stop()
        await scheduler.stop()
        await store.close()
        await client.close()


def main():
    setup_logging()
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
