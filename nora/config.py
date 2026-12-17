from __future__ import annotations

import dataclasses
import logging
import yaml
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)


@dataclass
class NoraIdentity:
    owner_name: str = "your user"     # the person who runs Nora; used in prompts


@dataclass
class LLMConfig:
    chat_url: str = "http://127.0.0.1:8081"   # OpenAI-compatible server (llama-server)
    chat_model: str = ""                      # sent as "model"; llama-server ignores it
    embed_url: str = ""                       # optional /v1/embeddings server; blank = keyword search
    embed_model: str = "nomic-embed-text-v1.5"
    embed_query_prefix: str = "search_query: "
    embed_document_prefix: str = "search_document: "
    think: bool = False                       # default thinking mode for calls that don't set it
    max_prompt_tokens: int = 6000             # keep below the server's --ctx-size minus reply room


@dataclass
class MemoryConfig:
    recent_turns: int = 25
    longterm_top_k: int = 6
    min_similarity: float = 0.55              # embeddings mode only
    db_path: str = "data/memory.db"


@dataclass
class BackgroundConfig:
    consolidate_after_idle_seconds: int = 300  # quiet time before memory consolidation runs
    verify_memories: bool = True               # second call checks each extracted memory
    personality_min_new_memories: int = 5
    decay_interval_seconds: int = 3600


@dataclass
class PipelineConfig:
    max_loops: int = 12
    loop_timeout_seconds: int = 320
    brain_timeout_seconds: int = 180


@dataclass
class TerrariumConfig:
    enabled: bool = False
    base_url: str = "http://localhost:8000"
    api_key: str = ""
    poll_interval: float = 30.0


@dataclass
class BrainsConfig:
    # Optional coding specialist: a second model call per technical request.
    enable_coding_brain: bool = False
    coding_timeout_seconds: int = 180


@dataclass
class ServerConfig:
    # Chat server for the Nora app (and a browser). `nora serve` always runs it;
    # plain `nora` runs it alongside the terminal only when enabled.
    enabled: bool = False
    listen: list[str] = field(default_factory=lambda: ["127.0.0.1"])  # "tailscale" = this machine's Tailscale IPv4
    port: int = 8790
    token: str = ""                          # empty: generated once and kept in data/app-token
    approval_timeout_seconds: int = 120      # unanswered approval requests are denied
    gpu_watchdog_state_dir: str = "~/.local/state/gpu-watchdog"


@dataclass
class DiscordConfig:
    # Moderation watch for Discord servers: alerts on joins and abuse, buttons to act. See README.
    enabled: bool = False
    token: str = ""                          # empty: read from data/discord-token
    guild_ids: list[int] = field(default_factory=list)          # empty: every server the bot is in
    alert_channel_id: int = 0                # 0: DM the moderators instead
    moderator_ids: list[int] = field(default_factory=list)      # empty: each server's owner
    ignore_channel_ids: list[int] = field(default_factory=list)
    rules: str = ""                          # your server rules, given to the abuse check
    alert_joins: bool = True                 # every join; off: only new accounts and raids
    new_account_days: float = 7
    raid_joins: int = 5                      # this many joins ...
    raid_window_seconds: float = 60          # ... within this many seconds is a raid
    flood_repeats: int = 4
    flood_window_seconds: float = 30
    mass_mentions: int = 5
    check_messages: bool = True              # the abuse check (one 9B call per batch)
    check_interval_seconds: float = 60
    check_batch_max: int = 20
    alert_min_severity: int = 2              # 1 rude, 2 needs a moderator, 3 urgent
    timeout_minutes: int = 60


@dataclass
class NoraConfig:
    nora: NoraIdentity = field(default_factory=NoraIdentity)
    llm: LLMConfig = field(default_factory=LLMConfig)
    memory: MemoryConfig = field(default_factory=MemoryConfig)
    background: BackgroundConfig = field(default_factory=BackgroundConfig)
    pipeline: PipelineConfig = field(default_factory=PipelineConfig)
    terrarium: TerrariumConfig = field(default_factory=TerrariumConfig)
    brains: BrainsConfig = field(default_factory=BrainsConfig)
    server: ServerConfig = field(default_factory=ServerConfig)
    discord: DiscordConfig = field(default_factory=DiscordConfig)
    action_permissions: dict[str, str] = field(default_factory=lambda: {
        "read_file": "auto",
        "list_directory": "auto",
        "write_file": "confirm",
        "run_command": "confirm",
        "delete_file": "deny",
    })


def _section(cls, raw: dict | None, name: str):
    """Build a config section, ignoring (and logging) keys it doesn't know."""
    raw = raw or {}
    known = {f.name for f in dataclasses.fields(cls)}
    unknown = sorted(set(raw) - known)
    if unknown:
        logger.warning("config.yaml [%s]: ignoring unknown keys %s", name, unknown)
    return cls(**{k: v for k, v in raw.items() if k in known})


def load_config(config_path: str | Path = "config.yaml") -> NoraConfig:
    path = Path(config_path)
    if not path.exists():
        return NoraConfig()

    with open(path) as f:
        raw = yaml.safe_load(f) or {}

    for legacy in ("ollama",):
        if legacy in raw:
            logger.warning("config.yaml: the [%s] section is no longer used; see config.example.yaml", legacy)

    return NoraConfig(
        nora=_section(NoraIdentity, raw.get("nora"), "nora"),
        llm=_section(LLMConfig, raw.get("llm"), "llm"),
        memory=_section(MemoryConfig, raw.get("memory"), "memory"),
        background=_section(BackgroundConfig, raw.get("background"), "background"),
        pipeline=_section(PipelineConfig, raw.get("pipeline"), "pipeline"),
        terrarium=_section(TerrariumConfig, raw.get("terrarium"), "terrarium"),
        brains=_section(BrainsConfig, raw.get("brains"), "brains"),
        server=_section(ServerConfig, raw.get("server"), "server"),
        discord=_section(DiscordConfig, raw.get("discord"), "discord"),
        action_permissions=raw.get("action_permissions") or NoraConfig().action_permissions,
    )
