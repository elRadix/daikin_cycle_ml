"""#596: forecast-aware leaving-water trim advice (``recommended_lwt_trim``).

The comfort trim blueprint reacts to the room. On a slow floor that is late:
the screed still releases the heat of the last hours when the sun comes in,
and it starts to charge only after a cold night has cooled the room. This
module looks ahead over the time the emitters need to respond (the floor
lag) and says which trim the leaving water should have now:

    window       = floor lag (radiators 1 h ... thick screed up to 12 h)
    demand(T, s) = UA * (room target - T) - gains - solar * s      [W]
    demand_now   = demand(outdoor now, 0)  (the curve never sees the sun)
    demand_ahead = demand(forecast mean over the window, sun share ahead)
    anticipation = (LWT - target) * ((demand_ahead / demand_now)^(1/n) - 1)
    room         = 2 K per K the room is off its target (max 2 K)
    advice       = round(anticipation + room), within the trim's range

``n`` is the emitter exponent (floor 1.1, radiators 1.3). ``LWT`` is the
leaving-water setpoint now (the controller's curve plus the trim it already
has), so the anticipation is a change from the curve as it runs now; 0
means "the curve is right for what comes". The sun term uses the solar gain
of the measured heat-loss fit, the sun's height for every hour of the window
and the forecast cloud cover. Comfort wins: when the room is off by more
than 0.3 K the opposite way, the forecast part is dropped.

The advice is published only when the inputs can be trusted (heat loss
learned, forecast fresh, curve advice past its learning phase, heating, a
live source). DHW and defrost keep the last value for a while, as does a
short gap in an input, so the state does not flap; it changes by at most
one kelvin per ``MIN_CHANGE_S``.

Shadow mode (#596 PR 1): published and logged next to what the trim does,
followed by nothing. Pure module: no Home Assistant imports.
"""
from __future__ import annotations

import math
import time
from collections.abc import Mapping, Sequence
from typing import Any

from . import weather_forecast as wf

ROOM_POLL_JITTER_S = 60.0   # permit a late coordinator evaluation, not a missed one
EVAL_S = 300.0               # compute every 5 min
GRACE_S = 1800.0             # a failing input keeps the last value this long
HOLD_S = 2700.0              # DHW / defrost keep the last value this long
MIN_CHANGE_S = 1800.0        # at most one 1 K change per 30 min
CONFIRM = 2                  # passing evaluations in a row before a first value
VALUE_HYST_K = 0.75          # raw must be this far from the value to move it
TRIM_RANGE_K = 3             # the trim blueprint's default limits
ROOM_GAIN = 2.0              # K of trim per K of room error
ROOM_MAX_K = 2.0
ROOM_DEADBAND_K = 0.2
COMFORT_WINS_K = 0.3
MIN_DEMAND_K = 0.5           # demand now below UA x this: no heating need
ROOM_WINDOW_S = 3600.0       # #623: the room error is the mean of the last hour ...
ROOM_COLLECT_S = 900.0       # ... once 15 min of readings are in (a door, a shower,
                             # the sun on the sensor do not steer the water)
DEFAULT_SCREED_CM = 6.0

# hours the emitters need to answer a change of the leaving water
WINDOW_H: dict[str, float] = {"radiators": 1.0, "fan_coils": 1.0, "mixed": 3.0, "unknown": 2.0}
WINDOW_MIN_H, WINDOW_MAX_H = 3.0, 12.0          # underfloor: screed cm -> h
EXPONENT: dict[str, float] = {"underfloor": 1.1, "radiators": 1.3, "fan_coils": 1.0,
                              "mixed": 1.2, "unknown": 1.2}

REASONS = ("heat_loss_not_learned", "no_forecast", "forecast_stale", "curve_learning",
           "cooling", "source_stale", "no_room", "no_target", "no_lwt", "no_outdoor",
           "no_heat_demand", "dhw", "defrost", "collecting_room")
HOLD_REASONS = frozenset({"dhw", "defrost"})


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _system(v: Any) -> str:
    s = str(v or "unknown")
    return s if s in EXPONENT else "unknown"


def window_h(system: Any, screed_cm: Any = None) -> float:
    """Hours to look ahead: the time the emitters need to answer."""
    s = _system(system)
    if s == "underfloor":
        cm = _num(screed_cm) or DEFAULT_SCREED_CM
        return max(WINDOW_MIN_H, min(WINDOW_MAX_H, cm))
    return WINDOW_H[s]


def solar_elevation(ts: float, lat: float, lon: float) -> float:
    """The sun's height (degrees) at ``ts`` (about 1 degree accurate)."""
    t = time.gmtime(ts)
    day = t.tm_yday + (t.tm_hour + t.tm_min / 60.0) / 24.0
    g = 2.0 * math.pi / 365.0 * (day - 1.0)
    decl = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g)
            + 0.000907 * math.sin(2 * g) - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    eqt = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g)
                    - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    minutes = t.tm_hour * 60.0 + t.tm_min + t.tm_sec / 60.0 + eqt + 4.0 * lon
    ha = math.radians(minutes / 4.0 - 180.0)
    phi = math.radians(lat)
    s = math.sin(phi) * math.sin(decl) + math.cos(phi) * math.cos(decl) * math.cos(ha)
    return math.degrees(math.asin(max(-1.0, min(1.0, s))))


def sun_share(ts0: float, ts1: float, lat: float | None, lon: float | None,
              hours: Sequence[tuple[float, float, float | None]] = ()) -> float | None:
    """Mean of max(0, sin(elevation)) x the cloud factor over [ts0, ts1].

    The heat-loss fit's ``sun`` is the same clear-sky sine, so ``solar_w``
    times this share is the gain in watts. ``hours`` are the forecast's
    (seconds, t, cloud) rows of the window, cloud cover per step."""
    if lat is None or lon is None or ts1 <= ts0:
        return None
    steps = max(1, int((ts1 - ts0) // 900))
    dt = (ts1 - ts0) / steps
    clouds = [c for _, _, c in hours if c is not None]
    total = 0.0
    for i in range(steps):
        ts = ts0 + (i + 0.5) * dt
        el = solar_elevation(ts, lat, lon)
        f = wf.sun_factor(_cloud_at(hours, ts0, ts)) if clouds else 1.0
        total += max(0.0, math.sin(math.radians(el))) * (f if f is not None else 1.0)
    return total / steps


def _cloud_at(hours: Sequence[tuple[float, float, float | None]], ts0: float, ts: float) -> float | None:
    """The cloud cover of the forecast step that holds ``ts`` (window order)."""
    acc = ts0
    last: float | None = None
    for secs, _t, c in hours:
        if c is not None:
            last = c
        acc += secs
        if ts < acc:
            return c if c is not None else last
    return last


def gate(inp: Mapping[str, Any], now: float) -> str | None:
    """Why no advice can be given now (None: all inputs are fine)."""
    fit = inp.get("fit") or {}
    mode = str(inp.get("mode") or "")
    if mode == "cooling":
        return "cooling"
    if inp.get("source_stale"):
        return "source_stale"
    if not fit.get("published") or _num(fit.get("ua_w_k")) is None:
        return "heat_loss_not_learned"
    w = inp.get("weather") or {}
    if not w.get("rows"):
        return "no_forecast"
    if now - float(w.get("ok_ts") or 0.0) > wf.STALE_S:
        return "forecast_stale"
    if str(inp.get("curve_advice") or "") in ("no_data", "learning"):
        return "curve_learning"
    if mode == "dhw":
        return "dhw"
    if inp.get("defrost") or mode == "defrost":
        return "defrost"
    for key, reason in (("room_c", "no_room"), ("target_c", "no_target"),
                        ("lwt_c", "no_lwt"), ("outdoor_c", "no_outdoor")):
        if _num(inp.get(key)) is None:
            return reason
    return None


def compute(inp: Mapping[str, Any], now: float) -> dict[str, Any]:
    """The raw advice and its parts (gate passed). ``reason`` set when the
    house needs no heat or the forecast does not cover the window."""
    fit = inp.get("fit") or {}
    system = _system(inp.get("heating_system"))
    hours_ahead = window_h(system, inp.get("screed_cm"))
    ua = float(fit["ua_w_k"])
    gains = _num(fit.get("gains_w")) or 0.0
    solar = _num(fit.get("solar_w")) or 0.0
    target = float(inp["target_c"])
    room = float(inp["room_c"])
    lwt = float(inp["lwt_c"])
    t_now = float(inp["outdoor_c"])
    lat, lon = _num(inp.get("lat")), _num(inp.get("lon"))
    rows = (inp.get("weather") or {}).get("rows") or []
    end = now + hours_ahead * 3600.0
    win = wf.window(rows, now, end)
    out: dict[str, Any] = {"window_h": hours_ahead, "curve_lwt_c": round(lwt, 1),
                           "exponent": EXPONENT[system], "heating_system": system}
    if win is None:
        out["reason"] = "no_forecast"
        return out
    # the controller's curve sees the outdoor temperature only, never the
    # sun: demand now is the curve's view (no sun), the window adds the sun
    sun_ahead = sun_share(now, end, lat, lon, win["hours"])
    t_ahead = float(win["t_mean"])
    s_ahead = (sun_ahead or 0.0) * solar
    d_now = ua * (target - t_now) - gains
    if d_now < max(100.0, ua * MIN_DEMAND_K):
        out["reason"] = "no_heat_demand"
        return out
    n = EXPONENT[system]

    def change(d_ahead: float) -> float:
        ratio: float = math.pow(max(0.0, d_ahead) / d_now, 1.0 / n)
        return (lwt - target) * (ratio - 1.0)

    temp_only = change(ua * (target - t_ahead) - gains)
    total = change(ua * (target - t_ahead) - gains - s_ahead)
    err = target - room
    room_k = 0.0 if abs(err) <= ROOM_DEADBAND_K else max(-ROOM_MAX_K, min(ROOM_MAX_K, ROOM_GAIN * err))
    overridden = abs(err) > COMFORT_WINS_K and total * err < 0
    raw = room_k + (0.0 if overridden else total)
    eff = t_ahead - s_ahead / ua
    out.update({
        "raw_k": round(raw, 2),
        "drivers": {
            "sun": round(total - temp_only, 2),
            "cold_ahead": round(max(0.0, temp_only), 2),
            "mild_ahead": round(min(0.0, temp_only), 2),
            "room_error": round(room_k, 2),
        },
        "comfort_override": overridden,
        "outdoor_now_c": round(t_now, 1),
        "outdoor_ahead_c": round(t_ahead, 1),
        "effective_outdoor_c": round(eff, 1),
        "required_lwt_c": round(lwt + total, 1),
        "room_error_k": round(err, 2),
        "room_target_c": target,
        "room_target_source": inp.get("target_source"),
        "sun_ahead": round(sun_ahead, 3) if sun_ahead is not None else None,
        "cloud_pct": round(win["cloud_pct"], 0) if win.get("cloud_pct") is not None else None,
        # #596: the forecast is shifted by this to match the local outdoor sensor
        "forecast_shift_k": round(float(_num((inp.get("weather") or {}).get("shift_k")) or 0.0), 1),
        "outdoor_source": inp.get("outdoor_source") or "sensor",
    })
    return out


def confidence(inp: Mapping[str, Any], res: Mapping[str, Any]) -> float:
    """0..1: how far the inputs carry the advice."""
    fit = inp.get("fit") or {}
    c = 1.0
    if fit.get("scatter"):
        c *= 0.7
    if _num(fit.get("solar_w")) is None:
        c *= 0.85
    if res.get("cloud_pct") is None:
        c *= 0.85
    if _system(inp.get("heating_system")) == "unknown":
        c *= 0.8
    if _num(inp.get("lat")) is None:
        c *= 0.9
    return round(c, 2)


def new_state() -> dict[str, Any]:
    return {"value": None, "value_ts": 0.0, "ok_ts": 0.0, "eval_ts": 0.0, "passes": 0,
            "reason": "not_computed", "detail": {}}


def room_window(state: dict[str, Any], room: float | None, now: float) -> dict[str, Any] | None:
    """Room mean after 15 min of contiguous, observed evaluation intervals."""
    hist = [h for h in state.get("room_hist") or [] if now - float(h[0]) <= ROOM_WINDOW_S]
    if room is None:
        state["room_hist"] = []
        return None
    if hist and now - float(hist[-1][0]) > EVAL_S + ROOM_POLL_JITTER_S:
        hist = []
    hist.append([now, room])
    state["room_hist"] = hist
    # A late poll may connect two readings, but cannot create extra evidence.
    covered = sum(min(EVAL_S, float(current[0]) - float(prev[0]))
                  for prev, current in zip(hist, hist[1:]))
    if covered < ROOM_COLLECT_S:
        return None
    return {"mean_c": sum(float(h[1]) for h in hist) / len(hist),
            "min": round(covered / 60.0)}


def step(state: dict[str, Any], inp: Mapping[str, Any], now: float,
         trim_range: int = TRIM_RANGE_K) -> bool:
    """Evaluate once per EVAL_S; returns True when it evaluated."""
    if state.get("eval_ts") and now - float(state["eval_ts"]) < EVAL_S:
        return False
    state["eval_ts"] = now
    reason = gate(inp, now)
    res: dict[str, Any] = {}
    room = room_window(state, _num(inp.get("room_c")), now)
    if reason is None and room is None:
        reason = "collecting_room"
    if reason is None and room is not None:
        res = compute({**inp, "room_c": room["mean_c"]}, now)
        res.update({"room_live_c": round(float(inp["room_c"]), 2), "room_window_min": room["min"]})
        reason = res.get("reason")
    value = state.get("value")
    if reason is not None:
        state["passes"] = 0
        keep = HOLD_S if reason in HOLD_REASONS else GRACE_S
        if value is not None and now - float(state.get("ok_ts") or 0.0) <= keep:
            state["held"] = reason
        else:
            state["value"] = None
            state.pop("held", None)
        state["reason"] = reason
        if res:
            state["detail"] = res
        return True
    state["passes"] = int(state.get("passes") or 0) + 1
    state["ok_ts"] = now
    state["reason"] = None
    state.pop("held", None)
    state["detail"] = {**res, "confidence": confidence(inp, res)}
    raw = float(res["raw_k"])
    want = max(-trim_range, min(trim_range, round(raw)))
    if value is None:
        if state["passes"] >= CONFIRM:
            state["value"] = int(want)
            state["value_ts"] = now
        return True
    if (want != value and abs(raw - value) >= VALUE_HYST_K
            and now - float(state.get("value_ts") or 0.0) >= MIN_CHANGE_S):
        state["value"] = int(value + (1 if want > value else -1))
        state["value_ts"] = now
    return True


def view(state: Mapping[str, Any]) -> dict[str, Any]:
    """The sensor: state + attributes."""
    d = dict(state.get("detail") or {})
    return {
        "state": state.get("value"),
        "shadow": True,
        "reason_unknown": state.get("reason") if state.get("value") is None else None,
        "held_by": state.get("held"),
        "since": state.get("value_ts") or None,
        "drivers": d.get("drivers"),
        "raw_k": d.get("raw_k"),
        "window_h": d.get("window_h"),
        "outdoor_now_c": d.get("outdoor_now_c"),
        "outdoor_ahead_c": d.get("outdoor_ahead_c"),
        "forecast_shift_k": d.get("forecast_shift_k"),
        "outdoor_source": d.get("outdoor_source"),
        "effective_outdoor_c": d.get("effective_outdoor_c"),
        "required_lwt_c": d.get("required_lwt_c"),
        "curve_lwt_c": d.get("curve_lwt_c"),
        "room_error_k": d.get("room_error_k"),
        "room_target_c": d.get("room_target_c"),
        "room_target_source": d.get("room_target_source"),
        "comfort_override": d.get("comfort_override"),
        "cloud_pct": d.get("cloud_pct"),
        "heating_system": d.get("heating_system"),
        "confidence": d.get("confidence"),
    }


MILD_MIN_H = 3.0             # #596 PR 3: look at least this far ahead for "mild"


def mild_ahead(weather: Mapping[str, Any] | None, now: float, turnover_c: Any,
               system: Any = None, screed_cm: Any = None) -> dict[str, Any]:
    """#596 PR 3: does the forecast stay above the learned turnover point over
    the emitters' window (at least ``MILD_MIN_H``)? None when it cannot tell.

    The turnover guard can then hold back before a mild afternoon instead of
    after the floor has already overheated the room."""
    hours = max(MILD_MIN_H, window_h(system, screed_cm))
    out: dict[str, Any] = {"mild_ahead": None, "mild_ahead_h": hours, "outdoor_min_ahead_c": None}
    turnover = _num(turnover_c)
    w = weather or {}
    if turnover is None or not w.get("rows") or now - float(w.get("ok_ts") or 0.0) > wf.STALE_S:
        return out
    # A missing hour could be cold: only assert it stays mild with complete coverage.
    win = wf.window(w["rows"], now, now + hours * 3600.0, min_share=1.0)
    if win is None:
        return out
    t_min = min(t for _, t, _ in win["hours"])
    out["mild_ahead"] = t_min > turnover
    out["outdoor_min_ahead_c"] = round(t_min, 1)
    return out
