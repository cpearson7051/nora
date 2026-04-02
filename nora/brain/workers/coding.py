from __future__ import annotations

import json
import logging
from typing import Any

from nora.brain.contracts import CodingAnalysis
from nora.llm.ollama_client import OllamaClient
from nora.parsers.base import PromptTemplate

logger = logging.getLogger(__name__)


class CodingWorker:
    """Specialist model for code, shell, and sysadmin analysis."""

    def __init__(
        self,
        client: OllamaClient,
        template: PromptTemplate,
        timeout_seconds: float | None = None,
    ):
        self.client = client
        self.template = template
        self.timeout_seconds = timeout_seconds

    async def analyze(
        self,
        user_input: str,
        parsed_data: str = "",
        recent_context: str = "",
        memory_context: str = "",
        relationship_context: str = "",
        working_context: str = "",
    ) -> CodingAnalysis:
        prompt = self.template.render(
            user_input=user_input,
            parsed_data=parsed_data or "None.",
            recent_context=recent_context or "None.",
            memory_context=memory_context or "None.",
            relationship_context=relationship_context or "None.",
            working_context=working_context or "None.",
        )

        response = await self.client.generate(
            model=self.template.model,
            prompt=prompt,
            system=self.template.system,
            temperature=self.template.temperature,
            max_tokens=self.template.max_tokens,
            timeout_seconds=self.timeout_seconds,
        )

        data = self._extract_json(response.text)
        return CodingAnalysis.from_dict(data, raw_response=response.text)

    def _extract_json(self, text: str) -> dict[str, Any]:
        cleaned = text.strip()
        if cleaned.startswith("```"):
            lines = [line for line in cleaned.splitlines() if not line.startswith("```")]
            cleaned = "\n".join(lines).strip()

        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            pass

        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start >= 0 and end > start:
            candidate = cleaned[start:end + 1]
            try:
                return json.loads(candidate)
            except json.JSONDecodeError:
                logger.warning("Coding worker returned invalid JSON: %s", text[:200])

        return {
            "task_kind": "coding",
            "summary": cleaned[:300] if cleaned else "Coding worker returned no analysis.",
            "facts": [],
            "recommended_actions": [],
            "risks": ["Coding worker output was not valid JSON."],
            "reply_points": [],
            "done": False,
        }
