"""#646 §4: backtest, what each blueprint would have done on your history.

A dry run of the blueprint's rule over the recorded hours of the last
``WINDOW_D`` days, with the settings that suit the house (#625
``suggestions``). The recorded room and outdoor series are replayed; only
the comfort trim sees its own effect, as the steady-state room shift of
its offset (``room_shift``), without the floor's delay. The guards act
on the recorded series as they were (open loop). Comfort figures are
estimates, labelled as such.

Hours come from ``cop_hourly`` (heating: outdoor, water temperature, COP,
samples); the day's heating electricity is spread over its hours by the
running share. The room is the room sensor's hourly mean when the
recorder has it, else the day's mean.

Per blueprint:

- ``damped_lwt_comfort_trim``: one step (1 K) towards the target when the
  room is outside the deadband, at most one per cooldown, between the
  offset limits and above the minimum water temperature, judged on the
  room it would have made; a reversal waits two cooldowns and narrows the
  range by 1 K (blueprint 1.6.0). ``room_per_k``: how far the room moves
  per 1 K step (steady state); far above the deadband, the trim must
  alternate (``reversals``). Saving per hour
  from the Carnot ratio (#652, ``control_savings.carnot_gain``).
- ``mild_weather_turnover_guard``: off above the turnover point plus half
  the hysteresis, on again below it minus half; holds at least the minimum
  hold time; potential saving = only estimated avoidable heat loss above the
  chosen replay room target during evidenced running fractions (UA × excess
  room temperature / COP), capped by allocated heating electricity. Paused
  heat at/below target is deferred heat, not a saving. Missing hour-specific
  room/COP/energy evidence withholds the figure.
- ``room_temp_climate_start_stop``: off above the setpoint plus the
  hysteresis, on below it minus the hysteresis (minimum on / off times);
  saving = only the overshoot heat (heat loss x overshoot / COP), as the
  rest would be needed later.
- ``learning_phase_guard``: no saving role (it protects the learning).

Pure: no Home Assistant import.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from .control_savings import carnot_gain

WINDOW_D = 30
FULL_HOUR_SAMPLES = 120          # 30 s polls in a running hour
TRIM_STEP_K = 1.0
REVERSE_WAIT = 2.0             # a reversal waits this many cooldowns
COLD_MARGIN_K = 0.5              # below target - this = a cold hour
SAVING_ROLES = ("damped_lwt_comfort_trim", "mild_weather_turnover_guard", "room_temp_climate_start_stop")


def _num(x: Any) -> float | None:
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def hours_of(days: Mapping[str, Mapping[str, Any]], hourly: Sequence[Mapping[str, Any]],
             room_hourly: Mapping[float, float] | None = None) -> list[dict[str, Any]]:
    """The replay hours. ``days``: day -> {heat_el, t_in}; ``hourly``: rows
    {ts, day, t_out, lwt, cop, n}; ``room_hourly``: hour start ts -> room."""
    run: dict[str, float] = {}
    for h in hourly:
        run[str(h["day"])] = run.get(str(h["day"]), 0.0) + min(1.0, float(h.get("n") or 0) / FULL_HOUR_SAMPLES)
    out: list[dict[str, Any]] = []
    for h in sorted(hourly, key=lambda r: float(r["ts"])):
        d = days.get(str(h["day"])) or {}
        el_day, share = _num(d.get("heat_el")), min(1.0, float(h.get("n") or 0) / FULL_HOUR_SAMPLES)
        room = (room_hourly or {}).get(float(h["ts"]))
        out.append({"ts": float(h["ts"]), "day": str(h["day"]), "t_out": _num(h.get("t_out")),
                    "lwt": _num(h.get("lwt")), "cop": _num(h.get("cop")), "run": share,
                    "el": el_day * share / run[str(h["day"])] if el_day and run[str(h["day"])] > 0 else 0.0,
                    "room": room if room is not None else _num(d.get("t_in")),
                    "room_observed": room, "heat_el_known": el_day is not None})
    return out


def _base(blueprint: str, hours: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    days = sorted({str(h["day"]) for h in hours})
    return {"blueprint": blueprint, "days": len(days), "first_day": days[0] if days else None,
            "last_day": days[-1] if days else None, "hours": len(hours), "method": "open_loop_replay",
            "el_kwh": round(sum(float(h["el"]) for h in hours), 2)}


def _finish(out: dict[str, Any], saved: float, writes: int, cold: int, **extra: Any) -> dict[str, Any]:
    el = float(out["el_kwh"])
    return {**out, "reason": None, "kwh_saved": round(saved, 2),
            "pct": round(100.0 * saved / el, 1) if el > 0 else None,
            "writes": writes, "writes_per_day": round(writes / out["days"], 1) if out["days"] else None,
            "cold_hours": cold, **extra}


def room_shift(offset_k: float, room: float, lwt: float | None, t_out: float | None) -> float:
    """Steady-state room change from an offset: the emitter gives
    ``offset / (lwt - room)`` more or less heat, and the room settles that
    share of the indoor-outdoor difference higher or lower."""
    if lwt is None or t_out is None or lwt - room <= 1.0:
        return 0.0
    return offset_k * (room - t_out) / (lwt - room)


def trim(hours: Sequence[Mapping[str, Any]], s: Mapping[str, Any], target: float) -> dict[str, Any]:
    out = _base("damped_lwt_comfort_trim", hours)
    if not any(h["room"] is not None for h in hours):
        return {**out, "reason": "no_room"}
    offset, last, writes, saved, cold = 0.0, float("-inf"), 0, 0.0, 0
    lo, hi, dead = float(s["min_offset_k"]), float(s["max_offset_k"]), float(s["deadband_k"])
    cool, last_dir, damping, reversals = float(s["cooldown_h"]) * 3600.0, 0, 0, 0
    effects: list[float] = []
    gains: list[float] = []
    for h in hours:
        room, lwt, t_out = h["room"], h["lwt"], h["t_out"]
        if room is None:
            continue
        eff = offset if lwt is None else (min(0.0, max(offset, float(s["min_lwt_c"]) - lwt)) if offset < 0
                                          else max(0.0, min(offset, float(s["max_lwt_c"]) - lwt)))
        shift = room_shift(eff, float(room), lwt, t_out)
        err = float(room) + shift - target          # the room the trim would have made
        direction = -1 if err > 0 else 1
        # 1.6.0: a reversal waits twice the cooldown and narrows the range by 1 K (damping)
        wait = cool * (REVERSE_WAIT if last_dir and direction != last_dir else 1)
        if abs(err) > dead and h["ts"] - last >= wait:
            if last_dir and direction != last_dir:
                damping += 1
                reversals += 1
            new = min(max(1.0, hi - damping), max(min(-1.0, lo + damping), offset + TRIM_STEP_K * direction))
            if new != offset:
                offset, last, writes, last_dir = new, h["ts"], writes + 1, direction
        cold += int(err < -COLD_MARGIN_K)
        if lwt is None or t_out is None or not h["run"]:
            continue
        saved += carnot_gain(float(h["el"]), lwt + eff, t_out, eff) or 0.0
        effects.append(shift)
        if lwt - float(room) > 1.0:
            gains.append(room_shift(-1.0, float(room), lwt, t_out))
    return _finish(out, saved, writes, cold, reversals=reversals,
                   room_effect_k=round(sum(effects) / len(effects), 2) if effects else None,
                   room_per_k=round(sum(gains) / len(gains), 2) if gains else None)


def _finite(x: Any) -> float | None:
    value = _num(x)
    return value if value is not None and math.isfinite(value) else None


def turnover_guard(hours: Sequence[Mapping[str, Any]], s: Mapping[str, Any], target: float,
                   ua_kw_k: float | None) -> dict[str, Any]:
    """Estimate avoidable overshoot, not energy merely shifted to later."""
    out = _base("mild_weather_turnover_guard", hours)
    if _finite(target) is None:
        return {**out, "reason": "no_target"}
    if not any(_finite(h.get("room_observed", h["room"])) is not None for h in hours):
        return {**out, "reason": "no_room"}
    ua = _finite(ua_kw_k)
    if ua is None or ua <= 0:
        return {**out, "reason": "no_heat_loss"}
    turn, half = float(s["turnover_c"]), float(s["guard_hysteresis_k"]) / 2.0
    hold = float(s["guard_min_hold_min"]) * 60.0
    off, last, writes, saved, cold = False, float("-inf"), 0, 0.0, 0
    reason: str | None = None
    for h in hours:
        t_out = h["t_out"]
        if t_out is not None and h["ts"] - last >= hold:
            if not off and t_out >= turn + half:
                off, last, writes = True, h["ts"], writes + 1
            elif off and t_out <= turn - half:
                off, last, writes = False, h["ts"], writes + 1
        if not off:
            continue
        room = _finite(h.get("room_observed", h["room"]))
        if room is None:
            reason = reason or "no_room"
            continue
        cold += int(room < target - COLD_MARGIN_K)
        # Replayed bins are individual real UTC hours (including both hours
        # of a repeated civil DST hour), never inferred across missing bins.
        el, cop, run_share = (_finite(h[k]) for k in ("el", "cop", "run"))
        if h.get("heat_el_known") is False or el is None or el < 0:
            reason = reason or "no_energy"
            continue
        if el == 0 or room <= target:
            continue
        if cop is None or cop <= 0 or run_share is None or not 0 < run_share <= 1:
            reason = reason or "no_cop"
            continue
        saved += min(el, ua * (room - target) * run_share / cop)
    if reason is not None:
        return {**out, "reason": reason}
    return _finish(out, saved, writes, cold, turnover_c=turn, turnover_learned=bool(s.get("turnover_learned")),
                   savings_basis="estimated_overshoot_heat_loss")


def start_stop(hours: Sequence[Mapping[str, Any]], s: Mapping[str, Any], target: float,
               ua_kw_k: float | None) -> dict[str, Any]:
    out = _base("room_temp_climate_start_stop", hours)
    if not any(h["room"] is not None for h in hours):
        return {**out, "reason": "no_room"}
    if not ua_kw_k:
        return {**out, "reason": "no_heat_loss"}
    hyst = float(s["hysteresis_k"])
    min_on, min_off = float(s["min_on_min"]) * 60.0, float(s["min_off_min"]) * 60.0
    off, last, writes, saved, cold = False, float("-inf"), 0, 0.0, 0
    for h in hours:
        room = h["room"]
        if room is None:
            continue
        if not off and room > target + hyst and h["ts"] - last >= min_on:
            off, last, writes = True, h["ts"], writes + 1
        elif off and room < target - hyst and h["ts"] - last >= min_off:
            off, last, writes = False, h["ts"], writes + 1
        cold += int(room < target - COLD_MARGIN_K)
        if off and h["cop"]:
            saved += min(float(h["el"]), ua_kw_k * max(0.0, float(room) - target) / float(h["cop"]))
    return _finish(out, saved, writes, cold)


def run(blueprint: str, hours: Sequence[Mapping[str, Any]], settings: Mapping[str, Any], *,
        target: float | None, ua_kw_k: float | None) -> dict[str, Any]:
    """The backtest of one blueprint."""
    if not hours:
        return {**_base(blueprint, hours), "reason": "no_hours"}
    if blueprint not in SAVING_ROLES:
        return {**_base(blueprint, hours), "reason": "no_saving_role"}
    if target is None:
        return {**_base(blueprint, hours), "reason": "no_target"}
    if blueprint == "damped_lwt_comfort_trim":
        return trim(hours, settings, target)
    if blueprint == "mild_weather_turnover_guard":
        return turnover_guard(hours, settings, target, ua_kw_k)
    return start_stop(hours, settings, target, ua_kw_k)
