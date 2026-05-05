# StarCommandMMO Integration Plan

Nora plays StarCommandMMO as an autonomous agent via the game's REST API.

## Architecture

```
nora/
  game/
    __init__.py
    client.py           # Async HTTP client for StarCommandMMO REST API
    calculators.py      # Strategic calculations (replicated from frontend)
    actions.py          # ActionHandlers that wrap API calls as brain tools
  perception/
    browser_game.py     # InputPlugin — polls game state, detects events
  prompts/
    game_brain.yaml     # Game-specific brain prompt
```

Fits into existing Nora pipeline:
- `BrowserGameInput(InputPlugin)` — same pattern as TerrariumInput
- Game action handlers register alongside existing file/shell handlers
- Goal system drives multi-step objectives (colonize, establish routes, etc.)
- Memory stores strategic lessons learned across sessions

## Game API Surface (key endpoints)

### State
- `GET /api/game/state` — full empire state (colonies, fleets, routes, designs, alerts)

### Colony
- `POST /api/colonies` — create colony
- `POST /api/buildings/{id}/construct` — build structure (colonyId, slotIndex, buildingType)
- `POST /api/buildings/{id}/start-production` — start production batch
- `POST /api/buildings/{id}/pause-production` / `resume-production`
- `POST /api/colonies/{id}/population-policy` — update population policy

### Fleet
- `POST /api/fleets` — create fleet
- `POST /api/fleets/{id}/move` — move fleet to destination
- `POST /api/fleets/{id}/dock` / `undock`
- `POST /api/fleets/{id}/merge` — merge fleets
- `POST /api/ships/{id}/supply` — load fuel/food/medicine
- `POST /api/ships/{id}/unload-supplies`
- `POST /api/ships/{id}/load-cargo` / `unload-cargo`

### Routes
- `POST /api/routes` — create trade route
- `PUT /api/routes/{id}` — update route
- `POST /api/routes/{id}/pause` / `resume`

### Ships
- `POST /api/designs` — save ship design
- `POST /api/buildings/{id}/start-ship-construction` — commission build

## Frontend-Computed Values to Replicate

The API returns raw data. These strategic calculations exist only in the frontend
and must be replicated in Python for the bot to make informed decisions.

### Burn Rate & Depletion
```python
burn_rate = (first_amount - last_amount) / time_diff_days
days_to_depletion = current_amount / burn_rate  # when burn_rate > 0
```

### Net Resource Flow (per colony, per resource)
```python
net_flow = (production_per_day + inbound_route_per_day) - (consumption_per_day + outbound_route_per_day)
route_flow_per_day = quantity / cycle_days
```

### Fleet Fuel
```python
fuel_for_journey = ceil(distance / 100) * ship_count
# Per-ship (time-based):
fuel_used = (travel_time_seconds / 3600) * (ship_fuel_rate * 10) / fuel_efficiency
```

### Distance
```python
# Inter-system:
stellar_distance = sqrt(dx**2 + dy**2)
total_distance = floor(stellar_distance * 100 + origin_orbit_offset + dest_orbit_offset)

# Intra-system planet-to-planet:
distance = abs(origin_orbit - dest_orbit) * 1000

# Travel time:
travel_time = distance / (slowest_ship_speed * 10)
```

### Population Growth
```python
projected_pop = current_pop * (1 + net_growth_rate) ** days_ahead
net_growth_rate = growth_rate - death_rate
```

### Crew Aging
```python
age_increment = elapsed_seconds * (food_mod * medicine_mod * goods_mod)
# food_mod: no_food=10.0, luxury=0.5, fortified=0.7, basic=1.0
# medicine_mod: advanced=0.8, basic=0.9, none=1.1
# goods_mod: luxury=0.9, basic=0.95, none=1.05
```

## Brain Tools (what the model sees)

High-level, decision-focused. The model never sees raw API details.

| Tool | Args | Purpose |
|------|------|---------|
| `game_overview` | — | Empire summary: colonies, fleets, alerts, critical issues |
| `planet_detail` | planet_id | Stockpiles, construction, labor, production, depletion forecasts |
| `fleet_detail` | fleet_id | Location, ships, supplies, fuel range, crew health |
| `build_structure` | colony_id, slot_index, building_type | Construct a building |
| `start_production` | building_id, product_id, quantity | Start production batch |
| `move_fleet` | fleet_id, destination_id | Move fleet to a body |
| `supply_fleet` | fleet_id, fuel, food, medicine | Load supplies onto fleet ships |
| `create_route` | name, stops, is_loop | Create automated trade route |
| `pause_route` / `resume_route` | route_id | Control route execution |
| `assign_labor` | colony_id, policy | Update population/labor policy |

## Game Perception Loop

```
every N seconds (configurable, default 60):
  1. GET /api/game/state
  2. Run calculators (depletion, flows, etc.)
  3. Diff against previous state → detect events
  4. If critical alert or significant change → yield PerceptionEvent
  5. If idle (no changes) → skip (don't waste brain cycles)
```

Event types that trigger brain involvement:
- Critical alerts (starvation, stranded fleet, construction stall)
- Construction/production complete (what to build/produce next?)
- Fleet arrived at destination (next move?)
- Route stalled (diagnose and fix)
- Periodic strategic review (every ~5 minutes)

## Config Addition (config.yaml)

```yaml
game:
  enabled: true
  base_url: http://localhost:5173/api   # or wherever the game API runs
  email: nora@bot.local
  password: nora_password
  poll_interval: 60.0
  strategic_review_interval: 300.0
  model: qwen3.5:27b                    # or whatever model is assigned
```

## Implementation Order

1. `game/client.py` — API client (auth + key endpoints)
2. `game/calculators.py` — strategic calculations
3. `game/actions.py` — action handlers wrapping API as brain tools
4. `perception/browser_game.py` — input plugin with state diffing
5. `prompts/game_brain.yaml` — game-specific brain prompt
6. Wire into config.yaml + main.py

## Model Size Notes

- **9B**: Can handle reactive play (respond to alerts, simple build queues) with this architecture
- **27B Q4_K_M**: Can handle strategic play (route planning, supply optimization, proactive expansion)
- The key enabler: model receives pre-computed strategic data (depletion forecasts, net flows), not raw numbers
- Tool schema is simple (pick from ~10 tools with clear args), not open-ended DOM interaction

## Optional Future: Playwright Visual Mode

Add later as a separate layer — Playwright opens the browser, API client drives actions,
browser just reflects what's happening. Useful for demos / debugging, not required for play.
