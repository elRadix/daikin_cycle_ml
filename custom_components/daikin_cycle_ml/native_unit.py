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
from typing import Any, NamedTuple

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .blueprint_support import installation_entity_identity, installation_source_identity
from .const import SOURCE_TYPE_P1P2
from .native_provider import require

VALVE = re.compile(r"P1P2MQTT_([A-Za-z0-9_-]+)_S1_Valve_Zone_Main_1\Z")
# Units without a zone valve, such as the EVLQ hybrid, do not report Valve_Zone_Main. On the
# EPRA12EAV3 this bit followed the same two stops and starts as the valve, within two seconds.
ACTIVE = re.compile(r"P1P2MQTT_([A-Za-z0-9_-]+)_S1_Climate_Active_Q4_1\Z")
BOOST = re.compile(r"P1P2MQTT_([A-Za-z0-9_-]+)_S1_SHC_Tank_1\Z")
_DEVIATION = re.compile(r"P1P2MQTT_([A-Za-z0-9_-]+)_S0_Deviation_Heating_0\Z")


# P1P2MQTT builds <device>_<bridge>_<category><source>_<name>_<source>, or a common name without a source.
# The bridge name can hold underscores: the last category and source that fit the end separate it from the name.
_STANDARD = re.compile(r"P1P2MQTT_([A-Za-z0-9_-]+)_[A-Z]([0-9A-Z])_.+_\2\Z")
_COMMON = re.compile(r"P1P2MQTT_([A-Za-z0-9_-]+)_(?:Gas_Number|LWT_(?:Heating|Cooling)(?:_Add)?)\Z")
# The main-zone water target: what the heat pump works towards, or the fixed target.
_SOURCE = re.compile(r"P1P2MQTT_([A-Za-z0-9_-]+)_(?:S1_LWT_Setpoint_1|S0_Abs_Heating_0)\Z")


class Source(NamedTuple):
    bus: str
    stem: str
    origin: tuple[str, str]


def bus_of(unique_id: str) -> str:
    """The bridge name in a P1P2MQTT unique ID, or ""."""
    match = _STANDARD.fullmatch(unique_id) or _COMMON.fullmatch(unique_id)
    return match[1] if match else ""


def discovery_stem(hass: HomeAssistant, device_id: str | None, *groups: str) -> str:
    """The name a bridge's devices share. P1P2MQTT can choose it independently of the bridge name in unique IDs."""
    device = dr.async_get(hass).async_get(device_id or "")
    if not device or getattr(device, "model", None) != "P1P2MQTT_bridge":
        return ""
    parts = [name.rpartition("_") for domain, name in device.identifiers if domain == "mqtt"]
    names = {stem for stem, _, group in parts if stem and (not groups or group in groups)}
    return names.pop() if len(names) == 1 else ""


def _settings(entry: Any) -> dict[str, Any]:
    return {**(getattr(entry, "data", None) or {}), **(getattr(entry, "options", None) or {})}


def p1p2_source(hass: HomeAssistant, entry: Any) -> Source | None:
    """The bridge of the selected main-zone source, or None when its registration leaves any doubt."""
    settings = _settings(entry)
    if settings.get("source_type") != SOURCE_TYPE_P1P2:
        return None
    row = er.async_get(hass).async_get((settings.get("p1p2_map") or {}).get("lw_setpoint") or "")
    match = _SOURCE.fullmatch(row.unique_id) if row else None
    origin = installation_entity_identity(hass, row.entity_id, "mqtt") if row and match else None
    stem = discovery_stem(hass, origin[0], "LWT") if origin else ""
    return Source(match[1], stem, origin) if match and origin and stem else None


def own_bridge(hass: HomeAssistant, entry: Any, bus: str, stem: str, owner: str | None) -> bool:
    """Does this bridge belong to the selected source? Without a P1/P2 source only the canonical name is an anchor."""
    origin = installation_source_identity(hass, entry) if entry else None
    device = dr.async_get(hass).async_get(origin[0]) if origin else None
    if _settings(entry).get("source_type") != SOURCE_TYPE_P1P2 and getattr(device, "model", None) != "P1P2MQTT_bridge":
        return stem == bus
    source = p1p2_source(hass, entry)
    return source is not None and (source.bus, source.stem, source.origin[1]) == (bus, stem, owner)


def is_answer(row: er.RegistryEntry | None, pattern: re.Pattern[str]) -> bool:
    return bool(row and row.domain == "binary_sensor" and row.platform == "mqtt" and not row.disabled_by
                and pattern.fullmatch(row.unique_id))


def answers(hass: HomeAssistant, pattern: re.Pattern[str], group: str, target: er.RegistryEntry,
            entry: Any = None) -> list[er.RegistryEntry]:
    """The heat pump's own bit. A bridge switch can only be answered on the same bus."""
    wanted = bus_of(target.unique_id), discovery_stem(hass, target.device_id), target.config_entry_id
    found = []
    for row in er.async_get(hass).entities.values():
        match = pattern.fullmatch(row.unique_id) if is_answer(row, pattern) else None
        stem = discovery_stem(hass, row.device_id, group) if match else ""
        if match and stem and ((match[1], stem, row.config_entry_id) == wanted if target.platform == "mqtt"
                               else own_bridge(hass, entry, match[1], stem, row.config_entry_id)):
            found.append(row)
    return found


def is_heating(row: er.RegistryEntry | None) -> bool:
    return is_answer(row, VALVE) or is_answer(row, ACTIVE)


def space_answers(hass: HomeAssistant, target: er.RegistryEntry, entry: Any = None) -> list[er.RegistryEntry]:
    """The zone valve, or without one the active bit of the same heat pump."""
    valves = answers(hass, VALVE, "Mode", target, entry)
    taken = {match[1] for row in valves if (match := VALVE.fullmatch(row.unique_id))}
    return valves + [row for row in answers(hass, ACTIVE, "Unknown", target, entry)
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
            and discovery_stem(hass, found.device_id, "LWT") else "")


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


def same_source(hass: HomeAssistant, entry: Any, row: tuple[Any, ...] | None, origin: tuple[str, str]) -> bool:
    """One P1/P2 bridge spreads its sensors over several devices of one MQTT entry.

    row is a registry identity (.., unique ID, platform, entry, device), origin is (device, entry)."""
    if not row or row[4] != origin[1]:
        return False
    source, bus = p1p2_source(hass, entry), bus_of(str(row[2]))
    if not source or source.origin != origin or not bus:
        return bool(row[5] == origin[0])
    return bus == source.bus and discovery_stem(hass, row[5]) == source.stem
