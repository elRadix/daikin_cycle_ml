"""#495 PR 3: degree days and heat per degree day from the #508 day rows.

Everything comes from ``daily_stats``: the "all" rows hold the degree days
of every scheme, the "heating" rows the space-heating heat. Today is not in
the table yet (rows are built at night), so today's degree days are worked
out live from the coordinator's outdoor accumulator with :func:`today_dd`.
"""
from __future__ import annotations

import datetime as dt
import time
from collections.abc import Mapping
from typing import Any

from ..engine import day_expect as de
from ..engine import heat_loss as hl
from ..engine import period_reports as pr
from . import reports as store
from .cop_provenance import INDEPENDENT_HEAT
from .report_builder import capacity_k

WINDOWS = (("week", 7), ("month", 30))


def _dd(row: Mapping[str, Any] | None, scheme: str) -> float | None:
    v = ((row or {}).get("degree_days") or {}).get(scheme)
    return float(v) if isinstance(v, (int, float)) else None


def _per_dd(days: list[tuple[float | None, float | None]]) -> dict[str, Any]:
    """Heat and degree days summed over days that have both."""
    pairs = [(h, d) for h, d in days if h is not None and d is not None]
    heat = sum(h for h, _ in pairs)
    dd = sum(d for _, d in pairs)
    return {"kwh": round(heat, 1), "dd": round(dd, 1), "days": len(pairs),
            "kwh_per_dd": round(heat / dd, 2) if dd >= 1.0 else None}


async def summary(conn: Any, scheme: str, today: str, season_start_month: int = 10) -> dict[str, Any]:
    """Yesterday, the last 7 / 30 complete days and the season so far."""
    first = pr.period_bounds("season", pr.period_key("season", today, season_start_month),
                             season_start_month)[0]
    t = dt.date.fromisoformat(today)
    first = min(first, (t - dt.timedelta(days=30)).isoformat())
    yday = (t - dt.timedelta(days=1)).isoformat()
    rows = await store.fetch_days(conn, first, yday)
    all_rows = {r["day"]: r["data"] for r in rows if r["mode"] == pr.ALL}
    heat = {r["day"]: r["data"].get("th_kwh") for r in rows if r["mode"] == "heating"}
    season_first = pr.period_bounds("season", pr.period_key("season", today, season_start_month),
                                    season_start_month)[0]

    def window(since: str) -> dict[str, Any]:
        return _per_dd([(heat.get(d), _dd(all_rows.get(d), scheme))
                        for d in sorted(all_rows) if d >= since])

    out: dict[str, Any] = {
        "scheme": scheme,
        "yesterday": _dd(all_rows.get(yday), scheme),
        "season_since": season_first,
        "season": window(season_first),
        # outdoor means of the two days before today (Belgian schemes use them)
        "prev_means": {d: (all_rows.get(d) or {}).get("outdoor_mean")
                       for d in ((t - dt.timedelta(days=i)).isoformat() for i in (1, 2))},
    }
    for name, n in WINDOWS:
        out[name] = window((t - dt.timedelta(days=n)).isoformat())
    out["last_season"] = await _last_season(conn, scheme, season_first, yday)
    return out


def _year_back(day: str) -> str:
    d = dt.date.fromisoformat(day)
    try:
        return d.replace(year=d.year - 1).isoformat()
    except ValueError:  # 29 February
        return d.replace(year=d.year - 1, day=28).isoformat()


async def _last_season(conn: Any, scheme: str, season_first: str, yday: str) -> dict[str, Any]:
    """The same stretch of the season one year earlier (season start to the
    same day): degree days and heat per degree day to compare with."""
    first, last = _year_back(season_first), _year_back(yday)
    if last < first:
        return {"since": first, "until": last, **_per_dd([])}
    rows = await store.fetch_days(conn, first, last)
    all_rows = {r["day"]: r["data"] for r in rows if r["mode"] == pr.ALL}
    heat = {r["day"]: r["data"].get("th_kwh") for r in rows if r["mode"] == "heating"}
    out = _per_dd([(heat.get(d), _dd(all_rows.get(d), scheme)) for d in sorted(all_rows)])
    # degree days alone, also on days without heat (a colder or milder season)
    out["dd_all"] = round(sum(v for v in (_dd(all_rows.get(d), scheme) for d in all_rows) if v is not None), 1)
    return {"since": first, "until": last, **out}


def today_dd(today: str, mean: float | None, tmin: float | None, tmax: float | None,
             prev_means: Mapping[str, Any] | None) -> dict[str, float] | None:
    """Every scheme for today, from today's outdoor values so far."""
    temps: dict[str, dict[str, Any]] = {today: {"mean": mean, "min": tmin, "max": tmax}}
    for day, m in (prev_means or {}).items():
        temps[day] = {"mean": m}
    return pr.degree_days(today, temps)


HEAT_LOSS_DAYS = 120


async def heat_loss(conn: Any, today: str, days: int = HEAT_LOSS_DAYS,
                    comfort_max_c: float | None = None) -> dict[str, Any]:
    """#495 PR 4: the UA fit over the "all" day rows of the last ``days`` days.
    ``comfort_max_c`` (#582): days above it are reported as ``overheating``."""
    t = dt.date.fromisoformat(today)
    first = (t - dt.timedelta(days=days)).isoformat()
    last = (t - dt.timedelta(days=1)).isoformat()
    rows = await store.fetch_days(conn, first, last, mode=pr.ALL)
    modes: dict[str, dict[str, Any]] = {}
    for mode in ("dhw", "heating"):
        for r in await store.fetch_days(conn, first, last, mode=mode):
            modes.setdefault(r["day"], {})[mode] = r
    res = hl.fit([((t - dt.date.fromisoformat(r["day"])).days, de.fit_row(r["day"], r["data"], modes.get(r["day"], {})))
                  for r in rows], await capacity_k(conn))
    # the steady-night median as a cross-check, independent of the fit (#1566)
    res.update(hl.night_ua(r["data"] for r in rows))
    res["overheating"] = hl.overheating(({"day": r["day"], **r["data"]} for r in rows), comfort_max_c, today)
    return res


async def pmin(conn: Any, today: str, rps_min: float | None, days: int = HEAT_LOSS_DAYS,
               *, tz: dt.tzinfo | None = None) -> dict[str, Any] | None:
    """#495 / #368: heat at minimum compressor speed, from the COP samples of
    space heating (no boiler, no backup heater). ``rps_min``: the learned or
    datasheet minimum speed; without it the slowest tenth of the samples."""
    since = store.day_start_ts((dt.date.fromisoformat(today) - dt.timedelta(days=days)).isoformat(), tz)
    cur = await conn.execute(
        "SELECT outdoor, thermal_kw, rps FROM cop_samples WHERE ts >= ? AND ts <= ? AND mode = 'heating' "
        "AND COALESCE(boiler_active, 0) = 0 AND COALESCE(buh_active, 0) = 0 "
        f"AND {INDEPENDENT_HEAT} AND rps > 0 AND outdoor IS NOT NULL", (since, time.time()))  # #1222
    rows = [(float(o), float(k), float(r)) for o, k, r in await cur.fetchall()]
    if not rows:
        return None
    floor = rps_min if rps_min and rps_min > 0 else sorted(r for _, _, r in rows)[len(rows) // 10]
    res = hl.pmin_fit((o, k) for o, k, r in rows if r <= floor * hl.PMIN_RPS_MARGIN)
    if res is not None:
        res["rps_floor"] = round(floor, 1)
        res["source"] = "learned_rps" if rps_min else "slowest_samples"
    return res
