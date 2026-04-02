from __future__ import annotations

from dataclasses import dataclass

from nora.perception.base import PerceptionEvent


_CODING_KEYWORDS = {
    "code", "coding", "repo", "repository", "file", "files", "folder", "folders",
    "function", "class", "module", "python", "yaml", "json", "config", "debug",
    "fix", "bug", "error", "traceback", "stack", "server", "deploy", "deployment",
    "sysadmin", "shell", "command", "terminal", "log", "logs", "service", "systemd",
    "nginx", "docker", "database", "sql", "sqlite", "ollama", "git", "patch",
}


@dataclass
class TaskRoute:
    kind: str = "general"
    reason: str = ""
    use_coding_worker: bool = False
    use_vision_worker: bool = False


class TaskRouter:
    """Deterministic task router for specialist-brain dispatch."""

    def route(
        self,
        event: PerceptionEvent,
        parsed_data: dict[str, dict[str, str]],
    ) -> TaskRoute:
        text = event.content.lower()
        entity_data = parsed_data.get("entity", {})
        intent_data = parsed_data.get("intent", {})

        has_visual_input = bool(
            event.metadata.get("image_path")
            or event.metadata.get("image_paths")
            or event.metadata.get("screenshot_path")
            or event.metadata.get("screenshots")
        ) if event.metadata else False

        coding_score = 0

        if entity_data.get("files"):
            coding_score += 3
        if entity_data.get("technologies"):
            coding_score += 2

        action_type = intent_data.get("action_type", "")
        if action_type in {"shell_command", "write_file", "read_file", "multi_step"}:
            coding_score += 2

        complexity = intent_data.get("complexity", "")
        if complexity in {"moderate", "complex"}:
            coding_score += 1

        keyword_hits = sum(1 for word in _CODING_KEYWORDS if word in text)
        coding_score += min(keyword_hits, 4)

        if "```" in event.content or "/" in event.content or "\\" in event.content:
            coding_score += 1

        use_coding = coding_score >= 3
        use_vision = has_visual_input

        if use_vision and use_coding:
            return TaskRoute(
                kind="vision_then_coding",
                reason="Visual input present and request contains technical/browser-task signals.",
                use_coding_worker=True,
                use_vision_worker=True,
            )
        if use_vision:
            return TaskRoute(
                kind="vision",
                reason="Visual input present.",
                use_vision_worker=True,
            )
        if use_coding:
            return TaskRoute(
                kind="coding",
                reason=f"Technical task detected (score={coding_score}).",
                use_coding_worker=True,
            )
        return TaskRoute(kind="general", reason="No specialist worker needed.")
