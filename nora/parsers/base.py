from __future__ import annotations

import logging
import yaml
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from string import Template

from nora.llm.ollama_client import OllamaClient, LLMResponse

logger = logging.getLogger(__name__)


@dataclass
class PromptTemplate:
    """A loaded prompt template from YAML."""

    name: str
    model: str
    temperature: float
    max_tokens: int
    output_format: str      # 'kv' or 'text'
    system: str
    template: str

    @classmethod
    def from_yaml(cls, path: str | Path) -> PromptTemplate:
        with open(path) as f:
            data = yaml.safe_load(f)
        return cls(
            name=data["name"],
            model=data["model"],
            temperature=data.get("temperature", 0.3),
            max_tokens=data.get("max_tokens", 200),
            output_format=data.get("output_format", "kv"),
            system=data["system"],
            template=data["template"],
        )

    def render(self, **kwargs) -> str:
        """Render the template with the given variables.
        Uses $variable syntax (safe_substitute) so content with {braces} won't break."""
        return Template(self.template).safe_substitute(**kwargs)


def parse_kv_output(text: str) -> dict[str, str]:
    """Parse key:value output from a small model.

    Handles variations like:
        key: value
        key:value
        key : value
        KEY: value
    """
    result = {}
    for line in text.strip().splitlines():
        line = line.strip()
        if not line or ":" not in line:
            continue
        key, _, value = line.partition(":")
        key = key.strip().lower().replace(" ", "_")
        value = value.strip()
        if key and value:
            result[key] = value
    return result


class Parser(ABC):
    """Base class for all parsers."""

    name: str = "base"

    def __init__(
        self,
        client: OllamaClient,
        prompt_template: PromptTemplate,
        timeout_seconds: float | None = None,
    ):
        self.client = client
        self.template = prompt_template
        self.timeout_seconds = timeout_seconds

    async def parse(self, input_text: str, source: str = "cli", **extra_context) -> dict[str, str]:
        """Run the parser and return key:value results."""
        prompt = self.template.render(input=input_text, source=source, **extra_context)

        response = await self.client.generate(
            model=self.template.model,
            prompt=prompt,
            system=self.template.system,
            temperature=self.template.temperature,
            max_tokens=self.template.max_tokens,
            timeout_seconds=self.timeout_seconds,
        )

        logger.debug("[%s] Raw output: %s", self.name, response.text)

        if self.template.output_format == "kv":
            return parse_kv_output(response.text)
        else:
            return {"text": response.text}
