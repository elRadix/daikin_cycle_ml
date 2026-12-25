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
# Units without a zone valve, such as the EVLQ hybrid, do not report Valve_Zone_Main. On the
# EPRA12EAV3 this bit followed the same two stops and starts as the valve, within two seconds.
ACTIVE = re.compile(r"P1P2MQTT_([A-Za-z0-9_-]+)_S1_Climate_Active_Q4_1\Z")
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


def is_heating(row: er.RegistryEntry | None) -> bool:
    return is_answer(row, VALVE) or is_answer(row, ACTIVE)


def space_answers(hass: HomeAssistant, target: er.RegistryEntry) -> list[er.RegistryEntry]:
    """The zone valve, or without one the active bit of the same heat pump."""
    valves = answers(hass, VALVE, "Mode", target)
    taken = {match[1] for row in valves if (match := VALVE.fullmatch(row.unique_id))}
    return valves + [row for row in answers(hass, ACTIVE, "Unknown", target)
                     if (match := ACTIVE.fullmatch(row.unique_id)) and match[1] not in taken]


# ESPAltherma 2.0 names a reading "<prefix>_<label key>": "LW setpoint (main)" becomes
# espaltherma_lw_setpoint_main. "LW setpoint (add)" is the second zone, never the offset's.
_ESP_SETPOINT = re.compile(r"espaltherma.*_lw_setpoint_main\Z", re.IGNORECASE)


def is_esp_setpoint(hass: HomeAssistant, row: er.RegistryEntry | None) -> bool:
    """ESPAltherma's reading of the water temperature the heat pump works towards (#1651).

    It is read from the unit itself, so without P1/P2 it shows whether an Onecta offset arrived."""
    from .blueprint_support import installation_entity_identity

    return bool(row and row.domain == "sensor" and not row.disabled_by and _ESP_SETPOINT.search(row.unique_id)
                and installation_entity_identity(hass, row.entity_id, "mqtt"))


def setpoint(hass: HomeAssistant, deviation: str) -> str:
    """The water temperature the heat pump says it works towards, on the same bridge as this offset.

    ESPAltherma's own setpoint reading is that temperature itself."""
    registry = er.async_get(hass)
    row = registry.async_get(deviation)
    if is_esp_setpoint(hass, row):
        return deviation
    match = _DEVIATION.fullmatch(row.unique_id) if row and row.platform == "mqtt" else None
    entity = registry.async_get_entity_id("sensor", "mqtt", f"P1P2MQTT_{match[1]}_S1_LWT_Setpoint_1") if match else None
    found = registry.async_get(entity) if entity else None
    return entity if match and entity and found and not found.disabled_by and _device(hass, found, match[1] + "_LWT") else ""


def heating(hass: HomeAssistant, row: er.RegistryEntry, value: str) -> str:
    """The valve or the bit can also go off while heating stays on. Off needs the controller's word too."""
    require(value in ("on", "off"), "invalid_readback")
    if value == "off":
        switch = er.async_get(hass).async_get_entity_id(
            "switch", "mqtt", re.sub(r"_S1_(?:Valve_Zone_Main|Climate_Active_Q4)_1\Z", "_S0_Altherma_On_0", row.unique_id))
        state = hass.states.get(switch) if switch else None
        require(state is not None and state.state == "off", "feedback_disagrees")
    return value


class Follow:
    """Did the heat pump's water setpoint move with the offset?

    The setpoint also moves with the weather, so only the step around a change
    counts. While a command waits for its answer, the starting point is the one
    stored with that command, also after a restart.
    """

    def __init__(self) -> None:
        self.base: dict[str, tuple[float, float]] = {}
        self.waiting: dict[str, dict[str, Any]] = {}

    def check(self, hass: HomeAssistant, name: str, deviation: str, offset: float, now: float) -> tuple[str, float, float]:
        entity = setpoint(hass, deviation)
        require(entity, "independent_feedback_required")
        try:
            water = float(current(hass, entity, now)[0].state)
        except ValueError as error:
            raise Blocked("invalid_readback") from error
        require(math.isfinite(water), "invalid_readback")
        open_command = self.waiting.get(name)
        if open_command:
            start = open_command["from"]
            require(start and start[0] == deviation, "unit_not_following")
            old_offset, old_water = start[1:]
            before, after = (float(value) for value in open_command["step"])
            if offset == old_offset == before:
                # Sent back before the heat pump ever answered: it may not show the changed value now.
                require((water - old_water) / (after - before) < 0.5, "unit_not_following")
        else:
            old_offset, old_water = self.base.get(deviation, (offset, water))
        # The bridge shows whole degrees and the curve drifts, so half a step is enough.
        require(offset == old_offset or (water - old_water) / (offset - old_offset) >= 0.5, "unit_not_following")
        self.base[deviation] = offset, water
        return deviation, offset, water


def bridge(hass: HomeAssistant, device_id: str) -> str:
    """The name of the P1/P2 bridge a device belongs to, or ""."""
    device = dr.async_get(hass).async_get(device_id)
    if device is None or getattr(device, "model", None) != "P1P2MQTT_bridge":
        return ""
    return next((name.rpartition("_")[0] for domain, name in device.identifiers if domain == "mqtt"), "")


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
