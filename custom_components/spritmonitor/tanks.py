"""Which Spritmonitor tank holds the fuel and which the electricity of a vehicle."""
from __future__ import annotations

from .const import TANK_TYPE_ADBLUE, TANK_TYPE_ELECTRICITY

# Spritmonitor's usual numbering, used only when tanks.json could not be fetched
DEFAULT_FUEL_TANK_ID = 1
DEFAULT_ELECTRIC_TANK_ID = 2


def _as_int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def resolve_tank_ids(vehicle: dict | None, tanks: list[dict] | None) -> dict[str, int | None]:
    """Return the ids of the vehicle's fuel tank and electricity tank.

    Uses the tank types from tanks.json, so it works however the tanks are numbered (for
    example a PHEV whose electricity tank is tank 1). The fuel tank is the vehicle's main tank
    when that holds fuel, otherwise its first fuel tank; AdBlue is never taken as the fuel tank.
    A tank type the vehicle doesn't have gives None.

    Without tanks.json it falls back to tank 1 for fuel and tank 2 for electricity.
    """
    usable = [t for t in tanks or [] if isinstance(t, dict) and _as_int(t.get("id")) is not None]
    if not usable:
        return {"fuel": DEFAULT_FUEL_TANK_ID, "electric": DEFAULT_ELECTRIC_TANK_ID}

    def tank_type(tank):
        return _as_int(tank.get("fuelsorttype"))

    electric = [t for t in usable if tank_type(t) == TANK_TYPE_ELECTRICITY]
    fuel = [t for t in usable if tank_type(t) not in (TANK_TYPE_ELECTRICITY, TANK_TYPE_ADBLUE)]

    main_id = _as_int((vehicle or {}).get("maintank"))
    fuel_tank = next((t for t in fuel if _as_int(t["id"]) == main_id), fuel[0] if fuel else None)

    return {
        "fuel": _as_int(fuel_tank["id"]) if fuel_tank else None,
        "electric": _as_int(electric[0]["id"]) if electric else None,
    }
