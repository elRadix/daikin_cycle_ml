"""Bind reversal learning to the coordinator's selected, actual reports."""
from __future__ import annotations

import logging
import math
import sqlite3
import time
from collections.abc import Mapping
from datetime import datetime
from hashlib import sha256
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import (
    ATTR_BUH_STEP1,
    ATTR_BUH_STEP2,
    ATTR_COMPRESSOR_ON_P1P2,
    ATTR_DEFROST_OPERATION,
    ATTR_FLOW_SENSOR,
    ATTR_INLET_WATER_R4T,
    ATTR_INV_FREQUENCY_RPS,
    ATTR_IU_OPERATION_MODE,
    ATTR_LEAVING_WATER_AFTER_BUH,
    ATTR_LEAVING_WATER_BEFORE_BUH,
    ATTR_OPERATION_MODE,
    ATTR_OUTDOOR_AIR_R1T,
    CONF_WEATHER_ENTITY,
    SOURCE_TYPE_P1P2,
)
from .engine import p1p2
from .engine.cycle_detector import classify_mode
from .engine.defrost_evidence import GAP_S, DefrostEvidence, Observation
from .p1p2_mqtt_receipts import exact_phase_reports, verified_param15_entity

KEY = "defrost_evidence_v1"
RH_S = 3600.0       # a weather service reports about every half hour, not every minute
_LOGGER = logging.getLogger(__name__)


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        v = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return v if math.isfinite(v) else None


def _binary(value: Any) -> bool | None:
    if str(value).strip().lower() in ("true", "on", "1"):
        return True
    if str(value).strip().lower() in ("false", "off", "0"):
        return False
    return None


def _stamp(state: Any, now: float, max_age: float = GAP_S) -> float | None:
    reported = getattr(state, "last_reported", None)
    if not isinstance(reported, datetime) or getattr(state, "state", None) in ("unknown", "unavailable") or getattr(state, "attributes", {}).get("restored") is True:
        return None
    stamp = reported.timestamp()
    return stamp if 0 <= now - stamp <= max_age else None


def _temperature(value: Any) -> float | None:
    v = _number(value)
    return v if v is not None and -70 <= v <= 100 else None


def _temp_state(state: Any) -> float | None:
    v = _number(state.state)
    unit = state.attributes.get("unit_of_measurement")
    if v is None or unit not in ("°C", "°F"):
        return None
    return _temperature(v if unit == "°C" else (v - 32) * 5 / 9)


def _watts(state: Any, now: float, *, idle: bool = False) -> float | None:
    """``idle``: a backup heater that is off can read just below zero; that is 0 W."""
    if _stamp(state, now) is None:
        return None
    unit = state.attributes.get("unit_of_measurement")
    v = _number(state.state)
    if idle and v is not None:
        v = max(0.0, v)
    if unit not in ("W", "kW") or v is None or v < 0:
        return None
    return v * (1000 if unit == "kW" else 1)


def _observe(c: Any, snap: Any, raw: Any, individual: Mapping[str, str], meter: Any, p1_values: Mapping[str, Any]) -> Observation | None:
    now = snap.last_sample_ts
    attrs = snap.attrs
    states = c.hass.states
    role_map: Mapping[str, str]
    phase_ts: float | None = None
    coil_ts: float | None = None
    oil_ts: float | None = None
    receipts: dict[str, float] = {}
    extra: dict[str, float] = {}
    mapping: Mapping[str, str] = {}
    registry = er.async_get(c.hass) if isinstance(c.hass, HomeAssistant) else None

    def device_key(eid: str) -> str | None:
        row = registry.async_get(eid) if registry is not None else None
        if row is None or not row.device_id or not row.config_entry_id:
            return None
        return f"{row.config_entry_id}:{row.device_id}"

    def related(eid: str, anchor: str) -> bool:
        identity = device_key(anchor)
        return identity is not None and device_key(eid) == identity
    if raw is not None:
        key = getattr(c, "source_entity", None)
        if not isinstance(key, str) or getattr(raw, "entity_id", None) != key:
            return None
        binding = "esp-mono:" + key + "|" + (device_key(key) or "unregistered")
        role_map = {}
        phase = None
        oil = _binary(raw.attributes.get("Oil Return Operation"))
        coil = _temperature(raw.attributes.get("O/U Heat Exch. Temp.(R4T)",
                                              raw.attributes.get("O/U Heat Exch. Temp.")))
        coil_ts = _stamp(raw, now)
        oil_ts = coil_ts
    elif individual:
        role_map = individual
        prefix = c.individual_prefix.split(".", 1)[-1]
        if not prefix or not prefix.endswith("_"):
            return None
        binding = "esp-v2:" + prefix
        phase = None
        anchor = individual.get(ATTR_DEFROST_OPERATION, "")
        oil_id = "binary_sensor." + prefix + "oil_return_operation"
        coil_id = "sensor." + prefix + "ou_heat_exch_tempr4t"
        oil_state = states.get(oil_id) if related(oil_id, anchor) else None
        coil_state = states.get(coil_id) if related(coil_id, anchor) else None
        oil_ts = _stamp(oil_state, now)
        oil = _binary(oil_state.state) if oil_state is not None and oil_ts is not None else None
        coil_ts = _stamp(coil_state, now)
        coil = _temp_state(coil_state) if coil_ts is not None else None
    elif c.source_type == SOURCE_TYPE_P1P2:
        mapping = c._source_resolution.get("mapping") or {}
        eid = mapping.get("defrost", "")
        prefix = p1p2.role_entity_prefix("defrost", eid)
        if prefix is None:
            return None
        role_map = {r.label: mapping[r.key] for r in p1p2.ROLES if r.label and r.key in mapping}
        binding = "p1p2:" + eid
        # Firmware creates this optional phase on its own 15_param subdevice;
        # names and the wide Mode device alone cannot prove its identity.
        phase_id = verified_param15_entity(c.hass, eid)
        phase_state = states.get(phase_id) if phase_id is not None else None
        started = getattr(c, "_hybrid_mqtt_started", None)
        if isinstance(started, (float, int)) and isinstance(c.hass, HomeAssistant):
            extra = exact_phase_reports(c.hass, mapping, p1_values, now=now, mono_now=time.monotonic(),
                                        started=started, ttl=GAP_S)
            receipts = {r.label: extra[r.key] for r in p1p2.ROLES if r.label and r.key in extra}
        phase_ts = _stamp(phase_state, now)
        phase = _binary(phase_state.state) if phase_state is not None and phase_ts is not None else None
        oil = None
        coil = None
    else:
        return None

    def report(role: str) -> float | None:
        entity = role_map.get(role, "")
        if raw is None and not related(entity, role_map.get(ATTR_DEFROST_OPERATION, "")):
            return None
        stamp = _stamp(raw if raw is not None else states.get(entity), now)
        return max(stamp or 0.0, receipts.get(role, 0.0)) or None

    def number(role: str) -> float | None:
        stamp = report(role)
        return _number(attrs.get(role)) if stamp is not None and 0 <= now - stamp <= GAP_S else None

    freq = number(ATTR_INV_FREQUENCY_RPS)
    run_role = ATTR_INV_FREQUENCY_RPS if freq is not None else ATTR_COMPRESSOR_ON_P1P2
    compressor = freq > 0 if freq is not None and freq >= 0 else None
    if freq is None and report(run_role) is not None:
        compressor = _binary(attrs.get(run_role))
    d = _binary(attrs.get(ATTR_DEFROST_OPERATION))
    rts = report(run_role)
    dts = report(ATTR_DEFROST_OPERATION)
    if compressor is None or d is None or rts is None or dts is None:
        return None
    if raw is None:
        run_id = role_map.get(run_role, "")
        defrost_id = role_map.get(ATTR_DEFROST_OPERATION, "")
        # Both core reports already proved the same registered device above.
        binding += "|" + run_id + "|" + defrost_id + "|" + str(device_key(defrost_id))
    weather = (getattr(c, "options", None) or {}).get(CONF_WEATHER_ENTITY)
    signature = repr((binding, getattr(c, "power_sensor", None),
                      getattr(c, "buh_power_sensor", None), weather))
    source = sha256(signature.encode()).hexdigest()
    ts = max(rts, dts, phase_ts or 0, oil_ts or 0)
    def known_at_cutoff(stamp: float | None) -> bool:
        return stamp is not None and 0 <= ts - stamp <= GAP_S

    mode = classify_mode(attrs)
    if raw is None and individual:
        # Qualify each mode independently: a stale or newer preferred I/U
        # mode must not replace the other mode observed at this cutoff.
        mode = classify_mode({role: attrs.get(role) for role in (ATTR_OPERATION_MODE, ATTR_IU_OPERATION_MODE)
                              if known_at_cutoff(report(role))})
    if not individual and raw is None:
        heating_entity = mapping.get("op_heating", "")
        heating_ts = _stamp(states.get(heating_entity), now) if related(heating_entity, role_map.get(ATTR_DEFROST_OPERATION, "")) else None
        if not known_at_cutoff(max(heating_ts or 0.0, extra.get("op_heating", 0.0)) or None):
            mode = "unknown"
    outdoor = _temperature(number(ATTR_OUTDOOR_AIR_R1T)) if known_at_cutoff(report(ATTR_OUTDOOR_AIR_R1T)) else None
    if not known_at_cutoff(coil_ts):
        coil = coil_ts = None
    ws = states.get(weather) if isinstance(weather, str) else None
    rh_ts = _stamp(ws, now, RH_S)
    rh = _number(ws.attributes.get("humidity")) if ws is not None and rh_ts is not None and rh_ts <= ts else None
    if rh is not None and not 0 < rh <= 100:
        rh = None
    flow = number(ATTR_FLOW_SENSOR)
    inlet = _temperature(number(ATTR_INLET_WATER_R4T))
    hydro_role = ATTR_LEAVING_WATER_BEFORE_BUH
    leaving = _temperature(number(hydro_role))
    if leaving is None and all(
        (stamp := report(role)) is not None and 0 <= ts - stamp <= 60 and _binary(attrs.get(role)) is False
        for role in (ATTR_BUH_STEP1, ATTR_BUH_STEP2)
    ):
        hydro_role = ATTR_LEAVING_WATER_AFTER_BUH
        leaving = _temperature(number(hydro_role))
    thermal = None
    hydro_stamps = [report(role) for role in (ATTR_FLOW_SENSOR, ATTR_INLET_WATER_R4T, hydro_role)]
    coherent = all(stamp is not None and 0 <= ts - stamp <= 60 for stamp in hydro_stamps)
    if coherent and not snap.is_bivalent and not snap.boiler_active and flow is not None and 0 < flow <= 100 and inlet is not None and leaving is not None and abs(leaving - inlet) <= 35:
        thermal = flow * (leaving - inlet) * 4.186 / 60
    buh_entity = getattr(c, "buh_power_sensor", None)
    buh_state = states.get(buh_entity) if buh_entity and buh_entity != getattr(c, "power_sensor", None) else None
    # A meter reports more often than the heat pump, so it is normally the newer of the two.
    # Its energy is a result of the reversal, never an input known before it.
    buh_ts = _stamp(buh_state, now)
    buh = _watts(buh_state, now, idle=True) if buh_ts is not None and abs(ts - buh_ts) <= 60 else None
    meter_ts = _stamp(meter, now)
    electric = _watts(meter, now) if meter_ts is not None and abs(ts - meter_ts) <= 60 else None
    return Observation(ts, source, compressor, mode, d, oil, phase, coil, outdoor, rh,
                       electric, thermal, buh, dts, phase_ts, coil_ts)


async def observe(c: Any, snap: Any, raw: Any, individual: Mapping[str, str], meter: Any, p1_values: Mapping[str, Any]) -> None:
    """One observation inside the existing coordinator acquisition loop."""
    sample = _observe(c, snap, raw, individual, meter, p1_values)
    if sample is None:
        hold(c, snap.last_sample_ts, lost=True)
        return
    collector = getattr(c, "_defrost_capture", None)
    if not isinstance(collector, DefrostEvidence):
        collector = DefrostEvidence()
        db = getattr(c, "db", None)
        if db is not None:
            try:
                collector.restore(sample.source, await db.async_get_model_state(KEY))
            except (sqlite3.Error, RuntimeError):
                # Starting empty here would overwrite the stored history. Read it again next tick.
                _LOGGER.debug("Defrost evidence history unavailable", exc_info=True)
                return
        c._defrost_capture = collector
    collector.observe(sample)
    c._defrost_evidence = collector.snapshot()
    if collector.dirty:
        db = getattr(c, "db", None)
        if db is not None:
            try:
                await db.async_set_model_state(KEY, c._defrost_evidence)
            except (sqlite3.Error, RuntimeError):
                _LOGGER.debug("Defrost evidence persistence deferred", exc_info=True)
                return
        collector.dirty = False


def hold(c: Any, now: float, *, lost: bool) -> None:
    """Invalidate live receipt and break continuity when source was lost."""
    collector = getattr(c, "_defrost_capture", None)
    if isinstance(collector, DefrostEvidence):
        collector.hold(now, lost=lost)
        c._defrost_evidence = collector.snapshot()
