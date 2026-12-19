"""#643 PR 2: the heat pump's electricity cost per hour, in Home Assistant.

Called from ``savings_tracker.async_refresh`` (every 6 h) for the
finalised days: the heat pump meter's hourly kWh (recorder statistics,
the same meter as #646 §9) times the hour's import price as you pay it
(``control_ledger.price_source`` + ``tariff``; a price entity as the
hour's time-weighted mean of its recorded states), worked out by
``engine/price_cost.py``. Days are kept in the model state
(``STATE_KEY``); the ``heat_cost_total`` sensor carries yesterday and the
week / month / year (attribute ``tariff``).

``exclude``: days on which a blueprint moved the heat pump to cheaper
hours (#643 PR 4) are left out of the usual shape, so it stays the shape
without shifting.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Collection, Mapping, Sequence
from typing import Any

from homeassistant.core import HomeAssistant

from . import control_ledger as cl
from . import energy_statistics as es
from .engine import day_plan as dp
from .engine import period_reports as pr
from .engine import price_cost as pc

STATE_KEY = "price_cost_v1"
KEEP_DAYS = 400
BACKFILL_DAYS = 60
RECENT_DAYS = 14
PERIODS = ("week", "month", "year")
H = 3600.0


def _start(day: str, tz: dt.tzinfo) -> float:
    return dt.datetime.combine(dt.date.fromisoformat(day), dt.time(), tzinfo=tz).timestamp()


def _local_hours(hp: Mapping[float, float], day: str, tz: dt.tzinfo) -> dict[int, float]:
    lo, hi = _start(day, tz), _start((dt.date.fromisoformat(day) + dt.timedelta(days=1)).isoformat(), tz)
    out: dict[int, float] = {}
    covered = 0
    for h, v in hp.items():
        if lo <= h < hi:
            lh = dt.datetime.fromtimestamp(h, tz).hour
            out[lh] = out.get(lh, 0.0) + v
            covered += 1
    return out if covered == round((hi - lo) / H) else {}


async def _hour_prices(hass: HomeAssistant, src: Mapping[str, Any], start: float,
                       hours: Sequence[float]) -> dict[float, float | None]:
    if src["kind"] == "fixed":
        return {h: float(src["number"]) for h in hours}
    pts = await cl._points(hass, str(src["entity"]), start)          # pylint: disable=protected-access
    return {h: cl.tariff(src, dp.step_mean(pts, h, h + H, complete=True)) if pts else None for h in hours}


def _shift(day: str, n: int) -> str:
    return (dt.date.fromisoformat(day) + dt.timedelta(days=n)).isoformat()


def shifted_days(coordinator: Any, tz: dt.tzinfo) -> set[str]:
    """#643 PR 4: the local days on which the Cheap hours pre-heat blueprint
    wrote (hold / step): left out of the usual hourly shape."""
    from .control import tracker_of  # pylint: disable=import-outside-toplevel
    t = tracker_of(coordinator)
    ctrls = (t.state.get("controllers") or {}) if t is not None else {}
    return {dt.datetime.fromtimestamp(float(a["ts"]), tz).date().isoformat()
            for c in ctrls.values() if c.get("role") == "price_shift"
            for a in c.get("actions") or [] if a.get("kind") in ("hold", "step") and a.get("ts")}


async def async_update(hass: HomeAssistant, coordinator: Any, *, final: Sequence[str],
                       by_day: Mapping[str, Mapping[str, Mapping[str, Any]]], tz: dt.tzinfo,
                       exclude: Collection[str] = ()) -> dict[str, Any]:
    src = cl.price_source(coordinator)
    meter = es.meters(hass, coordinator)["heat_pump"]
    if src is None or not isinstance(meter, str):
        out: dict[str, Any] = {"reason": "no_price" if src is None else "no_meter"}
        coordinator.price_cost = out
        return out
    stored = await coordinator.db.async_get_model_state(STATE_KEY)
    days: dict[str, Any] = dict(stored.get("days") or {}) if isinstance(stored, dict) else {}
    todo = [d for d in final[-BACKFILL_DAYS:]
            if d not in days or days[d].get("reason") in ("no_data", "partial")]
    if todo:
        first = _shift(todo[0], -pc.PROFILE_DAYS)
        start = dt.datetime.fromtimestamp(_start(first, tz), tz)
        end = dt.datetime.fromtimestamp(_start(_shift(todo[-1], 1), tz), tz)
        hp = (await es._hourly(hass, [meter], start, end)).get(meter) or {}   # pylint: disable=protected-access
        hours = sorted(h for h in hp if h >= _start(todo[0], tz))
        prices = await _hour_prices(hass, src, _start(todo[0], tz), hours)
        for d in todo:
            lo, hi = _start(d, tz), _start(_shift(d, 1), tz)
            before = [_shift(d, -k) for k in range(pc.PROFILE_DAYS, 0, -1)]
            usual = pc.profile(_local_hours(hp, b, tz) for b in before if b not in exclude)
            rows = {h: (dt.datetime.fromtimestamp(h, tz).hour, hp.get(h), prices.get(h)) for h in hours if lo <= h < hi}
            heat = (((by_day.get(d) or {}).get(pr.ALL) or {}).get("data") or {}).get("th_kwh")
            item = pc.day_item(d, rows, heat_kwh=heat, usual=usual, fixed=src["kind"] == "fixed",
                               expected_hours=round((hi - lo) / H))
            if item["priced_hours"] >= days.get(d, {}).get("priced_hours", 0):
                days[d] = item
        days = dict(sorted(days.items())[-KEEP_DAYS:])
        await coordinator.db.async_set_model_state(STATE_KEY, {"v": pc.COST_VERSION, "days": days})
    last = final[-1] if final else None
    ssm = pr.season_start_month(getattr(coordinator, "options", None))
    periods: dict[str, Any] = {}
    if last is not None:
        for ptype in PERIODS:
            key = pr.period_key(ptype, last, ssm)
            lo_d, hi_d = pr.period_bounds(ptype, key, ssm)
            periods[ptype] = {"key": key, **pc.aggregate(v for d, v in days.items() if lo_d <= d <= hi_d)}
    out = {"reason": None, "price": src, "yesterday": days.get(last) if last else None, "periods": periods,
           "days": [days[d] for d in sorted(days)[-RECENT_DAYS:]]}
    coordinator.price_cost = out
    return out


def diagnostics(coordinator: Any) -> dict[str, Any] | None:
    res = getattr(coordinator, "price_cost", None)
    if not isinstance(res, dict):
        return None
    return {k: v for k, v in res.items() if k != "days"} | {"n_days": len(res.get("days") or [])}
