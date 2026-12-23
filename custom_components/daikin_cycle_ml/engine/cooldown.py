"""#655 part 2: the whole house's heat storage, learned from cooling.

When the compressor is off for hours at night (no sun), the room falls
towards the outdoor temperature as ``T(t) = T_out + (T_0 - T_out) e^(-t/tau)``.
``tau`` (hours) is the house's time constant; with the heat-loss
coefficient ``UA`` and the internal gains ``G`` of the fit, the whole-house
heat capacity is ``C = tau x (UA - G / (T - T_out))`` (kWh/K): walls, floors
and furniture, not only the screed. Gains slow the cooling too, so
``UA x tau`` alone counts them as stored heat (#1566).

Windows: a compressor-off span of at least ``MIN_OFF_H`` that overlaps the
night (``NIGHT_FROM`` to ``NIGHT_TO``); the first ``SETTLE_H`` after the
stop are skipped (the emitters still give heat); at least ``MIN_POINTS``
hourly room values, falling steadily (no rise above ``MAX_RISE_K``, at
least ``MIN_DROP_K`` in all) and at least ``MIN_DT_K`` above outside.

Published from ``MIN_NIGHTS`` distinct local nights: the median ``tau``, the spread
(p25 / p75) and a confidence from the number of nights. Pure: no Home
Assistant import.
"""
from __future__ import annotations

import datetime as dt
import math
from collections.abc import Callable, Mapping, Sequence
from typing import Any

MIN_OFF_H = 2.0
SETTLE_H = 0.5
NIGHT_FROM, NIGHT_TO = 21, 7          # local hours
MIN_POINTS = 3
MIN_DROP_K = 0.2
MAX_RISE_K = 0.1
MIN_DT_K = 3.0
TAU_RANGE_H = (5.0, 500.0)            # outside this: not a cooling house (a window open, sun, a stove)
MIN_NIGHTS = 3
MEDIUM_NIGHTS, HIGH_NIGHTS = 6, 12
VERSION = 1


def _night_date(ts: float, tz: dt.tzinfo) -> dt.date:
    """The evening's local date, also for the following morning."""
    local = dt.datetime.fromtimestamp(ts, tz)
    return local.date() - dt.timedelta(days=1) if local.hour < NIGHT_TO else local.date()


def off_spans(runs: Sequence[tuple[float, float]]) -> list[tuple[float, float]]:
    """Compressor-off spans between the union of closed runs."""
    out: list[tuple[float, float]] = []
    end: float | None = None
    for start, run_end in sorted(runs):
        if end is not None and start - end >= MIN_OFF_H * 3600.0:
            out.append((end, start))
        end = run_end if end is None else max(end, run_end)
    return out


def night_windows(span: tuple[float, float], room: Mapping[float, float],
                  outdoor: Callable[[float], float | None], tz: dt.tzinfo) -> list[dict[str, Any]]:
    """Fit inputs grouped by local night, using only complete hourly buckets."""
    start = span[0] + SETTLE_H * 3600.0
    by_night: dict[dt.date, list[tuple[float, float]]] = {}
    for ts in sorted(room):
        if not start <= ts or ts + 3600.0 > span[1]:
            continue
        night = _night_date(ts, tz)
        night_start = dt.datetime.combine(night, dt.time(NIGHT_FROM), tz).timestamp()
        night_end = dt.datetime.combine(night + dt.timedelta(days=1), dt.time(NIGHT_TO), tz).timestamp()
        if night_start <= ts and ts + 3600.0 <= night_end:
            by_night.setdefault(night, []).append((ts, room[ts]))
    out: list[dict[str, Any]] = []
    for points in by_night.values():
        if (result := _window(points, outdoor)) is not None:
            out.append(result)
    return out


def window(span: tuple[float, float], room: Mapping[float, float], outdoor: Callable[[float], float | None],
           tz: dt.tzinfo) -> dict[str, Any] | None:
    """The first usable night of an off span, if any."""
    return next(iter(night_windows(span, room, outdoor, tz)), None)


def _window(pts: list[tuple[float, float]], outdoor: Callable[[float], float | None]) -> dict[str, Any] | None:
    if len(pts) < MIN_POINTS:
        return None
    if any(b[1] - a[1] > MAX_RISE_K for a, b in zip(pts, pts[1:])) or pts[0][1] - pts[-1][1] < MIN_DROP_K:
        return None
    outs = [o for t, _ in pts if (o := outdoor(t)) is not None]
    if not outs:
        return None
    t_out = sum(outs) / len(outs)
    if pts[-1][1] - t_out < MIN_DT_K:
        return None
    return {"start": pts[0][0], "points": pts, "t_out": t_out}


def fit_tau(points: Sequence[tuple[float, float]], t_out: float) -> float | None:
    """Least squares through the origin of ``ln((T - T_out) / (T_0 - T_out)) = -t / tau``."""
    t0, r0 = points[0]
    d0 = r0 - t_out
    sxx = sxy = 0.0
    for t, r in points[1:]:
        x, y = (t - t0) / 3600.0, math.log((r - t_out) / d0)
        sxx += x * x
        sxy += x * y
    if sxy >= 0:
        return None
    tau = -sxx / sxy
    return tau if TAU_RANGE_H[0] <= tau <= TAU_RANGE_H[1] else None


def _pct(xs: Sequence[float], q: float) -> float:
    s = sorted(xs)
    k = (len(s) - 1) * q
    lo = math.floor(k)
    return s[lo] + (s[min(lo + 1, len(s) - 1)] - s[lo]) * (k - lo)


def _capacity(windows: Sequence[Mapping[str, Any]], tau: float, ua_w_k: float | None,
              gains_w: float | None) -> float | None:
    """kWh/K: the heat the house still lost net of its gains, at the nights' own temperatures."""
    if not ua_w_k:
        return None
    gaps = [sum(r for _, r in w["points"]) / len(w["points"]) - float(w["t_out"]) for w in windows
            if fit_tau(w["points"], float(w["t_out"])) is not None]
    net = float(ua_w_k) - float(gains_w or 0.0) / _pct(gaps, 0.5)
    return round(net * tau / 1000.0, 1) if net > 0 else None


def learn(windows: Sequence[Mapping[str, Any]], ua_w_k: float | None, tz: dt.tzinfo = dt.UTC,
          gains_w: float | None = None) -> dict[str, Any]:
    """The published house time constant and heat capacity."""
    by_night: dict[dt.date, list[float]] = {}
    for w in windows:
        if (tau := fit_tau(w["points"], float(w["t_out"]))) is not None:
            night = _night_date(float(w["points"][0][0]), tz)
            by_night.setdefault(night, []).append(tau)
    taus = [_pct(values, 0.5) for values in by_night.values()]
    n = len(taus)
    out: dict[str, Any] = {"v": VERSION, "nights": n, "published": n >= MIN_NIGHTS,
                           "confidence": "high" if n >= HIGH_NIGHTS else "medium" if n >= MEDIUM_NIGHTS else "low"}
    if not out["published"]:
        return {**out, "tau_h": None, "capacity_kwh_k": None, "cools_1k_h": None}
    tau = _pct(taus, 0.5)
    return {**out, "tau_h": round(tau, 1), "tau_p25_h": round(_pct(taus, 0.25), 1),
            "tau_p75_h": round(_pct(taus, 0.75), 1),
            "capacity_kwh_k": _capacity(windows, tau, ua_w_k, gains_w),
            "cools_1k_h": cools_h(tau, 1.0, 15.0)}


def cools_h(tau_h: float, drop_k: float, dt_k: float) -> float | None:
    """Hours the room takes to fall ``drop_k`` from ``dt_k`` above outside."""
    if dt_k <= drop_k:
        return None
    return round(-tau_h * math.log(1.0 - drop_k / dt_k), 1)


def keeps_warm_min(capacity_kwh_k: float | None, loss_kw: float | None, drop_k: float = 1.0) -> int | None:
    """Minutes the house's stored heat covers the loss for ``drop_k`` of room drop."""
    if not capacity_kwh_k or not loss_kw or loss_kw <= 0:
        return None
    return round(capacity_kwh_k * drop_k / loss_kw * 60.0)
