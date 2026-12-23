"""What the heat pump itself answers on the P1/P2 bus (#1561).

The bridge writes as a second controller. Its own command, and the setting it
shows afterwards, prove nothing about the heat pump. Every unique ID names the
sender: S0 is the main controller, S1 is the heat pump. Measured on an
EPRA12EAV3, the heat pump answered every change within two seconds:

- heating off and on: Valve_Zone_Main went off and on
- hot-water boost: SHC_Tank went on and off
- offset +1, 0, -1, 0: LWT_Setpoint went 31, 32, 31, 30, 31

So P1/P2 is enough. An installation needs no ESPAltherma to confirm a change.
"""
from __future__ import annotations

import math
import re
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .native_liveness import current
from .native_provider import Blocked, require

VALVE = re.compile(r"P1P2MQTT_([A-Za-z0-9_-]+)_S1_Valve_Zone_Main_1\Z")
BOOST = re.compile(r"P1P2MQTT_([A-Za-z0-9_-]+)_S1_SHC_Tank_1\Z")
_DEVIATION = re.compile(r"P1P2MQTT_([A-Za-z0-9_-]+)_S0_Deviation_Heating_0\Z")


def _device(hass: HomeAssistant, row: er.RegistryEntry, expected: str) -> bool:
    device = dr.async_get(hass).async_get(row.device_id or "")
    return bool(device and ("mqtt", expected) in device.identifiers
                and getattr(device, "model", None) == "P1P2MQTT_bridge")


def is_answer(row: er.RegistryEntry | None, pattern: re.Pattern[str]) -> bool:
    return bool(row and row.domain == "binary_sensor" and row.platform == "mqtt" and not row.disabled_by
                and pattern.fullmatch(row.unique_id))


def answers(hass: HomeAssistant, pattern: re.Pattern[str], group: str, target: er.RegistryEntry) -> list[er.RegistryEntry]:
    """The heat pump's own bit. A bridge switch can only be answered on the same bus."""
    found = []
    for row in er.async_get(hass).entities.values():
        match = pattern.fullmatch(row.unique_id) if is_answer(row, pattern) else None
        if (match and _device(hass, row, f"{match[1]}_{group}")
                and (target.platform != "mqtt" or target.unique_id.startswith(f"P1P2MQTT_{match[1]}_S0_"))):
            found.append(row)
    return found


def setpoint(hass: HomeAssistant, deviation: str) -> str:
    """The water temperature the heat pump says it works towards, on the same bridge as this offset."""
    registry = er.async_get(hass)
    row = registry.async_get(deviation)
    match = _DEVIATION.fullmatch(row.unique_id) if row and row.platform == "mqtt" else None
    entity = registry.async_get_entity_id("sensor", "mqtt", f"P1P2MQTT_{match[1]}_S1_LWT_Setpoint_1") if match else None
    found = registry.async_get(entity) if entity else None
    return entity if match and entity and found and not found.disabled_by and _device(hass, found, match[1] + "_LWT") else ""


def heating(hass: HomeAssistant, row: er.RegistryEntry, value: str) -> str:
    """The valve can also close while heating stays on. Off needs the controller's word too."""
    require(value in ("on", "off"), "invalid_readback")
    if value == "off":
        switch = er.async_get(hass).async_get_entity_id(
            "switch", "mqtt", row.unique_id.replace("_S1_Valve_Zone_Main_1", "_S0_Altherma_On_0"))
        state = hass.states.get(switch) if switch else None
        require(state is not None and state.state == "off", "feedback_disagrees")
    return value


class Follow:
    """Did the heat pump's water setpoint move with the offset?

    The setpoint also moves with the weather, so only the step around a change
    counts. After a restart there is no earlier value to compare with. The
    offset then counts as before: the main controller reports it on the bus.
    """

    def __init__(self) -> None:
        self.base: dict[str, tuple[float, float]] = {}

    def check(self, hass: HomeAssistant, deviation: str, offset: float, now: float) -> None:
        entity = setpoint(hass, deviation)
        require(entity, "independent_feedback_required")
        try:
            water = float(current(hass, entity, now)[0].state)
        except ValueError as error:
            raise Blocked("invalid_readback") from error
        require(math.isfinite(water), "invalid_readback")
        old_offset, old_water = self.base.get(deviation, (offset, water))
        # The bridge shows whole degrees and the curve drifts, so half a step is enough.
        require(offset == old_offset or (water - old_water) / (offset - old_offset) >= 0.5, "unit_not_following")
        self.base[deviation] = offset, water


def same_source(hass: HomeAssistant, row: tuple[Any, ...] | None, origin: tuple[str, str]) -> bool:
    """One P1/P2 bridge spreads its sensors over several devices of one MQTT entry.

    row is a registry identity (.., unique ID, platform, entry, device), origin is (device, entry)."""
    if not row or row[4] != origin[1]:
        return False
    if row[5] == origin[0]:
        return True
    device = dr.async_get(hass).async_get(origin[0])
    if device is None or getattr(device, "model", None) != "P1P2MQTT_bridge":
        return False
    return any(domain == "mqtt" and name.endswith("_LWT")
               and re.match(rf"P1P2MQTT_{re.escape(name[:-4])}_(?:[A-Z][A-Z0-9]|Gas|LWT)_", str(row[2]))
               for domain, name in device.identifiers)
