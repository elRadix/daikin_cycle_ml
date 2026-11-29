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
STALE_S = 3 * 3600.0        # older than this: not used (persistence instead)
MIN_SHARE = 0.75            # the forecast must cover 75 % of a window
CLOUD_SUN_LOSS = 0.75       # full overcast keeps a quarter of the clear-sky sun


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    f = float(v)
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


def parse(response: Any, entity_id: str) -> list[dict[str, float | None]]:
    """Rows ``{ts, t, cloud}`` sorted by time; bad rows are left out."""
    block = response.get(entity_id) if isinstance(response, Mapping) else None
    items = block.get("forecast") if isinstance(block, Mapping) else None
    rows: list[dict[str, float | None]] = []
    for it in items if isinstance(items, Sequence) and not isinstance(items, str) else ():
        if not isinstance(it, Mapping):
            continue
        ts, t = _ts(it.get("datetime")), _num(it.get("temperature"))
        if ts is None or t is None or not -50.0 <= t <= 60.0:
            continue
        cloud = _num(it.get("cloud_coverage"))
        rows.append({"ts": ts, "t": t, "cloud": max(0.0, min(100.0, cloud)) if cloud is not None else None})
    rows.sort(key=lambda r: float(r["ts"] or 0.0))
    return rows


def window(rows: Sequence[Mapping[str, Any]], start_ts: float, end_ts: float) -> dict[str, Any] | None:
    """The hours from ``start_ts`` to ``end_ts`` (each hour weighted by its
    overlap), or None when the forecast covers less than ``MIN_SHARE``."""
    span = end_ts - start_ts
    if span <= 0:
        return None
    hours: list[tuple[float, float, float | None]] = []
    for r in rows:
        a, b = max(start_ts, float(r["ts"])), min(end_ts, float(r["ts"]) + 3600.0)
        if b > a:
            hours.append((b - a, float(r["t"]), _num(r.get("cloud"))))
    covered = sum(s for s, _, _ in hours)
    if covered < MIN_SHARE * min(span, 86400.0):
        return None
    clouds = [(s, c) for s, _, c in hours if c is not None]
    cs = sum(s for s, _ in clouds)
    return {"hours": hours, "covered_s": covered,
            "t_mean": sum(s * t for s, t, _ in hours) / covered,
            "cloud_pct": sum(s * c for s, c in clouds) / cs if cs else None}


def sun_factor(cloud_pct: float | None) -> float | None:
    """Share of the clear-sky sun that gets through (None: unknown)."""
    return None if cloud_pct is None else 1.0 - CLOUD_SUN_LOSS * cloud_pct / 100.0
