from __future__ import annotations

import yaml
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class OllamaConfig:
    hosts: dict[str, str] = field(default_factory=lambda: {"local": "http://localhost:11434"})
    model_host_map: dict[str, str] = field(default_factory=dict)

    def host_for_model(self, model: str) -> str:
        host_key = self.model_host_map.get(model, "local")
        return self.hosts[host_key]


@dataclass
class MemoryConfig:
    recent_turns: int = 25
    longterm_top_k: int = 12
    embedding_model: str = "nomic-embed-text"
    db_path: str = "data/memory.db"
    chroma_path: str = "data/chroma"
    max_context_tokens: int = 8192


@dataclass
class PipelineConfig:
    max_loops: int = 12
    loop_timeout_seconds: int = 320
    parser_timeout_seconds: int = 120
    brain_timeout_seconds: int = 180


@dataclass
class TerrariumConfig:
    enabled: bool = False
    base_url: str = "http://localhost:8000"
    api_key: str = ""
    poll_interval: float = 30.0


@dataclass
class BrainsConfig:
    companion_model: str = ""
    coding_model: str = ""
    vision_model: str = ""
    enable_coding_brain: bool = False
    enable_vision_brain: bool = False
    coding_timeout_seconds: int = 180
    vision_timeout_seconds: int = 180


@dataclass
class GameConfig:
    enabled: bool = False
    base_url: str = "http://localhost:5173"
    poll_interval: float = 60.0
    strategic_review_interval: float = 300.0
    model: str = ""  # brain model override for game mode


@dataclass
class NoraConfig:
    ollama: OllamaConfig = field(default_factory=OllamaConfig)
    memory: MemoryConfig = field(default_factory=MemoryConfig)
    pipeline: PipelineConfig = field(default_factory=PipelineConfig)
    terrarium: TerrariumConfig = field(default_factory=TerrariumConfig)
    brains: BrainsConfig = field(default_factory=BrainsConfig)
    game: GameConfig = field(default_factory=GameConfig)
    action_permissions: dict[str, str] = field(default_factory=lambda: {
        "respond": "auto",
        "read_file": "auto",
        "list_directory": "auto",
        "write_file": "confirm",
        "run_command": "confirm",
        "delete_file": "deny",
    })


def load_config(config_path: str | Path = "config.yaml") -> NoraConfig:
    path = Path(config_path)
    if not path.exists():
        return NoraConfig()

    with open(path) as f:
        raw = yaml.safe_load(f) or {}

    return NoraConfig(
        ollama=OllamaConfig(**raw.get("ollama", {})),
        memory=MemoryConfig(**raw.get("memory", {})),
        pipeline=PipelineConfig(**raw.get("pipeline", {})),
        terrarium=TerrariumConfig(**raw.get("terrarium", {})),
        brains=BrainsConfig(**raw.get("brains", {})),
        game=GameConfig(**raw.get("game", {})),
        action_permissions=raw.get("action_permissions", NoraConfig().action_permissions),
    )
