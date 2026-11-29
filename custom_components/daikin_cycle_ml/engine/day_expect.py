"""#547 A PR 1: what each day should have needed, against what it used.

For every finished day, from the days before it only (a trailing window,
so a backfilled day is judged the way it would have been that night):

- ``ua_day_w_k``: the day's own heat loss, from its space heat and the
  indoor - outdoor difference (with the fit's internal and solar gains when
  the fit is published, else the apparent value);
- ``heat_need_kwh``: the heat the house should have needed with the fit
  (UA x (Tin - Tout) - gains - sun), against the measured heating heat;
- ``el_expected_kwh``: that heat at the COP the heat pump reached at the
  same outdoor temperature (2 K bands of earlier days), plus the hot-water
  electricity of the same weekday, against the day's electricity;
- ``forecast_*``: the same model fed with the day before (its outdoor and
  indoor temperature and sun): a forecast that only knows what was known
  at midnight (``persistence``). A weather forecast replaces it later
  (#547 A PR 4).

:func:`aggregate` sums a period's days. Pure module: no Home Assistant
imports.
"""
from __future__ import annotations

import datetime as dt
import math
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from . import heat_loss as hl

EXPECT_VERSION = 1
WINDOW_D = 120               # trailing days for the fit and the models
BAND_K = 2.0                 # outdoor band of the COP model (same as the reports)
COP_MIN_DAYS = 3             # days in a band before its COP is used
DHW_WEEKS = 8                # hot-water days per weekday looked back on
DHW_MIN_SAME_WEEKDAY = 2
MIN_NEED_KWH = 1.0           # below this a percentage is noise
MIN_COOLING_KWH = 0.1
HIT_PCT = 15.0               # a forecast within 15 % is a hit
ENERGY_CHECKS = frozenset({"no_energy", "cop_out_of_range", "heat_mismatch", "power_mismatch", "outlier"})


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    f = float(v)
    return f if math.isfinite(f) else None


def _r(v: float | None, n: int = 2) -> float | None:
    return round(v, n) if v is not None else None


def _pct(actual: float | None, ref: float | None) -> float | None:
    if actual is None or ref is None or ref < MIN_NEED_KWH:
        return None
    return round(100.0 * (actual - ref) / ref, 1)


def valid_row(row: Mapping[str, Any] | None) -> bool:
    return bool(row) and not set((row or {}).get("checks") or ()) & ENERGY_CHECKS


def t_out_of(data: Mapping[str, Any]) -> float | None:
    """The outdoor temperature the building values use (home profile sensor first)."""
    t = _num(data.get("outdoor_building_mean"))
    return t if t is not None else _num(data.get("outdoor_mean"))


def fit_row(day: str, all_data: Mapping[str, Any], modes: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """An "all" day row as the heat-loss fit reads it (with the day's DHW / heating runtime)."""
    return {**all_data, "day": day,
            "dhw_runtime_s": ((modes.get("dhw") or {}).get("data") or {}).get("runtime_s"),
            "heat_runtime_s": ((modes.get("heating") or {}).get("data") or {}).get("runtime_s")}


# ---------- models from earlier days ----------

def with_outdoor(mode_row: Mapping[str, Any], all_row: Mapping[str, Any] | None) -> dict[str, Any]:
    """A mode row with the day's outdoor temperature when it has no run-time mean
    (no cop_hourly hours that day): the COP model needs one or the other."""
    data = dict(mode_row.get("data") or {})
    if _num(data.get("outdoor_run_mean")) is None and _num(data.get("outdoor_mean")) is None:
        data["outdoor_mean"] = t_out_of((all_row or {}).get("data") or {})
    return {**mode_row, "data": data}


def cop_model(heating_rows: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, float]]:
    """Heating COP per outdoor band (lower edge) from valid heating day rows."""
    acc: dict[float, list[float]] = {}
    for row in heating_rows:
        if not valid_row(row):
            continue
        data = row.get("data") or {}
        th, el = _num(data.get("th_kwh")) or 0.0, _num(data.get("el_kwh")) or 0.0
        t = _num(data.get("outdoor_run_mean"))
        t = t if t is not None else _num(data.get("outdoor_mean"))
        if t is None or el <= 0 or th <= 0:
            continue
        b = acc.setdefault(math.floor(t / BAND_K) * BAND_K, [0.0, 0.0, 0.0])
        b[0] += th
        b[1] += el
        b[2] += 1
    return {str(int(k)): {"cop": round(v[0] / v[1], 3), "days": int(v[2])}
            for k, v in sorted(acc.items()) if v[2] >= COP_MIN_DAYS}


def cop_at(model: Mapping[str, Mapping[str, float]], t_out: float | None) -> float | None:
    """COP at an outdoor temperature: linear between band centres, flat beyond."""
    if t_out is None or not model:
        return None
    pts = sorted((float(k) + BAND_K / 2.0, float(v["cop"])) for k, v in model.items())
    if t_out <= pts[0][0]:
        return pts[0][1]
    for (t0, c0), (t1, c1) in zip(pts, pts[1:], strict=False):
        if t_out <= t1:
            return c0 + (c1 - c0) * (t_out - t0) / (t1 - t0)
    return pts[-1][1]


def dhw_model(dhw_el: Mapping[str, float]) -> dict[str, Any]:
    """Hot-water electricity per weekday (0 = Monday) and overall, from day -> kWh."""
    by_wd: dict[int, list[float]] = {}
    for day, kwh in dhw_el.items():
        by_wd.setdefault(dt.date.fromisoformat(day).weekday(), []).append(kwh)
    vals = list(dhw_el.values())
    return {"weekday": {wd: round(sum(v) / len(v), 3) for wd, v in by_wd.items() if len(v) >= DHW_MIN_SAME_WEEKDAY},
            "mean": round(sum(vals) / len(vals), 3) if vals else None, "days": len(vals)}


def dhw_at(model: Mapping[str, Any], weekday: int) -> float | None:
    wd = (model.get("weekday") or {}).get(weekday)
    return float(wd) if wd is not None else _num(model.get("mean"))


def need_kwh(fit: Mapping[str, Any], t_in: float | None, t_out: float | None,
             sun_h: float | None, day_s: float) -> float | None:
    """The space heat the fit says the house needed over ``day_s`` seconds."""
    ua = _num(fit.get("ua_w_k"))
    if not fit.get("published") or ua is None or t_out is None:
        return None
    t_in = t_in if t_in is not None else _num(fit.get("t_in_mean"))
    if t_in is None:
        return None
    sun = (sun_h or 0.0) * 3600.0 / day_s if day_s else 0.0
    p_w = ua * (t_in - t_out) - (_num(fit.get("gains_w")) or 0.0) - (_num(fit.get("solar_w")) or 0.0) * sun
    return max(0.0, p_w) * day_s / 3.6e6


# ---------- one day ----------

def _expected_el(fit: Mapping[str, Any], cop_m: Mapping[str, Any], dhw_m: Mapping[str, Any],
                 t_in: float | None, t_out: float | None, sun_h: float | None,
                 day_s: float, weekday: int) -> dict[str, Any]:
    heat = need_kwh(fit, t_in, t_out, sun_h, day_s)
    cop = cop_at(cop_m, t_out)
    dhw = dhw_at(dhw_m, weekday)
    if heat is None:
        return {"heat": None, "cop": cop, "dhw": dhw, "el_heat": None, "el": None,
                "reason": "no_fit" if not fit.get("published") else "no_temperature"}
    if heat > 0 and cop is None:
        return {"heat": heat, "cop": None, "dhw": dhw, "el_heat": None, "el": None, "reason": "no_cop_history"}
    el_heat = heat / cop if heat > 0 and cop else 0.0
    return {"heat": heat, "cop": cop, "dhw": dhw, "el_heat": el_heat,
            "el": el_heat + (dhw or 0.0), "reason": None}


def day_metrics(day: str, modes: Mapping[str, Mapping[str, Any]], fit: Mapping[str, Any],
                cop_m: Mapping[str, Any], dhw_m: Mapping[str, Any],
                prev_all: Mapping[str, Any] | None,
                logged: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The ``expect`` block of one day. ``modes``: mode -> day row (data, checks).

    ``logged``: the day-ahead weather forecast stored before the day began
    (``forecast_log.<day>``, #547 A PR 4); it replaces the persistence
    forecast, which stays as ``forecast_persistence_el_kwh``."""
    all_row = modes.get("all") or {}
    data = all_row.get("data") or {}
    day_s = _num(data.get("day_len_s")) or 86400.0
    weekday = dt.date.fromisoformat(day).weekday()
    t_out, t_in, sun = t_out_of(data), _num(data.get("indoor_mean")), _num(data.get("sun_h"))
    out: dict[str, Any] = {"v": EXPECT_VERSION, "t_out": _r(t_out, 1), "t_in": _r(t_in, 1)}

    # the day's own heat loss
    point, why = hl.day_point(fit_row(day, data, modes))
    if point is None:
        out.update(ua_day_w_k=None, ua_day_reason=why)
    else:
        gains = (_num(fit.get("gains_w")) or 0.0) + (_num(fit.get("solar_w")) or 0.0) * point["sun"]
        published = bool(fit.get("published"))
        out.update(ua_day_w_k=round((point["p_w"] + (gains if published else 0.0)) / point["dt_k"], 1),
                   ua_day_dt_k=round(point["dt_k"], 2), ua_day_reason=None,
                   ua_day_basis="fit_gains" if published else "apparent")

    # heat and electricity against what the house should have needed
    exp = _expected_el(fit, cop_m, dhw_m, t_in, t_out, sun, day_s, weekday)
    heat = _num(((modes.get("heating") or {}).get("data") or {}).get("th_kwh"))
    el = _num(data.get("el_kwh"))
    cooling = _num(((modes.get("cooling") or {}).get("data") or {}).get("el_kwh")) or 0.0
    reason = exp["reason"]
    if reason is None and cooling >= MIN_COOLING_KWH:
        reason = "cooling"
    elif reason is None and not valid_row(all_row):
        reason = "checks"
    judged = reason is None
    out.update(
        heat_need_kwh=_r(exp["heat"], 2), heat_kwh=_r(heat, 2),
        heat_delta_pct=_pct(heat, exp["heat"]) if exp["heat"] is not None and reason != "checks" else None,
        cop_expected=_r(exp["cop"], 2),
        el_heat_expected_kwh=_r(exp["el_heat"], 2), el_dhw_expected_kwh=_r(exp["dhw"], 2),
        el_expected_kwh=_r(exp["el"], 2) if reason != "cooling" else None, el_kwh=_r(el, 2),
        el_delta_kwh=_r(el - exp["el"], 2) if judged and el is not None and exp["el"] is not None else None,
        el_delta_pct=_pct(el, exp["el"]) if judged else None,
        reason=reason,
    )

    # the forecast with what was known at midnight: the day before
    prev = prev_all or {}
    fc = _expected_el(fit, cop_m, dhw_m, _num(prev.get("indoor_mean")), t_out_of(prev),
                      _num(prev.get("sun_h")), day_s, weekday) if prev else None
    fc_el = fc["el"] if fc else None
    out.update(
        forecast_heat_kwh=_r(fc["heat"], 2) if fc else None,
        forecast_el_kwh=_r(fc_el, 2) if reason != "cooling" else None,
        forecast_t_out=_r(t_out_of(prev), 1) if prev else None,
        forecast_error_pct=_pct(el, fc_el) if judged else None,
        forecast_source="persistence",
    )
    log_el = _num((logged or {}).get("el_kwh"))
    if log_el is not None:
        out.update(
            forecast_persistence_el_kwh=out["forecast_el_kwh"],
            forecast_el_kwh=_r(log_el, 2) if reason != "cooling" else None,
            forecast_heat_kwh=_r(_num((logged or {}).get("heat_kwh")), 2),
            forecast_t_out=_r(_num((logged or {}).get("t_out")), 1),
            forecast_error_pct=_pct(el, log_el) if judged else None,
            forecast_source="weather",
        )
    out["basis"] = {"ua_w_k": fit.get("ua_w_k"), "gains_w": fit.get("gains_w"), "solar_w": fit.get("solar_w"),
                    "fit_published": bool(fit.get("published")), "fit_days": fit.get("valid_days"),
                    "cop_bands": len(cop_m), "dhw_days": dhw_m.get("days")}
    return out


# ---------- a period ----------

def aggregate(expects: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """A period from the ``expect`` blocks of its days."""
    if not expects:
        return None
    ua = [(e["ua_day_w_k"], e.get("ua_day_dt_k") or 0.0) for e in expects
          if _num(e.get("ua_day_w_k")) is not None and (e.get("ua_day_dt_k") or 0) > 0]
    ua_den = sum(w for _, w in ua)
    need = [e for e in expects if e.get("heat_delta_pct") is not None]
    n_need, n_heat = sum(float(e["heat_need_kwh"]) for e in need), sum(float(e["heat_kwh"]) for e in need)
    el = [e for e in expects if e.get("el_delta_kwh") is not None]
    x_el, a_el = sum(float(e["el_expected_kwh"]) for e in el), sum(float(e["el_kwh"]) for e in el)
    fc = [e for e in expects if e.get("forecast_error_pct") is not None]
    f_el = sum(float(e["forecast_el_kwh"]) for e in fc)
    f_act = sum(float(e["el_kwh"]) for e in fc)
    f_abs = sum(abs(float(e["el_kwh"]) - float(e["forecast_el_kwh"])) for e in fc)
    return {
        "ua_w_k": round(sum(u * w for u, w in ua) / ua_den, 1) if ua_den else None,
        "ua_days": len(ua),
        "heat_need_kwh": _r(n_need, 1) if need else None, "heat_kwh": _r(n_heat, 1) if need else None,
        "heat_delta_pct": _pct(n_heat, n_need) if need else None, "heat_days": len(need),
        "el_expected_kwh": _r(x_el, 1) if el else None, "el_kwh": _r(a_el, 1) if el else None,
        "el_delta_kwh": _r(a_el - x_el, 1) if el else None,
        "el_delta_pct": _pct(a_el, x_el) if el else None, "el_days": len(el),
        "forecast_el_kwh": _r(f_el, 1) if fc else None,
        "forecast_wape_pct": round(100.0 * f_abs / f_el, 1) if fc and f_el >= MIN_NEED_KWH else None,
        "forecast_bias_pct": _pct(f_act, f_el) if fc else None,
        "forecast_hit_pct": round(100.0 * sum(abs(float(e["forecast_error_pct"])) <= HIT_PCT for e in fc) / len(fc), 1)
        if fc else None,
        "forecast_days": len(fc),
    }
