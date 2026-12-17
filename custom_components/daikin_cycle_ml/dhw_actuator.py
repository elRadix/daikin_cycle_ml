"""Serialize DHW commands to a shared Home Assistant actuator (#893)."""
from __future__ import annotations

import asyncio
import math
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from typing import Any

from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er
from homeassistant.util.hass_dict import HassKey

from .engine.control_hold import _same, restore_call

# Offline HA paths use the same event loop. Give equally ready solar an
# opportunity to submit its real intent, not just an optimistic plan flag.
SOLAR_GRACE_S = 0.25
RELEASE_GRACE_S = 120.0
_LOCKS: HassKey[dict[str, asyncio.Lock]] = HassKey("daikin_cycle_ml_dhw_actuator")
KINDS = ("start", "release", "refresh")
BLUEPRINTS = ("solar_boost", "smart_hot_water")
METHODS = {"switch": "switch", "performance": "water_heater", "target": "number",
           "temperature": "water_heater"}


def lock(hass: HomeAssistant, entity: str) -> asyncio.Lock:
    return hass.data.setdefault(_LOCKS, {}).setdefault(entity, asyncio.Lock())


@asynccontextmanager
async def claim_lock(hass: HomeAssistant, entity: str, scope: str | None) -> AsyncIterator[None]:
    async with lock(hass, entity):
        if scope is None:
            yield
        else:
            async with lock(hass, scope):
                yield


def cooldown(state: dict[str, Any], key: str, until: float) -> None:
    items = state.setdefault("dhw_cooldowns", {})
    items[key] = max(until, items.get(key, 0.0))


def cooling(state: dict[str, Any], key: str, now: float) -> bool:
    items = state.get("dhw_cooldowns") or {}
    for expired in [k for k, until in items.items() if until <= now]:
        del items[expired]
    return key in items


def command(entity: str, method: str, value: Any) -> tuple[str, str, dict[str, Any]] | None:
    call = restore_call(entity, value)
    expected = {"switch": ("turn_on", "turn_off"), "performance": ("set_operation_mode",),
                "temperature": ("set_temperature",), "target": ("set_value",)}
    if call is None or call[0] != METHODS.get(method) or call[1] not in expected[method]:
        return None
    return call


def value_of(state: State | None, method: str) -> Any:
    if state is None or state.state in ("unknown", "unavailable"):
        return None
    return state.attributes.get("temperature") if method == "temperature" else state.state


def same(a: Any, b: Any) -> bool:
    return a is not None and b is not None and _same(a, b)


def owner_matches(row: Mapping[str, Any] | None, owner: str, blueprint: str) -> bool:
    return bool(row and row.get("automation") == owner and row.get("blueprint") == blueprint)



def target_identity(hass: HomeAssistant, entity: str) -> list[str] | None:
    """A stable JSON round-trip for a registered ESP hot-water number."""
    row = er.async_get(hass).async_get(entity)
    if row is None or row.platform != "mqtt" or not row.device_id or row.disabled_by is not None:
        return None
    return [row.id, row.config_entry_id or "", row.device_id, row.unique_id]


def ram_target(hass: HomeAssistant, entity: str, identity: Any, held: Any) -> bool:
    """Require explicit firmware working-memory state and the expected hold."""
    state = hass.states.get(entity)
    if not identity or target_identity(hass, entity) != identity or state is None:
        return False
    attrs = state.attributes
    current = attrs.get("held")
    return (attrs.get("ram_only") is True and attrs.get("restoring") is False
            and type(current) is int and same(current, held))


def can_return(hass: HomeAssistant, entity: str, row: Mapping[str, Any]) -> bool:
    """New ESP holds cannot transfer to another device or another firmware hold."""
    return "dhw_identity" not in row or ram_target(hass, entity, row["dhw_identity"], row["value"])


def valid_start(st: State | None, method: str, new: Any) -> bool:
    """Refuse a new target outside the native control's live capability."""
    if st is None or value_of(st, method) is None:
        return False
    if method == "switch":
        return bool(new == "on")
    if method == "performance":
        return bool(new == "performance" and new in (st.attributes.get("operation_list") or ()))
    try:
        cap = min(60.0, float(st.attributes.get("max_temp" if method == "temperature" else "max", 60)))
        floor = float(st.attributes.get("min_temp" if method == "temperature" else "min", 0))
        current = float(value_of(st, method))
        value = float(new)
    except (ValueError, TypeError):
        return False
    return math.isfinite(value) and max(floor, current) < value <= cap
