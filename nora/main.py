from __future__ import annotations

import asyncio
import fcntl
import logging
import os
import signal
import sys
from pathlib import Path

from rich.console import Console

from nora.config import load_config
from nora.llm.client import LLMClient
from nora.llm.prompt import PromptTemplate
from nora.memory.store import MemoryStore
from nora.memory.embeddings import EmbeddingService
from nora.memory.working import WorkingMemory
from nora.memory.recent import RecentMemory
from nora.memory.longterm import LongTermMemory
from nora.memory.relationship import RelationshipMemory
from nora.memory.consolidation import MemoryConsolidator
from nora.memory.personality import PersonalitySynthesizer
from nora.coalescer.coalescer import Coalescer
from nora.brain.brain import Brain
from nora.brain.router import TaskRouter
from nora.brain.workers import CodingWorker
from nora.action.shell import ShellAction
from nora.action.file_ops import WriteFileAction, ReadFileAction, ListDirectoryAction
from nora.action.safety import SafetyGate
from nora.brainstem.orchestrator import Orchestrator
from nora.brainstem.budget import BudgetManager
from nora.brainstem.scheduler import BackgroundScheduler
from nora.brainstem.task_queue import TaskQueue
from nora.action.output_router import OutputRouter
from nora.perception.cli import CLIInput
from nora.events import EventBus
from nora import ui

console = Console()

# Resolve project root (where config.yaml lives)
PROJECT_ROOT = Path(__file__).parent.parent


def setup_logging(level: str = "INFO"):
    # Send all logs to a file so the terminal stays clean for chat.
    # Watch logs live with: tail -f data/nora.log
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

    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def load_prompt(name: str) -> PromptTemplate:
    return PromptTemplate.from_yaml(PROJECT_ROOT / "prompts" / f"{name}.yaml")


async def build(config, events: EventBus | None = None, interactive: bool = True) -> dict:
    """Construct Nora's components. Returns them by name (used by run() and scripts).

    events: where the orchestrator and background jobs report what they're doing.
    interactive: whether a terminal is there to approve actions (False in service mode).
    """
    owner = config.nora.owner_name

    client = LLMClient(
        chat_url=config.llm.chat_url,
        embed_url=config.llm.embed_url,
        think=config.llm.think,
        chat_model=config.llm.chat_model,
        embed_model=config.llm.embed_model,
        timeout_seconds=config.pipeline.brain_timeout_seconds,
    )

    # Probe servers so problems show up at startup instead of on the first message.
    status = {}
    try:
        status["chat"] = await client.probe(client.chat_url)
    except Exception as e:
        status["chat_error"] = str(e)
    if client.embed_url:
        try:
            status["embed"] = await client.probe(client.embed_url)
        except Exception as e:
            status["embed_error"] = str(e)
            client.embed_url = ""   # fall back to keyword search for this session

    store = MemoryStore(PROJECT_ROOT / config.memory.db_path)
    await store.initialize()

    embeddings = EmbeddingService(
        client,
        model_tag=config.llm.embed_model,
        query_prefix=config.llm.embed_query_prefix,
        document_prefix=config.llm.embed_document_prefix,
    )
    working = WorkingMemory()
    recent = RecentMemory(store, config.memory.recent_turns)
    longterm = LongTermMemory(
        store, embeddings, top_k=config.memory.longterm_top_k, min_similarity=config.memory.min_similarity,
    )
    relationships = RelationshipMemory(store)

    personality = PersonalitySynthesizer(
        store=store,
        client=client,
        brief_path=PROJECT_ROOT / "data" / "personality.txt",
        owner=owner,
        min_new_memories=config.background.personality_min_new_memories,
        events=events,
    )
    coalescer = Coalescer(recent, longterm, relationships, personality, owner=owner)

    brain = Brain(
        client,
        load_prompt("brain"),
        owner=owner,
        timeout_seconds=config.pipeline.brain_timeout_seconds,
        max_prompt_tokens=config.llm.max_prompt_tokens,
    )

    coding_worker = None
    if config.brains.enable_coding_brain:
        coding_worker = CodingWorker(
            client, load_prompt("coding_brain"), timeout_seconds=config.brains.coding_timeout_seconds,
        )

    action_handlers = {
        "run_command": ShellAction(),
        "write_file": WriteFileAction(),
        "read_file": ReadFileAction(),
        "list_directory": ListDirectoryAction(),
    }

    budget = BudgetManager(
        max_loops=config.pipeline.max_loops,
        timeout_seconds=config.pipeline.loop_timeout_seconds,
    )

    # Background jobs. The model-backed ones wait until Nora has been idle a
    # while, so they don't compete with a live conversation for the shared server.
    bg = config.background
    consolidator = MemoryConsolidator(
        store, longterm, client, owner=owner, verify=bg.verify_memories, events=events,
    )
    scheduler = BackgroundScheduler()
    scheduler.register_idle_task(
        consolidator.consolidate, every_seconds=60,
        min_idle_seconds=bg.consolidate_after_idle_seconds, name="consolidate",
    )
    scheduler.register_idle_task(
        personality.maybe_synthesize, every_seconds=300,
        min_idle_seconds=bg.consolidate_after_idle_seconds, name="personality",
    )
    scheduler.register_idle_task(
        consolidator.apply_decay, every_seconds=bg.decay_interval_seconds, name="decay",
    )
    if longterm.embeddings:
        scheduler.register_idle_task(
            longterm.backfill_vectors, every_seconds=60, min_idle_seconds=30, name="backfill_vectors",
        )

    orchestrator = Orchestrator(
        coalescer=coalescer,
        brain=brain,
        action_handlers=action_handlers,
        safety=SafetyGate(config.action_permissions, interactive=interactive),
        working_memory=working,
        recent_memory=recent,
        relationship_memory=relationships,
        budget=budget,
        output_router=OutputRouter(),
        task_router=TaskRouter(),
        coding_worker=coding_worker,
        events=events,
    )

    return {
        "client": client, "store": store, "longterm": longterm, "consolidator": consolidator,
        "personality": personality, "scheduler": scheduler, "orchestrator": orchestrator,
        "recent": recent, "status": status,
    }


async def start_server(config, parts, bus: EventBus, queue: TaskQueue):
    from nora.server.app import NoraServer, load_or_create_token, resolve_hosts
    from nora.server.status import StatusProbe

    probe = StatusProbe(
        config.llm.chat_url, parts["store"], parts["longterm"],
        watchdog_state_dir=config.server.gpu_watchdog_state_dir,
        model_name=Path(parts["status"].get("chat", "")).name,
    )
    server = NoraServer(
        bus=bus,
        enqueue=queue.put_user_message,
        recent=parts["recent"],
        status=probe,
        token=load_or_create_token(config.server.token, TOKEN_PATH),
        static_dir=PROJECT_ROOT / "ui",
        owner=config.nora.owner_name,
        approval_timeout=config.server.approval_timeout_seconds,
    )
    parts["orchestrator"].safety.register_approver("app", server.approve)
    await server.start(await resolve_hosts(config.server.listen), config.server.port)
    return server


async def run(serve: bool = False):
    """serve=False: terminal chat (plus the app server if server.enabled).
    serve=True: no terminal; the app server is the way in (`nora serve`, the systemd service)."""
    config = load_config(PROJECT_ROOT / "config.yaml")
    if serve:
        ui.set_enabled(False)
    bus = EventBus()
    parts = await build(config, events=bus, interactive=not serve)
    client, store = parts["client"], parts["store"]
    scheduler, orchestrator = parts["scheduler"], parts["orchestrator"]
    status = parts["status"]
    await scheduler.start()
    queue = TaskQueue()
    stop = asyncio.Event()
    if serve:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, stop.set)

    server = None
    if serve or config.server.enabled:
        server = await start_server(config, parts, bus, queue)

    # --- Discord moderation watch (optional) ---
    discord_watch = None
    if config.discord.enabled:
        from nora.modwatch.bot import DiscordWatch

        discord_watch = DiscordWatch(config.discord, client, PROJECT_ROOT / "data", bus)
        if not discord_watch.start():
            discord_watch = None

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
        orchestrator.router.register("terrarium", terrarium_responder)
        console.print("[dim]Terrarium connected[/dim]")

    cli_turn_complete = asyncio.Event()
    cli_turn_complete.set()

    async def cli_producer():
        if serve:
            return
        cli = CLIInput()
        async for event in cli.listen():
            cli_turn_complete.clear()
            await queue.put_user_message(event)
            await cli_turn_complete.wait()
        stop.set()

    async def terrarium_producer():
        if not terrarium_input:
            return
        async for event in terrarium_input.listen():
            await queue.put_user_message(event)

    async def pause(seconds: float):
        """Sleep, but wake at once on shutdown."""
        try:
            await asyncio.wait_for(stop.wait(), seconds)
        except asyncio.TimeoutError:
            pass

    async def autonomous_producer():
        while not stop.is_set():
            goal = orchestrator.goals.active_goal
            if goal and not queue.has_user_messages():
                await queue.put_autonomous_step(goal.id)
            await pause(0.5)

    async def idle_producer():
        # Cheap tick; the scheduler decides whether anything is actually due.
        while not stop.is_set():
            if not orchestrator.goals.has_active_goal() and queue.empty():
                await queue.put_idle()
            await pause(5.0)

    async def consumer():
        while not stop.is_set() or not queue.empty():
            try:
                task = await asyncio.wait_for(queue.get(), timeout=1.0)
            except asyncio.TimeoutError:
                continue

            if task.type == "user_message" and task.event:
                await orchestrator.process_user(task.event)
                if task.event.source == "cli":
                    cli_turn_complete.set()
            elif task.type == "autonomous_step" and task.goal_id:
                if queue.has_user_messages():
                    continue
                await orchestrator.process_goal_step(task.goal_id)
            elif task.type == "idle":
                await scheduler.run_idle_tasks(orchestrator.idle_seconds())

    say = console.print if not serve else (lambda text: print(Console().render_str(text).plain, flush=True))
    say("[bold]Nora v0.2[/bold] — Neural Operations and Reasoning Assistant" + (" (service mode)" if serve else ""))
    if "chat" in status:
        say(f"[dim]Brain: {status['chat']} at {config.llm.chat_url}[/dim]")
    else:
        say(f"[red]Can't reach the chat server at {config.llm.chat_url}: {status.get('chat_error')}[/red]")
    memory_mode = parts["longterm"].mode
    if "embed_error" in status:
        say(f"[yellow]Embeddings server unreachable ({status['embed_error'][:80]}); using keyword memory search[/yellow]")
    say(f"[dim]Memory search: {memory_mode} · Logs: data/nora.log[/dim]")
    if discord_watch:
        say("[dim]Discord watch: starting (alerts go to " + (
            f"channel {config.discord.alert_channel_id}" if config.discord.alert_channel_id else "moderators by DM"
        ) + ")[/dim]")
    if server:
        say(f"[dim]App server: {', '.join('http://' + b for b in server.bound) or 'not listening yet'} · `nora token` shows the token[/dim]")
    if not serve:
        console.print()

    try:
        await asyncio.gather(
            cli_producer(),
            terrarium_producer(),
            autonomous_producer(),
            idle_producer(),
            consumer(),
        )
    finally:
        stop.set()
        if server:
            await server.stop()
        if discord_watch:
            await discord_watch.stop()
        if terrarium_input:
            await terrarium_input.stop()
        await scheduler.stop()
        await store.close()
        await client.close()


TOKEN_PATH = PROJECT_ROOT / "data" / "app-token"
LOCK_PATH = PROJECT_ROOT / "data" / "nora.lock"

USAGE = """usage: nora [serve|token]

  nora          chat in the terminal (also runs the app server if server.enabled)
  nora serve    run without a terminal; the app connects to the server (systemd service)
  nora token    print the app's connection addresses and token
"""


def acquire_lock():
    """Only one Nora at a time: two would both run memory jobs on the same database."""
    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    handle = open(LOCK_PATH, "a+")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.seek(0)
        pid = handle.read().strip() or "?"
        print(f"Nora is already running (pid {pid}), probably as the service.\n"
              "Chat with her in the app, or stop the service first: systemctl --user stop nora",
              file=sys.stderr)
        sys.exit(1)
    handle.truncate(0)
    handle.write(str(os.getpid()))
    handle.flush()
    return handle


def print_token():
    from nora.server.app import load_or_create_token, resolve_hosts

    config = load_config(PROJECT_ROOT / "config.yaml")
    token = load_or_create_token(config.server.token, TOKEN_PATH)
    hosts = asyncio.run(resolve_hosts(config.server.listen))
    print(f"Token: {token}\n")
    print("Server addresses (from server.listen):")
    for host in hosts:
        print(f"  http://{host}:{config.server.port}")
    browser_host = next((h for h in hosts if not h.startswith("127.")), hosts[0] if hosts else "127.0.0.1")
    print(f"\nBrowser link (saves the token): http://{browser_host}:{config.server.port}/#token={token}")


def main():
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command in ("-h", "--help", "help") or command not in ("", "serve", "token"):
        print(USAGE, end="")
        sys.exit(0 if command in ("-h", "--help", "help") else 2)
    if command == "token":
        print_token()
        return
    setup_logging()
    lock = acquire_lock()  # held for the life of the process
    try:
        asyncio.run(run(serve=command == "serve"))
    except KeyboardInterrupt:
        pass
    finally:
        lock.close()


if __name__ == "__main__":
    main()
