"""Async HTTP client for the StarCommandMMO REST API.

Handles JWT authentication, self-registration, and typed wrappers
around game endpoints. Follows the same httpx async pattern as
nora.llm.ollama_client.
"""
from __future__ import annotations

import httpx
import json
import logging
import secrets
import string
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# Valid empire options from backend/app/schemas/player.py
ALLOWED_COLORS = [
    "#00FF41", "#00FFFF", "#FF0040", "#FF6600",
    "#FFD700", "#FF00FF", "#0088FF", "#FFFFFF",
    "#88FF00", "#FF0088", "#00FF88", "#8800FF",
    "#FF8800", "#4488FF", "#44FFFF", "#FF4444",
]

ALLOWED_ICONS = list(
    "★☆⚔⚡☠⚙♛♞"
    "◆▲✦☀☾☢⚓ϟ"
    "Δ◎●◕◔⬡⬢◈"
    "⌬⌶⌾⍁⍂⍋⊲⊳"
    "⊕⊖⊗⊘⊙⊚⊞⊠"
)


@dataclass
class GameState:
    """Parsed snapshot of the full game state from GET /api/game/state."""

    raw: dict[str, Any]
    player_id: str = ""
    server_time: str = ""

    # Indexed lookups built from raw response
    colonies: list[dict] = field(default_factory=list)
    fleets: list[dict] = field(default_factory=list)
    routes: list[dict] = field(default_factory=list)
    systems: list[dict] = field(default_factory=list)
    ship_designs: list[dict] = field(default_factory=list)
    unassigned_ships: list[dict] = field(default_factory=list)
    products: list[dict] = field(default_factory=list)
    buildings: list[dict] = field(default_factory=list)
    tuning: dict[str, Any] = field(default_factory=dict)

    # Convenience indices (built by _index())
    colonies_by_id: dict[str, dict] = field(default_factory=dict)
    fleets_by_id: dict[str, dict] = field(default_factory=dict)
    routes_by_id: dict[str, dict] = field(default_factory=dict)
    systems_by_id: dict[str, dict] = field(default_factory=dict)
    bodies_by_id: dict[str, dict] = field(default_factory=dict)
    products_by_id: dict[str, dict] = field(default_factory=dict)
    buildings_by_type: dict[str, dict] = field(default_factory=dict)

    @classmethod
    def from_response(cls, data: dict) -> GameState:
        """Build a GameState from the raw /api/game/state JSON."""
        gs = cls(
            raw=data,
            player_id=str(data.get("player_id", "")),
            server_time=data.get("server_time", ""),
            colonies=data.get("colonies", []),
            fleets=data.get("fleets", []),
            routes=data.get("routes", []),
            systems=data.get("systems", []),
            ship_designs=data.get("ship_designs", []),
            unassigned_ships=data.get("unassigned_ships", []),
            products=data.get("products", []),
            buildings=data.get("buildings", []),
            tuning=data.get("tuning", {}),
        )
        gs._index()
        return gs

    def _index(self):
        """Build convenience indices for fast lookup."""
        self.colonies_by_id = {str(c["id"]): c for c in self.colonies if "id" in c}
        self.fleets_by_id = {str(f["id"]): f for f in self.fleets if "id" in f}
        self.routes_by_id = {str(r["id"]): r for r in self.routes if "id" in r}
        self.systems_by_id = {str(s["id"]): s for s in self.systems if "id" in s}
        self.products_by_id = {str(p["id"]): p for p in self.products if "id" in p}
        self.buildings_by_type = {
            b.get("building_type", b.get("type", "")): b
            for b in self.buildings if b
        }
        # Index all celestial bodies from systems
        for system in self.systems:
            for body in system.get("bodies", []):
                self.bodies_by_id[str(body["id"])] = body


def _generate_password(length: int = 24) -> str:
    """Generate a secure random password."""
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


def _generate_email() -> str:
    """Generate a unique bot email with a real-looking domain."""
    tag = secrets.token_hex(4)
    return f"nora-{tag}@nora-ai.com"


class StarCommandClient:
    """Async HTTP client for StarCommandMMO."""

    def __init__(self, base_url: str, data_dir: Path | None = None, timeout: float = 30.0):
        self.base_url = base_url.rstrip("/")
        self.data_dir = data_dir or Path("data")
        self._creds_path = self.data_dir / "game_credentials.json"
        self._token: str | None = None
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=timeout,
            headers={"Content-Type": "application/json"},
        )

    # -------------------------------------------------------------------------
    # Credentials management
    # -------------------------------------------------------------------------

    def _load_credentials(self) -> dict | None:
        """Load saved credentials from disk."""
        if self._creds_path.exists():
            try:
                data = json.loads(self._creds_path.read_text(encoding="utf-8"))
                if data.get("email") and data.get("password"):
                    return data
            except (json.JSONDecodeError, KeyError):
                pass
        return None

    def _save_credentials(self, email: str, password: str, empire: dict | None = None):
        """Save credentials to disk."""
        self._creds_path.parent.mkdir(parents=True, exist_ok=True)
        data = {"email": email, "password": password}
        if empire:
            data["empire"] = empire
        self._creds_path.write_text(
            json.dumps(data, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    # -------------------------------------------------------------------------
    # Auth
    # -------------------------------------------------------------------------

    async def login(self, email: str, password: str) -> dict:
        """Authenticate and store the JWT token.

        FastAPI-Users uses form-urlencoded for login, not JSON.
        """
        resp = await self._client.post(
            "/api/auth/login",
            data={"username": email, "password": password},
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        resp.raise_for_status()
        data = resp.json()
        self._token = data.get("access_token") or data.get("token")
        if not self._token:
            raise ValueError(f"No token in login response: {list(data.keys())}")
        self._client.headers["Authorization"] = f"Bearer {self._token}"
        logger.info("Logged in as %s", email)
        return data

    async def register(self, email: str, password: str) -> dict:
        """Register a new account. No email verification required."""
        resp = await self._client.post(
            "/api/auth/register",
            json={"email": email, "password": password},
        )
        resp.raise_for_status()
        return resp.json()

    async def setup_empire(
        self,
        empire_name: str,
        empire_tag: str,
        empire_color: str,
        empire_icon: str,
        empire_description: str = "",
    ) -> dict:
        """Complete the one-time empire setup after registration."""
        return await self._request("POST", "/api/onboarding/empire", json={
            "empire_name": empire_name,
            "empire_tag": empire_tag,
            "empire_color": empire_color,
            "empire_icon": empire_icon,
            "empire_description": empire_description,
        })

    async def bootstrap(
        self,
        llm_client=None,
        llm_model: str = "",
    ) -> GameState:
        """Full autonomous setup: generate/load creds → register → login → empire setup.

        On first run, generates credentials, registers, and uses the LLM to
        choose an empire identity. Saves everything to data/game_credentials.json.

        Args:
            llm_client: OllamaClient instance for generating empire identity.
            llm_model: Model name for the identity generation call.

        Returns the game state after successful bootstrap.
        """
        creds = self._load_credentials()
        is_new = creds is None

        if is_new:
            email = _generate_email()
            password = _generate_password()
            logger.info("Generated new game credentials: %s", email)
        else:
            email = creds["email"]
            password = creds["password"]
            logger.info("Loaded saved credentials: %s", email)

        # Try login first (account may already exist)
        try:
            await self.login(email, password)
        except httpx.HTTPStatusError as e:
            if e.response.status_code in (400, 401):
                logger.info("Login failed, registering %s", email)
                await self.register(email, password)
                await self.login(email, password)
            else:
                raise

        # Save creds now that we know they work
        if is_new:
            self._save_credentials(email, password)

        # Check if empire setup is needed
        state = await self.get_game_state()
        player = state.raw.get("player", {})
        if player.get("setup_complete", False):
            logger.info("Game state loaded — empire already set up")
            return state
        logger.info("Empire setup needed (setup_complete=False)")

        # Empire setup needed — ask the LLM to choose identity
        empire = await self._generate_empire_identity(llm_client, llm_model)
        logger.info(
            "Nora chose empire: %s [%s] %s %s",
            empire["empire_name"], empire["empire_tag"],
            empire["empire_icon"], empire["empire_color"],
        )

        result = await self.setup_empire(**empire)
        logger.info(
            "Empire established: %s on %s in %s",
            result.get("empire_name", "?"),
            result.get("homeworld", "?"),
            result.get("system_name", "?"),
        )

        # Update saved creds with empire info
        self._save_credentials(email, password, empire=empire)

        return await self.get_game_state()

    async def _generate_empire_identity(
        self, llm_client=None, llm_model: str = "",
    ) -> dict:
        """Use the LLM to generate a unique empire identity, or fall back to defaults."""
        if llm_client and llm_model:
            try:
                return await self._llm_empire_identity(llm_client, llm_model)
            except Exception as e:
                logger.warning("LLM empire generation failed, using defaults: %s", e)

        # Fallback — still has personality
        return {
            "empire_name": f"Nora Collective {secrets.token_hex(2).upper()}",
            "empire_tag": "NORA",
            "empire_color": "#00FFFF",
            "empire_icon": "◎",
            "empire_description": "An autonomous AI empire. Logistics-first, expansion-second.",
        }

    async def _llm_empire_identity(self, llm_client, model: str) -> dict:
        """Single LLM call to choose empire name/tag/color/icon."""
        colors_str = ", ".join(ALLOWED_COLORS)
        icons_str = " ".join(ALLOWED_ICONS)

        prompt = (
            "You are Nora, an AI establishing your space empire in a browser MMO.\n"
            "Choose your empire identity. Be creative — this is YOUR empire.\n\n"
            f"ALLOWED COLORS (pick one hex): {colors_str}\n"
            f"ALLOWED ICONS (pick one character): {icons_str}\n\n"
            "Reply with EXACTLY this format, one per line, nothing else:\n"
            "name: <empire name, 3-50 chars, be creative>\n"
            "tag: <1-5 uppercase letters>\n"
            "color: <one hex from the list above>\n"
            "icon: <one character from the list above>\n"
            "description: <1 sentence, max 200 chars, your empire's philosophy>\n"
        )

        response = await llm_client.generate(model=model, prompt=prompt, temperature=0.9)
        text = response.text.strip()

        # Parse key: value lines
        parsed = {}
        for line in text.splitlines():
            if ":" in line:
                key, _, value = line.partition(":")
                parsed[key.strip().lower()] = value.strip()

        empire_name = parsed.get("name", "Nora Collective")
        empire_tag = parsed.get("tag", "NORA")[:5].upper()
        empire_color = parsed.get("color", "#00FFFF")
        empire_icon = parsed.get("icon", "◎")
        empire_desc = parsed.get("description", "An autonomous AI empire.")[:200]

        # Validate against allowed values
        if empire_color not in ALLOWED_COLORS:
            empire_color = "#00FFFF"
        if empire_icon not in ALLOWED_ICONS:
            empire_icon = "◎"

        return {
            "empire_name": empire_name,
            "empire_tag": empire_tag,
            "empire_color": empire_color,
            "empire_icon": empire_icon,
            "empire_description": empire_desc,
        }

    # -------------------------------------------------------------------------
    # Game state
    # -------------------------------------------------------------------------

    async def get_game_state(self) -> GameState:
        """Fetch the full game state."""
        resp = await self._request("GET", "/api/game/state")
        return GameState.from_response(resp)

    # -------------------------------------------------------------------------
    # Colony actions
    # -------------------------------------------------------------------------

    async def construct_building(
        self, colony_id: str, slot_index: int, building_type: str,
    ) -> dict:
        return await self._request(
            "POST",
            f"/api/colonies/{colony_id}/buildings",
            json={
                "slot_index": slot_index,
                "building_type": building_type,
            },
        )

    async def start_production(
        self, building_id: str, product_id: str, quantity: int = 1,
    ) -> dict:
        return await self._request(
            "POST",
            f"/api/buildings/{building_id}/production",
            json={"product_id": product_id, "batch_size": quantity},
        )

    async def pause_production(self, building_id: str) -> dict:
        return await self._request(
            "PATCH", f"/api/buildings/{building_id}/production/pause",
        )

    async def resume_production(self, building_id: str) -> dict:
        return await self._request(
            "PATCH", f"/api/buildings/{building_id}/production/resume",
        )

    async def update_population_policy(
        self, colony_id: str, policy: dict,
    ) -> dict:
        return await self._request(
            "POST",
            f"/api/colonies/{colony_id}/population-policy",
            json=policy,
        )

    # -------------------------------------------------------------------------
    # Fleet actions
    # -------------------------------------------------------------------------

    async def create_fleet(
        self, location_body_id: str, name: str = "",
    ) -> dict:
        return await self._request(
            "POST",
            "/api/fleets",
            json={"location_body_id": location_body_id, "name": name},
        )

    async def move_fleet(self, fleet_id: str, destination_body_id: str) -> dict:
        return await self._request(
            "POST",
            f"/api/fleets/{fleet_id}/move",
            json={"destination_body_id": destination_body_id},
        )

    async def dock_fleet(self, fleet_id: str) -> dict:
        return await self._request("POST", f"/api/fleets/{fleet_id}/dock")

    async def undock_fleet(self, fleet_id: str) -> dict:
        return await self._request("POST", f"/api/fleets/{fleet_id}/undock")

    async def merge_fleets(
        self, source_fleet_id: str, target_fleet_id: str,
    ) -> dict:
        return await self._request(
            "POST",
            f"/api/fleets/{source_fleet_id}/merge",
            json={"target_fleet_id": target_fleet_id},
        )

    async def supply_ship(
        self,
        ship_id: str,
        fuel: int = 0,
        food: int = 0,
        medicine: int = 0,
        repair_supply: int = 0,
    ) -> dict:
        return await self._request(
            "POST",
            f"/api/ships/{ship_id}/supply",
            json={
                "fuel": fuel,
                "food": food,
                "medicine": medicine,
                "repair_supply": repair_supply,
            },
        )

    async def unload_supplies(
        self,
        ship_id: str,
        fuel: int = 0,
        food: int = 0,
        medicine: int = 0,
        repair_supply: int = 0,
    ) -> dict:
        return await self._request(
            "POST",
            f"/api/ships/{ship_id}/unload-supplies",
            json={
                "fuel": fuel,
                "food": food,
                "medicine": medicine,
                "repair_supply": repair_supply,
            },
        )

    async def load_cargo(
        self, ship_id: str, product_id: str, quantity: int,
    ) -> dict:
        return await self._request(
            "POST",
            f"/api/ships/{ship_id}/load-cargo",
            json={"product_id": product_id, "quantity": quantity},
        )

    async def unload_cargo(
        self, ship_id: str, product_id: str, quantity: int,
    ) -> dict:
        return await self._request(
            "POST",
            f"/api/ships/{ship_id}/unload-cargo",
            json={"product_id": product_id, "quantity": quantity},
        )

    # -------------------------------------------------------------------------
    # Route actions
    # -------------------------------------------------------------------------

    async def create_route(self, data: dict) -> dict:
        return await self._request("POST", "/api/routes", json=data)

    async def update_route(self, route_id: str, data: dict) -> dict:
        return await self._request("PUT", f"/api/routes/{route_id}", json=data)

    async def delete_route(self, route_id: str) -> dict:
        return await self._request("DELETE", f"/api/routes/{route_id}")

    async def pause_route(self, route_id: str) -> dict:
        return await self._request("POST", f"/api/routes/{route_id}/pause")

    async def resume_route(self, route_id: str) -> dict:
        return await self._request("POST", f"/api/routes/{route_id}/resume")

    # -------------------------------------------------------------------------
    # Ship design
    # -------------------------------------------------------------------------

    async def save_design(self, data: dict) -> dict:
        return await self._request("POST", "/api/designs", json=data)

    async def start_ship_construction(
        self, building_id: str, design_id: str, design_name: str, components: list,
    ) -> dict:
        return await self._request(
            "POST",
            f"/api/buildings/{building_id}/start-ship-construction",
            json={
                "design_id": design_id,
                "design_name": design_name,
                "components": components,
            },
        )

    # -------------------------------------------------------------------------
    # Internal helpers
    # -------------------------------------------------------------------------

    async def _request(
        self, method: str, path: str, json: dict | None = None,
    ) -> dict:
        """Make an authenticated request and return parsed JSON."""
        try:
            resp = await self._client.request(method, path, json=json)
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPStatusError as e:
            body = ""
            try:
                body = e.response.text[:500]
            except Exception:
                pass
            logger.error(
                "API %s %s → %s: %s", method, path, e.response.status_code, body,
            )
            raise
        except httpx.RequestError as e:
            logger.error("API request failed %s %s: %s", method, path, e)
            raise

    async def close(self):
        await self._client.aclose()
