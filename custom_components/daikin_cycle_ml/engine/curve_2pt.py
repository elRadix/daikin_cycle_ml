"""#660: a two-point heating curve from the house's own days (advice only).

1. **Daily points:** finalised days with an indoor mean, little room drift
   and a heating LWT: outdoor, indoor, mean water temperature
   (LWT - ΔT/2) and the ΔT.
2. **Emitter law** Q = K x (MWT - T_in)^n. Q is the heat the house needs
   that day: UA x (T_in - T_out) - gains from the heat-loss fit, else the
   measured space heat. n comes from the heating system (fan coils 1.0,
   underfloor 1.1, radiators 1.3, mixed 1.2) and is fitted (within ``N_FIT_K``) once
   there are ``FIT_N_DAYS`` days over ``FIT_N_SPREAD`` K. K is a least-squares fit
   weighted by Q²: on mild days Q is a small difference of two large
   numbers and says little about the emitters.
3. **Required curve:** per °C from the design temperature to the heating
   limit, the LWT that holds the room target: MWT from the emitter law plus
   half the ΔT (linear in Q, as measured), plus the measured tracking gap
   and the trim's median offset, clipped to the emitter floor and the
   unit's range.
4. **Two points:** a straight line through that table, read at the unit's
   ambient anchors (Daikin [1-00] / [1-01], default -10 / +15 °C), rounded
   to whole °C as the controller takes them.
   *Follow the days (#1572):* the emitter law only holds for emitters whose
   output rises with the water temperature. Fan coils and rooms with valves
   deliver twice the heat at the same water. When the law misses the measured
   water by more than ``MAX_MODEL_ERR_K`` (RMS) and a line through the days
   does better, the days lead (``basis: days``): each day's water, moved to
   the room target with that day's own emission. Colder than the measured
   days the emission of the coldest days is kept and the heat demand grows.
5. **Confidence** per point: ``measured`` (3 days within 3 K),
   ``interpolated`` (inside the days' outdoor range) or ``extrapolated``.
   No advice before ``MIN_DAYS`` days in ``MIN_BANDS`` bands of 2 K that
   span ``MIN_SPAN`` K. Confidence and every weather-span gate count only
   the days that enter the fit (#696): a day without usable heat output
   is observed (``days``) but not fitted (``fit_days``).

No Home Assistant import (engine rule).
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from statistics import median
from typing import Any

EXPONENT = {"fan_coils": 1.0, "underfloor": 1.1, "radiators": 1.3, "mixed": 1.2}
FLOOR_C = {"fan_coils": 25.0, "underfloor": 22.0, "radiators": 28.0, "mixed": 25.0}
DEFAULT_EXPONENT, DEFAULT_FLOOR = 1.2, 25.0
ANCHORS = (-10.0, 15.0)
MIN_DAYS, MIN_BANDS, MIN_SPAN = 14, 3, 6.0
FIT_N_DAYS, FIT_N_SPREAD = 30, 8.0
N_FIT_K = 0.15          # a fitted n stays this close to the heating system's
MAX_DRIFT_K = 1.0
MIN_COVERAGE = 0.8
NEAR_K, NEAR_DAYS = 3.0, 3
BAND_K = 2
MAX_MODEL_ERR_K = 1.0   # #1572: the emitter law may miss the measured water by this much (RMS)
COLD_DAYS = 5           # #1572: the coldest days give the emission used below the measured weather
GAP_DAYS, GAP_MIN_DAYS, GAP_SPREAD_K, GAP_MAX_K = 14, 7, 1.5, 3.0


def day_point(all_: Mapping[str, Any], heating: Mapping[str, Any] | None) -> dict[str, float] | None:
    """A day's point, or None when it cannot be used."""
    h = heating or {}
    t_out, t_in = all_.get("outdoor_mean"), all_.get("indoor_mean")
    lwt, dt = h.get("lwt_mean"), h.get("dt_mean")
    if None in (t_out, t_in, lwt, dt) or abs(float(all_.get("indoor_drift") or 0.0)) > MAX_DRIFT_K:
        return None
    cov = all_.get("coverage")
    if cov is not None and float(cov) < MIN_COVERAGE:
        return None
    p = {"t_out": float(t_out), "t_in": float(t_in), "lwt": float(lwt), "dt": abs(float(dt))}  # type: ignore[arg-type]
    heat = all_.get("heat_sh_signed_kwh")
    day_s = all_.get("day_len_s", 86400.0)
    if (heat is not None and float(heat) > 0 and type(day_s) in (int, float)
            and math.isfinite(day_s) and day_s > 0):
        p["q_meas"] = float(heat) * 3600.0 / day_s
    return p


def _q(p: Mapping[str, float], house: Mapping[str, Any] | None) -> float | None:
    if house and house.get("ua_w_k"):
        return (float(house["ua_w_k"]) * (p["t_in"] - p["t_out"]) - float(house.get("gains_w") or 0.0)) / 1000.0
    return p.get("q_meas")


def _fit_k(pts: Sequence[tuple[float, float]], n: float) -> tuple[float, float] | None:
    """K and the weighted residual for (Q, MWT - T_in) pairs."""
    num = den = 0.0
    for q, x in pts:
        w = q * q
        num += w * q * x ** n
        den += w * x ** (2 * n)
    if den <= 0:
        return None
    k = num / den
    res = sum(q * q * (q - k * x ** n) ** 2 for q, x in pts) / sum(q * q for q, _ in pts)
    return k, res


def _line(xy: Sequence[tuple[float, float]]) -> tuple[float, float]:
    n = len(xy)
    mx, my = sum(x for x, _ in xy) / n, sum(y for _, y in xy) / n
    den = sum((x - mx) ** 2 for x, _ in xy)
    b = sum((x - mx) * (y - my) for x, y in xy) / den if den else 0.0
    return my - b * mx, b


def curve_at(curve: Mapping[str, Any], t_out: float) -> float:
    """Water temperature a two-point curve asks for: flat outside its points."""
    lo_a, hi_a = float(curve["low_ambient_c"]), float(curve["high_ambient_c"])
    lo, hi = float(curve["low_lwt_c"]), float(curve["high_lwt_c"])
    share = min(1.0, max(0.0, (t_out - lo_a) / (hi_a - lo_a)))
    return lo + (hi - lo) * share


def delivered_gap(points: Sequence[Mapping[str, Any]], curve: Mapping[str, Any] | None) -> float | None:
    """#1572: how far the measured water stays below the unit's curve, from the
    last days. None when the days disagree (the curve or its shift changed)."""
    if not curve or float(curve["low_ambient_c"]) >= float(curve["high_ambient_c"]):
        return None
    gaps = sorted(curve_at(curve, p["t_out"]) - p["lwt"] for p in points[-GAP_DAYS:])
    if len(gaps) < GAP_MIN_DAYS:
        return None
    cut = len(gaps) // 4
    if gaps[-1 - cut] - gaps[cut] > GAP_SPREAD_K:
        return None
    return float(round(min(GAP_MAX_K, max(0.0, median(gaps))), 1))


def _held(pairs: Sequence[tuple[float, float, Mapping[str, float]]], ua_kw_k: float,
          target_c: float) -> list[tuple[float, float]]:
    """(outdoor, water that holds the target) per day. A room 1 K off needs that
    kelvin plus the change in heat loss through the day's own emission."""
    return [(p["t_out"], p["lwt"] + (target_c - p["t_in"]) * (1.0 + ua_kw_k * x / q)) for q, x, p in pairs]


def _rms(errors: Sequence[float]) -> float:
    return math.sqrt(sum(e * e for e in errors) / len(errors))


def _confidence(anchor: float, temps: Sequence[float]) -> str:
    if sum(1 for t in temps if abs(t - anchor) <= NEAR_K) >= NEAR_DAYS:
        return "measured"
    return "interpolated" if min(temps) < anchor < max(temps) else "extrapolated"


def advise(points: Sequence[Mapping[str, float]], *, house: Mapping[str, Any] | None, target_c: float,
           heating_system: str = "unknown", anchors: tuple[float, float] = ANCHORS,
           lwt_range: tuple[float, float] = (20.0, 55.0), tracking_gap_k: float = 0.0,
           trim_offset_k: float = 0.0, limit_c: float | None = None,
           current: Mapping[str, Any] | None = None) -> dict[str, Any]:
    temps = [p["t_out"] for p in points]
    bands: dict[str, int] = {}
    for t in temps:
        key = str(int(t // BAND_K * BAND_K))
        bands[key] = bands.get(key, 0) + 1
    out: dict[str, Any] = {"days": len(points), "days_by_band": dict(sorted(bands.items(), key=lambda kv: int(kv[0]))),
                           "basis": "heat_model" if house and house.get("ua_w_k") else "measured",
                           "reason_unknown": None}
    if len(points) < MIN_DAYS or len(bands) < MIN_BANDS or max(temps) - min(temps) < MIN_SPAN:
        out["reason_unknown"] = "few_days"
        return out
    pairs = [(q, p["lwt"] - p["dt"] / 2 - p["t_in"], p) for p in points
             if (q := _q(p, house)) is not None and q > 0.3 and p["lwt"] - p["dt"] / 2 - p["t_in"] > 0.5]
    out["fit_days"] = len(pairs)
    if len(pairs) < MIN_DAYS // 2:
        out["reason_unknown"] = "no_heat"
        return out
    # #696: the weather the fit saw, not every observed day
    fit_temps = [p["t_out"] for _, _, p in pairs]
    if len({int(t // BAND_K) for t in fit_temps}) < MIN_BANDS or max(fit_temps) - min(fit_temps) < MIN_SPAN:
        out["reason_unknown"] = "few_days"
        return out
    n = EXPONENT.get(heating_system, DEFAULT_EXPONENT)
    if len(pairs) >= FIT_N_DAYS and max(fit_temps) - min(fit_temps) >= FIT_N_SPREAD:
        n = min((round(n - N_FIT_K + i * 0.05, 2) for i in range(int(2 * N_FIT_K / 0.05) + 1)),
                key=lambda e: (_fit_k([(q, x) for q, x, _ in pairs], e) or (0.0, float("inf")))[1])
    k, res = _fit_k([(q, x) for q, x, _ in pairs], n) or (0.0, 0.0)
    d0, d1 = _line([(q, p["dt"]) for q, _, p in pairs])
    out["fit"] = {"k_kw": round(k, 3), "n": n, "residual": round(res, 3), "dt0": round(d0, 2), "dt_per_kw": round(d1, 3)}

    def need(t_out: float) -> float:
        if house and house.get("ua_w_k"):
            return max(0.0, (float(house["ua_w_k"]) * (target_c - t_out) - float(house.get("gains_w") or 0.0)) / 1000.0)
        a, b = _line([(p["t_out"], q) for q, _, p in pairs])
        return max(0.0, a + b * t_out)

    # #1572: does the emitter law give the water these days really ran?
    law_err = _rms([p["t_in"] + (q / k) ** (1 / n) + max(0.0, d0 + d1 * q) / 2 - p["lwt"] for q, _, p in pairs])
    ua = float(house["ua_w_k"]) / 1000.0 if house and house.get("ua_w_k") else (
        median(q / (p["t_in"] - p["t_out"]) for q, _, p in pairs if p["t_in"] - p["t_out"] > 1.0)
        if any(p["t_in"] - p["t_out"] > 1.0 for _, _, p in pairs) else 0.0)
    held = _held(pairs, ua, target_c)
    h0, h1 = _line(held)
    days_err = _rms([y - h0 - h1 * x for x, y in held])
    follow = law_err > MAX_MODEL_ERR_K and days_err < law_err
    out["fit"].update({"error_k": round(law_err, 1), "days_error_k": round(days_err, 1)})
    if follow:
        out["basis"] = "days"
    coldest = sorted(pairs, key=lambda v: v[2]["t_out"])[:COLD_DAYS]
    cold_t = coldest[0][2]["t_out"]
    k_cold = median(q / x for q, x, _ in coldest)

    def water(t_out: float) -> float:
        q = need(t_out)
        half_dt = max(0.0, d0 + d1 * q) / 2
        if not follow:
            return float(target_c + (q / k) ** (1 / n) + half_dt)
        line = h0 + h1 * t_out
        if t_out >= cold_t:
            return line
        # colder than any measured day: the line's end plus the extra heat at the emission seen there
        q0 = need(cold_t)
        extra = max(0.0, q - q0) / k_cold + half_dt - max(0.0, d0 + d1 * q0) / 2
        return max(line, h0 + h1 * cold_t + extra)

    floor = max(FLOOR_C.get(heating_system, DEFAULT_FLOOR), lwt_range[0])
    top = limit_c if limit_c is not None else anchors[1]
    table: dict[str, float] = {}
    for t in range(int(anchors[0]), int(max(anchors[0] + 1, min(top, anchors[1]))) + 1):
        lwt = water(float(t)) + tracking_gap_k + trim_offset_k
        table[str(t)] = round(min(lwt_range[1], max(floor, lwt)), 1)
    a, b = _line([(float(t), v) for t, v in table.items()])
    cold = a + b * anchors[0]
    if follow:      # the table bends below the measured days: never less than it asks at the cold point
        cold = max(cold, table[str(int(anchors[0]))])
    lo = round(min(lwt_range[1], max(floor, cold)))
    hi = round(min(lwt_range[1], max(floor, a + b * anchors[1])))
    out.update({"low_ambient_c": anchors[0], "low_lwt_c": lo, "high_ambient_c": anchors[1], "high_lwt_c": hi,
                "table": table, "confidence": {"low": _confidence(anchors[0], fit_temps),
                                               "high": _confidence(anchors[1], fit_temps)},
                "delta_per_5k": round(b * 5, 1)})
    limited = {k: side for k, v in (("low", lo), ("high", hi))
               if (side := "min" if v <= round(lwt_range[0]) else "max" if v >= round(lwt_range[1]) else None)}
    if limited:
        out["limited"] = limited
    if current and current.get("low_lwt_c") is not None and current.get("high_lwt_c") is not None:
        out["current_curve"] = dict(current)
        out["delta_at"] = {"low": lo - float(current["low_lwt_c"]), "high": hi - float(current["high_lwt_c"])}
    return out
