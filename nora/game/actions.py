"""Game action handlers — brain tools that call the StarCommandMMO API.

Each handler implements ActionHandler and wraps a game API call.
The orchestrator dispatches to these the same way it dispatches to
read_file/write_file/run_command — by matching action.action to handler.action_type.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from nora.action.base import ActionHandler, ActionResult
from nora.game.client import StarCommandClient, GameState
from nora.game.calculators import (
    analyze_empire,
    format_analysis_for_brain,
    ColonyAnalysis,
    FleetAnalysis,
)

logger = logging.getLogger(__name__)


# =============================================================================
# Tool definitions (OpenAI-compatible, passed to the brain alongside BRAIN_TOOLS)
# =============================================================================

GAME_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "game_overview",
            "description": (
                "Get a strategic overview of your empire: all colonies, fleets, "
                "routes, critical alerts, and resource status."
            ),
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "planet_detail",
            "description": (
                "Get detailed info about a specific colony/planet: stockpiles, "
                "buildings, population, construction status, and resource forecasts."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "colony_id": {
                        "type": "string",
                        "description": "Colony name or ID (e.g. 'Thetalqua Colony')",
                    },
                },
                "required": ["colony_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fleet_detail",
            "description": (
                "Get detailed info about a specific fleet: location, ships, "
                "supplies, fuel range, crew health."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "fleet_id": {
                        "type": "string",
                        "description": "Fleet name or ID",
                    },
                },
                "required": ["fleet_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "build_structure",
            "description": (
                "Construct a building in a colony. Slot auto-picked if not specified. "
                "Use colony name or ID, and building type from the catalog (e.g. 'farm', 'iron_mine')."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "colony_id": {
                        "type": "string",
                        "description": "Colony name or ID (e.g. 'Thetalqua Colony')",
                    },
                    "slot_index": {
                        "type": "integer",
                        "description": "Slot number (0-based). Omit to auto-pick next free slot.",
                    },
                    "building_type": {
                        "type": "string",
                        "description": "Building type from catalog (e.g. 'farm', 'iron_mine', 'shipyard')",
                    },
                },
                "required": ["colony_id", "building_type"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "start_production",
            "description": "Start a production batch at a building. Use building type name (e.g. 'farm'), slot number, or ID.",
            "parameters": {
                "type": "object",
                "properties": {
                    "building_id": {
                        "type": "string",
                        "description": "Building type (e.g. 'farm'), slot number (e.g. '1'), or UUID",
                    },
                    "product_id": {
                        "type": "string",
                        "description": "Product ID to produce (e.g. 'basic_food', 'steel', 'iron')",
                    },
                    "quantity": {
                        "type": "integer",
                        "description": "Batch size (default 1)",
                    },
                },
                "required": ["building_id", "product_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "move_fleet",
            "description": "Move a fleet to a destination. Use names or IDs for both.",
            "parameters": {
                "type": "object",
                "properties": {
                    "fleet_id": {
                        "type": "string",
                        "description": "Fleet name or ID",
                    },
                    "destination_id": {
                        "type": "string",
                        "description": "Destination body name or ID (e.g. 'Thetalqua', 'Kepler-7b')",
                    },
                },
                "required": ["fleet_id", "destination_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "supply_fleet",
            "description": (
                "Load supplies onto ships in a fleet from the local colony stockpile. "
                "Fleet must be docked at a colony."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "ship_id": {
                        "type": "string",
                        "description": "Ship to supply",
                    },
                    "fuel": {"type": "integer", "description": "Fuel to load"},
                    "food": {"type": "integer", "description": "Food to load"},
                    "medicine": {"type": "integer", "description": "Medicine to load"},
                },
                "required": ["ship_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_route",
            "description": "Create a new automated trade route.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "Route name",
                    },
                    "stops": {
                        "type": "array",
                        "items": {"type": "object"},
                        "description": "List of stop objects with destination and cargo rules",
                    },
                    "is_loop": {
                        "type": "boolean",
                        "description": "Whether the route loops (default true)",
                    },
                },
                "required": ["name", "stops"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "pause_route",
            "description": "Pause an active trade route.",
            "parameters": {
                "type": "object",
                "properties": {
                    "route_id": {"type": "string", "description": "Route to pause"},
                },
                "required": ["route_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "resume_route",
            "description": "Resume a paused trade route.",
            "parameters": {
                "type": "object",
                "properties": {
                    "route_id": {"type": "string", "description": "Route to resume"},
                },
                "required": ["route_id"],
            },
        },
    },
]


# =============================================================================
# Shared state — the game client and cached state are shared across handlers
# =============================================================================

class GameContext:
    """Shared state for all game action handlers.

    Created once during startup, holds the API client and caches the latest
    game state so multiple tool calls in the same brain loop don't each
    make their own API request.
    """

    def __init__(self, client: StarCommandClient):
        self.client = client
        self._state: GameState | None = None

    async def get_state(self, force_refresh: bool = False) -> GameState:
        """Get the current game state, fetching if needed."""
        if self._state is None or force_refresh:
            self._state = await self.client.get_game_state()
        return self._state

    def invalidate(self):
        """Force a refresh on next access (call after mutations)."""
        self._state = None

    def find_colony(self, query: str, state: GameState) -> dict | None:
        """Find a colony by ID or name (case-insensitive partial match)."""
        # Try exact ID first
        colony = state.colonies_by_id.get(query)
        if colony:
            return colony
        # Try name match
        q = query.lower().strip()
        for c in state.colonies:
            cname = c.get("name", "").lower()
            if q == cname or q in cname:
                return c
        return None

    def find_fleet(self, query: str, state: GameState) -> dict | None:
        """Find a fleet by ID or name (case-insensitive partial match)."""
        fleet = state.fleets_by_id.get(query)
        if fleet:
            return fleet
        q = query.lower().strip()
        for f in state.fleets:
            fname = f.get("name", "").lower()
            if q == fname or q in fname:
                return f
        return None

    def find_building(self, query: str, state: GameState, colony_id: str = "") -> dict | None:
        """Find a building by ID, type name, or slot index.

        Accepts: UUID, building_type like 'farm', slot index like '1',
        or fuzzy names like 'the farm'. Scoped to colony_id if provided.
        """
        q = query.lower().strip()
        candidates = []
        for colony in state.colonies:
            if colony_id and str(colony.get("id", "")) != colony_id:
                continue
            for b in colony.get("buildings", []):
                candidates.append(b)

        # Try exact ID
        for b in candidates:
            if str(b.get("id", "")) == query:
                return b

        # Try building_type match
        for b in candidates:
            if b.get("building_type", "").lower() == q:
                return b

        # Try slot index
        if q.isdigit():
            slot = int(q)
            for b in candidates:
                if b.get("slot_index") == slot:
                    return b

        # Try fuzzy name match (e.g. "the farm" matches "farm")
        for b in candidates:
            if q in b.get("building_type", "").lower():
                return b

        return None

    def find_body(self, query: str, state: GameState) -> dict | None:
        """Find a celestial body by ID or name."""
        body = state.bodies_by_id.get(query)
        if body:
            return body
        q = query.lower().strip()
        for bid, b in state.bodies_by_id.items():
            if q == b.get("name", "").lower() or q in b.get("name", "").lower():
                return b
        return None


# =============================================================================
# Action handlers
# =============================================================================

class GameOverviewAction(ActionHandler):
    action_type = "game_overview"

    def __init__(self, ctx: GameContext):
        self.ctx = ctx

    async def execute(self, **kwargs) -> ActionResult:
        try:
            state = await self.ctx.get_state(force_refresh=True)
            analysis = analyze_empire(state)
            output = format_analysis_for_brain(analysis)
            return ActionResult(action_type=self.action_type, success=True, output=output)
        except Exception as e:
            return ActionResult(action_type=self.action_type, success=False, output=str(e))


class PlanetDetailAction(ActionHandler):
    action_type = "planet_detail"

    def __init__(self, ctx: GameContext):
        self.ctx = ctx

    async def execute(self, **kwargs) -> ActionResult:
        raw = kwargs.get("raw_args") or {}
        query = raw.get("colony_id", "") or kwargs.get("content", "")
        if not query:
            return ActionResult(
                action_type=self.action_type, success=False,
                output="Missing colony_id argument",
            )

        try:
            state = await self.ctx.get_state()
            colony = self.ctx.find_colony(query, state)
            if not colony:
                available = [
                    f"{c.get('name', '?')} (id={c.get('id', '?')})"
                    for c in state.colonies[:10]
                ]
                return ActionResult(
                    action_type=self.action_type, success=False,
                    output=f"Colony '{query}' not found. Available: {available}",
                )

            colony_id = str(colony.get("id", ""))
            body_id = str(colony.get("body_id", ""))
            body = state.bodies_by_id.get(body_id, {})
            lines = [
                f"Colony: {colony.get('name', 'Unknown')} on {body.get('name', body_id)}",
                f"Colony ID: {colony_id}",
            ]

            # Population — can be int or dict depending on game version
            pop = colony.get("population", 0)
            if isinstance(pop, dict):
                pop_count = pop.get("total", 0)
            else:
                pop_count = int(pop) if pop else 0
            lines.append(f"Population: {pop_count}")

            # Population state (growth info)
            pop_state = colony.get("population_state", {})
            if isinstance(pop_state, dict):
                fractional = pop_state.get("fractional", 0)
                if fractional:
                    lines.append(f"  Fractional: {fractional:.2f}")

            # Buildings — the game uses a 'buildings' array
            # Total slots = body.size // 500
            buildings = colony.get("buildings", [])
            built = [b for b in buildings if b and b.get("building_type")]
            body_size = body.get("size", 0)
            total_slots = int(body_size) // 500 if body_size else "?"
            lines.append(f"Buildings: {len(built)}/{total_slots} slots")
            for b in built:
                bid = b.get("id", "?")
                btype = b.get("building_type", "unknown")
                status = b.get("status", "idle")
                slot = b.get("slot_index", "?")
                prod = b.get("production")
                prod_str = ""
                if prod:
                    prod_str = f" — producing {prod.get('recipe_id', '?')}"
                lines.append(f"  [{slot}] {btype} (lv{b.get('level', 1)}) id={bid} — {status}{prod_str}")

            # Show next available slot index
            used_slots = {b.get("slot_index", -1) for b in built}
            next_slot = 0
            while next_slot in used_slots:
                next_slot += 1
            lines.append(f"Next available slot: {next_slot}")

            # Labor allocation
            labor = colony.get("labor_allocation", {})
            if labor:
                lines.append(f"Labor: {labor}")

            # Available building types (from game catalog)
            building_catalog = state.buildings
            if building_catalog:
                lines.append("Available building types:")
                for bc in building_catalog[:15]:
                    bc_id = bc.get("id", "?")
                    bc_name = bc.get("name", bc_id)
                    lines.append(f"  {bc_name} (type={bc_id})")

            # Stockpile
            stockpile = colony.get("stockpile", {})
            batches = stockpile.get("batches", [])
            if batches:
                lines.append("Stockpile:")
                # Aggregate by product
                totals: dict[str, float] = {}
                for b in batches:
                    pid = str(b.get("product_id", ""))
                    totals[pid] = totals.get(pid, 0) + b.get("quantity", 0)
                for pid, qty in sorted(totals.items(), key=lambda x: -x[1]):
                    name = state.products_by_id.get(pid, {}).get("name", pid)
                    lines.append(f"  {name} (id={pid}): {qty:.0f}")

            # Construction queue
            cs = colony.get("construction_state", {})
            queue = cs.get("build_queue", [])
            if queue:
                lines.append("Construction queue:")
                for item in queue[:5]:
                    lines.append(f"  {item}")

            return ActionResult(
                action_type=self.action_type, success=True,
                output="\n".join(lines),
            )
        except Exception as e:
            return ActionResult(action_type=self.action_type, success=False, output=str(e))


class FleetDetailAction(ActionHandler):
    action_type = "fleet_detail"

    def __init__(self, ctx: GameContext):
        self.ctx = ctx

    async def execute(self, **kwargs) -> ActionResult:
        raw = kwargs.get("raw_args") or {}
        query = raw.get("fleet_id", "") or kwargs.get("content", "")
        if not query:
            return ActionResult(
                action_type=self.action_type, success=False,
                output="Missing fleet_id argument",
            )

        try:
            state = await self.ctx.get_state()
            fleet = self.ctx.find_fleet(query, state)
            if not fleet:
                available = [
                    f"{f.get('name', '?')} (id={f.get('id', '?')})"
                    for f in state.fleets[:10]
                ]
                return ActionResult(
                    action_type=self.action_type, success=False,
                    output=f"Fleet '{query}' not found. Available: {available}",
                )

            ships = fleet.get("ships", [])
            loc_id = fleet.get("location_body_id")
            if loc_id:
                body = state.bodies_by_id.get(str(loc_id), {})
                location = body.get("name", str(loc_id))
            else:
                dest = fleet.get("destination_body_id", "unknown")
                body = state.bodies_by_id.get(str(dest), {})
                location = f"In transit → {body.get('name', dest)}"

            lines = [
                f"Fleet: {fleet.get('name', fleet_id)} @ {location}",
                f"Ships: {len(ships)}",
            ]

            total_fuel = total_food = total_med = 0.0
            total_crew = 0
            for s in ships:
                sname = s.get("name", s.get("id", "?"))
                fuel = s.get("fuel", 0)
                food = s.get("food", 0)
                med = s.get("medicine", 0)
                total_fuel += fuel
                total_food += food
                total_med += med
                crew = s.get("crew", 0)
                crew_count = sum(c.get("count", c.get("quantity", 1)) for c in crew) if isinstance(crew, list) else int(crew)
                total_crew += crew_count
                lines.append(
                    f"  {sname}: fuel={fuel:.0f} food={food:.0f} med={med:.0f} crew={crew_count}"
                )

            lines.append(f"Totals: fuel={total_fuel:.0f} food={total_food:.0f} medicine={total_med:.0f} crew={total_crew}")

            # Route assignment
            route_id = fleet.get("route_id")
            if route_id:
                route = state.routes_by_id.get(str(route_id), {})
                lines.append(f"Assigned route: {route.get('name', route_id)}")

            return ActionResult(
                action_type=self.action_type, success=True,
                output="\n".join(lines),
            )
        except Exception as e:
            return ActionResult(action_type=self.action_type, success=False, output=str(e))


class BuildStructureAction(ActionHandler):
    action_type = "build_structure"

    def __init__(self, ctx: GameContext):
        self.ctx = ctx

    async def execute(self, **kwargs) -> ActionResult:
        raw = kwargs.get("raw_args") or {}
        colony_query = raw.get("colony_id", "")
        slot_index = raw.get("slot_index", None)
        building_type = raw.get("building_type", "")
        if not colony_query or not building_type:
            return ActionResult(
                action_type=self.action_type, success=False,
                output="Missing colony_id or building_type",
            )

        try:
            state = await self.ctx.get_state()
            colony = self.ctx.find_colony(colony_query, state)
            if not colony:
                return ActionResult(
                    action_type=self.action_type, success=False,
                    output=f"Colony '{colony_query}' not found",
                )
            colony_id = str(colony["id"])

            # Auto-pick next available slot if not specified
            if slot_index is None:
                used_slots = {
                    b.get("slot_index", -1)
                    for b in colony.get("buildings", [])
                    if b and b.get("building_type")
                }
                slot_index = 0
                while slot_index in used_slots:
                    slot_index += 1

            result = await self.ctx.client.construct_building(colony_id, slot_index, building_type)
            self.ctx.invalidate()
            return ActionResult(
                action_type=self.action_type, success=True,
                output=f"Built {building_type} at slot {slot_index} in {colony.get('name', colony_id)}",
            )
        except Exception as e:
            return ActionResult(action_type=self.action_type, success=False, output=str(e))


class StartProductionAction(ActionHandler):
    action_type = "start_production"

    def __init__(self, ctx: GameContext):
        self.ctx = ctx

    async def execute(self, **kwargs) -> ActionResult:
        raw = kwargs.get("raw_args") or {}
        building_query = raw.get("building_id", "")
        product_id = raw.get("product_id", "")
        quantity = raw.get("quantity", 1)
        if not building_query or not product_id:
            return ActionResult(
                action_type=self.action_type, success=False,
                output="Missing building_id or product_id",
            )

        try:
            state = await self.ctx.get_state()
            # Resolve building by name/type/slot/UUID
            building = self.ctx.find_building(building_query, state)
            if not building:
                return ActionResult(
                    action_type=self.action_type, success=False,
                    output=f"Building '{building_query}' not found. Use building type (e.g. 'farm') or slot number.",
                )
            building_id = str(building["id"])
            btype = building.get("building_type", "?")

            result = await self.ctx.client.start_production(building_id, product_id, quantity)
            self.ctx.invalidate()
            return ActionResult(
                action_type=self.action_type, success=True,
                output=f"Started producing {product_id} x{quantity} at {btype} (slot {building.get('slot_index', '?')})",
            )
        except Exception as e:
            return ActionResult(action_type=self.action_type, success=False, output=str(e))


class MoveFleetAction(ActionHandler):
    action_type = "move_fleet"

    def __init__(self, ctx: GameContext):
        self.ctx = ctx

    async def execute(self, **kwargs) -> ActionResult:
        raw = kwargs.get("raw_args") or {}
        fleet_query = raw.get("fleet_id", "")
        dest_query = raw.get("destination_id", "")
        if not fleet_query or not dest_query:
            return ActionResult(
                action_type=self.action_type, success=False,
                output="Missing fleet_id or destination_id",
            )

        try:
            state = await self.ctx.get_state()
            fleet = self.ctx.find_fleet(fleet_query, state)
            if not fleet:
                return ActionResult(
                    action_type=self.action_type, success=False,
                    output=f"Fleet '{fleet_query}' not found",
                )
            fleet_id = str(fleet["id"])

            body = self.ctx.find_body(dest_query, state)
            if not body:
                return ActionResult(
                    action_type=self.action_type, success=False,
                    output=f"Destination '{dest_query}' not found",
                )
            dest_id = str(body["id"])

            result = await self.ctx.client.move_fleet(fleet_id, dest_id)
            self.ctx.invalidate()
            return ActionResult(
                action_type=self.action_type, success=True,
                output=f"Fleet {fleet.get('name', fleet_id)} moving to {body.get('name', dest_id)}",
            )
        except Exception as e:
            return ActionResult(action_type=self.action_type, success=False, output=str(e))


class SupplyFleetAction(ActionHandler):
    action_type = "supply_fleet"

    def __init__(self, ctx: GameContext):
        self.ctx = ctx

    async def execute(self, **kwargs) -> ActionResult:
        raw = kwargs.get("raw_args") or {}
        ship_id = raw.get("ship_id", "")
        if not ship_id:
            return ActionResult(
                action_type=self.action_type, success=False,
                output="Missing ship_id",
            )

        try:
            result = await self.ctx.client.supply_ship(
                ship_id,
                fuel=raw.get("fuel", 0),
                food=raw.get("food", 0),
                medicine=raw.get("medicine", 0),
            )
            self.ctx.invalidate()
            return ActionResult(
                action_type=self.action_type, success=True,
                output=f"Supplied ship {ship_id}: {json.dumps(raw)[:200]}",
            )
        except Exception as e:
            return ActionResult(action_type=self.action_type, success=False, output=str(e))


class CreateRouteAction(ActionHandler):
    action_type = "create_route"

    def __init__(self, ctx: GameContext):
        self.ctx = ctx

    async def execute(self, **kwargs) -> ActionResult:
        raw = kwargs.get("raw_args") or {}
        name = raw.get("name", "")
        stops = raw.get("stops", [])
        is_loop = raw.get("is_loop", True)
        if not name or not stops:
            return ActionResult(
                action_type=self.action_type, success=False,
                output="Missing name or stops",
            )

        try:
            result = await self.ctx.client.create_route({
                "name": name,
                "stops": stops,
                "is_loop": is_loop,
            })
            self.ctx.invalidate()
            return ActionResult(
                action_type=self.action_type, success=True,
                output=f"Created route '{name}' with {len(stops)} stops (loop={is_loop})",
            )
        except Exception as e:
            return ActionResult(action_type=self.action_type, success=False, output=str(e))


class PauseRouteAction(ActionHandler):
    action_type = "pause_route"

    def __init__(self, ctx: GameContext):
        self.ctx = ctx

    async def execute(self, **kwargs) -> ActionResult:
        raw = kwargs.get("raw_args") or {}
        route_id = raw.get("route_id", "")
        if not route_id:
            return ActionResult(
                action_type=self.action_type, success=False,
                output="Missing route_id",
            )

        try:
            await self.ctx.client.pause_route(route_id)
            self.ctx.invalidate()
            return ActionResult(
                action_type=self.action_type, success=True,
                output=f"Route {route_id} paused",
            )
        except Exception as e:
            return ActionResult(action_type=self.action_type, success=False, output=str(e))


class ResumeRouteAction(ActionHandler):
    action_type = "resume_route"

    def __init__(self, ctx: GameContext):
        self.ctx = ctx

    async def execute(self, **kwargs) -> ActionResult:
        raw = kwargs.get("raw_args") or {}
        route_id = raw.get("route_id", "")
        if not route_id:
            return ActionResult(
                action_type=self.action_type, success=False,
                output="Missing route_id",
            )

        try:
            await self.ctx.client.resume_route(route_id)
            self.ctx.invalidate()
            return ActionResult(
                action_type=self.action_type, success=True,
                output=f"Route {route_id} resumed",
            )
        except Exception as e:
            return ActionResult(action_type=self.action_type, success=False, output=str(e))


# =============================================================================
# Registration helper
# =============================================================================

def create_game_handlers(ctx: GameContext) -> dict[str, ActionHandler]:
    """Create all game action handlers, keyed by action_type."""
    handlers = [
        GameOverviewAction(ctx),
        PlanetDetailAction(ctx),
        FleetDetailAction(ctx),
        BuildStructureAction(ctx),
        StartProductionAction(ctx),
        MoveFleetAction(ctx),
        SupplyFleetAction(ctx),
        CreateRouteAction(ctx),
        PauseRouteAction(ctx),
        ResumeRouteAction(ctx),
    ]
    return {h.action_type: h for h in handlers}
