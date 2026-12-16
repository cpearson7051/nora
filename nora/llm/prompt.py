from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from string import Template

import yaml


@dataclass
class PromptTemplate:
    """A prompt loaded from prompts/*.yaml.

    system and template both use $variable placeholders (safe_substitute, so text
    with {braces} or stray $ signs never breaks rendering).
    """

    name: str
    model: str
    temperature: float
    max_tokens: int
    system: str
    template: str = ""
    think: bool | None = None   # None = use the client default (llm.think)

    @classmethod
    def from_yaml(cls, path: str | Path) -> PromptTemplate:
        with open(path) as f:
            data = yaml.safe_load(f)
        return cls(
            name=data["name"],
            model=data.get("model", ""),
            temperature=data.get("temperature", 0.3),
            max_tokens=data.get("max_tokens", 200),
            system=data["system"],
            template=data.get("template", ""),
            think=data.get("think"),
        )

    def render(self, **kwargs) -> str:
        return Template(self.template).safe_substitute(**kwargs)

    def render_system(self, **kwargs) -> str:
        return Template(self.system).safe_substitute(**kwargs)
