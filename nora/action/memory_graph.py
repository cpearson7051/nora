from __future__ import annotations

import logging
from typing import Any

from nora.action.base import ActionHandler, ActionResult
from nora.action.safety import SafetyGate
from nora.config import MemoryConfig
from nora.memory.graph import GraphMemory
from nora.memory.graph_longterm import GraphLongTermMemory

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Tool schemas (extended into BRAIN_TOOLS by main.py when graph is enabled)
# ---------------------------------------------------------------------------

MEMORY_GRAPH_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "save_memory",
            "description": (
                "Save a stable fact about a person, project, preference, place, or other entity. "
                "Use when the user shares information worth remembering long-term — names, "
                "preferences, projects, goals, or relationships."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "entity_type": {
                        "type": "string",
                        "description": (
                            "One of: person, project, preference, fact, event, place, "
                            "organisation, concept, skill, media, goal, style, self_knowledge, system."
                        ),
                    },
                    "subject": {
                        "type": "string",
                        "description": "Short stable name (e.g. 'Chris', 'Nora', 'local-first AI').",
                    },
                    "description": {
                        "type": "string",
                        "description": "Human-readable description of what this entity is.",
                    },
                    "aliases": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Other names this entity goes by.",
                    },
                    "tags": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Free-form tags for filtering and grouping.",
                    },
                    "importance": {
                        "type": "number",
                        "description": "0.0 to 1.0. Default 0.5. Bump for things that matter.",
                    },
                },
                "required": ["entity_type", "subject"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "link_memory",
            "description": (
                "Connect two entities with a typed relationship. "
                "Use when the user explicitly states or strongly implies a relationship "
                "(e.g. 'I work on Nora', 'Nora uses Ollama')."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "source": {
                        "type": "string",
                        "description": "Subject name of the source entity.",
                    },
                    "relation_type": {
                        "type": "string",
                        "description": (
                            "Relationship label, e.g. works_on, uses, prefers, has_goal, "
                            "lives_in, works_at, friend_of, knows."
                        ),
                    },
                    "target": {
                        "type": "string",
                        "description": "Subject name of the target entity.",
                    },
                    "confidence": {
                        "type": "number",
                        "description": "0.0 to 1.0. Default 0.8.",
                    },
                },
                "required": ["source", "relation_type", "target"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_memory",
            "description": (
                "Search remembered entities by meaning. "
                "Use when the user asks broad memory questions ('what do you know about X?', "
                "'remember anything about Y?'). Returns related entities and their connections."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Natural-language query. Free-form text works fine.",
                    },
                    "entity_type": {
                        "type": "string",
                        "description": "Optional filter to one entity type.",
                    },
                    "hops": {
                        "type": "integer",
                        "description": "How far to traverse (1 default, 2 for broad questions).",
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "explore_memory",
            "description": (
                "Show what is known about a specific named subject. "
                "Use for 'what do you know about Chris?' or 'how is X connected to Y?' style questions."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "subject": {
                        "type": "string",
                        "description": "The exact subject or alias to explore.",
                    },
                    "hops": {
                        "type": "integer",
                        "description": "How far to traverse from this subject (1 default).",
                    },
                },
                "required": ["subject"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_memory",
            "description": (
                "Correct or extend an existing memory. "
                "Use when the user clarifies, corrects, or adds detail to something already known."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "subject": {
                        "type": "string",
                        "description": "Subject of the entity to update.",
                    },
                    "description": {
                        "type": "string",
                        "description": "New description (or addition, when merge=true).",
                    },
                    "tags": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Tags to add (merge=true) or replace (merge=false).",
                    },
                    "importance": {"type": "number"},
                    "merge": {
                        "type": "boolean",
                        "description": "If true (default), append/merge fields. If false, replace.",
                    },
                },
                "required": ["subject"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "forget_memory",
            "description": (
                "Delete an entity and all its relations. "
                "Use only when the user explicitly asks to forget something. "
                "This action requires confirmation by default."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "subject": {
                        "type": "string",
                        "description": "Subject of the entity to forget.",
                    },
                    "forget_relations": {
                        "type": "boolean",
                        "description": "Always true in effect (relations cascade with entity).",
                    },
                },
                "required": ["subject"],
            },
        },
    },
]


# Action types that auto-confirm (low risk).
SAFE_ACTIONS = ("save_memory", "search_memory", "link_memory", "explore_memory")
# Action types that always require confirmation.
DESTRUCTIVE_ACTIONS = ("update_memory", "forget_memory")


# ---------------------------------------------------------------------------
# Sensitivity detection
# ---------------------------------------------------------------------------

# Conservative keyword list — false negatives are preferable to false positives.
# Match-on-substring against the lowercased blob of subject + description + tags + aliases.
_SENSITIVE_KEYWORDS: tuple[str, ...] = (
    "password", "passcode", "api key", "api_key",
    "auth token", "bearer token", "access token", "refresh token",
    "private key", "ssh key", "secret",
    "credential",
    "ssn", "social security",
    "credit card", "card number", "cvv",
    "bank account", "routing number",
    "home address",
    "diagnosis", "medication", "prescription", "medical record",
    "mental health", "psychiatric",
)


def _detect_sensitive(*texts: str) -> str | None:
    """Return the first matched sensitive keyword (lowercase) or None."""
    blob = " ".join(t.lower() for t in texts if t)
    for kw in _SENSITIVE_KEYWORDS:
        if kw in blob:
            return kw
    return None


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------

class _MemoryActionBase(ActionHandler):
    def __init__(
        self,
        graph: GraphMemory,
        graph_longterm: GraphLongTermMemory | None,
        safety: SafetyGate,
        config: MemoryConfig,
    ):
        self.graph = graph
        self.graph_longterm = graph_longterm
        self.safety = safety
        self.config = config

    @staticmethod
    def _args(raw_args: Any) -> dict:
        return raw_args if isinstance(raw_args, dict) else {}


class SaveMemoryAction(_MemoryActionBase):
    action_type = "save_memory"

    async def execute(self, raw_args: Any = None, **_) -> ActionResult:
        args = self._args(raw_args)
        entity_type = (args.get("entity_type") or "").strip().lower()
        subject = (args.get("subject") or "").strip()
        description = (args.get("description") or "").strip()
        aliases = list(args.get("aliases") or [])
        tags = list(args.get("tags") or [])
        importance = float(args.get("importance") or 0.5)

        if not entity_type or not subject:
            return ActionResult(
                self.action_type, False,
                "save_memory: 'entity_type' and 'subject' are required.",
            )

        if self.config.sensitive_memory_requires_confirm:
            kw = _detect_sensitive(
                subject, description, " ".join(aliases), " ".join(tags)
            )
            if kw:
                desc = f"sensitive memory ({kw}): [{entity_type}] {subject}"
                ok = await self.safety.check("save_memory_sensitive", desc)
                if not ok:
                    return ActionResult(
                        self.action_type, False,
                        f"Refused: '{kw}' looks sensitive — user did not confirm.",
                    )

        try:
            entity = await self.graph.save_entity(
                entity_type=entity_type,
                subject=subject,
                description=description,
                aliases=aliases,
                tags=tags,
                importance=importance,
                source="live",
            )
        except ValueError as e:
            return ActionResult(self.action_type, False, f"save_memory error: {e}")

        return ActionResult(
            self.action_type, True,
            f"Saved [{entity['entity_type']}] {entity['subject']} (#{entity['id']})",
        )


class LinkMemoryAction(_MemoryActionBase):
    action_type = "link_memory"

    async def execute(self, raw_args: Any = None, **_) -> ActionResult:
        args = self._args(raw_args)
        source_subject = (args.get("source") or "").strip()
        target_subject = (args.get("target") or "").strip()
        relation_type = (args.get("relation_type") or "").strip()
        confidence = float(args.get("confidence") or 0.8)

        if not source_subject or not target_subject or not relation_type:
            return ActionResult(
                self.action_type, False,
                "link_memory: source, target, and relation_type are required.",
            )

        if self.config.sensitive_memory_requires_confirm:
            kw = _detect_sensitive(source_subject, target_subject, relation_type)
            if kw:
                desc = f"sensitive link ({kw}): {source_subject} -[{relation_type}]-> {target_subject}"
                ok = await self.safety.check("link_memory_sensitive", desc)
                if not ok:
                    return ActionResult(
                        self.action_type, False,
                        f"Refused: '{kw}' looks sensitive — user did not confirm.",
                    )

        source = await self.graph.find_entity(source_subject)
        if source is None:
            source = await self._auto_create_placeholder(source_subject)
        if source is None:
            return ActionResult(
                self.action_type, False,
                f"Source '{source_subject}' is unknown — call save_memory for it first.",
            )

        target = await self.graph.find_entity(target_subject)
        if target is None:
            target = await self._auto_create_placeholder(target_subject)
        if target is None:
            return ActionResult(
                self.action_type, False,
                f"Target '{target_subject}' is unknown — call save_memory for it first.",
            )

        try:
            rel = await self.graph.add_relation(
                source["id"], target["id"], relation_type,
                confidence=confidence, source="live",
            )
        except ValueError as e:
            return ActionResult(self.action_type, False, f"link_memory error: {e}")

        return ActionResult(
            self.action_type, True,
            f"Linked: {source['subject']} --[{rel['relation_label']}]--> {target['subject']}",
        )

    async def _auto_create_placeholder(self, subject: str) -> dict | None:
        """Create a minimal `concept` placeholder for subjects that look proper."""
        if not subject or len(subject) < 2:
            return None
        # Only auto-create when the subject looks like a proper noun or named thing.
        if not (subject[0].isupper() or " " in subject):
            return None
        try:
            return await self.graph.save_entity(
                entity_type="concept",
                subject=subject,
                description="",
                source="live",
                confidence=0.6,
            )
        except ValueError:
            return None


class SearchMemoryAction(_MemoryActionBase):
    action_type = "search_memory"

    async def execute(self, raw_args: Any = None, **_) -> ActionResult:
        args = self._args(raw_args)
        query = (args.get("query") or "").strip()
        entity_type = (args.get("entity_type") or "").strip().lower() or None
        hops = int(args.get("hops") or self.config.graph_recall_hops)

        if not query:
            return ActionResult(self.action_type, False, "search_memory: 'query' is required.")
        if self.graph_longterm is None:
            return ActionResult(
                self.action_type, False,
                "search_memory: graph recall is not configured.",
            )

        try:
            result = await self.graph_longterm.search(
                query, hops=hops, entity_type=entity_type,
            )
        except Exception as e:
            logger.warning("search_memory failed: %s", e)
            return ActionResult(self.action_type, False, f"search_memory error: {e}")

        if not result.get("seeds"):
            return ActionResult(
                self.action_type, True,
                f"No memories matching '{query}'.",
            )
        return ActionResult(self.action_type, True, result["context"])


class ExploreMemoryAction(_MemoryActionBase):
    action_type = "explore_memory"

    async def execute(self, raw_args: Any = None, **_) -> ActionResult:
        args = self._args(raw_args)
        subject = (args.get("subject") or "").strip()
        hops = int(args.get("hops") or 1)

        if not subject:
            return ActionResult(self.action_type, False, "explore_memory: 'subject' is required.")

        entity = await self.graph.find_entity(subject)
        if entity is None:
            return ActionResult(
                self.action_type, True,
                f"I don't have memory of '{subject}' yet.",
            )

        relations = await self.graph.get_neighbors(entity["id"], hops=hops, limit=25)
        await self.graph.touch_entities([entity["id"]])

        header = f"[{entity['entity_type']}] {entity['subject']}"
        desc = entity.get("description") or "(no description)"
        if not relations:
            return ActionResult(
                self.action_type, True,
                f"{header}: {desc}\n(no connections yet)",
            )

        seen_neighbor_ids: set[int] = set()
        neighbors: list[dict] = []
        for r in relations:
            nb = r.get("neighbor")
            if nb and nb["id"] not in seen_neighbor_ids:
                seen_neighbor_ids.add(nb["id"])
                neighbors.append(nb)

        if self.graph_longterm is not None:
            ctx = self.graph_longterm._format_context([entity], neighbors, relations)
        else:
            ctx = self._format_minimal(entity, relations)

        return ActionResult(self.action_type, True, ctx)

    @staticmethod
    def _format_minimal(entity: dict, relations: list[dict]) -> str:
        lines = [f"- [{entity['entity_type']}] {entity['subject']}: "
                 f"{entity.get('description') or '(no description)'}"]
        if relations:
            lines.append("  Connections:")
            for r in relations:
                src = entity["subject"] if r["direction"] == "outgoing" else r["neighbor"]["subject"]
                tgt = r["neighbor"]["subject"] if r["direction"] == "outgoing" else entity["subject"]
                lines.append(f"  - {src} --[{r['relation_label']}]--> {tgt}")
        return "\n".join(lines)


class UpdateMemoryAction(_MemoryActionBase):
    action_type = "update_memory"

    async def execute(self, raw_args: Any = None, **_) -> ActionResult:
        args = self._args(raw_args)
        subject = (args.get("subject") or "").strip()
        if not subject:
            return ActionResult(self.action_type, False, "update_memory: 'subject' is required.")

        entity = await self.graph.find_entity(subject)
        if entity is None:
            return ActionResult(
                self.action_type, False,
                f"update_memory: no entity matches '{subject}'.",
            )

        merge = bool(args.get("merge", True))
        structural: dict[str, Any] = {}

        if "description" in args and args["description"] is not None:
            new_desc = str(args["description"]).strip()
            if merge and entity.get("description"):
                merged = f"{entity['description']}\n{new_desc}".strip()
                cap = self.config.entity_description_max_chars
                if len(merged) > cap:
                    return ActionResult(
                        self.action_type, False,
                        f"update_memory: merged description would exceed {cap} chars. "
                        "Pass merge=false to replace, or shorten the addition.",
                    )
                structural["description"] = merged
            else:
                structural["description"] = new_desc

        if isinstance(args.get("tags"), list):
            new_tags = [str(t) for t in args["tags"]]
            if merge:
                seen = []
                for t in [*(entity.get("tags") or []), *new_tags]:
                    if t not in seen:
                        seen.append(t)
                structural["tags"] = seen
            else:
                structural["tags"] = new_tags

        if "importance" in args:
            structural["importance"] = float(args["importance"])
        if "confidence" in args:
            structural["confidence"] = float(args["confidence"])

        if not structural:
            return ActionResult(self.action_type, False, "update_memory: nothing to update.")

        try:
            updated = await self.graph.update_entity(entity["id"], structural=structural)
        except ValueError as e:
            return ActionResult(self.action_type, False, f"update_memory error: {e}")

        return ActionResult(
            self.action_type, True,
            f"Updated [{updated['entity_type']}] {updated['subject']}.",
        )


class ForgetMemoryAction(_MemoryActionBase):
    action_type = "forget_memory"

    async def execute(self, raw_args: Any = None, **_) -> ActionResult:
        args = self._args(raw_args)
        subject = (args.get("subject") or "").strip()
        if not subject:
            return ActionResult(self.action_type, False, "forget_memory: 'subject' is required.")

        entity = await self.graph.find_entity(subject)
        if entity is None:
            return ActionResult(
                self.action_type, False,
                f"forget_memory: no entity matches '{subject}'.",
            )

        relations = await self.graph.get_relations(entity["id"], current_only=False)
        ok = await self.graph.delete_entity(entity["id"])
        if not ok:
            return ActionResult(
                self.action_type, False,
                f"forget_memory: failed to delete '{subject}'.",
            )

        return ActionResult(
            self.action_type, True,
            f"Forgot [{entity['entity_type']}] {entity['subject']} "
            f"({len(relations)} relation(s) removed).",
        )


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

def create_memory_handlers(
    graph: GraphMemory,
    graph_longterm: GraphLongTermMemory | None,
    safety: SafetyGate,
    config: MemoryConfig,
) -> dict[str, ActionHandler]:
    """Return all six memory-graph action handlers, ready for registration."""
    return {
        "save_memory":   SaveMemoryAction(graph, graph_longterm, safety, config),
        "link_memory":   LinkMemoryAction(graph, graph_longterm, safety, config),
        "search_memory": SearchMemoryAction(graph, graph_longterm, safety, config),
        "explore_memory": ExploreMemoryAction(graph, graph_longterm, safety, config),
        "update_memory": UpdateMemoryAction(graph, graph_longterm, safety, config),
        "forget_memory": ForgetMemoryAction(graph, graph_longterm, safety, config),
    }
