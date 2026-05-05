"""StarCommandMMO perception plugin — polls the game API for state changes.

Follows the same InputPlugin pattern as TerrariumInput:
  - start() bootstraps (self-register, empire setup via LLM) and fetches initial state
  - listen() polls on interval, yields PerceptionEvents on significant changes
  - stop() cleans up

The plugin doesn't flood the brain with every tick. It yields events when:
  1. Critical alerts appear (starvation, stranded fleet, stalled route)
  2. Construction or production completes
  3. Fleets arrive at destinations
  4. Periodic strategic review (configurable interval)
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import AsyncIterator

from nora.perception.base import InputPlugin, PerceptionEvent
from nora.game.client import StarCommandClient, GameState
from nora.game.calculators import analyze_empire, format_analysis_for_brain, EmpireAnalysis
from nora.game.actions import GameContext

logger = logging.getLogger(__name__)


class BrowserGameInput(InputPlugin):
    """Polls StarCommandMMO for game state changes and yields PerceptionEvents."""

    name = "starcommand"

    def __init__(
        self,
        client: StarCommandClient,
        game_ctx: GameContext,
        llm_client=None,
        llm_model: str = "",
        poll_interval: float = 60.0,
        strategic_review_interval: float = 300.0,
    ):
        self.client = client
        self.game_ctx = game_ctx
        self._llm_client = llm_client
        self._llm_model = llm_model
        self.poll_interval = poll_interval
        self.strategic_review_interval = strategic_review_interval
        self._running = True
        self._boot_event: PerceptionEvent | None = None
        self._last_analysis: EmpireAnalysis | None = None
        self._last_strategic_review: float = 0
        self._prev_critical_issues: set[str] = set()
        self._prev_fleet_locations: dict[str, str | None] = {}
        self._tick_count = 0

    async def start(self):
        """Bootstrap: self-register, choose empire identity via LLM, fetch initial state."""
        try:
            state = await self.client.bootstrap(
                llm_client=self._llm_client,
                llm_model=self._llm_model,
            )
            # Cache the bootstrapped state so we don't re-fetch immediately
            self.game_ctx._state = state
            self._last_analysis = analyze_empire(state)

            # Seed previous state for diffing
            self._prev_critical_issues = set(self._last_analysis.critical_issues)
            self._prev_fleet_locations = {
                f.fleet_id: f.location for f in self._last_analysis.fleets
            }
            self._last_strategic_review = _now_ts()

            logger.info(
                "StarCommand connected: %d colonies, %d fleets, %d routes",
                len(state.colonies), len(state.fleets), len(state.routes),
            )

            # Queue an immediate "first contact" event so the brain acts right away
            self._boot_event = PerceptionEvent(
                source="starcommand:review",
                content=(
                    "You just connected to your empire. Assess the current state, "
                    "identify priorities, and set an initial strategic goal."
                ),
                content_type="text",
                metadata={
                    "platform": "starcommand",
                    "event_type": "strategic_review",
                    "game_state": format_analysis_for_brain(self._last_analysis),
                },
            )
        except Exception as e:
            logger.error("Failed to connect to StarCommandMMO: %s", e)
            self._running = False

    async def listen(self) -> AsyncIterator[PerceptionEvent]:
        """Poll game state and yield events on significant changes."""
        if not self._running:
            return

        # Yield the boot event first so the brain acts immediately
        if self._boot_event:
            yield self._boot_event
            self._boot_event = None

        while self._running:
            try:
                events = await self._poll_tick()
                for event in events:
                    yield event
            except Exception as e:
                logger.error("StarCommand poll error: %s", e)

            await asyncio.sleep(self.poll_interval)

    async def stop(self):
        self._running = False
        await self.client.close()

    # -------------------------------------------------------------------------
    # Internal
    # -------------------------------------------------------------------------

    async def _poll_tick(self) -> list[PerceptionEvent]:
        """Single poll cycle. Returns events to yield."""
        self._tick_count += 1
        state = await self.game_ctx.get_state(force_refresh=True)
        analysis = analyze_empire(state)
        events: list[PerceptionEvent] = []

        now = _now_ts()

        # 1. New critical issues
        current_crits = set(analysis.critical_issues)
        new_crits = current_crits - self._prev_critical_issues
        if new_crits:
            events.append(PerceptionEvent(
                source="starcommand:alert",
                content=f"CRITICAL ALERTS:\n" + "\n".join(f"  ! {c}" for c in new_crits),
                content_type="text",
                metadata={
                    "platform": "starcommand",
                    "event_type": "critical_alert",
                    "alerts": list(new_crits),
                    "game_state": format_analysis_for_brain(analysis),
                },
            ))
            logger.info("StarCommand: %d new critical issues", len(new_crits))

        # 2. Fleet arrivals (location changed from "In transit" to a body)
        for fa in analysis.fleets:
            prev_loc = self._prev_fleet_locations.get(fa.fleet_id)
            if (
                prev_loc
                and prev_loc.startswith("In transit")
                and not fa.location.startswith("In transit")
            ):
                events.append(PerceptionEvent(
                    source="starcommand:fleet",
                    content=f"Fleet {fa.fleet_name} arrived at {fa.location}",
                    content_type="text",
                    metadata={
                        "platform": "starcommand",
                        "event_type": "fleet_arrived",
                        "fleet_id": fa.fleet_id,
                        "fleet_name": fa.fleet_name,
                        "location": fa.location,
                        "game_state": format_analysis_for_brain(analysis),
                    },
                ))

        # 3. Periodic strategic review
        if now - self._last_strategic_review >= self.strategic_review_interval:
            events.append(PerceptionEvent(
                source="starcommand:review",
                content="Periodic strategic review — assess empire state and plan next actions.",
                content_type="text",
                metadata={
                    "platform": "starcommand",
                    "event_type": "strategic_review",
                    "game_state": format_analysis_for_brain(analysis),
                },
            ))
            self._last_strategic_review = now

        # Update state for next diff
        self._prev_critical_issues = current_crits
        self._prev_fleet_locations = {
            f.fleet_id: f.location for f in analysis.fleets
        }
        self._last_analysis = analysis

        if events:
            logger.info("StarCommand tick %d: %d events", self._tick_count, len(events))

        return events


def _now_ts() -> float:
    return datetime.now(timezone.utc).timestamp()
