"""#1614: the tank target for the Planner, and whether the user can change it there.

Read-only: this names the one entity that sets the target on this heat pump. The
card changes it with Home Assistant's own service, only when the user presses the
button. A tank on the unit's own curve takes a target only through ESPAltherma,
which can give the curve back.
"""
from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er

from . import native_p1p2
from .native_profiles import HOT

NUMBER = "_hot_water_target"
OFFLINE = ("unknown", "unavailable")


def _num(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _own(hass: HomeAssistant, rows: list[er.RegistryEntry], tank: str | None) -> er.RegistryEntry | None:
    """The one that belongs to the device of the tank sensor, or the only one."""
    source = er.async_get(hass).async_get(tank) if tank else None
    same = [r for r in rows if source and source.device_id and r.device_id == source.device_id]
    found = same or rows
    return found[0] if len(found) == 1 else None


def _candidates(hass: HomeAssistant, coordinator: Any, tank: str | None, onecta: str | None) -> Iterator[tuple[str, str, State]]:
    """(route, entity, state) of every control that is online, best first."""
    registry = er.async_get(hass)
    rows = [r for r in registry.entities.values() if not r.disabled_by]
    esp = _own(hass, [r for r in rows if r.domain == "number" and r.platform == "mqtt" and r.unique_id.endswith(NUMBER)], tank)
    bridge = _own(hass, [r for r in rows if r.domain == "climate" and r.platform == "mqtt"
                         and (match := native_p1p2.TANK.fullmatch(r.unique_id)) and match[2] == "Setpoint"], None)
    for route, entity in (("espaltherma", esp.entity_id if esp else None), ("p1p2", bridge.entity_id if bridge else None),
                          ("onecta", onecta)):
        state = hass.states.get(entity) if entity else None
        if entity and state is not None and state.state not in OFFLINE:
            if route == "p1p2" and native_p1p2.tank_on_curve(hass, coordinator.entry, entity):
                continue
            yield route, entity, state


def _limits(hass: HomeAssistant, route: str, state: State) -> tuple[float, float, float] | None:
    attrs = state.attributes
    keys = ("min", "max", "step") if route == "espaltherma" else ("min_temp", "max_temp", "target_temp_step")
    low, high, step = (_num(attrs.get(k)) for k in keys)
    unit = attrs.get("unit_of_measurement") if route == "espaltherma" else hass.config.units.temperature_unit
    if unit != UnitOfTemperature.CELSIUS or low is None or high is None or not 20 <= low < high <= 80:
        return None                 # Onecta reports -127 to 127 when the unit works out its own target
    return low, high, max(1.0, step or 1.0)


def _smart(coordinator: Any) -> bool:
    """Smart hot water holds a temperature now: it puts the original back by itself."""
    runtime = getattr(getattr(coordinator, "control", None), "native", None)
    action = (getattr(getattr(runtime, "notifications", None), "actions", None) or {}).get(HOT) or {}
    # Through Onecta it moves the time in the schedule, not the temperature.
    return action.get("via") not in (None, "onecta") and not (action["returning"] and action["confirmed_at"])


def facts(hass: HomeAssistant, coordinator: Any, *, target_c: float | None, source: str | None,
          tank: str | None, onecta: str | None) -> dict[str, Any] | None:
    """What the Planner shows. ``target_c`` is what the unit reports, not the entity's own number."""
    out: dict[str, Any] = {"target_c": target_c if source != "observed" else None, "route": None, "entity": None,
                           "by": None, "curve": None, "restore": None, "reason": "no_control"}
    for route, entity, state in _candidates(hass, coordinator, tank, onecta):
        limits = _limits(hass, route, state)
        if limits is None:
            continue
        low, high, step = limits
        out.update(route=route, entity=entity, min=low, max=high, step=step, by="set", reason=None)
        attrs = state.attributes
        if route == "espaltherma":
            changed = (_num(attrs.get("curve_orig_hi")) or -1) >= 0 or (_num(attrs.get("held")) or -1) >= 0
            warm, cold = _num(float(state.state)), _num(attrs.get("curve_low"))
            if not changed:
                out.update(by="curve", curve=[warm, cold] if cold is not None else None)
            row = er.async_get(hass).async_get(entity)
            button = er.async_get(hass).async_get_entity_id("button", "mqtt", f"{row.unique_id}_restore") if row else None
            if changed and button and hass.states.get(button):
                out["restore"] = button
            out["saved"] = attrs.get("ram_only") is not True
            if attrs.get("restoring") is True:
                out["reason"] = "restoring"
        else:
            out["target_c"] = out["target_c"] or _num(attrs.get("temperature"))
        break
    if _smart(coordinator):
        out.update(by="smart", reason="smart")
    return out if out["target_c"] is not None or out["entity"] else None
