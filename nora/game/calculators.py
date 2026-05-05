"""Strategic calculators replicated from the StarCommandMMO frontend.

These computations exist only in the JS frontend. The API returns raw data;
these functions derive the strategic insights Nora needs to make decisions.

Sources:
  frontend/src/services/analyticsCalculators/depletionForecast.js
  frontend/src/services/analyticsCalculators/flowCalculators.js
  frontend/src/components/helpers/fleetFuelConsumption.js
  frontend/src/components/helpers/distanceCalculator.js
  frontend/src/components/helpers/effectiveAgeManager.js
  frontend/src/services/analyticsCalculators/populationForecast.js
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from nora.game.client import GameState


# =============================================================================
# Data structures for calculator output
# =============================================================================

@dataclass
class ResourceStatus:
    """Status of a single resource at a colony."""
    product_id: str
    product_name: str
    quantity: float
    net_flow_per_day: float  # positive = surplus, negative = deficit
    days_to_depletion: float | None  # None if not depleting
    severity: str  # "ok", "watch", "warning", "critical"


@dataclass
class ColonyAnalysis:
    """Analyzed state of a single colony."""
    colony_id: str
    colony_name: str
    body_name: str
    population: int
    labor_capacity: int
    unemployed: int
    resources: list[ResourceStatus]
    critical_alerts: list[str]
    construction_slots_used: int
    construction_slots_total: int


@dataclass
class FleetAnalysis:
    """Analyzed state of a single fleet."""
    fleet_id: str
    fleet_name: str
    location: str  # body name or "in transit to X"
    ship_count: int
    fuel_total: float
    food_total: float
    medicine_total: float
    fuel_range_bodies: int  # how many intra-system jumps worth of fuel
    days_of_food: float | None  # at current crew count
    crew_count: int
    alerts: list[str]


@dataclass
class RouteAnalysis:
    """Analyzed state of a trade route."""
    route_id: str
    route_name: str
    status: str  # "active", "paused", "stalled"
    stop_count: int
    fleet_count: int
    alerts: list[str]


@dataclass
class EmpireAnalysis:
    """Full strategic analysis of the player's empire."""
    colonies: list[ColonyAnalysis]
    fleets: list[FleetAnalysis]
    routes: list[RouteAnalysis]
    critical_issues: list[str]
    summary: str


# =============================================================================
# Distance and fuel calculations
# =============================================================================

STELLAR_MULTIPLIER = 100
ENGINE_FUEL_RATE_MULTIPLIER = 10


def calculate_distance_intersystem(
    origin_coords: dict, dest_coords: dict,
    origin_orbit_offset: float = 0, dest_orbit_offset: float = 0,
) -> int:
    """Euclidean distance between two star systems, scaled and offset."""
    dx = dest_coords.get("x", 0) - origin_coords.get("x", 0)
    dy = dest_coords.get("y", 0) - origin_coords.get("y", 0)
    stellar_distance = math.sqrt(dx * dx + dy * dy)
    return int(math.floor(
        stellar_distance * STELLAR_MULTIPLIER + origin_orbit_offset + dest_orbit_offset
    ))


def calculate_distance_intrasystem(
    origin_body: dict, dest_body: dict,
) -> int:
    """Distance between two bodies in the same system."""
    o_type = origin_body.get("body_type", "")
    d_type = dest_body.get("body_type", "")
    o_orbit = origin_body.get("orbit_index", 0)
    d_orbit = dest_body.get("orbit_index", 0)
    o_parent = origin_body.get("parent_orbit_index", o_orbit)
    d_parent = dest_body.get("parent_orbit_index", d_orbit)

    # Moon to same-parent moon
    if o_type == "moon" and d_type == "moon" and o_parent == d_parent:
        return 100
    # Moon to different-parent moon
    if o_type == "moon" and d_type == "moon":
        return abs(o_parent - d_parent) * 1000 + 100
    # Planet to its own moon
    if o_type == "planet" and d_type == "moon" and d_parent == o_orbit:
        return 50
    if d_type == "planet" and o_type == "moon" and o_parent == d_orbit:
        return 50
    # Planet to another planet's moon
    if o_type == "planet" and d_type == "moon":
        return abs(o_orbit - d_parent) * 1000 + 50
    if d_type == "planet" and o_type == "moon":
        return abs(d_orbit - o_parent) * 1000 + 50
    # Asteroid same field
    if o_type == "asteroid" and d_type == "asteroid" and o_orbit == d_orbit:
        return 100
    # Asteroid different fields
    if o_type == "asteroid" and d_type == "asteroid":
        return abs(o_orbit - d_orbit) * 1000
    # Planet to planet (or fallback)
    return abs(o_orbit - d_orbit) * 1000


def calculate_fleet_fuel(distance: int, ship_count: int) -> int:
    """Total fuel cells for a fleet journey: ceil(distance/100) * ship_count."""
    return math.ceil(distance / 100) * ship_count


def calculate_travel_time(distance: int, slowest_speed: float) -> float:
    """Travel time in seconds. Each speed unit = 10 distance units/sec."""
    if slowest_speed <= 0:
        return float("inf")
    return distance / (slowest_speed * 10)


def get_fleet_slowest_speed(fleet: dict) -> float:
    """Get the speed of the slowest ship in a fleet."""
    ships = fleet.get("ships", [])
    if not ships:
        return 0
    speeds = [s.get("max_speed", 1) for s in ships]
    return min(speeds) if speeds else 1


# =============================================================================
# Resource and depletion calculations
# =============================================================================

def calculate_net_flow(
    production_per_day: float,
    consumption_per_day: float,
    inbound_route_per_day: float = 0,
    outbound_route_per_day: float = 0,
) -> float:
    """Net resource flow: positive = surplus, negative = deficit."""
    return (production_per_day + inbound_route_per_day) - (
        consumption_per_day + outbound_route_per_day
    )


def days_to_depletion(current_amount: float, burn_rate_per_day: float) -> float | None:
    """Days until a resource depletes. None if not depleting."""
    if burn_rate_per_day <= 0:
        return None  # not depleting
    if current_amount <= 0:
        return 0.0
    return current_amount / burn_rate_per_day


def classify_depletion_severity(days: float | None) -> str:
    """Classify urgency of a depletion forecast."""
    if days is None:
        return "ok"
    if days <= 1:
        return "critical"
    if days <= 3:
        return "warning"
    if days <= 7:
        return "watch"
    return "ok"


# =============================================================================
# Population calculations
# =============================================================================

def project_population(
    current_pop: int, net_growth_rate: float, days_ahead: int,
) -> int:
    """Compound growth: P = P0 * (1 + r)^t"""
    if net_growth_rate == 0:
        return current_pop
    return round(current_pop * (1 + net_growth_rate) ** days_ahead)


# =============================================================================
# Crew aging
# =============================================================================

FOOD_AGING = {"none": 10.0, "basic": 1.0, "fortified": 0.7, "luxury": 0.5}
MEDICINE_AGING = {"none": 1.1, "basic": 0.9, "advanced": 0.8}
GOODS_AGING = {"none": 1.05, "basic": 0.95, "luxury": 0.9}


def crew_aging_rate(
    food_quality: str = "basic",
    has_medicine: bool = True,
    medicine_quality: str = "basic",
    has_goods: bool = True,
    goods_quality: str = "basic",
) -> float:
    """Combined aging rate multiplier. Lower is better (crew ages slower)."""
    food_mod = FOOD_AGING.get(food_quality, 1.0)
    med_mod = MEDICINE_AGING.get(medicine_quality if has_medicine else "none", 1.1)
    goods_mod = GOODS_AGING.get(goods_quality if has_goods else "none", 1.05)
    return food_mod * med_mod * goods_mod


# =============================================================================
# High-level empire analysis
# =============================================================================

def _get_stockpile_quantity(colony: dict, product_id: str) -> float:
    """Sum all batches for a given product in a colony's stockpile."""
    stockpile = colony.get("stockpile", {})
    batches = stockpile.get("batches", [])
    return sum(
        b.get("quantity", 0)
        for b in batches
        if str(b.get("product_id", "")) == str(product_id)
    )


def _get_product_name(state: GameState, product_id: str) -> str:
    """Look up a product name from the game state catalog."""
    product = state.products_by_id.get(str(product_id), {})
    return product.get("name", product.get("display_name", str(product_id)))


def _count_colony_slots(colony: dict, state: GameState) -> tuple[int, int]:
    """Return (used, total) construction slots.

    The game uses a 'buildings' array. Total slots = body.size // 500.
    """
    buildings = colony.get("buildings", []) or colony.get("placements", [])
    used = sum(1 for b in buildings if b and b.get("building_type"))
    # Total slots = body.size // 500 (from backend/app/api/colonies.py)
    body_id = str(colony.get("body_id", ""))
    body = state.bodies_by_id.get(body_id, {})
    body_size = body.get("size", 0)
    if body_size:
        total = int(body_size) // 500
    else:
        total = colony.get("slots") or max(used + 3, 6)
    return used, total


def _sum_fleet_supplies(fleet: dict) -> tuple[float, float, float, int]:
    """Sum fuel, food, medicine, crew across all ships in a fleet."""
    fuel = food = medicine = 0.0
    crew = 0
    for ship in fleet.get("ships", []):
        fuel += ship.get("fuel", 0)
        food += ship.get("food", 0)
        medicine += ship.get("medicine", 0)
        # Crew can be a count or a list of batches
        ship_crew = ship.get("crew", 0)
        if isinstance(ship_crew, list):
            crew += sum(c.get("count", c.get("quantity", 1)) for c in ship_crew)
        elif isinstance(ship_crew, (int, float)):
            crew += int(ship_crew)
    return fuel, food, medicine, crew


def _fleet_food_days(food: float, crew: int) -> float | None:
    """Days of food at 0.01 per crew per minute = 14.4 per crew per day."""
    if crew <= 0:
        return None
    consumption_per_day = crew * 0.01 * 60 * 24  # 0.01/crew/min
    if consumption_per_day <= 0:
        return None
    return food / consumption_per_day


def analyze_empire(state: GameState) -> EmpireAnalysis:
    """Run all calculators and produce a strategic analysis of the empire.

    This is the main entry point — the perception plugin calls this each tick
    and feeds the result into the brain's context.
    """
    critical_issues: list[str] = []

    # -- Colonies --
    colony_analyses = []
    for colony in state.colonies:
        cid = str(colony.get("id", ""))
        cname = colony.get("name", "Unknown Colony")
        body_id = str(colony.get("body_id", ""))
        body = state.bodies_by_id.get(body_id, {})
        body_name = body.get("name", body_id)

        pop_data = colony.get("population", 0)
        if isinstance(pop_data, dict):
            population = pop_data.get("total", 0)
        else:
            population = int(pop_data) if pop_data else 0

        slots_used, slots_total = _count_colony_slots(colony, state)

        # Compute resource status for key consumables
        resources = []
        # We check common critical resources — food is always important
        for pid_key in _find_colony_product_ids(colony):
            pid = str(pid_key)
            qty = _get_stockpile_quantity(colony, pid)
            pname = _get_product_name(state, pid)

            # Simple flow estimate: we don't have historical snapshots via API,
            # so we estimate from production/consumption if available
            net = 0.0  # TODO: derive from production buildings vs population consumption
            depletion = days_to_depletion(qty, -net if net < 0 else 0)
            severity = classify_depletion_severity(depletion)

            resources.append(ResourceStatus(
                product_id=pid,
                product_name=pname,
                quantity=qty,
                net_flow_per_day=net,
                days_to_depletion=depletion,
                severity=severity,
            ))

        alerts = []
        food_resources = [r for r in resources if "food" in r.product_name.lower()]
        for fr in food_resources:
            if fr.severity == "critical":
                msg = f"CRITICAL: {cname} food ({fr.product_name}) depleting in <1 day"
                alerts.append(msg)
                critical_issues.append(msg)
            elif fr.severity == "warning":
                alerts.append(f"WARNING: {cname} food low — {fr.days_to_depletion:.1f} days")

        colony_analyses.append(ColonyAnalysis(
            colony_id=cid,
            colony_name=cname,
            body_name=body_name,
            population=population,
            labor_capacity=0,  # TODO: derive from buildings
            unemployed=0,
            resources=resources,
            critical_alerts=alerts,
            construction_slots_used=slots_used,
            construction_slots_total=slots_total,
        ))

    # -- Fleets --
    fleet_analyses = []
    for fleet in state.fleets:
        fid = str(fleet.get("id", ""))
        fname = fleet.get("name", f"Fleet {fid[:6]}")
        ships = fleet.get("ships", [])

        # Location
        loc_body_id = fleet.get("location_body_id")
        if loc_body_id:
            body = state.bodies_by_id.get(str(loc_body_id), {})
            location = body.get("name", str(loc_body_id))
        else:
            dest = fleet.get("destination_body_id", "unknown")
            body = state.bodies_by_id.get(str(dest), {})
            location = f"In transit → {body.get('name', dest)}"

        fuel, food, medicine, crew = _sum_fleet_supplies(fleet)

        # Fuel range: how many typical intra-system jumps (1000 distance = 10 fuel/ship)
        ship_count = len(ships)
        fuel_per_jump = max(1, math.ceil(1000 / 100) * ship_count)
        fuel_range = int(fuel / fuel_per_jump) if fuel_per_jump > 0 else 0

        food_days = _fleet_food_days(food, crew)

        alerts = []
        if food_days is not None and food_days < 1:
            msg = f"CRITICAL: Fleet {fname} food < 1 day ({food_days:.1f}d)"
            alerts.append(msg)
            critical_issues.append(msg)
        if fuel < fuel_per_jump and ship_count > 0:
            alerts.append(f"WARNING: Fleet {fname} insufficient fuel for next jump")

        fleet_analyses.append(FleetAnalysis(
            fleet_id=fid,
            fleet_name=fname,
            location=location,
            ship_count=ship_count,
            fuel_total=fuel,
            food_total=food,
            medicine_total=medicine,
            fuel_range_bodies=fuel_range,
            days_of_food=food_days,
            crew_count=crew,
            alerts=alerts,
        ))

    # -- Routes --
    route_analyses = []
    for route in state.routes:
        rid = str(route.get("id", ""))
        rname = route.get("name", f"Route {rid[:6]}")
        status = route.get("status", "unknown")
        stops = route.get("stops", [])
        fleets = route.get("fleet_ids", route.get("assigned_fleets", []))

        alerts = []
        if status == "stalled":
            msg = f"Route {rname} is stalled"
            alerts.append(msg)
            critical_issues.append(msg)

        route_analyses.append(RouteAnalysis(
            route_id=rid,
            route_name=rname,
            status=status,
            stop_count=len(stops),
            fleet_count=len(fleets) if isinstance(fleets, list) else 0,
            alerts=alerts,
        ))

    # -- Summary --
    summary_parts = [
        f"{len(state.colonies)} colonies, {len(state.fleets)} fleets, {len(state.routes)} routes.",
    ]
    if critical_issues:
        summary_parts.append(f"{len(critical_issues)} critical issues.")
    else:
        summary_parts.append("No critical issues.")

    return EmpireAnalysis(
        colonies=colony_analyses,
        fleets=fleet_analyses,
        routes=route_analyses,
        critical_issues=critical_issues,
        summary=" ".join(summary_parts),
    )


def _find_colony_product_ids(colony: dict) -> list[str]:
    """Extract all product IDs present in a colony's stockpile."""
    stockpile = colony.get("stockpile", {})
    batches = stockpile.get("batches", [])
    seen = set()
    result = []
    for b in batches:
        pid = str(b.get("product_id", ""))
        if pid and pid not in seen:
            seen.add(pid)
            result.append(pid)
    return result


def format_analysis_for_brain(analysis: EmpireAnalysis) -> str:
    """Format the empire analysis as a concise text briefing for the brain prompt."""
    lines = [f"=== EMPIRE STATUS === {analysis.summary}"]

    if analysis.critical_issues:
        lines.append("\nCRITICAL ISSUES:")
        for issue in analysis.critical_issues:
            lines.append(f"  ! {issue}")

    lines.append(f"\nCOLONIES ({len(analysis.colonies)}):")
    for c in analysis.colonies:
        slot_str = f"slots {c.construction_slots_used}/{c.construction_slots_total}"
        lines.append(f"  {c.colony_name} ({c.body_name}) id={c.colony_id} — pop {c.population}, {slot_str}")
        for r in c.resources:
            if r.severity != "ok":
                dep = f", depletes in {r.days_to_depletion:.1f}d" if r.days_to_depletion is not None else ""
                lines.append(f"    {r.product_name}: {r.quantity:.0f}{dep} [{r.severity.upper()}]")
        for alert in c.critical_alerts:
            lines.append(f"    ! {alert}")

    lines.append(f"\nFLEETS ({len(analysis.fleets)}):")
    for f in analysis.fleets:
        food_str = f"{f.days_of_food:.1f}d food" if f.days_of_food is not None else "no crew"
        lines.append(
            f"  {f.fleet_name} @ {f.location} — "
            f"{f.ship_count} ships, {f.crew_count} crew, "
            f"fuel={f.fuel_total:.0f} ({f.fuel_range_bodies} jumps), {food_str}"
        )
        for alert in f.alerts:
            lines.append(f"    ! {alert}")

    if analysis.routes:
        lines.append(f"\nROUTES ({len(analysis.routes)}):")
        for r in analysis.routes:
            lines.append(
                f"  {r.route_name} [{r.status}] — {r.stop_count} stops, {r.fleet_count} fleets"
            )
            for alert in r.alerts:
                lines.append(f"    ! {alert}")

    return "\n".join(lines)
