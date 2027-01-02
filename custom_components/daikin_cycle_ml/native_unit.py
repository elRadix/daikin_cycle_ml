"""What the heat pump itself answers on the P1/P2 bus (#1561).

The bridge writes as a second controller. Its own command, and the setting it
shows afterwards, prove nothing about the heat pump. Every unique ID names the
sender: S0 is the main controller, S1 is the heat pump. Measured on an
EPRA12EAV3, the heat pump answered every change within two seconds:

- heating off and on: Valve_Zone_Main went off and on
- hot-water boost: SHC_Tank went on and off
- offset +1, 0, -1, 0: LWT_Setpoint went 31, 32, 31, 30, 31

P1/P2 can independently confirm changes without ESPAltherma when its exact
reviewed raw S1 answer proves a step. An absolute water target alone is not proof.
"""
from __future__ import annotations

import re
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .native_provider import require

VALVE = re.compile(r"P1P2MQTT_([A-Za-z0-9_-]+)_S1_Valve_Zone_Main_1\Z")
# Units without a zone valve, such as the EVLQ hybrid, do not report Valve_Zone_Main. On the
# EPRA12EAV3 this bit followed the same two stops and starts as the valve, within two seconds.
ACTIVE = re.compile(r"P1P2MQTT_([A-Za-z0-9_-]+)_S1_Climate_Active_Q4_1\Z")
BOOST = re.compile(r"P1P2MQTT_([A-Za-z0-9_-]+)_S1_SHC_Tank_1\Z")
_DEVIATION = re.compile(r"P1P2MQTT_([A-Za-z0-9_-]+)_S0_Deviation_Heating_0\Z")


def discovery_stem(hass: HomeAssistant, device_id: str, group: str) -> str:
    """P1P2MQTT can name discovery devices independently of entity unique IDs."""
    device = dr.async_get(hass).async_get(device_id)
    if not device or getattr(device, "model", None) != "P1P2MQTT_bridge":
        return ""
    suffix = "_" + group
    names = {name.removesuffix(suffix) for domain, name in device.identifiers
             if domain == "mqtt" and name.endswith(suffix)}
    return names.pop() if len(names) == 1 else ""


def source_bridge(hass: HomeAssistant, origin: tuple[str, str]) -> str:
    """Read the bus identity from the registered main-zone source, never its display name."""
    sources = er.async_entries_for_device(er.async_get(hass), origin[0])
    names = {match[1] for source in sources
             if source.platform == "mqtt" and source.config_entry_id == origin[1] and not source.disabled_by
             and (match := re.fullmatch(r"P1P2MQTT_([A-Za-z0-9_-]+)_S1_LWT_Setpoint_1", source.unique_id))}
    return names.pop() if len(names) == 1 else ""


def on_bus(unique_id: str, bus: str) -> bool:
    """Does this entity carry the bus identity in its own unique ID?"""
    return bool(bus and re.match(rf"P1P2MQTT_{re.escape(bus)}_(?:[A-Z][A-Z0-9]|Gas|LWT)_", unique_id))


def is_answer(row: er.RegistryEntry | None, pattern: re.Pattern[str]) -> bool:
    return bool(row and row.domain == "binary_sensor" and row.platform == "mqtt" and not row.disabled_by
                and pattern.fullmatch(row.unique_id))


def answers(hass: HomeAssistant, pattern: re.Pattern[str], group: str, target: er.RegistryEntry) -> list[er.RegistryEntry]:
    """The heat pump's own bit. A bridge switch can only be answered on the same bus."""
    found = []
    for row in er.async_get(hass).entities.values():
        match = pattern.fullmatch(row.unique_id) if is_answer(row, pattern) else None
        if not match:
            continue
        stem = discovery_stem(hass, row.device_id or "", group)
        if not stem:
            continue
        if target.platform == "mqtt":
            if (not target.unique_id.startswith(f"P1P2MQTT_{match[1]}_S0_")
                    or target.config_entry_id != row.config_entry_id):
                continue
            if pattern is VALVE:
                if target.device_id != row.device_id:
                    continue
            else:
                target_group = "DHW" if pattern is BOOST else "Mode"
                if discovery_stem(hass, target.device_id or "", target_group) != stem:
                    continue
        elif stem != match[1]:
            continue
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


def setpoint(hass: HomeAssistant, deviation: str) -> str:
    """The water temperature the heat pump says it works towards, on the same bridge as this offset."""
    registry = er.async_get(hass)
    row = registry.async_get(deviation)
    match = _DEVIATION.fullmatch(row.unique_id) if row and row.platform == "mqtt" else None
    entity = registry.async_get_entity_id("sensor", "mqtt", f"P1P2MQTT_{match[1]}_S1_LWT_Setpoint_1") if match else None
    found = registry.async_get(entity) if entity else None
    return (entity if row and entity and found and not found.disabled_by and found.device_id == row.device_id
            and found.config_entry_id == row.config_entry_id
            and discovery_stem(hass, found.device_id or "", "LWT") else "")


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
    """Setpoint movement alone never proves an offset, in either direction.

    Use the same reviewed receive-only bus proof as Comfort Trim: a current S1
    answer gives the offset the pump received and its own water target. A
    command is only witnessed by two matching answers from a previously steady
    target; the controller's echo plus a coincident weather change is not proof.
    """

    def __init__(self) -> None:
        self.base: dict[str, tuple[float, float]] = {}
        self.waiting: dict[str, dict[str, Any]] = {}

    def check(self, hass: HomeAssistant, name: str, deviation: str, offset: float, now: float,
              receipt_binding: str = "") -> tuple[str, float, float]:
        from .native_p1p2_receipts import ANSWER_S, SKEW, TTL, registered, steady

        receiver = registered(hass, receipt_binding)
        require(receiver and receiver.pair.feedback == deviation, "independent_feedback_required")
        assert receiver
        require(receiver.reading(now).offset.value == offset, "unit_not_following")
        latest = receiver.answers[-1] if receiver.answers else None
        require(latest and latest.value == offset and -SKEW <= now - latest.measured <= TTL,
                "unit_not_following")
        assert latest
        command = self.waiting.get(name)
        if command:
            start = command["from"]
            require(start and start[0] == deviation, "unit_not_following")
            before, after = (float(value) for value in command["step"])
            returning, sent = command["returning"], command["sent"]
            old, wanted = (after, before) if returning else (before, after)
            if command.get("held"):
                # The outward step has already been confirmed. Weather may
                # change the water target while the same offset remains held;
                # that is not authority for another outward step.
                require(offset == after, "unit_not_following")
                self.base[deviation] = offset, latest.water
                return deviation, offset, latest.water
            step = receiver.step
            # A return can be independently seen later (e.g. by the user), but
            # an outward step must be bound to the command's short window.
            changed = bool(step and step.measured >= sent - SKEW
                           and (step.before, step.wanted) == (old, wanted)
                           and latest.water == step.water and step.confirmed > sent
                           and (returning or step.confirmed <= sent + ANSWER_S + SKEW))
            # If no outward change ever reached the pump, a contiguous S1
            # answer at the original baseline can prove there is nothing to undo.
            never_left = (returning and start[1] == before and latest.value == before
                          and latest.water == start[2] and 0 < receiver.still <= sent
                          and latest.measured - sent > ANSWER_S)
            require(offset == wanted and (changed or never_left), "unit_not_following")
        else:
            # No new offset while the water target is changing with weather.
            require(steady(list(receiver.answers), now) is not None, "water_target_moving")
        self.base[deviation] = offset, latest.water
        return deviation, offset, latest.water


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
    stem = discovery_stem(hass, origin[0], "LWT")
    if not stem or bridge(hass, row[5]) != stem:
        return False
    # Without its water answer the bridge name must be the same as the discovery name.
    return on_bus(str(row[2]), source_bridge(hass, origin) or stem)
