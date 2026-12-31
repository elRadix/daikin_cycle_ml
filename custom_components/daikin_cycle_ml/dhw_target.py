"""#1614: the tank target for the Planner, and whether the user can change it there.

Read-only: this names the one entity that sets the target on this heat pump, and
only when Home Assistant's registry or a connection the user confirmed proves that
it is this heat pump. ``dhw_target_set`` changes it when the user presses the button. A tank on the unit's own curve takes a target only through ESPAltherma,
which can give the curve back.
"""
from __future__ import annotations

import math
import re
from typing import Any

from homeassistant.components.water_heater import WaterHeaterEntityFeature
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from . import native_p1p2
from .engine.dhw_schedule import legionella as current_legionella
from .blueprint_support import installation_entity_identity, installation_source_identity
from .native_pairing import paired_targets
from .native_profiles import HOT
from .temperature_sensor import celsius_temperature_action

NUMBER = "_dhw_target"                # number.<name>_hot_water_target; ESPAltherma, include/topics.h
ONECTA = "daikin_onecta"
OFFLINE = ("unknown", "unavailable")


def _num(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and abs(value) < 1e6 else None


def _devices(hass: HomeAssistant, entry: Any, tank: str | None) -> set[str]:
    """Devices and P1/P2 bridges proven to be this heat pump: its own source, its tank sensor and connections the user confirmed."""
    registry = er.async_get(hass)
    proven = [scope for scope in (installation_source_identity(hass, entry),
                                  installation_entity_identity(hass, tank, "mqtt") if tank else None) if scope]
    rows = [row for entity in paired_targets(hass, entry) if (row := registry.async_get(entity))]
    return {scope[0] for scope in proven} | {row.device_id for row in rows if row.device_id and not row.disabled_by}



DISINFECTION_FIELDS = {
    "2-00": "A442_DHW_Disinfection_Operation_Day",
    "2-01": "A441_DHW_Disinfection",
    "2-02": "A443_DHW_Disinfection_Start_Time",
    "2-03": "A444_DHW_Disinfection_Setpoint",
    "2-04": "A445_DHW_Disinfection_Duration",
}


def _bridge_bindings(hass: HomeAssistant, devices: set[str]) -> set[tuple[str, str]]:
    """Only exact bridge/device and MQTT owner pairs proven by the installation."""
    registry = er.async_get(hass)
    device_registry = dr.async_get(hass)
    bindings: set[tuple[str, str]] = set()
    for device in devices:
        record = device_registry.async_get(device)
        if record is None or getattr(record, "model", None) != "P1P2MQTT_bridge":
            continue
        for platform, identity in record.identifiers:
            if platform != "mqtt":
                continue
            match = re.fullmatch(r"([A-Za-z0-9_-]+)_(LWT|DHW|Mode|FieldSettings)", identity)
            if match is None:
                continue
            bridge = match[1]
            for row in er.async_entries_for_device(registry, device):
                if (row.platform == "mqtt" and row.unique_id.startswith(f"P1P2MQTT_{bridge}_")
                        and (scope := installation_entity_identity(hass, row.entity_id, "mqtt"))
                        and scope[0] == device):
                    bindings.add((bridge, scope[1]))
    return bindings


def hygiene_fields(hass: HomeAssistant, coordinator: Any, tank: str | None) -> dict[str, dict[str, Any]]:
    """Read installer fields from the pump's proven bridge, independently of telemetry."""
    entry = getattr(coordinator, "entry", None)
    if entry is None:
        return {}
    bindings = _bridge_bindings(hass, _devices(hass, entry, tank))
    registry = er.async_get(hass)
    if len(bindings) != 1:
        return {}
    bridge, owner = next(iter(bindings))
    fields: dict[str, dict[str, Any]] = {}
    for code, name in DISINFECTION_FIELDS.items():
        uid = f"P1P2MQTT_{bridge}_FF_{code.replace('-', '_')}_{name}_F"
        entity = registry.async_get_entity_id("sensor", "mqtt", uid)
        if entity is None:
            continue
        scope = installation_entity_identity(hass, entity, "mqtt")
        if not scope or scope[1] != owner or not native_p1p2._device_matches(hass, scope[0], bridge + "_FieldSettings"):
            continue
        state = hass.states.get(entity)
        # A HA-restored value is not a report by the paired bridge.
        # Static installer fields do not need a made-up short expiry, but
        # restored placeholders cannot clear a disinfection window.
        if state is None or state.attributes.get("restored") is True:
            continue
        try:
            value = float(state.state)
        except (TypeError, ValueError):
            continue
        if math.isfinite(value):
            fields[code] = {"value": value}
    return fields


def hygiene_schedule(hass: HomeAssistant, coordinator: Any, now: float, tank: str | None = None) -> dict[str, Any]:
    """Qualify current installer fields at the decision, not an earlier schedule read."""
    from .engine.dhw_comfort import _num as finite_number
    schedule = getattr(coordinator, "dhw_schedule", None) or {}
    cached = schedule.get("legionella") or {}
    if tank is None:
        selected = getattr(getattr(coordinator, "dhw_tank", None), "tank_entity", None)
        tank = selected() if callable(selected) else None
    fields = hygiene_fields(hass, coordinator, tank)
    info = current_legionella(finite_number(cached.get("last_hot_ts")), None, now, fields)
    # A missing enabled/time/duration field cannot authorize a different
    # target. A missing operation day is conservatively reserved every day.
    recurring = info.get("scheduled") or {}
    hour, duration = _num(recurring.get("start_hour")), _num(recurring.get("duration_min"))
    if recurring.get("enabled") not in (0, 1) or (recurring.get("enabled") == 1 and
            (hour is None or not 0 <= hour < 24 or duration is None or not 0 < duration <= 360)):
        info["status"] = "unknown"
    return {**schedule, "legionella": info}


def _candidates(hass: HomeAssistant, coordinator: Any, tank: str | None) -> tuple[list[tuple[str, str, State]], bool]:
    """(route, entity, state) of every control of this heat pump that is online, best first, and whether others exist.

    The only control in Home Assistant can still belong to another heat pump, so being alone proves nothing."""
    devices = _devices(hass, coordinator.entry, tank)
    bindings = _bridge_bindings(hass, devices)
    found: dict[str, list[str]] = {"espaltherma": [], "p1p2": [], "onecta": []}
    out, unproven = [], False
    for row in er.async_get(hass).entities.values():
        if row.disabled_by:
            continue
        own = row.device_id in devices
        if row.platform == "mqtt" and row.domain == "number" and row.unique_id.endswith(NUMBER):
            route = "espaltherma"
        elif row.platform == "mqtt" and row.domain == "climate" and (m := native_p1p2.TANK.fullmatch(row.unique_id)) and m[2] == "Setpoint":
            route = "p1p2"
            scope = installation_entity_identity(hass, row.entity_id, "mqtt")
            own = bool(scope and len(bindings) == 1 and (m[1], scope[1]) in bindings
                       and native_p1p2._device_matches(hass, scope[0], m[1] + "_DHW"))
        elif row.platform == ONECTA and row.domain == "water_heater":
            route = "onecta"
        else:
            continue
        if own and installation_entity_identity(hass, row.entity_id, row.platform):
            found[route].append(row.entity_id)
        else:
            unproven = True
    for route, entities in found.items():
        state = hass.states.get(entities[0]) if len(entities) == 1 else None
        if state is not None and state.state not in OFFLINE:
            if route == "p1p2" and native_p1p2.tank_on_curve(hass, coordinator.entry, entities[0]):
                continue
            features = state.attributes.get("supported_features")
            if route == "onecta" and isinstance(features, int) and not features & WaterHeaterEntityFeature.TARGET_TEMPERATURE:
                continue            # Daikin does not let Onecta set the tank temperature of this unit (#1671)
            out.append((route, entities[0], state))
    return out, unproven


def _limits(hass: HomeAssistant, route: str, state: State) -> tuple[float, float, float] | None:
    attrs = state.attributes
    keys = ("min", "max", "step") if route == "espaltherma" else ("min_temp", "max_temp", "target_temp_step")
    low, high, step = (_num(attrs.get(k)) for k in keys)
    unit_ok = (attrs.get("unit_of_measurement") == UnitOfTemperature.CELSIUS if route == "espaltherma"
               else celsius_temperature_action(hass, state))
    if not unit_ok or low is None or high is None or not 20 <= low < high <= 80:
        return None                 # Onecta reports -127 to 127 when the unit works out its own target
    return low, high, max(1.0, step or 1.0)


def _smart(coordinator: Any) -> bool:
    """Smart hot water holds a temperature now: it puts the original back by itself."""
    runtime = getattr(getattr(coordinator, "control", None), "native", None)
    action = (getattr(getattr(runtime, "notifications", None), "actions", None) or {}).get(HOT) or {}
    # Through Onecta it moves the time in the schedule, not the temperature.
    return action.get("via") not in (None, "onecta") and not (action["returning"] and action["confirmed_at"])


def facts(hass: HomeAssistant, coordinator: Any, *, target_c: float | None, source: str | None,
          tank: str | None) -> dict[str, Any] | None:
    """What the Planner shows. ``target_c`` is what the unit reports, not the entity's own number."""
    out: dict[str, Any] = {"target_c": target_c if source != "observed" else None, "route": None, "entity": None,
                           "by": None, "curve": None, "restore": None, "reason": "no_control"}
    own, unproven = _candidates(hass, coordinator, tank)
    if unproven and not own:
        out["reason"] = "not_linked"
    for route, entity, state in own:
        limits = _limits(hass, route, state)
        if limits is None:
            continue
        warm = None
        if route == "espaltherma":
            try:
                warm = _num(float(state.state))
            except ValueError:
                continue
            if warm is None:
                continue
        low, high, step = limits
        out.update(route=route, entity=entity, min=low, max=high, step=step, by="set", reason=None)
        attrs = state.attributes
        if route == "espaltherma":
            changed = (_num(attrs.get("curve_orig_hi")) or -1) >= 0 or (_num(attrs.get("held")) or -1) >= 0
            cold = _num(attrs.get("curve_low"))
            if not changed:
                out.update(by="curve", curve=[warm, cold] if cold is not None else None)
            row = er.async_get(hass).async_get(entity)
            button = er.async_get(hass).async_get_entity_id("button", "mqtt", f"{row.unique_id}_restore") if row else None
            restore = hass.states.get(button) if button else None
            if (changed and button and restore and restore.state != "unavailable"
                    and installation_entity_identity(hass, button, "mqtt") == installation_entity_identity(hass, entity, "mqtt")):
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
