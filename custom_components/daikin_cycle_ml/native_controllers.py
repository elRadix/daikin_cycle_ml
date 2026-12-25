"""Main and backup controller of an installation, for the options screen (#1527).

The order is the ``backend_order`` preference of each native function (automatic by default), the
connections are the operator reviews of ``native_pairing``. Neither one is
write authority: enrollment, live feedback and ownership are checked elsewhere.
"""
from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from . import native_autoconnect
from .native_pairing import administer, connection_reason, review_candidates
from .native_profiles import FIXED, HOT, ORDER, PRICE, ROOM, SUN, TRIM, automatic, ranked
from .native_provider import require

AUTO = "auto"
NAMES = {"p1p2": "P1/P2", "onecta": "Onecta", "espaltherma_v2": "ESPAltherma v2"}
FUNCTIONS = {"heating": (TRIM, SUN, PRICE), "room": (ROOM,), "water": (HOT,)}
ROUTES = {
    "heating": ("p1p2-heating_offset", "onecta-heating_offset", "espaltherma_v2-heating_target"),
    "room": ("onecta-space_heating", "p1p2-space_heating"),
    "water": ("p1p2-hot_water_target", "p1p2-hot_water_boost", "onecta-hot_water_schedule",
              "onecta-hot_water_boost", "espaltherma_v2-hot_water_target"),
}


def native(entry: Any) -> Any:
    """The running native controller of this installation."""
    runtime = getattr(getattr(getattr(entry, "runtime_data", None), "control", None), "native", None)
    require(runtime, "runtime_offline")
    return runtime


async def connections(hass: HomeAssistant, entry: Any) -> dict[str, str]:
    """Saved connections by route: "" when intact, else the reason to review it again."""
    saved = (await administer(hass, entry, "", {"action": "list"}))["routes"]
    return {f'{row["backend"]}-{row["operation"]}': connection_reason(hass, entry, row) for row in saved}


def adapter_status(hass: HomeAssistant, entry: Any, saved: dict[str, str], group: str, backend: str) -> str:
    """The best state over the operations of one adapter: a label key."""
    routes = [route for route in ROUTES[group] if route.startswith(backend + "-")]
    linked = [saved[route] for route in routes if route in saved]
    if linked:
        return "controller_connected" if "" in linked else "route_" + linked[0]
    rows = [row for route in routes for row in review_candidates(hass, entry, route)]
    if any(row["selectable"] for row in rows):
        return "controller_found"
    if group == "room" and rows and rows[0]["reason"] == "missing":
        return "route_missing_space"        # nearly every model has the value, it only has to be switched on (#1671)
    return "route_" + rows[0]["reason"] if rows else "route_no_control"


def present(hass: HomeAssistant, entry: Any, saved: dict[str, str], group: str) -> list[str]:
    """The adapters this home has for a group: one with a control, or with a saved connection."""
    return [backend for backend in NAMES
            if adapter_status(hass, entry, saved, group, backend) != "route_no_control"]


def fixed_water(hass: HomeAssistant) -> bool:
    """Onecta says that the heat pump keeps a fixed water temperature: there is no offset to adjust (#1671)."""
    unit = native_autoconnect.onecta_unit(hass)
    rows = [row for row in er.async_entries_for_device(er.async_get(hass), unit)
            if row.platform == "daikin_onecta" and row.translation_key == "setpointmode"] if unit else []
    state = hass.states.get(rows[0].entity_id) if len(rows) == 1 else None
    return state is not None and state.state in ("fixed", "weather_dependent_cooling_fixed_heating")


async def refresh(entry: Any) -> None:
    """Connect what is certain now, instead of at the next check (#1653)."""
    runtime = native(entry)
    async with runtime.lock:
        runtime.autoconnect_at = 0.0
        added = await native_autoconnect.connect(runtime)
    if added:
        runtime.schedule()


def _functions(view: dict[str, Any], group: str) -> dict[str, dict[str, Any]]:
    """Imported automations keep their own binding and have no order."""
    return {name: view["profiles"][name] for name in FUNCTIONS[group]
            if ORDER.name in view["profiles"][name]["fields"]}


async def orders(entry: Any) -> dict[str, tuple[list[str], bool, bool]]:
    """The adapter order of each group, whether its functions differ, and whether DCM chooses."""
    view = await native(entry).preferences({"action": "read_profiles"})
    out = {}
    for group in FUNCTIONS:
        rows = _functions(view, group)
        found = [ranked(name, row["values"]) for name, row in rows.items()] or [ranked(FUNCTIONS[group][0], {})]
        out[group] = (found[0], any(order != found[0] for order in found),
                      all(automatic(row["values"]) for row in rows.values()))
    return out


async def choose(entry: Any, group: str, main: str, backup: str = "") -> None:
    """Save one order for every native function of the group. Nothing is enrolled."""
    if main == AUTO:
        order = str(ORDER.default)
    else:
        require(main in NAMES and backup in (*NAMES, "") and main != backup, "same_controller")
        order = ",".join(dict.fromkeys(name for name in (main, backup, *NAMES) if name))
        order = FIXED if order == ORDER.default else order      # the user's own choice, not automatic
    runtime = native(entry)
    async with runtime.lock:
        view = await runtime.preferences({"action": "read_profiles"})
        rows = _functions(view, group)
        require(rows, "imported_functions")
        # Check every function first: never save half of a group.
        require(not any(row["enrolled"] or row["stopping"] for row in rows.values()), "stop_unattended_first")
        require(not any(row["reason"] for row in rows.values()), "binding_changed")
        for name, row in rows.items():
            if row["values"][ORDER.name] != order:
                view = await runtime.preferences({
                    "action": "save_profile", "feature": name, "mode": row["mode"], "revision": view["revision"],
                    "scope": row["scope"], "values": {**row["values"], ORDER.name: order}})
