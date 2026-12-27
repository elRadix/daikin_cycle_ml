"""Automatic local evidence for heat arrival, independent of control and planning."""

from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import CONF_HEATING_SYSTEM, CONF_OUTDOOR_SENSOR, CONF_ROOM_SOURCE, DOMAIN
from .engine.heat_arrival import MIN_WINDOWS, compare_arrival
from .engine.heat_arrival_evidence import WINDOW_S, Run, Trace, window
from .engine.heat_arrival_start import MAX_HISTORY_S, arriving_heat_bounds
from .engine.timer_health import latest_source_report
from .temperature_sensor import temperature_to_celsius

_LOGGER = logging.getLogger(__name__)
DAYS = 10
DAY_S = 86400
FRESH_WINDOW_S = 3 * DAY_S
OBSERVATION_SLOT_S = 120
SOURCE_MAX_AGE_S = 180
# A one-response model is not validated for more than one emitter type.
SINGLE_EMITTERS = ("underfloor", "radiators", "fan_coils")


def paired_entities(coord: Any) -> tuple[str, str] | None:
    """Only opt-in by already configured, matching room and outdoor inputs."""
    opts = getattr(coord, "options", None) or {}
    outdoor = opts.get(CONF_OUTDOOR_SENSOR)
    room = getattr(coord, "indoor_temp_entity", None)
    if (not isinstance(room, str) or not room or not isinstance(outdoor, str) or not outdoor
            or room == outdoor or (opts.get(CONF_ROOM_SOURCE) or "auto") not in ("auto", "sensor")
            or getattr(coord, "is_hybrid", False) is True or getattr(coord, "is_bivalent", False) is True):
        return None
    return room, outdoor


def sources_fresh(snapshot: Any, hass: HomeAssistant | None) -> bool:
    """One fresh bridge input must not cover an old water-side observation."""
    ids = getattr(snapshot, "source_entity_ids", None)
    if hass is None or not ids:
        return False
    now = getattr(snapshot, "last_sample_ts", 0.0)
    return all(stamp > 0 and 0 <= now - stamp <= SOURCE_MAX_AGE_S
               for stamp in (latest_source_report(hass.states, (eid,)) for eid in ids))


def heat_sample(snapshot: Any, *, flow: float | None, dt_k: float | None,
                rps: float | None, reversed_flow: bool) -> tuple[int, float] | None:
    """Water-side measurement only; idle requires an actual zero flow and speed."""
    now = getattr(snapshot, "last_sample_ts", 0.0)
    stamp = getattr(snapshot, "last_success_ts", 0.0)
    if not stamp or not 0 <= now - stamp <= SOURCE_MAX_AGE_S or getattr(snapshot, "missing_attrs", None):
        return None
    if rps == 0 and flow == 0 and snapshot.state == "idle":
        return int(stamp) // OBSERVATION_SLOT_S, 0.0
    if (snapshot.state == "running" and snapshot.mode == "heating" and not reversed_flow
            and rps is not None and rps > 0 and flow is not None and flow > 0 and dt_k is not None and dt_k > 0):
        return int(stamp) // OBSERVATION_SLOT_S, round(flow * dt_k * 4.186 / 60.0, 3)
    return None


def _heat_as_recorded(st: Any) -> float | None:
    if st.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        return None
    sample = st.attributes.get("heat_arrival_sample")
    if not isinstance(sample, (tuple, list)) or len(sample) != 2 or type(sample[0]) is not int:
        return None
    age = st.last_updated.timestamp() - sample[0] * OBSERVATION_SLOT_S
    if (not 0 <= age < OBSERVATION_SLOT_S + SOURCE_MAX_AGE_S
            or type(sample[1]) not in (int, float) or not 0 <= sample[1] <= 100):
        return None
    return float(sample[1])


def _trace(states: Sequence[Any], kind: str) -> Trace:
    points: list[tuple[float, float | None]] = []
    for st in states:
        when = st.last_updated.timestamp()
        if kind == "thermal":
            value = _heat_as_recorded(st)
            # If HA arrived later than the sample slot, never shift the reading
            # back in time; provenance records age, not observation coverage.
        elif kind == "sun":
            value = {"above_horizon": 1.0, "below_horizon": 0.0}.get(st.state)
        else:
            value = temperature_to_celsius(st.state, st.attributes.get("unit_of_measurement"))
        points.append((when, value))
    return Trace.from_rows(points)


async def _history(hass: HomeAssistant, ids: list[str], start: float,
                   end: float) -> Mapping[str, Sequence[Any]]:
    from homeassistant.components.recorder.history import get_significant_states  # noqa: PLC0415
    from homeassistant.helpers.recorder import get_instance  # noqa: PLC0415

    return await get_instance(hass).async_add_executor_job(
        lambda: get_significant_states(hass, dt.datetime.fromtimestamp(start, dt.UTC),
                                       dt.datetime.fromtimestamp(end, dt.UTC), ids,
                                       include_start_time_state=False, significant_changes_only=False))


async def _runs(conn: Any, start: float, end: float) -> list[Run]:
    async with conn.execute(
        "SELECT start_ts, end_ts, mode, buh_used, defrost_used, boiler_contribution_samples, is_reconstructed "
        "FROM cycles WHERE start_ts < ? AND (end_ts > ? OR end_ts IS NULL)", (end, start)
    ) as cur:
        return [Run(s, end if e is None else e,
                    e is not None and mode == "heating" and not (buh or df or gas or reconstructed))
                for s, e, mode, buh, df, gas, reconstructed in await cur.fetchall()]


def _starts(now: float, tz: dt.tzinfo) -> list[int]:
    today = dt.datetime.fromtimestamp(now, tz).date()
    starts: list[int] = []
    for i in range(DAYS, 0, -1):
        day = today - dt.timedelta(days=i)
        at = int(dt.datetime.combine(day, dt.time(21), tz).timestamp())
        if at + WINDOW_S <= now and (not starts or at - starts[-1] >= DAY_S):
            starts.append(at)
    return starts


async def async_update(hass: HomeAssistant, coord: Any, conn: Any, *,
                       now: float, tz: dt.tzinfo) -> None:
    """Rebuild a compact summary; never retain an old fit on invalid inputs."""
    coord.heat_arrival = {"outcome": "inputs_missing", "candidate_delay_h": None}
    coord._heat_arrival_basis = None
    fit = getattr(coord, "heat_loss", None) or {}
    cooldown = getattr(coord, "house_cooldown", None) or {}
    pair = paired_entities(coord)
    entry = getattr(getattr(coord, "entry", None), "entry_id", None)
    if ("recorder" not in hass.config.components or not fit.get("published") or fit.get("scatter")
            or not cooldown.get("published") or pair is None or not entry):
        return
    room, outdoor = pair
    thermal = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{DOMAIN}_{entry}_thermal_power_live")
    sun = "sun.sun"
    if not thermal or len({room, outdoor, thermal, sun}) != 4:
        return
    emitter = (getattr(coord, "options", None) or {}).get(CONF_HEATING_SYSTEM)
    starts = _starts(now, tz)
    start, end = starts[0], starts[-1] + WINDOW_S
    ids = [room, outdoor, thermal, sun]
    try:
        # Keep some leading observations for the freshness-checked start.
        history = await _history(hass, ids, start - DAY_S, end + 1)
        if any(not history.get(eid) for eid in ids):
            return
        runs = await _runs(conn, start, end)
    except Exception:  # noqa: BLE001 - recorder/db errors cannot block the savings refresh
        _LOGGER.debug("Heat-arrival evidence unavailable", exc_info=True)
        coord.heat_arrival["outcome"] = "recorder_unavailable"
        return
    r, o, h, sun_trace = (_trace(history[eid], kind) for eid, kind in
                          zip(ids, ("temperature", "temperature", "thermal", "sun"), strict=True))
    windows = [v for at in starts if (v := window(at, room=r, outdoor=o, heat=h, sun=sun_trace, runs=runs))]
    count = len(windows)
    coord.heat_arrival.update(outcome="waiting_for_paired_windows", paired_windows=count)
    if count < MIN_WINDOWS or now - windows[-1]["start_ts"] > FRESH_WINDOW_S:
        return
    coord.heat_arrival = {
        **compare_arrival({
            "evidence": "recorded", "step_s": 1800, "ua_w_k": fit.get("ua_w_k"),
            "capacity_kwh_k": cooldown.get("capacity_kwh_k"), "gains_w": fit.get("gains_w"),
            "windows": windows,
        }),
        "paired_windows": count,
        "used_in_plan": False,
    }

    coord._heat_arrival_basis = (
        pair, thermal, fit.get("ua_w_k"), fit.get("gains_w"),
        cooldown.get("capacity_kwh_k"), windows[-1]["start_ts"], emitter,
    )


@dataclass(frozen=True)
class PlanStart:
    """Measured room and bounded heat arriving at the optimization boundary."""

    room_c: float
    delay_h: float
    pending_kw: tuple[float, float]
    observed_peak_kw: float


async def async_plan_start(hass: HomeAssistant, coord: Any, conn: Any, *,
                           now: float) -> PlanStart | None:
    candidate = getattr(coord, "heat_arrival", None) or {}
    basis = getattr(coord, "_heat_arrival_basis", None)
    if basis is None or candidate.get("outcome") != "candidate_improved_all_validation_windows":
        return None
    pair, thermal, ua, gains, cap, window_start, emitter = basis
    if (emitter not in SINGLE_EMITTERS
            or emitter != (getattr(coord, "options", None) or {}).get(CONF_HEATING_SYSTEM)):
        return None
    fit = getattr(coord, "heat_loss", None) or {}
    cooldown = getattr(coord, "house_cooldown", None) or {}
    delay = candidate.get("candidate_delay_h")
    if (not fit.get("published") or fit.get("scatter") or not cooldown.get("published")
            or pair != paired_entities(coord) or now - window_start > FRESH_WINDOW_S
            or fit.get("ua_w_k") != ua or fit.get("gains_w") != gains
            or cooldown.get("capacity_kwh_k") != cap
            or type(delay) not in (int, float) or type(cap) not in (int, float)):
        return None
    entry = getattr(getattr(coord, "entry", None), "entry_id", None)
    if not entry or thermal != er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{DOMAIN}_{entry}_thermal_power_live"
    ):
        return None
    room, _outdoor = pair
    stamp = latest_source_report(hass.states, (room,))
    st = hass.states.get(room)
    if st is None or stamp <= 0 or not 0 <= now - stamp <= SOURCE_MAX_AGE_S:
        return None
    room_c = temperature_to_celsius(st.state, st.attributes.get("unit_of_measurement"))
    if room_c is None or not 5 <= room_c <= 35:
        return None
    try:
        # Confounded or open runs may not warm-start the advice. A completed
        # clean suffix must still be long enough to bound earlier unknown heat.
        runs = await _runs(conn, now - MAX_HISTORY_S, now)
        cutoff = max((r.end for r in runs if not r.clean_heat), default=now - MAX_HISTORY_S)
        history = await _history(hass, [thermal], cutoff, now + 1)
    except Exception:  # noqa: BLE001 - omit advice when Recorder or DB is unavailable
        _LOGGER.debug("Heat-arrival start unavailable", exc_info=True)
        return None
    trace = _trace(history.get(thermal, ()), "thermal")
    # 100 kW bounds input admitted by the evidence sensor; it is not a
    # planning power limit. Use an actually observed clean peak for that.
    bounds = arriving_heat_bounds(trace, at=now, delay_h=float(delay or 0.0), max_output_kw=100.0,
                                  capacity_kwh_k=float(cap or 0.0))
    peak = max((v for t, v in zip(trace.ts, trace.val, strict=True)
                if t <= now and v is not None), default=0.0)
    if bounds is None or peak <= 0:
        return None
    return PlanStart(room_c, float(delay or 0.0), bounds, peak)
