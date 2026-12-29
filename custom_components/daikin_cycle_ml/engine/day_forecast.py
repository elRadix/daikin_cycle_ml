"""#547 A PR 2: today's heat demand forecast and its progress during the day.

The models of #547 A PR 1 (heat-loss fit, COP per outdoor band, hot water
per weekday, all from the days before today) applied to today as it goes:

- **so far**: every hour at its own measured outdoor temperature, the room
  so far and the sun so far: what the heat pump should have used by now,
  against what it used (the delta);
- **rest of today**: the remaining hours at the latest outdoor temperature;
- **tomorrow**: today's outdoor mean, yesterday's sun, tomorrow's weekday
  (``persistence``; a weather forecast replaces it in PR 4).

Hourly values come from a small per-hour accumulator the coordinator ticks
(outdoor time-weighted, cumulative electricity at the end of the hour).
Pure module: no Home Assistant imports.
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from . import day_expect as de
from . import weather_forecast as wf

DAY_S = 86400.0
CONF_HIGH_PCT, CONF_MEDIUM_PCT = 10.0, 25.0   # 14-day WAPE limits
CONF_MIN_DAYS = 7


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    try:
        f = float(v)
    except OverflowError:
        return None
    return f if math.isfinite(f) else None


def _r(v: float | None, n: int = 2) -> float | None:
    return round(v, n) if v is not None else None


# ---------- the per-hour accumulator ----------

def new_hours() -> dict[str, dict[str, float]]:
    return {}


def tick_hours(hours: dict[str, dict[str, float]], hour: int, *, dt_s: float,
               t_out: float | None, el_total: float, th_total: float) -> None:
    """One tick: the hour's outdoor time-weighted, the day's cumulative energy."""
    h = hours.setdefault(str(hour), {"out_sum": 0.0, "out_s": 0.0, "el": 0.0, "th": 0.0})
    if t_out is not None and dt_s > 0:
        h["out_sum"] += t_out * dt_s
        h["out_s"] += dt_s
    h["el"] = max(h["el"], el_total)
    h["th"] = max(h["th"], th_total)


def restore_hours(raw: Any) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    if not isinstance(raw, Mapping):
        return out
    for k, v in raw.items():
        if not isinstance(v, Mapping) or not str(k).isdecimal():
            continue
        try:
            hour = int(str(k))
        except ValueError:
            continue
        if 0 <= hour <= 23:
            values = {f: _num(v.get(f)) for f in ("out_sum", "out_s", "el", "th")}
            # A corrupt hour is missing evidence, not 0 C or zero consumption.
            if all(value is not None for value in values.values()):
                out[str(hour)] = {f: value for f, value in values.items() if value is not None}
    return out


# ---------- the forecast ----------

def _el(models: Mapping[str, Any], heat: float, t_out: float | None) -> float | None:
    if heat <= 0:
        return 0.0
    cop = de.cop_at(models.get("cop") or {}, t_out)
    return heat / cop if cop else None


# #570: a unit that hardly stops cannot deliver less than its minimum
# output (install 2 ran at 15 rps all day, 45 % above the forecast).
CONTINUOUS_DUTY_PCT = 90.0   # mean duty of the last days before the floor applies


def floor_kwh(models: Mapping[str, Any], t_out: float | None, secs: float) -> float:
    """Heat at the learned minimum compressor output over ``secs`` (``pmin``:
    P = a + b x T), or 0 when the unit cycles or the minimum is not learned."""
    pmin = models.get("pmin") or {}
    a = _num(pmin.get("a_kw"))
    if not models.get("continuous") or a is None or t_out is None or secs <= 0:
        return 0.0
    return max(0.0, a + (_num(pmin.get("b_kw_per_k")) or 0.0) * t_out) * secs / 3600.0


def _floored(models: Mapping[str, Any], heat: float, el: float | None, t_out: float | None,
             secs: float) -> tuple[float, float | None, bool]:
    """``heat`` raised to the minimum output, its electricity redone when raised."""
    fl = floor_kwh(models, t_out, secs)
    if fl > heat:
        return fl, _el(models, fl, t_out), True
    return heat, el, False


def _window_energy(models: Mapping[str, Any], t_in: float | None, win: Mapping[str, Any],
                   span_s: float, sun_h: float) -> tuple[float, float | None]:
    """Heat and electricity over a forecast window: each hour at its own
    temperature (and COP), seconds the forecast does not cover at its mean,
    the sun taken off the total."""
    fit = models.get("fit") or {}
    parts = [(secs, t) for secs, t, _ in win["hours"]]
    if span_s > win["covered_s"]:
        parts.append((span_s - win["covered_s"], win["t_mean"]))
    raw = [(de.need_kwh(fit, t_in, t, 0.0, secs) or 0.0, t) for secs, t in parts]
    total = sum(h for h, _ in raw)
    heat = max(0.0, total - (_num(fit.get("solar_w")) or 0.0) * sun_h / 1000.0)
    scale = heat / total if total > 0 else 0.0
    els = [_el(models, h * scale, t) for h, t in raw]
    return heat, None if any(e is None for e in els) else sum(e or 0.0 for e in els)


def confidence(models: Mapping[str, Any]) -> str:
    fit = models.get("fit") or {}
    if not fit.get("published") or not models.get("cop"):
        return "learning"
    recent = models.get("recent") or {}
    wape = _num(recent.get("forecast_wape_pct"))
    if wape is None or int(recent.get("forecast_days") or 0) < CONF_MIN_DAYS:
        return "low"
    if wape <= CONF_HIGH_PCT:
        return "high"
    return "medium" if wape <= CONF_MEDIUM_PCT else "low"


def forecast(models: Mapping[str, Any] | None, hours: Mapping[str, Mapping[str, float]], *,
             elapsed_s: float, weekday: int, t_in: float | None, sun_h: float | None,
             el_so_far: float, day_s: float = DAY_S, tomorrow_s: float = DAY_S,
             weather: Mapping[str, Any] | None = None,
             dhw_el_so_far: float | None = None, cooling_el_so_far: float | None = 0.0) -> dict[str, Any]:
    """Today so far, the rest of today and tomorrow. ``weekday``: 0 = Monday.

    ``weather``: the forecast windows ``rest`` (now to midnight) and
    ``tomorrow`` (:func:`weather_forecast.window`); without them, persistence.
    ``tomorrow_s`` is the actual duration of the local calendar day."""
    models = models or {}
    fit = models.get("fit") or {}
    conf = confidence(models)
    out: dict[str, Any] = {"source": "persistence", "today_source": "persistence", "tomorrow_source": "persistence",
                           "confidence": conf,
                           "actual_so_far_kwh": _r(el_so_far), "progress": _r(min(1.0, elapsed_s / day_s), 3)}
    recent = models.get("recent") or {}
    out.update(forecast_error_pct=recent.get("forecast_wape_pct"), forecast_bias_pct=recent.get("forecast_bias_pct"),
               forecast_hit_pct=recent.get("forecast_hit_pct"), forecast_days=recent.get("forecast_days"),
               yesterday=_yesterday((models.get("yesterday") or {}).get("expect")))
    if conf == "learning":
        out.update(state=None, reason="no_fit" if not fit.get("published") else "no_cop_history",
                   learning={"valid_days": fit.get("valid_days"), "fit_reason": fit.get("reason"),
                             "cop_bands": len(models.get("cop") or {})})
        return out

    # so far: hour by hour at the hour's own outdoor temperature
    seen = [(int(h), v) for h, v in hours.items()]
    seen.sort()
    covered = sum(v["out_s"] for _, v in seen)
    t_mean = sum(v["out_sum"] for _, v in seen) / covered if covered else None
    if t_mean is None:
        out.update(state=None, reason="no_temperature")
        return out
    t_in_ = t_in if t_in is not None else _num(fit.get("t_in_mean"))
    dhw_day = de.dhw_at(models.get("dhw") or {}, weekday) or 0.0
    rows: list[dict[str, Any]] = []
    heat_raw, el_prev = 0.0, 0.0
    for h, v in seen:
        secs = v["out_s"]
        t_h = v["out_sum"] / secs if secs else t_mean
        need = de.need_kwh(fit, t_in_, t_h, 0.0, secs) or 0.0
        heat_raw += need
        rows.append({"h": h, "t_out": _r(t_h, 1), "heat_exp": need, "el": max(0.0, v["el"] - el_prev)})
        el_prev = max(el_prev, v["el"])
    missing = max(0.0, elapsed_s - covered)            # seconds with no outdoor value
    missing_raw = (de.need_kwh(fit, t_in_, t_mean, 0.0, missing) or 0.0) if missing else 0.0
    heat_raw += missing_raw
    sun_kwh = (_num(fit.get("solar_w")) or 0.0) * (sun_h or 0.0) / 1000.0
    heat_so_far = max(0.0, heat_raw - sun_kwh)
    scale = heat_so_far / heat_raw if heat_raw > 0 else 0.0
    el_heat_so_far = 0.0
    cum_exp = cum_el = 0.0
    floored = False
    heating_el_known = True
    for row in rows:
        heat_h = row.pop("heat_exp") * scale
        fl = floor_kwh(models, row["t_out"], hours[str(row["h"])]["out_s"])
        if fl > heat_h:
            heat_so_far += fl - heat_h
            heat_h, floored = fl, True
        expected_el = _el(models, heat_h, row["t_out"])
        heating_el_known = heating_el_known and expected_el is not None
        e = expected_el or 0.0
        e_dhw = dhw_day * (hours[str(row["h"])]["out_s"] / day_s)
        el_heat_so_far += e
        cum_exp += e + e_dhw
        cum_el += row["el"]
        row.update(heat_exp=_r(heat_h), el_exp=_r(e + e_dhw), el=_r(row["el"]),
                   cum_exp=_r(cum_exp), cum_el=_r(cum_el))
    # Missing outdoor readings still use the same minimum output as other
    # elapsed intervals, evaluated at the mean used to fill the gap.
    imputed_heat = missing_raw * scale
    heat_missing, el_missing, floor_missing = _floored(
        models, imputed_heat, _el(models, imputed_heat, t_mean), t_mean, missing)
    heat_so_far += heat_missing - imputed_heat
    heating_el_known = heating_el_known and el_missing is not None
    el_heat_so_far += el_missing or 0.0
    floored = floored or floor_missing
    # #605: hot water runs at its own hours, not spread over the day. What
    # it already used today (up to a normal day's) is expected so far, and
    # the rest of the day expects only what is left: prod-1 heated its tank
    # 03:00-05:35 and read 16.5 % "above expected" at 09:00
    dhw_so_far = dhw_day * min(1.0, elapsed_s / day_s)
    if dhw_el_so_far is not None and dhw_el_so_far > dhw_so_far:
        dhw_so_far = min(dhw_day, float(dhw_el_so_far))
    el_so_far_exp = el_heat_so_far + dhw_so_far

    # the rest of today: the weather forecast's hours, else the latest hour's
    # temperature; the sun: clear-sky sun x the cloud factor, else what is
    # left of yesterday's sun
    weather = weather or {}
    rest_s = max(0.0, day_s - elapsed_s)
    t_now = rows[-1]["t_out"] if rows else t_mean
    sun_y = _num((models.get("yesterday") or {}).get("sun_h"))
    sun_clear = _num(models.get("sun_clear_h"))
    win = weather.get("rest")
    factor = wf.sun_factor(win.get("cloud_pct")) if win else None
    if factor is not None and sun_clear is not None:
        sun_rest = max(0.0, sun_clear - (sun_h or 0.0)) * factor
    else:
        sun_rest = max(0.0, (sun_y or 0.0) - (sun_h or 0.0))
    if win and rest_s > 0:
        heat_rest, el_rest_heat = _window_energy(models, t_in_, win, rest_s, sun_rest)
        out["today_source"] = "forecast"
    else:
        heat_rest = de.need_kwh(fit, t_in_, t_now, sun_rest * day_s / rest_s if rest_s else 0.0, rest_s) or 0.0
        el_rest_heat = _el(models, heat_rest, t_now)
    heat_rest, el_rest_heat, fl_rest = _floored(
        models, heat_rest, el_rest_heat, win["t_mean"] if win and rest_s > 0 else t_now, rest_s)
    el_rest = (el_rest_heat or 0.0) + max(0.0, dhw_day - dhw_so_far) * (1.0 if rest_s > 0 else 0.0)
    today_el = el_so_far_exp + el_rest

    # tomorrow: its local weather window, else today's outdoor mean and yesterday's sun
    win_tm = weather.get("tomorrow")
    factor_tm = wf.sun_factor(win_tm.get("cloud_pct")) if win_tm else None
    sun_tm = sun_clear * factor_tm if factor_tm is not None and sun_clear is not None else (sun_y or 0.0)
    if win_tm:
        heat_tm, el_tm_heat = _window_energy(models, t_in_, win_tm, tomorrow_s, sun_tm)
        t_tm = win_tm["t_mean"]
        out["tomorrow_source"] = "forecast"
    else:
        heat_tm = de.need_kwh(fit, t_in_, t_mean, sun_tm, tomorrow_s) or 0.0
        el_tm_heat, t_tm = _el(models, heat_tm, t_mean), t_mean
    heat_tm, el_tm_heat, fl_tm = _floored(models, heat_tm, el_tm_heat, t_tm, tomorrow_s)
    dhw_tm = de.dhw_at(models.get("dhw") or {}, (weekday + 1) % 7) or 0.0
    # Keep the combined flag for older consumers; horizon-specific labels use their own flag.
    if "forecast" in (out["today_source"], out["tomorrow_source"]):
        out["source"] = "forecast"
    delta = el_so_far - el_so_far_exp
    # #1663: heating on its own; a disinfection run says nothing about the house
    split = [_num(v) for v in (el_so_far, dhw_el_so_far, cooling_el_so_far)]
    heating = None
    if all(v is not None and v >= 0.0 for v in split):
        total, dhw, cooling = split
        assert total is not None and dhw is not None and cooling is not None
        remainder = total - dhw - cooling
        if remainder >= -1e-8:     # arithmetic round-off, not conflicting meters
            heating = max(0.0, remainder)
    out.update(
        state=_r(today_el), reason=None,
        today_el_kwh=_r(today_el), today_heat_kwh=_r(heat_so_far + heat_rest),
        expected_so_far_kwh=_r(el_so_far_exp), delta_kwh=_r(delta),
        delta_pct=round(100.0 * delta / el_so_far_exp, 1) if el_so_far_exp >= de.MIN_NEED_KWH else None,
        heating_so_far_kwh=_r(heating),
        heating_expected_so_far_kwh=_r(el_heat_so_far) if heating_el_known else None,
        heating_expected_so_far_heat_kwh=_r(heat_so_far),
        heating_today_el_kwh=_r(el_heat_so_far + el_rest_heat)
        if heating_el_known and el_rest_heat is not None else None,
        heating_today_heat_kwh=_r(heat_so_far + heat_rest),
        heating_tomorrow_el_kwh=_r(el_tm_heat), heating_tomorrow_heat_kwh=_r(heat_tm),
        heating_delta_pct=round(100.0 * (heating - el_heat_so_far) / el_heat_so_far, 1)
        if heating is not None and heating_el_known and el_heat_so_far >= de.MIN_NEED_KWH else None,
        dhw_so_far_kwh=_r(dhw_el_so_far),
        dhw_kwh=_r(dhw_day), t_out_so_far=_r(t_mean, 1), t_out_now=_r(t_now, 1),
        cop_expected=_r(de.cop_at(models.get("cop") or {}, t_now)),
        tomorrow_heat_kwh=_r(heat_tm),
        tomorrow_el_kwh=_r(el_tm_heat + dhw_tm) if el_tm_heat is not None else None,
        tomorrow_cop=_r(heat_tm / el_tm_heat) if el_tm_heat else _r(de.cop_at(models.get("cop") or {}, t_tm)),
        tomorrow_t_out=_r(t_tm, 1), tomorrow_sun_h=_r(sun_tm),
        tomorrow_cloud_pct=_r(win_tm.get("cloud_pct"), 0) if win_tm else None,
        rest_t_out=_r(win["t_mean"], 1) if win else _r(t_now, 1),
        hourly=rows,
        # #570: the minimum output raised the forecast (today so far, rest, tomorrow)
        min_output_floor={"so_far": floored, "rest": fl_rest, "tomorrow": fl_tm}
        if models.get("continuous") and models.get("pmin") else None,
    )
    return out


def _yesterday(exp: Any) -> dict[str, Any] | None:
    if not isinstance(exp, Mapping):
        return None
    return {k: exp.get(k) for k in ("el_expected_kwh", "el_kwh", "el_delta_pct", "forecast_el_kwh",
                                    "forecast_error_pct", "heat_need_kwh", "heat_kwh", "ua_day_w_k", "reason")}
