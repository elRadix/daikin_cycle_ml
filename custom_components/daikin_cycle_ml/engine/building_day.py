"""#495 PR 1: the building's day data, accumulated tick by tick.

What the heat-loss engine (#495 PR 4) and the energy balance (#368 / #438)
need per local day, next to the #508 day totals:

- room temperature, time-weighted, with its first and last value (drift)
  and its source (``sensor``: the room sensor chosen in the setup,
  ``controller``: the indoor unit's or P1/P2 thermostat's own reading,
  ``combined``: the mean of both when they are within 3 K);
- space heat as **signed** flow x (leaving - return): a defrost pulls heat
  out of the loop and counts negative; hot water and cooling are left out.
  A hybrid's gas boiler heats the same water before R2T, so its heat is in
  the measurement (#1513); an external boiler is not and stays out. Seconds
  with a measurement give the coverage; hot-water
  time (3-way valve to the tank) and a stopped pump are known seconds of
  zero space heat and count in it too (``heat_off_s``); the seconds that
  could not be measured are kept per cause (``heat_lost_*_s``);
- the sun: the integral of max(0, sin(elevation)) over the day, in hours
  (one hour of sun at the zenith = 1.0), from Home Assistant's ``sun``;
- the outdoor temperature the building values use (an outdoor sensor from
  the home profile, else the unit's R1T), time-weighted;
- the night (00:00 - 07:00 local): space heat, room, outdoor and defrost,
  for the steady-night check of the heat loss (no sun, few gains).

The accumulator is a plain dict: it is persisted with ``runtime_acc.<day>``
and restored after a restart. Pure module: no Home Assistant imports.
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from ..const import (
    ATTR_3WAY_VALVE,
    ATTR_COMPRESSOR_ON_P1P2,
    ATTR_DEFROST_OPERATION,
    ATTR_DHW_TANK_TEMP,
    ATTR_INLET_WATER_R4T,
    ATTR_INV_FREQUENCY_RPS,
    ATTR_LEAVING_WATER_AFTER_BUH,
    ATTR_LEAVING_WATER_BEFORE_BUH,
    tolerant_on,
)
from .cycle_detector import classify_mode
from .thermal import _flow_dt_kw, flow_from_attrs

INDOOR_RANGE = (0.0, 40.0)
MAX_WATER_DT_K = 20.0     # a larger leaving - return difference is a bad reading
MAX_FLOW_LMIN = 150.0

_NUMERIC = ("indoor_sum", "indoor_s", "heat_sh_kwh", "heat_sh_s", "sun_h", "sun_s", "sun_observed_s", "out_sum", "out_s",
            "night_s", "night_heat_kwh", "night_heat_s", "night_in_sum", "night_in_s",
            "night_out_sum", "night_out_s", "night_defrost_s", "heat_off_s",
            "heat_lost_boiler_s", "heat_lost_mode_s", "heat_lost_reading_s")
NIGHT_END_H = 7
SOURCES = ("combined", "sensor", "controller")   # best first
OUTDOOR_RANGE = (-50.0, 60.0)


def new_acc() -> dict[str, Any]:
    acc: dict[str, Any] = dict.fromkeys(_NUMERIC, 0.0)
    acc.update(indoor_first=None, indoor_last=None, indoor_src=None, night_in_first=None, night_in_last=None)
    return acc


def restore(payload: Mapping[str, Any]) -> dict[str, Any]:
    """The accumulator from a persisted ``runtime_acc`` payload (missing keys = 0)."""
    acc = new_acc()
    raw = payload.get("building")
    src: Mapping[str, Any] = raw if isinstance(raw, Mapping) else {}
    for k in _NUMERIC:
        acc[k] = _num(src.get(k)) or 0.0
    for k in ("indoor_first", "indoor_last", "night_in_first", "night_in_last"):
        acc[k] = _num(src.get(k))
    acc["indoor_src"] = src.get("indoor_src") if src.get("indoor_src") in SOURCES else None
    return acc


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _says_off(raw: Any) -> bool:
    """A reading that really says off; "unknown" or "unavailable" does not."""
    if isinstance(raw, str) and raw.strip().lower() in ("off", "false", "no", "closed", "inactive"):
        return True
    return raw is False or _num(raw) == 0


def _pump_only(view: Mapping[str, Any], no_tank: bool) -> bool:
    """The compressor stands still and the water surely goes to the house."""
    on = view.get(ATTR_COMPRESSOR_ON_P1P2)
    stopped = _says_off(on) or (not tolerant_on(on) and _num(view.get(ATTR_INV_FREQUENCY_RPS)) == 0)
    # without a valve that says "space" only a unit without a tank is sure
    return stopped and (_says_off(view.get(ATTR_3WAY_VALVE))
                        or no_tank and view.get(ATTR_DHW_TANK_TEMP) is None)


def space_heat_kw(view: Mapping[str, Any], *, no_tank: bool = False) -> float | None:
    """Signed space-heat power (kW) now, or None when it is not space heating
    or not measurable. Negative during a defrost. ``no_tank``: it is certain
    that the unit has no hot-water tank (a missing reading is not enough)."""
    if tolerant_on(view.get(ATTR_3WAY_VALVE)):
        return None  # the water goes to the tank
    defrost = tolerant_on(view.get(ATTR_DEFROST_OPERATION))
    mode = classify_mode(view)
    if mode == "dhw" and _says_off(view.get(ATTR_3WAY_VALVE)) and _num(view.get(ATTR_INV_FREQUENCY_RPS)) == 0:
        # #582: the I/U mode keeps reading "DHW" while the unit stands still
        # after a tank run (33 h on one install). With the compressor stopped
        # and the 3-way valve on the space circuit the water goes to the house
        # (flow x dT about 0); a real tank run has the compressor running
        mode = "heating"
    elif mode == "unknown" and _pump_only(view, no_tank):
        # #1513: between two heating runs the controller reports "Off" while the
        # pump keeps the water moving: flow x dT is what the house gets then
        mode = "heating"
    if not defrost and mode != "heating":
        return None
    flow = flow_from_attrs(dict(view))
    lwt = _num(view.get(ATTR_LEAVING_WATER_AFTER_BUH))
    if lwt is None:
        lwt = _num(view.get(ATTR_LEAVING_WATER_BEFORE_BUH))
    rwt = _num(view.get(ATTR_INLET_WATER_R4T))
    if flow is None or lwt is None or rwt is None or not 0.0 < flow <= MAX_FLOW_LMIN:
        return None
    dt = lwt - rwt
    if abs(dt) > MAX_WATER_DT_K:
        return None
    return _flow_dt_kw(flow, dt)  # the integration's own flow x dT formula, signed


def to_tank(view: Mapping[str, Any]) -> bool:
    """The 3-way valve sends the water to the hot-water tank."""
    return tolerant_on(view.get(ATTR_3WAY_VALVE))


def heat_known_off(view: Mapping[str, Any]) -> bool:
    """True when the house surely gets no heat from the unit: the water goes
    to the tank, or the pump is stopped (flow 0) outside a defrost."""
    if tolerant_on(view.get(ATTR_3WAY_VALVE)):
        return True
    flow = flow_from_attrs(dict(view))
    return flow == 0.0 and not tolerant_on(view.get(ATTR_DEFROST_OPERATION))


def tick(acc: dict[str, Any], view: Mapping[str, Any], *, dt_s: float,
         indoor: float | None, indoor_src: str | None,
         sun_elevation: float | None, boiler: bool = False, boiler_in_loop: bool = False, no_tank: bool = False,
         outdoor: float | None = None, hour: int | None = None) -> None:
    """Add one tick of ``dt_s`` seconds (``hour``: local hour, for the night).

    ``boiler``: a boiler heats the house now. ``boiler_in_loop``: it is the
    hybrid's own, between R1T and R2T, so R2T - R4T holds its heat too (#1513)."""
    if dt_s <= 0:
        return
    t_in = _num(indoor)
    if t_in is not None and not INDOOR_RANGE[0] <= t_in <= INDOOR_RANGE[1]:
        t_in = None
    t_out = _num(outdoor)
    if t_out is not None and not OUTDOOR_RANGE[0] <= t_out <= OUTDOOR_RANGE[1]:
        t_out = None
    if t_out is not None:
        acc["out_sum"] += t_out * dt_s
        acc["out_s"] += dt_s
    hidden = boiler and not (boiler_in_loop and _num(view.get(ATTR_LEAVING_WATER_AFTER_BUH)) is not None)
    p = None if hidden else space_heat_kw(view, no_tank=no_tank)
    if p is None and not hidden and heat_known_off(view):
        p = 0.0
        acc["heat_off_s"] += dt_s
    if p is None:
        lost = "boiler" if hidden else "mode" if classify_mode(view) != "heating" else "reading"
        acc[f"heat_lost_{lost}_s"] += dt_s
    if t_in is not None and _other_place(acc, indoor_src):
        # #1566: the unit's own reading (often a fixed 20.0) is not the room the
        # sensor measures. A day has one of the two, never their average
        if indoor_src == "controller":
            t_in = None
        else:
            for k in ("indoor_sum", "indoor_s", "night_in_sum", "night_in_s"):
                acc[k] = 0.0
            for k in ("indoor_first", "indoor_last", "night_in_first", "night_in_last"):
                acc[k] = None
    ends = _ends(acc, indoor_src) if t_in is not None else "keep"
    if hour is not None and 0 <= hour < NIGHT_END_H:
        _tick_night(acc, view, dt_s, t_in, t_out, p, ends)
    if t_in is not None:
        acc["indoor_sum"] += t_in * dt_s
        acc["indoor_s"] += dt_s
        if ends != "skip":
            if acc["indoor_first"] is None or ends == "reset":
                acc["indoor_first"] = t_in
            acc["indoor_last"] = t_in
        # the best source seen during the day names it
        if indoor_src in SOURCES and (acc["indoor_src"] not in SOURCES
                                      or SOURCES.index(indoor_src) < SOURCES.index(acc["indoor_src"])):
            acc["indoor_src"] = indoor_src
    if p is not None:
        acc["heat_sh_kwh"] += p * dt_s / 3600.0
        acc["heat_sh_s"] += dt_s
    elev = _num(sun_elevation)
    if elev is not None:
        acc["sun_observed_s"] = acc.get("sun_observed_s", 0.0) + dt_s
        if elev > 0:
            acc["sun_h"] += math.sin(math.radians(min(elev, 90.0))) * dt_s / 3600.0
            acc["sun_s"] += dt_s


def _other_place(acc: Mapping[str, Any], indoor_src: str | None) -> bool:
    """The day has a room sensor's values and this is the unit's, or the reverse."""
    day = acc.get("indoor_src")
    return day in SOURCES and indoor_src in SOURCES and (day == "controller") != (indoor_src == "controller")


def _rank(src: str | None) -> int:
    return SOURCES.index(src) if src in SOURCES else len(SOURCES)


def _ends(acc: Mapping[str, Any], indoor_src: str | None) -> str:
    """#605: how a reading moves the day's first / last room value.

    The drift (last - first) compares one source with itself. prod-1: the
    room sensor was unavailable for a moment at midnight and the unit's
    fixed 20.0 became the day's last value (drift -2.41 K) and the next
    day's first (+2.09 K), so both days lost their heat-loss check.
    ``skip``: a worse source than the day's best; ``reset``: a better
    source than the one the day started with; ``keep``: the same."""
    new, best = _rank(indoor_src), _rank(acc.get("indoor_src"))
    if new > best:
        return "skip"
    return "reset" if new < best else "keep"


def _tick_night(acc: dict[str, Any], view: Mapping[str, Any], dt_s: float,
                t_in: float | None, t_out: float | None, p: float | None,
                ends: str = "keep") -> None:
    acc["night_s"] += dt_s
    if p is not None:
        acc["night_heat_kwh"] += p * dt_s / 3600.0
        acc["night_heat_s"] += dt_s
    if t_in is not None:
        acc["night_in_sum"] += t_in * dt_s
        acc["night_in_s"] += dt_s
        if ends != "skip":
            if acc["night_in_first"] is None or ends == "reset":
                acc["night_in_first"] = t_in
            acc["night_in_last"] = t_in
    if t_out is not None:
        acc["night_out_sum"] += t_out * dt_s
        acc["night_out_s"] += dt_s
    if tolerant_on(view.get(ATTR_DEFROST_OPERATION)):
        acc["night_defrost_s"] += dt_s


def _night_fields(acc: Mapping[str, Any]) -> dict[str, Any]:
    ns, hs, ins, outs = acc["night_s"], acc["night_heat_s"], acc["night_in_s"], acc["night_out_s"]
    first, last = acc["night_in_first"], acc["night_in_last"]
    return {
        "night_s": int(ns),
        "night_heat_kwh": round(acc["night_heat_kwh"], 3) if hs else None,
        "night_heat_s": int(hs),
        "night_indoor_mean": round(acc["night_in_sum"] / ins, 2) if ins else None,
        "night_indoor_drift": round(last - first, 2) if ins and first is not None and last is not None else None,
        "night_outdoor_mean": round(acc["night_out_sum"] / outs, 2) if outs else None,
        "night_defrost_s": int(acc["night_defrost_s"]),
    }


def day_fields(payload: Mapping[str, Any]) -> dict[str, Any]:
    """The day-row fields from a persisted ``runtime_acc`` payload."""
    acc = restore(payload)
    s = acc["indoor_s"]
    first, last = acc["indoor_first"], acc["indoor_last"]
    return {
        "indoor_mean": round(acc["indoor_sum"] / s, 2) if s else None,
        "indoor_source": acc["indoor_src"] if s else None,
        "indoor_s": int(s),
        "indoor_drift": round(last - first, 2) if s and first is not None and last is not None else None,
        "heat_sh_signed_kwh": round(acc["heat_sh_kwh"], 3) if acc["heat_sh_s"] > acc["heat_off_s"] else None,
        "heat_sh_s": int(acc["heat_sh_s"]),
        "heat_off_s": int(acc["heat_off_s"]),
        "heat_lost_s": {k: int(acc[f"heat_lost_{k}_s"]) for k in ("boiler", "mode", "reading")},
        "sun_h": round(acc["sun_h"], 3) if acc["sun_observed_s"] or acc["sun_s"] else None,
        "sun_s": int(acc["sun_s"]),
        "sun_observed_s": int(acc["sun_observed_s"] or acc["sun_s"]),
        "outdoor_building_s": int(acc["out_s"]),
        "outdoor_building_mean": round(acc["out_sum"] / acc["out_s"], 2) if acc["out_s"] else None,
        **_night_fields(acc),
    }
