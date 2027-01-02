"""Reviewed P1/P2 main-zone offset and bridge budget identity.

Stock P1P2MQTT publishes the main-zone climate/readback and the budget as
different MQTT discovery devices. A shared broker or similar entity name
does not pair them. Require the exact upstream unique IDs and discovery
identifiers, then bind those registry records to an explicit pump review.
"""
from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass
from typing import Any

from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .temperature_sensor import celsius_temperature_action
from .blueprint_support import installation_entity_identity, installation_source_identity
from .const import DOMAIN, MODEL_CHOICES, MODEL_BASISPROFIEL, MODEL_CUSTOM, SOURCE_TYPE_P1P2, resolve_model_key
from .native_journal import digest, encode
from .native_ownership import shared_device
from .native_profiles import identity
from .native_provider import Blocked, live, require
from .native_unit import discovery_stem, on_bus

_TARGET = re.compile(r"P1P2MQTT_([A-Za-z0-9_-]+)_LWT_Heating\Z")


@dataclass(frozen=True)
class OffsetPair:
    target: str
    feedback: str
    budget: str
    origin: tuple[str, str]
    devices: tuple[str, ...]
    binding: str


def _device_matches(hass: HomeAssistant, device: str, expected: str) -> bool:
    row = dr.async_get(hass).async_get(device)
    return bool(row and ("mqtt", expected) in row.identifiers
                and getattr(row, "model", None) == "P1P2MQTT_bridge")


def _offset_identity(hass: HomeAssistant, target: str, feedback: str) -> tuple[str, tuple[str, str]]:
    """Only the main-zone deviation channel has the upstream delta semantics."""
    registry = er.async_get(hass)
    dest = registry.async_get(target)
    read = registry.async_get(feedback)
    match = _TARGET.fullmatch(dest.unique_id) if dest else None
    scope = installation_entity_identity(hass, target, "mqtt")
    require(dest and read and match and scope and dest.domain == "climate" and read.domain == "sensor"
            and installation_entity_identity(hass, feedback, "mqtt") == scope, "p1p2_offset_identity")
    assert match and read and scope
    bridge = match.group(1)
    require(read.unique_id == f"P1P2MQTT_{bridge}_S0_Deviation_Heating_0"
            and discovery_stem(hass, scope[0], "LWT"), "p1p2_offset_identity")
    return bridge, scope


def celsius_delta(hass: HomeAssistant, target: str, feedback: str) -> bool:
    """Upstream labels the exact deviation sensor °C; its values are deltas, not absolute temperatures."""
    try:
        _offset_identity(hass, target, feedback)
    except Blocked:
        return False
    return True


_DEVIATION = re.compile(r"P1P2MQTT_([A-Za-z0-9_-]+)_S0_Deviation_Heating_0\Z")


def is_deviation(hass: HomeAssistant, row: er.RegistryEntry | None) -> bool:
    """The main-zone offset as the bridge reads it from the bus. It also follows Onecta (#1553)."""
    match = _DEVIATION.fullmatch(row.unique_id) if row and row.domain == "sensor" and not row.disabled_by else None
    scope = installation_entity_identity(hass, row.entity_id, "mqtt") if row and match else None
    return bool(match and scope and discovery_stem(hass, scope[0], "LWT"))


def resolve(hass: HomeAssistant, entry: Any, target: str, feedback: str) -> OffsetPair:
    bridge, destination = _offset_identity(hass, target, feedback)
    return _pair(hass, entry, target, feedback, bridge, destination, "offset")


TANK = re.compile(r"P1P2MQTT_([A-Za-z0-9_-]+)_S0_DHW_(Setpoint|Boost)_0\Z")
# Heating/cooling on or off on the user interface. Hot water has its own setting.
# High and low tank target, then the warm and cold outdoor temperature they belong to.
_TANK_CURVE = ("B_A47_DHW_WD_Curve_High_Amb_Setpoint", "C_A47_DHW_WD_Curve_Low_Amb_Setpoint",
               "D_A47_DHW_WD_Curve_High_Amb", "E_A47_DHW_WD_Curve_Low_Amb")
SPACE = re.compile(r"P1P2MQTT_([A-Za-z0-9_-]+)_S0_Altherma_On_0\Z")


def _number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def tank_on_curve(hass: HomeAssistant, entry: Any, target: str) -> bool:
    """Does the unit work out its own tank target from the outdoor temperature?

    It then ignores a fixed target from the bridge without refusing it (seen on
    an EPRA12EAV3, #1561). The bridge shows whole degrees, so the evidence is
    ESPAltherma: a target with decimals that lies on the curve in the field
    settings. A whole degree on the curve proves nothing and keeps the last answer.
    """
    registry = er.async_get(hass)
    row = registry.async_get(target)
    match = TANK.fullmatch(row.unique_id) if row else None
    if not match or match[2] != "Setpoint":
        return False

    def read(unique_id: str) -> float | None:
        entity = registry.async_get_entity_id("sensor", "mqtt", unique_id)
        state = hass.states.get(entity) if entity else None
        return _number(state.state) if state else None

    bridge = f"P1P2MQTT_{match[1]}_"
    warm_c, cold_c, warm, cold = (read(f"{bridge}FF_0_0{key}_F") for key in _TANK_CURVE)
    outdoor = read(bridge + "T1_Temperature_Outside_1")
    source = hass.states.get({**entry.data, **entry.options}.get("source_sensor") or "")
    actual = _number(source.attributes.get("DHW setpoint")) if source else None
    if actual is None:
        actual = read("espaltherma_dhw_setpoint")
    known: set[str] = hass.data.setdefault(f"{DOMAIN}.tank_on_curve", set())
    if (warm_c is None or cold_c is None or warm is None or cold is None
            or outdoor is None or actual is None or warm <= cold):
        return target in known
    share = (warm - min(max(outdoor, cold), warm)) / (warm - cold)
    away = abs(actual - (warm_c + share * (cold_c - warm_c)))
    if away <= 0.6 and abs(actual * 2 - round(actual * 2)) > 0.05:
        known.add(target)
    elif away > 2:
        known.discard(target)
    return target in known


def tank_pair(hass: HomeAssistant, entry: Any, target: str, feedback: str, role: str) -> OffsetPair:
    row = er.async_get(hass).async_get(target)
    match = TANK.fullmatch(row.unique_id) if row else None
    destination = installation_entity_identity(hass, target, "mqtt")
    require(match and destination and discovery_stem(hass, destination[0], "DHW"),
            "bridge_mapping")
    assert match and destination
    return _pair(hass, entry, target, feedback, match[1], destination, role)


def _pair(hass: HomeAssistant, entry: Any, target: str, feedback: str, bridge: str,
          destination: tuple[str, str], role: str) -> OffsetPair:
    origin = installation_source_identity(hass, entry)
    require(origin, "missing_source")
    assert origin
    registry = er.async_get(hass)
    budget_uid = f"P1P2MQTT_{bridge}_S8_Write_Budget_8"
    candidates = [row for row in er.async_entries_for_config_entry(registry, destination[1])
                  if row.domain == "number" and row.unique_id == budget_uid
                  and row.platform == "mqtt" and not row.disabled_by]
    require(len(candidates) == 1, "missing_or_ambiguous_budget")
    budget = candidates[0].entity_id
    budget_scope = installation_entity_identity(hass, budget, "mqtt")
    group = {"offset": "LWT", "space_heating": "Mode"}.get(role, "DHW")
    stem = discovery_stem(hass, destination[0], group)
    require(budget_scope and budget_scope[1] == destination[1] and stem
            and discovery_stem(hass, budget_scope[0], "Bridge") == stem, "bridge_budget_pairing")
    settings = {**entry.data, **entry.options}
    device = dr.async_get(hass).async_get(origin[0])
    if settings.get("source_type") == SOURCE_TYPE_P1P2 or getattr(device, "model", None) == "P1P2MQTT_bridge":
        source = registry.async_get((settings.get("p1p2_map") or {}).get("lw_setpoint") or "")
        require(source and (source.device_id, source.config_entry_id) == origin and origin[1] == destination[1]
                and on_bus(source.unique_id, bridge) and discovery_stem(hass, origin[0], "LWT") == stem, "bridge_mapping")
    else:
        # Without a P1/P2 source the canonical name is our only independent anchor.
        require(stem == bridge, "bridge_mapping")
    assert budget_scope
    devices = tuple(sorted({origin[0], destination[0], budget_scope[0]}))
    require(not any(shared_device(hass, entry.entry_id, dev) for dev in devices), "competing_owner")
    model = settings.get("model")
    require(isinstance(model, str) and resolve_model_key(model.strip().lower()) in MODEL_CHOICES
            and resolve_model_key(model.strip().lower()) not in (MODEL_BASISPROFIEL, MODEL_CUSTOM),
            "p1p2_capability_unverified")
    refs = [identity(hass, ref) for ref in (target, feedback, budget)]
    require(all(refs), "unverified_reference")
    # Only configured identities. The coordinator rebuilds source_entity_ids
    # on every tick (a briefly unavailable sensor drops out of it), so it
    # would invalidate a confirmed review by itself; the routes still check
    # every live source against the reviewed origin (#1464).
    source_refs = (settings.get("source_sensor"), *sorted(str(v) for v in (settings.get("p1p2_map") or {}).values() if v))
    source_ids = [identity(hass, ref) for ref in source_refs if ref]
    fingerprint = digest(encode([entry.entry_id, "main", "p1p2", role, origin, destination,
                                 budget_scope, bridge, model, settings.get("source_type"), source_ids, refs]))
    return OffsetPair(target, feedback, budget, origin, devices, fingerprint)


def space_pair(hass: HomeAssistant, entry: Any, target: str, feedback: str) -> OffsetPair:
    """The bridge's space-heating switch with its write budget (#1535)."""
    row = er.async_get(hass).async_get(target)
    match = SPACE.fullmatch(row.unique_id) if row else None
    destination = installation_entity_identity(hass, target, "mqtt")
    require(match and destination and discovery_stem(hass, destination[0], "Mode"), "bridge_mapping")
    assert match and destination
    return _pair(hass, entry, target, feedback, match[1], destination, "space_heating")


def live_offset(hass: HomeAssistant, target: str) -> State:
    """The upstream deviation climate denotes the weather-dependent heating channel."""
    state = live(hass, target)
    require(state.state == "heat" and celsius_temperature_action(hass, state),
            "bridge_mapping")
    return state


def diagnostic(hass: HomeAssistant, pair: OffsetPair, now: float | None = None) -> dict[str, Any]:
    """Report the actual blockers; a review never makes stale data fresh."""
    from .native_liveness import reported
    from .native_routes import Route, fresh, observe

    now = time.time() if now is None else now
    from .native_p1p2_receipts import observation, registered

    if registered(hass, pair.binding) is not None:
        try:
            raw = observation(hass, pair.binding, pair.target, pair.feedback, pair.budget, now)
            assert raw is not None
            return {"feedback_age_s": round(now-raw.offset.measured, 1),
                    "budget_age_s": round(now-raw.budget.measured, 1), "blockers": [],
                    "max_age_s": 30, "requires_independent_gateway": True}
        except (ValueError, KeyError, TypeError, OverflowError):
            return {"feedback_age_s": None, "budget_age_s": None, "blockers": ["p1p2_raw_receipts_unavailable"],
                    "max_age_s": 30, "requires_independent_gateway": True}
    ages = {}
    blockers = []
    for role, entity in (("feedback", pair.feedback), ("budget", pair.budget)):
        state = hass.states.get(entity)
        ages[role] = None if state is None else round(now - reported(hass, state, now), 1)
        try:
            fresh(hass, entity, now)
        except Blocked:
            blockers.append(role + "_stale_or_untrusted")
    try:
        live_offset(hass, pair.target)
        observe(hass, Route("p1p2", "offset", (pair.target,), (pair.feedback,), pair.budget, pair.binding, True), now)
    except (ValueError, KeyError, TypeError, OverflowError) as err:
        if "feedback_stale_or_untrusted" not in blockers:
            blockers.append(str(err) if isinstance(err, Blocked) else "invalid_feedback")
    if not any(reason.startswith("budget_") for reason in blockers):
        state = hass.states.get(pair.budget)
        assert state
        try:
            value = float(state.state)
            require(value.is_integer() and 0 <= value <= 100, "invalid_write_budget")
        except (ValueError, OverflowError):
            blockers.append("invalid_write_budget")
    return {"feedback_age_s": ages["feedback"], "budget_age_s": ages["budget"],
            "blockers": blockers, "max_age_s": 120, "requires_independent_gateway": True}
