"""#655 part 2: the whole house's heat storage, learned from cooling.

When the compressor is off for hours at night (no sun), the room falls
towards the outdoor temperature as ``T(t) = T_out + (T_0 - T_out) e^(-t/tau)``.
``tau`` (hours) is the house's time constant; with the heat-loss
coefficient ``UA`` of the fit, the whole-house heat capacity is
``C = UA x tau`` (kWh/K): walls, floors and furniture, not only the screed.

Windows: a compressor-off span of at least ``MIN_OFF_H`` that overlaps the
night (``NIGHT_FROM`` to ``NIGHT_TO``); the first ``SETTLE_H`` after the
stop are skipped (the emitters still give heat); at least ``MIN_POINTS``
hourly room values, falling steadily (no rise above ``MAX_RISE_K``, at
least ``MIN_DROP_K`` in all) and at least ``MIN_DT_K`` above outside.

Published from ``MIN_NIGHTS`` windows: the median ``tau``, the spread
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


def _night(ts: float, tz: dt.tzinfo) -> bool:
    h = dt.datetime.fromtimestamp(ts, tz).hour
    return h >= NIGHT_FROM or h < NIGHT_TO


def off_spans(runs: Sequence[tuple[float, float]]) -> list[tuple[float, float]]:
    """Compressor-off spans of at least ``MIN_OFF_H`` between sorted runs."""
    out = []
    for (_s0, e0), (s1, _e1) in zip(runs, runs[1:]):
        if s1 - e0 >= MIN_OFF_H * 3600.0:
            out.append((e0, s1))
    return out


def window(span: tuple[float, float], room: Mapping[float, float], outdoor: Callable[[float], float | None],
           tz: dt.tzinfo) -> dict[str, Any] | None:
    """The cooling points of one off span (night hours only), or None."""
    start = span[0] + SETTLE_H * 3600.0
    pts = [(t, room[t]) for t in sorted(room) if start <= t <= span[1] and _night(t, tz)]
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


def learn(windows: Sequence[Mapping[str, Any]], ua_w_k: float | None) -> dict[str, Any]:
    """The published house time constant and heat capacity."""
    taus = [t for w in windows if (t := fit_tau(w["points"], float(w["t_out"]))) is not None]
    n = len(taus)
    out: dict[str, Any] = {"v": VERSION, "nights": n, "published": n >= MIN_NIGHTS,
                           "confidence": "high" if n >= HIGH_NIGHTS else "medium" if n >= MEDIUM_NIGHTS else "low"}
    if not out["published"]:
        return {**out, "tau_h": None, "capacity_kwh_k": None, "cools_1k_h": None}
    tau = _pct(taus, 0.5)
    return {**out, "tau_h": round(tau, 1), "tau_p25_h": round(_pct(taus, 0.25), 1),
            "tau_p75_h": round(_pct(taus, 0.75), 1),
            "capacity_kwh_k": round(float(ua_w_k) * tau / 1000.0, 1) if ua_w_k else None,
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
