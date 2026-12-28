"""#547 A PR 4: the optional weather forecast entity, read hourly.

``weather.get_forecasts`` (type ``hourly``) answers per entity with a list
of hours: ``datetime`` (ISO), ``temperature`` and, for most providers,
``cloud_coverage`` (%). This module turns that answer into plain rows and
picks the hours of a time window. Pure module: no Home Assistant imports.
"""
from __future__ import annotations

import datetime as dt
import math
from collections.abc import Mapping, Sequence
from typing import Any

REFRESH_S = 3600.0          # read the forecast once an hour
PROVIDER_TIMEOUT_S = 10.0  # keep a stalled provider from blocking the update
STALE_S = 3 * 3600.0        # older than this: not used (persistence instead)
MIN_SHARE = 0.75            # the forecast must cover 75 % of a window
CLOUD_SUN_LOSS = 0.75       # full overcast keeps a quarter of the clear-sky sun


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    try:
        f = float(v)
    except OverflowError:
        return None
    return f if math.isfinite(f) else None


def _ts(v: Any) -> float | None:
    if not isinstance(v, str):
        return None
    try:
        d = dt.datetime.fromisoformat(v)
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=dt.UTC)
    return d.timestamp()


def parse(response: Any, entity_id: str, *, temperature_unit: str = "°C") -> list[dict[str, float | None]]:
    """Rows ``{ts, t, cloud}`` sorted by time; bad rows are left out."""
    if temperature_unit not in {"°C", "°F"}:
        return []
    block = response.get(entity_id) if isinstance(response, Mapping) else None
    items = block.get("forecast") if isinstance(block, Mapping) else None
    rows: list[dict[str, float | None]] = []
    for it in items if isinstance(items, Sequence) and not isinstance(items, str) else ():
        if not isinstance(it, Mapping):
            continue
        ts, t = _ts(it.get("datetime")), _num(it.get("temperature"))
        if ts is None or t is None:
            continue
        if temperature_unit == "°F":
            t = (t - 32.0) / 1.8
        if not -50.0 <= t <= 60.0:
            continue
        cloud = _num(it.get("cloud_coverage"))
        row = {"ts": ts, "t": t, "cloud": max(0.0, min(100.0, cloud)) if cloud is not None else None}
        rh = _num(it.get("humidity"))
        if rh is not None and 0.0 <= rh <= 100.0:
            row["rh_pct"] = rh
        rows.append(row)
    rows.sort(key=lambda r: float(r["ts"] or 0.0))
    return rows


def window(rows: Sequence[Mapping[str, Any]], start_ts: float, end_ts: float,
           *, min_share: float = MIN_SHARE) -> dict[str, Any] | None:
    """The unique covered intervals in the window, or None below ``min_share``.
    The earliest row supplies an overlap, so a duplicate cannot add coverage."""
    span = end_ts - start_ts
    if span <= 0:
        return None
    hours: list[tuple[float, float, float | None]] = []
    covered_until = start_ts
    for r in sorted(rows, key=lambda row: float(row["ts"])):
        ts = float(r["ts"])
        a, b = max(covered_until, ts), min(end_ts, ts + 3600.0)
        if b > a:
            hours.append((b - a, float(r["t"]), _num(r.get("cloud"))))
            covered_until = b
    covered = sum(s for s, _, _ in hours)
    if not hours or covered < min_share * span:
        return None
    clouds = [(s, c) for s, _, c in hours if c is not None]
    cs = sum(s for s, _ in clouds)
    return {"hours": hours, "covered_s": covered,
            "t_mean": sum(s * t for s, t, _ in hours) / covered,
            "cloud_pct": sum(s * c for s, c in clouds) / cs if cs else None}


def sun_factor(cloud_pct: float | None) -> float | None:
    """Share of the clear-sky sun that gets through (None: unknown)."""
    return None if cloud_pct is None else 1.0 - CLOUD_SUN_LOSS * cloud_pct / 100.0


# #596: align the forecast to the local outdoor sensor. A forecast is a
# grid-cell value (several km); the sensor at the wall reads 1-2 K off for
# siting, sun or town. The advice must follow the forecast's change over
# the coming hours, not that offset: every hour is shifted by the smoothed
# difference sensor - forecast at the current moment.
BIAS_MAX_K = 6.0            # a larger gap is a broken sensor or forecast: not used
BIAS_TAU_S = 3600.0         # smoothing (a sun spike on the sensor fades out)


def t_at(rows: Sequence[Mapping[str, Any]], ts: float) -> float | None:
    """The forecast temperature at ``ts`` (linear between hour rows; the
    last row holds for its hour). None outside the forecast."""
    prev: Mapping[str, Any] | None = None
    for r in rows:
        r_ts = float(r["ts"])
        if r_ts >= ts:
            if r_ts == ts or prev is None:
                return float(r["t"]) if r_ts == ts else None
            p_ts = float(prev["ts"])
            if r_ts - p_ts > 2 * 3600.0:
                return None
            f = (ts - p_ts) / (r_ts - p_ts)
            return float(prev["t"]) + f * (float(r["t"]) - float(prev["t"]))
        prev = r
    if prev is not None and ts - float(prev["ts"]) <= 3600.0:
        return float(prev["t"])
    return None


def update_bias(w: dict[str, Any], sensor_c: Any, now: float) -> None:
    """Smooth ``bias_k`` = sensor - forecast into ``w`` (kept as is when the
    sensor or the forecast for now is missing, or the gap is implausible)."""
    s = _num(sensor_c)
    f = t_at(w.get("rows") or [], now) if s is not None else None
    if s is None or f is None or abs(s - f) > BIAS_MAX_K:
        return
    inst = s - f
    prev, prev_ts = _num(w.get("bias_k")), _num(w.get("bias_ts"))
    if prev is None or prev_ts is None or now - prev_ts > STALE_S:
        k = inst
    else:
        a = 1.0 - math.exp(-max(0.0, now - prev_ts) / BIAS_TAU_S)
        k = prev + a * (inst - prev)
    w.update({"bias_k": k, "bias_ts": now, "sensor_c": s, "forecast_now_c": f})


def aligned(w: Mapping[str, Any], now: float) -> dict[str, Any]:
    """``w`` with every row shifted by a fresh ``bias_k`` (unchanged without one)."""
    k, ts = _num(w.get("bias_k")), _num(w.get("bias_ts"))
    if k is None or ts is None or now - ts > STALE_S or not w.get("rows"):
        return {**w, "shift_k": 0.0}
    return {**w, "shift_k": k, "rows": [{**r, "t": float(r["t"]) + k} for r in w["rows"]]}


def alignment(w: Mapping[str, Any], now: float, hours: int = 6) -> dict[str, Any]:
    """Diagnostics: the shift and the first forecast hours, as given and aligned."""
    al = aligned(w, now)
    k = float(al["shift_k"])
    first = [r for r in w.get("rows") or [] if float(r["ts"]) + 3600.0 > now][:hours]
    return {"shift_k": round(k, 2),
            "sensor_c": w.get("sensor_c"),
            "forecast_now_c": None if w.get("forecast_now_c") is None else round(float(w["forecast_now_c"]), 1),
            "bias_ts": w.get("bias_ts"),
            "first_hours": [{"ts": r["ts"], "t": r["t"], "t_aligned": round(float(r["t"]) + k, 1),
                             "cloud": r.get("cloud")} for r in first]}


CACHE_KEY = "weather_hourly_v1"


def merge_day_rows(previous: Any, fresh: Any, *, start: float, end: float,
                   now: float) -> list[dict[str, Any]]:
    """Merge individually valid UTC hours in a bounded local-day horizon."""
    merged: dict[float, dict[str, Any]] = {}
    for rows, received in ((previous, None), (fresh, now)):
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, Mapping):
                continue
            ts, temp = _num(row.get("ts")), _num(row.get("t"))
            stamp = received if received is not None else _num(row.get("received_ts"))
            cloud = _num(row.get("cloud"))
            if (ts is None or temp is None or not -50.0 <= temp <= 60.0 or stamp is None
                    or not start - 86400.0 <= stamp <= now or not start < ts + REFRESH_S or ts >= end):
                continue
            merged[ts] = {"ts": ts, "t": temp,
                          "cloud": cloud if cloud is not None and 0.0 <= cloud <= 100.0 else None,
                          "received_ts": stamp}
            rh = _num(row.get("rh_pct"))
            if rh is not None and 0.0 <= rh <= 100.0:
                merged[ts]["rh_pct"] = rh
    return [row for _, row in sorted(merged.items())]


def cache_status(rows: list[dict[str, Any]], now: float, last: float | None,
                 *, outage: bool) -> dict[str, Any]:
    """Expose provenance without calling an old forecast a fresh reading."""
    future = [r for r in rows if float(r["ts"]) + REFRESH_S > now]
    if not future:
        return {"status": "unavailable"}
    fresh = [r for r in future if not outage and last is not None
             and r["received_ts"] == last and now - last <= STALE_S]
    status = "fresh" if len(fresh) == len(future) else "partial" if fresh else "cached"
    covered_until = now
    for start in sorted(float(r["ts"]) for r in future):
        if start > covered_until:
            break
        covered_until = max(covered_until, start + REFRESH_S)
    return {"status": status, "updated_ts": max(r["received_ts"] for r in future),
            "covered_until_ts": covered_until if covered_until > now else None}
