## Nora Multi-Brain Integration Plan

### Goal

Evolve Nora from a single-brain local assistant into a coordinated multi-brain system with:

- a companion brain for user-facing conversation and planning
- a coding brain for code, shell, and sysadmin reasoning
- a vision brain for screenshots, browser state, and game-state interpretation

The design should preserve Nora's personality and memory continuity while allowing specialist models to handle narrower technical tasks more reliably.

### Core Principle

Keep one orchestrator.

Nora should not become three separate agents. The existing orchestrator remains the only authority that can:

- receive user input
- read and write memory
- execute tools
- ask for approval
- choose which specialist to invoke
- produce the final user-visible response

Specialist brains should return structured analysis, not free-form user conversation.

### Proposed Model Roles

#### Companion Brain

Purpose:

- user-facing conversation
- high-level planning
- tool choice
- memory-aware interaction
- final answer generation

Suggested model:

- `Qwen3-14B`

This model remains "Nora" from the user's point of view.

#### Coding Brain

Purpose:

- repository analysis
- debugging
- shell/sysadmin diagnosis
- code-edit planning
- technical summarization for the companion brain

Suggested model:

- `Qwen2.5-Coder-14B`

This model should not talk directly to the user or execute tools on its own.

#### Vision Brain

Purpose:

- screenshot understanding
- browser/game state interpretation
- visual target identification
- UI/action recommendations

Suggested model:

- `Qwen3.5-9B`

This model becomes especially useful if Nora later interacts with a browser-based game through screenshots and browser tools.

### Architecture

Current shape:

`input -> parsers -> coalescer -> brain -> tools -> loop`

Target shape:

`input -> parsers -> task router -> specialist brain(s) -> coalescer -> companion brain -> tools -> loop`

The orchestrator still owns the loop.

### New Components

#### 1. Task Router

Add a deterministic router that decides whether the current task is:

- general
- coding
- vision
- vision_then_coding

Inputs:

- parser outputs
- event source
- metadata
- attachment/image presence
- current working state

Heuristic examples:

- code/files/logs/config/debug/deploy/server/command requests -> coding
- screenshots/browser/game UI/image attachments -> vision
- screenshot plus technical diagnosis request -> vision_then_coding
- normal conversation -> general

This router should be implemented as Python logic first, not an LLM.

#### 2. Coding Worker

Add a coding worker wrapper under a new worker module.

Responsibilities:

- receive a compact technical brief
- analyze code/system state
- return structured output

Suggested output schema:

```json
{
  "task_kind": "coding|sysadmin|repo_analysis",
  "summary": "short diagnosis",
  "facts": ["observed fact 1", "observed fact 2"],
  "recommended_actions": [
    {"tool": "read_file", "args": {"path": "nora/main.py"}, "reason": "inspect entrypoint"}
  ],
  "risks": ["possible config mismatch"],
  "reply_points": ["explain the timestamp mismatch to the user"],
  "done": false
}
```

This worker should not emit final prose for the user unless specifically asked for a technical draft.

#### 3. Vision Worker

Add a vision worker wrapper for screenshots and browser state.

Responsibilities:

- classify the visible screen
- extract salient visual state
- identify candidate UI targets
- recommend likely next actions

Suggested output schema:

```json
{
  "screen_type": "browser_game|web_app|terminal|unknown",
  "observations": ["health bar low", "quest dialog open"],
  "targets": [
    {"label": "Attack button", "bbox_hint": "bottom-right", "confidence": 0.82}
  ],
  "state_summary": "Player is in combat with one enemy selected",
  "recommended_actions": [
    {"tool": "browser_click", "target": "Attack button", "reason": "advance combat"}
  ],
  "uncertainties": ["minimap text unreadable"]
}
```

The vision worker should return structured scene understanding, not agentic behavior.

#### 4. Specialist Context Packing

Extend the coalescer so it can incorporate worker outputs as dedicated context sections.

New optional sections:

- `coding_context`
- `vision_context`
- `specialist_context`

The companion brain should consume these sections instead of re-deriving the same information.

#### 5. Brain Contracts

Create explicit data contracts for specialist outputs.

Preferred options:

- dataclasses
- or Pydantic models if stronger validation is desired

This is important because multi-model systems get messy quickly if outputs remain free-form.

### Behavioral Rules

#### Rule 1: Companion Brain Owns the User Relationship

Only the companion brain should:

- decide final wording
- preserve Nora's voice
- summarize specialist results
- decide when to ask clarifying questions

#### Rule 2: Specialist Brains Never Execute Tools Directly

Workers may recommend actions, but the orchestrator decides whether to execute them.

This preserves safety and keeps all approval logic centralized.

#### Rule 3: Specialists Produce Structured Outputs

No free-form cross-brain chatter.

The orchestrator should pass compact, validated worker outputs forward.

#### Rule 4: Worker Invocations Must Be Visible in Working Memory

Whenever a specialist brain runs, store:

- which worker ran
- why it ran
- what it concluded
- what actions it recommended

That keeps later loops explainable.

### Prompt Strategy

#### Companion Prompt

Update the main brain prompt so it understands:

- specialist outputs are authoritative inputs
- Nora should not redo low-level analysis if coding/vision context exists
- Nora should focus on planning, action choice, user communication, and summarization

#### Coding Prompt

The coding worker prompt should be strict and technical.

It should optimize for:

- concise diagnosis
- reliable action recommendations
- explicit risks
- minimal fluff

#### Vision Prompt

The vision worker prompt should optimize for:

- scene interpretation
- objective observations
- likely actionable targets
- uncertainty reporting

### Repository-Level Integration Plan

Suggested additions:

- `nora/brain/router.py`
- `nora/brain/contracts.py`
- `nora/brain/workers/__init__.py`
- `nora/brain/workers/coding.py`
- `nora/brain/workers/vision.py`
- `prompts/coding_brain.yaml`
- `prompts/vision_brain.yaml`

Likely updates:

- `nora/main.py`
- `nora/brainstem/orchestrator.py`
- `nora/coalescer/coalescer.py`
- `nora/memory/working.py`
- `prompts/brain.yaml`
- `config.yaml`
- `nora/config.py`

### Config Changes

Add a dedicated section for specialist models.

Suggested shape:

```yaml
brains:
  companion_model: Qwen3-14B
  coding_model: Qwen2.5-Coder-14B
  vision_model: Qwen3.5-9B
  enable_coding_brain: true
  enable_vision_brain: false
```

Additional toggles may be useful:

- worker timeouts
- max specialist calls per user turn
- whether workers may run during autonomous goals

### Browser/Game Path

If Nora later needs to interact with a browser-based game, extend the architecture with:

- screenshot capture tool
- browser action tools such as click/type/navigate
- optional DOM snapshot tool
- state tracker for game progress

Recommended loop:

1. capture screenshot
2. vision brain extracts state
3. companion brain decides next action
4. browser tool executes one step
5. repeat

This should still remain one-action-per-step to avoid runaway behavior.

### Recommended Implementation Order

#### Phase 1: Coding Brain

Implement first because it provides immediate value with the least architectural complexity.

Deliverables:

- task router
- coding worker
- coding prompt
- structured coding output
- companion prompt update

#### Phase 2: Specialist Context Integration

Deliverables:

- coalescer support for specialist context
- working memory tracking for worker calls
- config support for specialist models

#### Phase 3: Vision Brain

Deliverables:

- vision worker
- vision prompt
- screenshot input path
- specialist routing for visual tasks

#### Phase 4: Browser/Game Tooling

Deliverables:

- screenshot tool
- browser action tools
- state tracking for browser/game loops

### Risks

#### Risk: Over-Orchestration

Too many cross-calls will make Nora slow and hard to debug.

Mitigation:

- deterministic routing
- explicit worker budgets
- only call specialists when necessary

#### Risk: Personality Fragmentation

If specialist outputs are too verbose or conversational, Nora will sound inconsistent.

Mitigation:

- companion brain always owns final voice
- workers return structured technical outputs only

#### Risk: Tool Thrashing

If coding or vision workers recommend too many steps, the system may loop excessively.

Mitigation:

- cap specialist recommendations
- keep orchestrator loop budget strict
- allow only the orchestrator to approve execution

### Recommended First Milestone

First milestone should be:

"Nora can delegate code/system analysis to a coding brain, then summarize the result in her normal voice."

That gives the architecture real value without introducing multimodal complexity too early.

### Git Recommendation

Initialize a git repository before implementing this plan.

This work will touch:

- config
- prompts
- orchestration
- memory/working state
- model integration

Having clean commits for each phase will make it much easier to review, test, and revert.
