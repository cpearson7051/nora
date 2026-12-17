from __future__ import annotations

import logging
import re
import time

from nora.perception.base import PerceptionEvent, is_owner_source
from nora.events import EventBus
from nora.brain.router import TaskRouter
from nora.brain.workers.coding import CodingWorker
from nora.coalescer.coalescer import Coalescer
from nora.brain.brain import Brain, BrainAction, Conversation
from nora.action.base import ActionHandler
from nora.action.safety import SafetyGate
from nora.action.output_router import OutputRouter
from nora.memory.working import WorkingMemory
from nora.memory.recent import RecentMemory
from nora.memory.relationship import RelationshipMemory
from nora.brainstem.budget import BudgetManager
from nora.brainstem.goals import GoalTracker
from nora import ui

logger = logging.getLogger(__name__)

# Detects a reply that announced a file/system action but didn't call a tool
# ("Let me check the prompts folder."). It needs both an action phrase and a
# file-ish object in the same sentence, so chat like "I'll see you tomorrow"
# or "I'll check in later" doesn't trigger it.
_TOOL_INTENT_RE = re.compile(
    r"\b(?:let me|i'?ll|i will)\s+(?:check|look (?:at|in|through|into)|list|read|open|run|search|grep|cat)\b"
    r"[^.!?\n]{0,60}?"
    r"(?:\b(?:files?|folders?|director(?:y|ies)|dir|repo(?:sitory)?|logs?|config|command|path|contents"
    r"|containers?|docker|process(?:es)?|services?|status|disks?|gpu|ports?)\b"
    r"|\S+/\S*"
    r"|\b[\w-]+\.(?:py|ya?ml|json|md|txt|toml|log|sh|cfg|ini|conf)\b)",
    re.IGNORECASE,
)

TOOL_NUDGE = (
    "(system) You said you'd do that but didn't call a tool. "
    "Call the tool now instead of describing it."
)

# Detects a reply that gives results as if a command ran when no tool ran this turn:
# "Running it now: Total: 28.4% …". Models copy earlier answers from the history, so a
# made-up one tends to repeat (and repeat its numbers). Checked against 400 chat replies
# from the A/B runs with no false alarms.
_OUTPUT_LINE_RE = re.compile(
    r"^\s*[%*-]?\s*(?:total|cpu\s?\d*|%cpu\d*|ram|mem(?:ory)?|swap|gpu\s?\d*|vram|load(?: average)?|disk|uptime"
    r"|temp(?:erature)?)(?:\s+\w+)?\s*[:=]\s*[\d.]+\s*(?:%|[GMK]i?B?|°C|C\b|/)",
    re.IGNORECASE | re.MULTILINE,
)
_RAN_CLAIM_RE = re.compile(
    r"\b(?:ran it(?! by)|running (?:it|the command|that)(?: (?:now|again))?(?=\s*[:.!—-]|\s*$)"
    r"|i ran (?:it|the|that)|i(?:'ve| have) (?:run|executed) (?:it|the|that)|i (?:just )?executed"
    r"|here'?s the (?:real |actual )?(?:output|result)|(?:actual |the )?tool call result|fresh numbers|real numbers from)\b",
    re.IGNORECASE,
)

MADE_UP_NUDGE = (
    "(system) Nothing ran: you gave results without calling a tool. "
    "Call the tool now and answer from its output."
)


def looks_like_made_up_output(text: str) -> bool:
    return bool(_RAN_CLAIM_RE.search(text) or _OUTPUT_LINE_RE.search(text))


class Orchestrator:
    """Main pipeline: context → brain (one call per step) → actions → loop."""

    def __init__(
        self,
        coalescer: Coalescer,
        brain: Brain,
        action_handlers: dict[str, ActionHandler],
        safety: SafetyGate,
        working_memory: WorkingMemory,
        recent_memory: RecentMemory,
        relationship_memory: RelationshipMemory,
        budget: BudgetManager,
        output_router: OutputRouter | None = None,
        task_router: TaskRouter | None = None,
        coding_worker: CodingWorker | None = None,
        events: EventBus | None = None,
    ):
        self.coalescer = coalescer
        self.brain = brain
        self.action_handlers = action_handlers
        self.safety = safety
        self.working = working_memory
        self.recent = recent_memory
        self.relationships = relationship_memory
        self.budget = budget
        self.goals = GoalTracker()
        self.router = output_router or OutputRouter()
        self.task_router = task_router or TaskRouter()
        self.coding_worker = coding_worker
        self.events = events
        self._source = "cli"
        self.last_activity = time.monotonic()
        self._model_calls = 0
        self._first_token_at: float | None = None
        # Tool calls made while answering the current message, saved with its reply.
        self._turn_tools: list[dict] = []
        self._turn_reply_id: int | None = None

    def _emit(self, type: str, **data):
        if self.events:
            self.events.emit(type, **data)

    def idle_seconds(self) -> float:
        return time.monotonic() - self.last_activity

    async def process_user(self, event: PerceptionEvent):
        """Handle one incoming message: usually a single brain call."""
        logger.info("Processing event from %s: %s", event.source, event.content[:80])
        started_at = self.last_activity = time.monotonic()
        self._source = event.source
        self._model_calls = 0
        self._first_token_at = None
        self._emit("user", source=event.source, text=event.content)
        self._emit("state", state="thinking", source=event.source, detail="")

        entity = event.metadata.get("author_name", "user") if event.metadata else "user"
        if entity == "user" and not is_owner_source(event.source):
            entity = event.source  # fallback: use source as entity

        self.working.start_task(event.content)
        self.budget.start()
        self._turn_tools = []
        self._turn_reply_id = None

        try:
            sections, history = await self.coalescer.gather(
                user_input=event.content,
                working=self.working,
                entity=entity,
                source=event.source,
                goal_context=self.goals.get_active_context(),
            )
            await self.recent.add("user", event.content, event.source)
            await self.relationships.record_interaction(entity)
            memories = [
                line[2:] for line in sections.get("memory_context", "").splitlines() if line.startswith("- ")
            ]
            self._emit("memories", source=event.source, items=memories)

            if self.coding_worker:
                sections["specialist_context"] = await self._maybe_run_coding_worker(event, history)

            convo = self.brain.start(sections, history, event.content)
            await self._run_loop(convo, ui.nora_prefix)
            if self._turn_tools and self._turn_reply_id is not None:
                await self.recent.attach_tools(self._turn_reply_id, self._turn_tools)

        except Exception as e:
            logger.error("Pipeline error: %s", e, exc_info=True)
            ui.error(f"Error: {e}")
            self._emit("error", source=event.source, message=str(e))
        finally:
            self.working.finish_task()
            self.last_activity = time.monotonic()
            wait = (self._first_token_at - started_at) if self._first_token_at else None
            self._emit(
                "done", source=event.source, model_calls=self._model_calls,
                wait_ms=round(wait * 1000) if wait is not None else None,
                total_ms=round((self.last_activity - started_at) * 1000),
            )
            self._emit("state", state="idle", source=event.source, detail="")

    async def _maybe_run_coding_worker(self, event: PerceptionEvent, history: list[dict]) -> str:
        """Optional second model call for technical requests (brains.enable_coding_brain)."""
        route = self.task_router.route(event, {})
        self.working.set_route(route.kind, route.reason)
        if not route.use_coding_worker:
            return ""
        recent = "\n".join(f"{t['role']}: {t['content']}" for t in history[-6:])
        analysis = await self.coding_worker.analyze(user_input=event.content, recent_context=recent)
        self.working.set_specialist_context("coding", analysis.to_context_string())
        return self.working.specialist_context_string()

    async def _run_loop(self, convo: Conversation, prefix) -> None:
        """Brain → actions, repeated while tools ran and need a follow-up reply."""
        nudged = False
        while self.budget.tick():
            actions, response = await self._stream(convo, prefix)

            needs_loop = await self._execute_actions(actions, convo)

            text_only = (
                not needs_loop
                and not nudged
                and response is not None
                and response.text
                and not response.tool_calls
            )
            if text_only and not self._turn_tools and looks_like_made_up_output(response.text):
                logger.info("Reply gave results with no tool run; dropping it from history and nudging once")
                if self._turn_reply_id is not None:
                    await self.recent.forget(self._turn_reply_id)
                    self._turn_reply_id = None
                self._emit("notice", source=self._source, severity=1,
                           text="Those numbers didn't come from a command. Asking Nora to actually run it.")
                convo.add_user(MADE_UP_NUDGE)
                nudged = True
            elif text_only and _TOOL_INTENT_RE.search(response.text):
                logger.info("Reply announced a tool action without calling one; nudging once")
                convo.add_user(TOOL_NUDGE)
                nudged = True
            elif not needs_loop:
                break

            self.working.increment_loop()

    async def _stream(self, convo: Conversation, prefix):
        """One brain call, streamed to the terminal and to event listeners."""
        started = False
        source = self._source
        self._model_calls += 1

        async def on_token(token: str):
            nonlocal started
            if not started:
                prefix()
                started = True
                if self._first_token_at is None:
                    self._first_token_at = time.monotonic()
                self._emit("state", state="talking", source=source, detail="")
            ui.write_token(token)
            self._emit("token", source=source, text=token)

        actions, response = await self.brain.stream(convo, on_token)
        if started:
            ui.newline()
        return actions, response

    async def process_goal_step(self, goal_id: str):
        """Take a single autonomous step toward a goal (one brain call)."""
        goal = self.goals.get_goal(goal_id)
        if not goal or goal.status != "active":
            return

        logger.info("Goal step %s [%d/%d]: %s", goal.id, len(goal.steps) + 1, goal.max_steps, goal.description[:60])
        self._source = "cli"
        self._model_calls = 0
        self._first_token_at = None
        owner = self.coalescer.owner

        try:
            sections, history = await self.coalescer.gather(
                user_input=goal.description,
                working=self.working,
                entity="user",
                source="cli",
                goal_context=goal.to_context_string(),
            )
            convo = self.brain.start(
                sections,
                history,
                f"(Autonomous goal step, not a message from {owner}.) Continue the active goal: "
                "do the next unchecked checklist item with a tool call, and check items off as they're done.",
            )

            self._emit("state", state="thinking", source="goal", detail=goal.description[:80])
            actions, _ = await self._stream(convo, ui.nora_goal_prefix)

            results = await self._execute_actions(actions, convo, collect=True)
            for action in actions:
                if action.action.startswith("_"):
                    continue
                summary = results.get(action.call_id, action.content[:200])
                goal.record_step(action.action, summary[:200])

            if goal.is_stuck():
                ui.goal_paused(goal.stuck_reason)

        except Exception as e:
            logger.error("Goal step error: %s", e, exc_info=True)
            goal.pause(f"Error: {e}")
            self._emit("error", source="goal", message=str(e))
        finally:
            self._emit("state", state="idle", source="goal", detail="")

    async def _execute_actions(self, actions: list[BrainAction], convo: Conversation, collect: bool = False):
        """Execute brain actions, adding a tool result to convo for every tool call.

        Returns needs_loop (whether the brain should be called again to follow up),
        or with collect=True a {call_id: output} dict.
        """
        needs_loop = False
        outputs: dict[str, str] = {}

        def result(action: BrainAction, output: str, loop: bool):
            nonlocal needs_loop
            convo.add_tool_result(action.call_id, output)
            outputs[action.call_id] = output
            needs_loop = needs_loop or loop
            self._turn_tools.append({"name": action.action, "arguments": action.raw_args, "output": output})

        for action in actions:
            if action.action == "_streamed_respond":
                # Already shown on the console; store it and send it to external platforms.
                self._turn_reply_id = await self.recent.add("assistant", action.content, self._source)
                await self.router.send(self._source, action.content)
                self._emit("reply", source=self._source, text=action.content)
                continue

            if action.action == "set_goal":
                checklist = action.raw_args.get("checklist", []) or []
                goal = self.goals.create_goal(
                    action.content, action.raw_args.get("max_steps", 50), checklist=checklist,
                )
                ui.goal_created(goal.description)
                for i, item in enumerate(checklist):
                    ui.checklist_pending(i, item)
                result(action, f"Goal set: {goal.description} (id={goal.id}, {len(checklist)} checklist items)", False)
                continue

            if action.action in ("check_item", "complete_goal"):
                goal = self.goals.active_goal
                if not goal:
                    logger.info("Ignored %s: no active goal", action.action)
                    result(action, "No active goal.", False)
                    continue
                if action.action == "complete_goal":
                    self.goals.complete_active_goal()
                    ui.goal_completed(action.content or "Goal completed.")
                    result(action, action.content or "Goal completed.", False)
                    continue
                index = action.raw_args.get("index", 0)
                label = goal.checklist[index].label if isinstance(index, int) and 0 <= index < len(goal.checklist) else "?"
                if action.raw_args.get("skip", False):
                    goal.skip_item(index)
                    ui.checklist_skipped(index, label)
                    verb = "Skipped"
                else:
                    goal.check_item(index)
                    ui.checklist_done(index, label)
                    verb = "Checked"
                result(action, f"{verb} item {index}: {label} ({goal.checklist_progress()})", False)
                continue

            handler = self.action_handlers.get(action.action)
            if not handler:
                logger.warning("Unknown tool: %s", action.action)
                result(action, f"Error: there is no tool called {action.action}.", True)
                continue

            description = self._describe_action(action)
            if not await self.safety.check(action.action, description, source=self._source):
                self.working.add_action_result(action.action, "Denied by user", success=False)
                self._emit("tool", source=self._source, name=action.action, description=description,
                           success=False, denied=True, output="")
                result(action, "The user denied this action.", True)
                continue

            self._emit("state", state="tool", source=self._source, detail=description)
            outcome = await handler.execute(content=action.content, path=action.path, command=action.command)
            if outcome.output:
                ui.tool_header(action.action.replace("_", " "), is_error=not outcome.success)
                ui.tool_output(outcome.output)
            self._emit("tool", source=self._source, name=action.action, description=description,
                       success=outcome.success, denied=False, output=(outcome.output or "")[:4000])
            self._emit("state", state="thinking", source=self._source, detail="")
            self.working.add_action_result(action.action, outcome.output, outcome.success)
            result(action, outcome.output if outcome.success else f"Error: {outcome.output}", True)

        return outputs if collect else needs_loop

    def _describe_action(self, action: BrainAction) -> str:
        if action.action == "run_command":
            return f"Run command: {action.command}"
        if action.action == "write_file":
            return f"Write to: {action.path} ({len(action.content)} chars)"
        if action.action == "read_file":
            return f"Read: {action.path}"
        if action.action == "list_directory":
            return f"List directory: {action.path or '.'}"
        return f"{action.action}: {action.content[:80]}"
