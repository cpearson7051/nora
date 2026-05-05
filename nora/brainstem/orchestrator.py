from __future__ import annotations

import asyncio
import logging
import re

from nora.perception.base import PerceptionEvent
from nora.parsers.base import Parser
from nora.brain.router import TaskRouter
from nora.brain.workers.coding import CodingWorker
from nora.coalescer.coalescer import Coalescer
from nora.brain.brain import Brain, BrainAction
from nora.action.base import ActionHandler
from nora.action.safety import SafetyGate
from nora.action.output_router import OutputRouter
from nora.memory.working import WorkingMemory
from nora.memory.recent import RecentMemory
from nora.memory.longterm import LongTermMemory
from nora.memory.relationship import RelationshipMemory
from nora.brainstem.budget import BudgetManager
from nora.brainstem.context_budget import ContextBudget
from nora.brainstem.scheduler import BackgroundScheduler
from nora.brainstem.goals import GoalTracker
from nora import ui

logger = logging.getLogger(__name__)

# Pattern that detects when the model *intended* to use a tool but just narrated instead.
# Only matches phrases where the model is clearly describing an action it plans to take.
_TOOL_INTENT_RE = re.compile(
    r"let me (?:check|look|explore|list|read|open|see|find|show|get|run|search)"
    r"|i'?ll (?:check|look|explore|list|read|open|see|find|show|get|run|search)"
    r"|let me (?:take a look|pull up|grab|fetch|browse)"
    r"|i'?ll (?:take a look|pull up|grab|fetch|browse)",
    re.IGNORECASE,
)

TOOL_NUDGE = (
    "You said you would use a tool but didn't call one. "
    "Output a tool call NOW using this exact format:\n"
    '<tool_call>{"name": "list_directory", "arguments": {"path": "."}}</tool_call>\n'
    "Replace the name and arguments as needed. Do it now, no more talking."
)


class Orchestrator:
    """Main pipeline orchestrator — the brainstem of Nora."""

    def __init__(
        self,
        parsers: list[Parser],
        coalescer: Coalescer,
        brain: Brain,
        action_handlers: dict[str, ActionHandler],
        safety: SafetyGate,
        working_memory: WorkingMemory,
        recent_memory: RecentMemory,
        longterm_memory: LongTermMemory,
        relationship_memory: RelationshipMemory,
        budget: BudgetManager,
        scheduler: BackgroundScheduler,
        max_context_tokens: int = 6000,
        output_router: OutputRouter | None = None,
        task_router: TaskRouter | None = None,
        coding_worker: CodingWorker | None = None,
        game_brain: Brain | None = None,
    ):
        self.parsers = parsers
        self.coalescer = coalescer
        self.brain = brain
        self.game_brain = game_brain
        self.action_handlers = action_handlers
        self.safety = safety
        self.working = working_memory
        self.recent = recent_memory
        self.longterm = longterm_memory
        self.relationships = relationship_memory
        self.budget = budget
        self.context_budget = ContextBudget(max_context_tokens=max_context_tokens)
        self.scheduler = scheduler
        self.goals = GoalTracker()
        self.router = output_router or OutputRouter()
        self.task_router = task_router or TaskRouter()
        self.coding_worker = coding_worker
        self._current_event: PerceptionEvent | None = None

    def _brain_for_event(self, event: PerceptionEvent) -> Brain:
        """Select the appropriate brain based on event source."""
        if self.game_brain and event.source.startswith("starcommand"):
            return self.game_brain
        return self.brain

    async def process_user(self, event: PerceptionEvent):
        """Process a user message through the full pipeline."""
        logger.info("Processing event from %s: %s", event.source, event.content[:80])
        self._current_event = event
        brain = self._brain_for_event(event)

        # Save user input to recent memory
        await self.recent.add("user", event.content, event.source)

        # Initialize working memory for this task
        self.working.start_task(event.content)
        self.budget.start()

        try:
            # Step 1: Run parsers in parallel
            parsed_data = await self._run_parsers(event)
            self.working.parsed_data = parsed_data
            route = self.task_router.route(event, parsed_data)
            self.working.set_route(route.kind, route.reason)

            # Determine entity for relationship tracking
            entity = event.metadata.get("author_name", "user") if event.metadata else "user"
            if entity == "user" and event.source != "cli":
                entity = event.source  # fallback: use source as entity

            # Step 2: Build initial context (filtered by source)
            context = await self.coalescer.coalesce(
                user_input=event.content,
                parsed_data=parsed_data,
                working=self.working,
                entity=entity,
                source=event.source,
            )

            if route.use_coding_worker:
                if self.coding_worker:
                    coding_analysis = await self.coding_worker.analyze(
                        user_input=event.content,
                        parsed_data=context.get("parsed_data", ""),
                        recent_context=context.get("recent_context", ""),
                        memory_context=context.get("memory_context", ""),
                        relationship_context=context.get("relationship_context", ""),
                        working_context=context.get("working_context", ""),
                    )
                    self.working.set_specialist_context("coding", coding_analysis.to_context_string())
                    self.working.context_notes.append(
                        f"Coding brain: {coding_analysis.summary or route.reason}"
                    )
                    context = await self.coalescer.coalesce(
                        user_input=event.content,
                        parsed_data=parsed_data,
                        working=self.working,
                        entity=entity,
                        source=event.source,
                    )
                else:
                    self.working.context_notes.append(
                        "Coding task detected, but coding brain is disabled."
                    )
                    context = await self.coalescer.coalesce(
                        user_input=event.content,
                        parsed_data=parsed_data,
                        working=self.working,
                        entity=entity,
                        source=event.source,
                    )

            if route.use_vision_worker:
                self.working.context_notes.append(
                    "Vision task detected, but vision input support is not wired into this runtime yet."
                )
                context = await self.coalescer.coalesce(
                    user_input=event.content,
                    parsed_data=parsed_data,
                    working=self.working,
                    entity=entity,
                    source=event.source,
                )

            context = self.context_budget.allocate(context)

            # Build the initial message list for the brain
            messages = brain.build_messages(
                user_input=event.content,
                briefing=context.get("parsed_data", ""),
                recent_context=context.get("recent_context", ""),
                memory_context=context.get("memory_context", ""),
                relationship_context=context.get("relationship_context", ""),
                working_context=context.get("working_context", ""),
                specialist_context=context.get("specialist_context", ""),
                personality_context=context.get("personality_context", ""),
                goal_context=self.goals.get_active_context(),
            )

            # Step 3: Brain → Action loop with proper multi-turn history
            first_turn = True
            while self.budget.tick():
                # Stream the brain's response
                ui.nora_prefix()
                streamed_text = []

                async def on_token(token: str):
                    streamed_text.append(token)
                    ui.write_token(token)

                if first_turn:
                    actions = await brain.think_stream(
                        on_token=on_token,
                        user_input=event.content,
                        briefing=context.get("parsed_data", ""),
                        recent_context=context.get("recent_context", ""),
                        memory_context=context.get("memory_context", ""),
                        relationship_context=context.get("relationship_context", ""),
                        working_context=context.get("working_context", ""),
                        specialist_context=context.get("specialist_context", ""),
                        personality_context=context.get("personality_context", ""),
                        goal_context=self.goals.get_active_context(),
                    )
                    first_turn = False
                else:
                    # Subsequent turns: use accumulated message history
                    actions = await brain.continue_stream(messages, on_token)

                # Finish the streamed line
                if streamed_text:
                    ui.newline()

                # Get the raw response for building message history
                response = brain.client.last_stream_result

                # Debug: log what the brain produced
                if response:
                    logger.info(
                        "Brain result: text=%d chars, thinking=%d chars, "
                        "tool_calls=%d, actions=%s",
                        len(response.text or ""),
                        len(response.thinking or ""),
                        len(response.tool_calls),
                        [a.action for a in actions],
                    )

                # Execute actions and collect tool results
                tool_results, needs_loop = await self._execute_actions(actions)

                # Check if the brain narrated tool intent but didn't call any tools
                nudge_needed = False
                if (
                    not needs_loop
                    and response
                    and response.text
                    and not response.tool_calls
                    and _TOOL_INTENT_RE.search(response.text)
                ):
                    logger.info("Brain narrated tool intent without calling tools — nudging")
                    nudge_needed = True

                if not needs_loop and not nudge_needed:
                    break

                # Build proper multi-turn messages for the next iteration.
                # Append: assistant message (text + tool_calls) → tool result messages.
                # This way the model knows what it already said and what tools returned.
                if response:
                    assistant_msg: dict = {"role": "assistant", "content": response.text or ""}
                    # Include thinking for models that use it (Qwen3.5 etc.)
                    if response.thinking:
                        assistant_msg["thinking"] = response.thinking
                    if response.tool_calls:
                        assistant_msg["tool_calls"] = [
                            {"function": {"name": tc.name, "arguments": tc.arguments}}
                            for tc in response.tool_calls
                        ]
                    messages.append(assistant_msg)

                    for tool_name, output, success in tool_results:
                        messages.append({
                            "role": "tool",
                            "content": output if success else f"Error: {output}",
                        })

                # If nudging, append a system-like nudge as a user message
                if nudge_needed:
                    messages.append({"role": "user", "content": TOOL_NUDGE})

                self.working.increment_loop()

        except Exception as e:
            logger.error("Pipeline error: %s", e, exc_info=True)
            ui.error(f"Error: {e}")
        finally:
            self.working.finish_task()

    async def process_goal_step(self, goal_id: str):
        """Take a single autonomous step toward a goal.

        This runs one brain turn, executes any tools, records the step,
        and returns. The queue will schedule the next step.
        """
        goal = self.goals.get_goal(goal_id)
        if not goal or goal.status != "active":
            return

        logger.info("Goal step %s [%d/%d]: %s", goal.id, len(goal.steps) + 1, goal.max_steps, goal.description[:60])

        # Build context for this goal step
        context = await self.coalescer.coalesce(
            user_input=f"[Autonomous goal] {goal.description}",
            parsed_data={},
            working=self.working,
        )
        context = self.context_budget.allocate(context)

        # Build messages with goal context
        messages = self.brain.build_messages(
            user_input=f"Continue working on your goal: {goal.description}",
            briefing=context.get("parsed_data", ""),
            recent_context=context.get("recent_context", ""),
            memory_context=context.get("memory_context", ""),
            relationship_context=context.get("relationship_context", ""),
            working_context=context.get("working_context", ""),
            specialist_context=context.get("specialist_context", ""),
            personality_context=context.get("personality_context", ""),
            goal_context=goal.to_context_string(),
        )

        try:
            # One brain turn — stream output
            ui.nora_goal_prefix()
            streamed_text = []

            async def on_token(token: str):
                streamed_text.append(token)
                ui.write_token(token)

            actions = await self.brain.continue_stream(messages, on_token)

            if streamed_text:
                ui.newline()

            # Execute actions
            tool_results, _ = await self._execute_actions(actions)

            # Record the step
            for action in actions:
                if action.action.startswith("_"):
                    continue
                result_summary = ""
                for name, output, success in tool_results:
                    if name == action.action:
                        result_summary = output[:200]
                        break
                goal.record_step(action.action, result_summary or action.content[:200])

            # Check for stall
            if goal.is_stuck():
                ui.goal_paused(goal.stuck_reason)

        except Exception as e:
            logger.error("Goal step error: %s", e, exc_info=True)
            goal.pause(f"Error: {e}")

    async def _run_parsers(self, event: PerceptionEvent) -> dict[str, dict[str, str]]:
        """Run all parsers in parallel and collect results."""

        async def run_one(parser: Parser) -> tuple[str, dict[str, str]]:
            try:
                result = await parser.parse(event.content, event.source)
                return parser.name, result
            except Exception as e:
                logger.error("Parser %s failed: %s", parser.name, e)
                return parser.name, {"error": str(e)}

        tasks = [run_one(p) for p in self.parsers]
        results = await asyncio.gather(*tasks)

        return dict(results)

    async def _execute_actions(
        self, actions: list[BrainAction],
    ) -> tuple[list[tuple[str, str, bool]], bool]:
        """Execute brain actions.

        Returns:
            (tool_results, needs_loop) where tool_results is a list of
            (tool_name, output, success) for building multi-turn messages.
        """
        tool_executed = False
        tool_results: list[tuple[str, str, bool]] = []

        for action in actions:
            # Handle streamed text — already displayed on console, route externally
            if action.action == "_streamed_respond":
                source = self._current_event.source if self._current_event else "cli"
                await self.recent.add("assistant", action.content, source)
                # Send to external platform if this event came from one
                await self.router.send(source, action.content)
                continue

            # Handle goal management (not a regular action handler)
            if action.action == "set_goal":
                description = action.content
                max_steps = action.raw_args.get("max_steps", 50)
                checklist = action.raw_args.get("checklist", [])
                goal = self.goals.create_goal(description, max_steps, checklist=checklist)
                output = f"Goal set: {goal.description} (id={goal.id})"
                if checklist:
                    output += f"\nChecklist: {len(checklist)} items"
                ui.goal_created(goal.description)
                for i, item in enumerate(checklist):
                    ui.checklist_pending(i, item)
                tool_results.append((action.action, output, True))
                continue

            if action.action == "check_item":
                goal = self.goals.active_goal
                if not goal:
                    tool_results.append((action.action, "No active goal", False))
                    continue
                index = action.raw_args.get("index", 0)
                skip = action.raw_args.get("skip", False)
                if skip:
                    goal.skip_item(index)
                    label = goal.checklist[index].label if index < len(goal.checklist) else "?"
                    output = f"Skipped item {index}: {label}"
                    ui.checklist_skipped(index, label)
                else:
                    goal.check_item(index)
                    label = goal.checklist[index].label if index < len(goal.checklist) else "?"
                    output = f"Checked item {index}: {label}"
                    ui.checklist_done(index, label)
                output += f" ({goal.checklist_progress()})"
                tool_results.append((action.action, output, True))
                continue

            if action.action == "complete_goal":
                self.goals.complete_active_goal()
                summary = action.content or "Goal completed."
                ui.goal_completed(summary)
                tool_results.append((action.action, summary, True))
                continue

            handler = self.action_handlers.get(action.action)
            if not handler:
                logger.warning("Unknown action type: %s", action.action)
                continue

            # Safety check
            description = self._describe_action(action)
            if not await self.safety.check(action.action, description):
                self.working.add_action_result(action.action, "Denied by user", success=False)
                tool_results.append((action.action, "Denied by user", False))
                continue

            # Execute
            result = await handler.execute(
                content=action.content,
                path=action.path,
                command=action.command,
                raw_args=action.raw_args,
            )

            # Display tool result directly to user
            if result.output:
                label = action.action.replace("_", " ")
                ui.tool_header(label, is_error=not result.success)
                ui.tool_output(result.output)

            # Track result in working memory
            self.working.add_action_result(action.action, result.output, result.success)
            tool_results.append((action.action, result.output, result.success))

            # Any tool execution means we loop back for the brain to summarize
            if action.action != "respond":
                tool_executed = True

            # Save non-streamed assistant responses to recent memory + route
            if action.action == "respond" and result.success:
                source = self._current_event.source if self._current_event else "cli"
                await self.recent.add("assistant", action.content, source)
                await self.router.send(source, action.content)

        return tool_results, tool_executed

    def _describe_action(self, action: BrainAction) -> str:
        if action.action == "run_command":
            return f"Run command: {action.command}"
        elif action.action == "write_file":
            return f"Write to: {action.path} ({len(action.content)} chars)"
        elif action.action == "read_file":
            return f"Read: {action.path}"
        elif action.action == "list_directory":
            return f"List directory: {action.path or '.'}"
        elif action.action == "respond":
            return f"Respond: {action.content[:80]}..."
        elif action.action in ("save_memory", "update_memory", "forget_memory", "explore_memory"):
            args = action.raw_args or {}
            subject = args.get("subject", "?")
            etype = args.get("entity_type")
            verb = action.action.replace("_memory", "").capitalize()
            label = f"[{etype}] {subject}" if etype else subject
            return f"{verb} memory: {label}"
        elif action.action == "link_memory":
            args = action.raw_args or {}
            return (
                f"Link memory: {args.get('source', '?')} "
                f"--[{args.get('relation_type', '?')}]--> {args.get('target', '?')}"
            )
        elif action.action == "search_memory":
            args = action.raw_args or {}
            return f"Search memory: {args.get('query', '')[:80]}"
        return f"{action.action}: {action.content[:80]}"
