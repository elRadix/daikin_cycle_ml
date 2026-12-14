"""#641 PR 2: the heat pump's green share on every day and period.

Reads the recorder's hourly statistics of the meters the energy setup
found (#658): the heat pump meter, solar, grid import / export and the
battery's charge / discharge meters, and runs ``engine/solar_share.py``
over them. Two entry points:

- ``day_blocks``: the ``solar`` block of finalised days for ``daily_stats``
  (called by the savings refresh every 6 h; days without a block are
  backfilled from the recorder's long-term statistics, which Home
  Assistant keeps for good);
- ``async_refresh``: today so far plus week / month / season / year from
  the stored blocks, for the ``solar`` sensor (every hour).

Without a solar meter or a heat pump meter nothing is written and the
sensor says why (``reason``).
"""
from __future__ import annotations

import datetime as dt
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from . import control_ledger, energy_statistics
from .engine import period_reports as pr
from .engine import solar_share as ss
from .storage import reports as rp

CONF_SOLAR_SHARE = "solar_share"          # Configure -> Energy: proportional | hp_first
EVERY = timedelta(hours=1)
WARMUP_DAYS = 2                           # hours before the first day fill the battery store
RECENT_DAYS = 31
PERIODS = ("week", "month", "season", "year")


def mode_of(coordinator: Any) -> str:
    m = (getattr(coordinator, "options", None) or {}).get(CONF_SOLAR_SHARE)
    return m if m in ss.MODES else ss.MODES[0]


def meters(hass: HomeAssistant, coordinator: Any) -> dict[str, Any]:
    """The statistic ids per series (``solar_share.SERIES``)."""
    m = energy_statistics.meters(hass, coordinator)
    lines = ((getattr(coordinator, "energy_setup", None) or {}).get("lines") or {})
    grid, batt = lines.get("grid") or {}, lines.get("battery") or {}

    def ids(v: Any) -> list[str]:
        return [e for e in v or [] if isinstance(e, str)]
    return {"hp": [m["heat_pump"]] if isinstance(m["heat_pump"], str) else [], "solar": m["solar"],
            "import": ids(grid.get("imports")), "export": m["export"],
            "b_in": ids(batt.get("ins")), "b_out": ids(batt.get("outs"))}


def reason(m: Mapping[str, Sequence[str]]) -> str | None:
    return "no_solar" if not m["solar"] else "no_heat_pump_meter" if not m["hp"] else None


def _start(day: str, tz: dt.tzinfo) -> float:
    return dt.datetime.combine(dt.date.fromisoformat(day), dt.time(), tzinfo=tz).timestamp()


def _next(day: str) -> str:
    return (dt.date.fromisoformat(day) + dt.timedelta(days=1)).isoformat()


async def _series(hass: HomeAssistant, m: Mapping[str, Sequence[str]], start: float,
                  end: float) -> dict[str, dict[float, float]]:
    every = [i for ids in m.values() for i in ids]
    stats = await energy_statistics._hourly(hass, every, dt_util.utc_from_timestamp(start),  # pylint: disable=protected-access
                                            dt_util.utc_from_timestamp(end))
    return {k: energy_statistics._sum([stats.get(i) or {} for i in ids])  # pylint: disable=protected-access
            for k, ids in m.items()}


async def _prices(hass: HomeAssistant, coordinator: Any, days: Sequence[str],
                  tz: dt.tzinfo) -> tuple[dict[str, float | None], dict[str, float | None]]:
    imp = await control_ledger.day_prices(hass, control_ledger.price_source(coordinator), days, tz)
    line = (((getattr(coordinator, "energy_setup", None) or {}).get("lines") or {}).get("export_price") or {})
    src = ({"kind": "fixed", "number": float(line["number"])} if isinstance(line.get("number"), (int, float))
           else {"kind": "entity", "entity": line["entity"]} if isinstance(line.get("entity"), str) else None)
    exp = await control_ledger.day_prices(hass, src, days, tz)
    return imp, exp


async def blocks_for(hass: HomeAssistant, coordinator: Any, days: Sequence[str], tz: dt.tzinfo,
                     *, end: float | None = None) -> dict[str, dict[str, Any] | None]:
    """The ``solar`` block of each of ``days`` (sorted, consecutive or not);
    None for a day without the heat pump's hours. ``end`` cuts the last day
    (today so far)."""
    m = meters(hass, coordinator)
    if not days or reason(m):
        return {d: None for d in days}
    first = (dt.date.fromisoformat(days[0]) - dt.timedelta(days=WARMUP_DAYS)).isoformat()
    lo, hi = _start(first, tz), end if end is not None else _start(_next(days[-1]), tz)
    series = await _series(hass, m, lo, hi)
    hours = sorted({h for s in series.values() for h in s if lo <= h < hi})
    rows, _ = ss.allocate(hours, series, mode=mode_of(coordinator))
    imp, exp = await _prices(hass, coordinator, days, tz)
    has_import = bool(series.get("import"))
    out: dict[str, dict[str, Any] | None] = {}
    for d in days:
        a, b = _start(d, tz), _start(_next(d), tz)
        day = [r for r in rows if a <= r["ts"] < b]
        if not any(r["ts"] in series["hp"] for r in day):
            out[d] = None
            continue
        out[d] = ss.day_block(day, mode=mode_of(coordinator), has_import=has_import,
                              import_price=imp[d], export_price=exp[d])
    return out


async def day_blocks(hass: HomeAssistant, coordinator: Any, *, final: Sequence[str],
                     by_day: Mapping[str, Mapping[str, Mapping[str, Any]]], tz: dt.tzinfo) -> dict[str, Any]:
    """The finalised days whose ``solar`` block is missing or of another
    version or method; {} when nothing is to do."""
    mode = mode_of(coordinator)
    todo = [d for d in final if not isinstance(blk := ((by_day[d].get(pr.ALL) or {}).get("data") or {}).get("solar"), dict)
            or blk.get("v") != ss.SOLAR_VERSION or blk.get("mode", mode) != mode]
    if not todo:
        return {}
    res = await blocks_for(hass, coordinator, todo, tz)
    return {d: {**b, "mode": mode} for d, b in res.items() if b is not None}


def _has_boost(coordinator: Any) -> bool:
    """A Solar boost blueprint reports to the control tracker."""
    from .control import tracker_of  # pylint: disable=import-outside-toplevel
    tracker = tracker_of(coordinator)
    ctrls = (tracker.state.get("controllers") or {}) if tracker is not None else {}
    return any(c.get("role") == "solar_boost" for c in ctrls.values())


def _cap_kwh(coordinator: Any) -> float | None:
    """Electric kWh the house stores at 1 K (the solar plan's store / COP)."""
    plan = getattr(coordinator, "solar_plan", None) or {}
    vals = [v for v in (plan.get("store_kwh_k"), plan.get("cop"))
            if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0]
    return float(vals[0]) / float(vals[1]) if len(vals) == 2 else None


async def async_refresh(hass: HomeAssistant, coordinator: Any, *, now: float | None = None) -> dict[str, Any]:
    """Today so far and the periods for the ``solar`` sensor."""
    now = time.time() if now is None else now
    tz = dt_util.get_default_time_zone()
    today = dt.datetime.fromtimestamp(now, tz).date()
    m = meters(hass, coordinator)
    why = reason(m)
    ssm = pr.season_start_month(getattr(coordinator, "options", None))
    out: dict[str, Any] = {"state": None, "reason": why, "mode": mode_of(coordinator),
                           "meters": m, "ts": round(now)}
    if why is None:
        t = today.isoformat()
        y = (today - dt.timedelta(days=1)).isoformat()      # not stored before it is final (2 days)
        live = await blocks_for(hass, coordinator, [y, t], tz, end=now)
        blk = live[t]
        first = min(pr.period_bounds(p, pr.period_key(p, t, ssm), ssm)[0] for p in ("season", "year"))
        rows = await rp.fetch_days(coordinator.db._require(), first, t, pr.ALL)  # pylint: disable=protected-access
        stored = {r["day"]: b for r in rows if isinstance(b := (r.get("data") or {}).get("solar"), dict)}
        if (yesterday := live[y]) is not None:
            stored.setdefault(y, yesterday)
        if blk is not None:
            stored[t] = blk
        out["today"] = blk
        for p in PERIODS:
            a, b = pr.period_bounds(p, pr.period_key(p, t, ssm), ssm)
            out[p] = ss.aggregate({**v, "day": d} for d, v in stored.items() if a <= d <= b)
        out["days"] = [{"day": d, **{k: v.get(k) for k in ("green_kwh", "hp_kwh", "green_pct", "value")}}
                       for d, v in sorted(stored.items())[-RECENT_DAYS:]]
        out["state"] = (out["month"] or {}).get("green_pct")
        if not _has_boost(coordinator):        # #641 PR 5: advice without the blueprint
            yb = stored.get(y) or live[y]
            out["missed"] = ss.missed({**yb, "day": y} if yb else None, cap_kwh=_cap_kwh(coordinator))
        out["reason"] = None if stored else "no_days"
    coordinator.solar = out
    return out


async def async_setup_solar(hass: HomeAssistant, coordinator: Any) -> Callable[[], None]:
    from . import solar_planner  # pylint: disable=import-outside-toplevel

    async def _tick(_now: Any = None) -> None:
        await async_refresh(hass, coordinator)
        await solar_planner.async_refresh(hass, coordinator)        # #641 PR 3
        coordinator.async_update_listeners()
    await _tick()
    return async_track_time_interval(hass, _tick, EVERY, cancel_on_shutdown=True)


async def diagnostics(coordinator: Any) -> dict[str, Any] | None:
    res = getattr(coordinator, "solar", None)
    if not isinstance(res, dict):
        return None
    return {k: v for k, v in res.items() if k != "days"} | {"n_days": len(res.get("days") or [])}
