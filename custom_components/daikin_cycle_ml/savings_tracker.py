"""#639: savings against the frozen baseline, worked out every 6 hours from
the finalised days (``daily_stats``) with ``engine/savings.py``.

- The baseline is stored once in ``model_state['savings_baseline']`` and
  only replaced by a blueprint baseline (own history -> blueprint) or by
  the service ``reset_savings_baseline``.
- Each finalised day after the freeze gets a ``savings`` block in its
  ``all`` row; the periods it belongs to are aggregated again (the Reports
  card reads them through ``get_report``).
- ``coordinator.savings``: the ``savings`` sensor and the diagnostics.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import time
from collections import defaultdict
from collections.abc import Callable, Mapping
from datetime import timedelta
from typing import Any

import aiosqlite
from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from . import (backtest_runner, control_ledger, cooldown_learner, energy_statistics, heat_arrival_tracker, hybrid_cost_tracker,
               native_profiles, price_cost_tracker,
               solar_tracker)
from .dhw_usage import DB_ERRORS
from .engine import control_savings as cs
from .engine import day_expect as de
from .engine import period_reports as pr
from .engine import savings as sv
from .engine import solar_share as ss
from .storage import report_builder as rb
from .storage import reports as rp

_LOGGER = logging.getLogger(__name__)
BASELINE_KEY = "savings_baseline"
EVERY = timedelta(hours=6)
PRICE_CHECK = timedelta(minutes=2)
DAYS_BACK = 400            # days judged (a season and a half)
RECENT_DAYS = 62           # days listed on the sensor
PERIODS = ("week", "month", "season")


def _shift(day: str, days: int) -> str:
    return (dt.date.fromisoformat(day) + dt.timedelta(days=days)).isoformat()


def _controllers(coordinator: Any) -> dict[str, Any]:
    from .control import tracker_of  # noqa: PLC0415
    t = tracker_of(coordinator)
    return dict((t.state.get("controllers") or {}) if t is not None else {})


def meta(base: dict[str, Any] | None) -> dict[str, Any] | None:
    """The baseline without its models (sensor attribute)."""
    if not base:
        return None
    return {k: base.get(k) for k in ("source", "freeze_day", "first_day", "last_day", "days", "ready",
                                      "scheme", "heat_scale", "controlled_before")}


async def _periods(conn: Any, days: set[str], today: str, ssm: int) -> None:
    """Aggregate the ``all`` rows of the periods of ``days`` again (their
    savings blocks changed; a frozen period too)."""
    final_limit = _shift(today, -rb.FINALISE_AFTER_DAYS)
    out: list[rp.PeriodRow] = []
    for ptype, key in sorted({p for d in days for p in pr.periods_of_day(d, ssm)}):
        first, last = pr.period_bounds(ptype, key, ssm)
        rows = await rp.fetch_days(conn, first, last, pr.ALL)   # holds the changed day
        n_days = len(pr.day_range(first, min(last, today)))
        final = last <= final_limit and all(r["finalised"] for r in rows)
        data = pr.aggregate(rows, n_days_in_period=n_days)
        existing = await rp.fetch_periods(conn, ptype, [key], pr.ALL)
        if existing and existing[0]["finalised"]:
            old = existing[0]
            # Savings and solar are annotations, not authority to replace
            # archived measurements or rebuild a period from pruned days.
            if (old["first_day"], old["last_day"]) != (first, last):
                continue
            archived = old["data"]
            recorded = archived.get("n_days_recorded")
            if len(rows) != recorded or not final:
                continue
            data = {**archived, "savings": data["savings"], "solar": data["solar"]}
        out.append((ptype, key, pr.ALL, first, last, data, final))
    await rp.upsert_periods(conn, out, force=True)   # #1557: written together, after all reads
    await conn.commit()


def _green(by_day: Mapping[str, Mapping[str, Any]], fresh: Mapping[str, Any], days: list[str]) -> dict[str, Any] | None:
    """#641 PR 5: the green share of the judged days (the heat pump's own
    solar in the same days the savings count)."""
    blk = [{**b, "day": d} for d in days
           if isinstance(b := fresh.get(d) or ((by_day[d].get(pr.ALL) or {}).get("data") or {}).get("solar"), dict)]
    agg = ss.aggregate(blk, expected_days=len(days))
    return (None if agg is None or not ss.complete(agg)
            else {k: agg.get(k) for k in ("green_kwh", "hp_kwh", "green_pct", "value", "days")})


async def _provisional(conn: Any, days: list[str], by_day: Mapping[str, Mapping[str, Any]],
                       judge: Callable[[str], dict[str, Any] | None], ctrls: Mapping[str, Mapping[str, Any]], now: float,
                       tz: dt.tzinfo) -> dict[str, dict[str, float]]:
    """#1970: what each function saved on a finished day that is not final yet. For the
    chart only: a total adds a day once, so it waits for the final figures."""
    out: dict[str, dict[str, float]] = {}
    for day in days:
        rows = await conn.execute_fetchall("SELECT updated_ts FROM daily_stats WHERE day = ? AND mode = ?",
                                            (day, pr.ALL))
        ended = dt.datetime.combine(dt.date.fromisoformat(day) + timedelta(days=1), dt.time(), tzinfo=tz).timestamp()
        if not rows or float(rows[0][0]) < ended or (block := judge(day)) is None:   # built while the day still ran
            continue
        saved: dict[str, float] = {}
        for r in cs.day_rows(day, ctrls, block=block, heating=(by_day[day].get("heating") or {}).get("data"),
                             t_out=de.t_out_of(by_day[day][pr.ALL]["data"]), price=None, now=now, tz=tz):
            if r["kwh_delta"] is not None:
                saved[r["blueprint"]] = round(saved.get(r["blueprint"], 0.0) + float(r["kwh_delta"]), 2)
        if saved:
            out[day] = saved
    return out


async def async_refresh(hass: HomeAssistant, coordinator: Any, *, now: float | None = None,
                        reset: bool = False) -> dict[str, Any]:
    """Serialize the periodic refresh and the admin baseline reset for an entry."""
    lock = getattr(coordinator, "_savings_refresh_lock", None)
    if lock is None:
        lock = coordinator._savings_refresh_lock = asyncio.Lock()
    async with lock:
        return await _refresh_locked(hass, coordinator, now=now, reset=reset)


async def _refresh_locked(hass: HomeAssistant, coordinator: Any, *, now: float | None,
                          reset: bool) -> dict[str, Any]:
    now = time.time() if now is None else now
    tz = rp.report_zone(hass) or dt_util.get_default_time_zone()
    today = dt.datetime.fromtimestamp(now, tz).date().isoformat()
    first = _shift(today, -DAYS_BACK)
    db = coordinator.db
    conn = db._require()
    by_day: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for row in await rp.fetch_days(conn, first, _shift(today, -1)):
        by_day[row["day"]][row["mode"]] = row
    days = sorted(by_day)
    scheme = str(getattr(coordinator, "degree_day_scheme", None) or "nl18")
    final = [d for d in days if pr.ALL in by_day[d] and all(r["finalised"] for r in by_day[d].values())]
    values = [v for d in final if (v := sv.day_values(d, by_day[d], scheme)[0]) is not None]
    hourly = await rb.hourly_cop_by_day(conn, first, _shift(today, -1), tz)
    cap = await rb.capacity_k(conn)

    def models_at(day: str) -> sv.Models:
        window = [d for d in days if _shift(day, -sv.BASE_DAYS) <= d < day]
        return rb.trailing_models(by_day, window, day, hourly, cap)

    ctrls = _controllers(coordinator)
    stored = await db.async_get_model_state(BASELINE_KEY)
    if reset:
        base: dict[str, Any] | None = sv.reset(values, models_at(today), today=today, scheme=scheme, now=now)
    else:
        base = sv.choose(stored if isinstance(stored, dict) else None, values, models_at,
                         first_write_day=sv.first_write_day(ctrls, tz), scheme=scheme, now=now)
    if base is not None and base != stored:
        await db.async_set_model_state(BASELINE_KEY, base)

    revisions = await conn.execute_fetchall("SELECT value_json, updated_ts FROM model_state WHERE key GLOB ? "
                                            "ORDER BY updated_ts", (native_profiles.KEY + ".revision.*",))
    automatic = await hass.async_add_executor_job(
        native_profiles.automatic_spans, revisions, coordinator.entry.entry_id)   # #1822: the built-in functions too
    follow = getattr(getattr(coordinator, "dhw_tank", None), "follow", None)
    tank = getattr(follow, "state", {})
    if follow is not None and (chosen := follow.spans(now)):       # #1964: also when Smart hot water does not move the runs
        automatic["smart_hot_water"] = [*automatic.get("smart_hot_water", []), *chosen]
    spans = sv.spans_of(ctrls, now) + [s for times in automatic.values() for s in times]
    ctrls |= cs.built_in(automatic)                                              # #1883: each with its own saving
    heat = [s for c in ctrls.values() if c.get("role") in cs.HEAT_ROLES for s in cs.spans(c, now)]
    solar = await solar_tracker.day_blocks(hass, coordinator, final=final, by_day=by_day, tz=tz)   # #641
    blocks: dict[str, dict[str, Any]] = {}
    updates: list[tuple[str, str, dict[str, Any]]] = []

    def judged(day: str) -> dict[str, Any] | None:
        if base is None or day < str(base["freeze_day"]):
            return None
        v, why = sv.day_values(day, by_day[day], scheme)
        return (sv.judge(v, base, sv.control_share(day, spans, tz), sv.control_share(day, heat, tz),
                         (tank.get("days") or {}).get(day, 0.0)) if v is not None
                else {"v": sv.SAVINGS_VERSION, "freeze_day": base["freeze_day"], "reason": why})

    for day in final:
        want = judged(day)
        if want is not None:
            blocks[day] = want
        data = by_day[day][pr.ALL]["data"]
        if data.get("savings") != want or day in solar:
            new = {k: val for k, val in data.items() if k != "savings"}
            if want is not None:
                new["savings"] = want
            if day in solar:
                new["solar"] = solar[day]
            updates.append((day, pr.ALL, new))
    if updates:
        await rp.set_day_data(conn, updates)
        await _periods(conn, {d for d, _, _ in updates}, today, pr.season_start_month(coordinator.options))

    ssm = pr.season_start_month(getattr(coordinator, "options", None))
    last = final[-1] if final else _shift(today, -1)
    periods: dict[str, Any] = {}
    for ptype in PERIODS:
        key = pr.period_key(ptype, last, ssm)
        lo, hi = pr.period_bounds(ptype, key, ssm)
        periods[ptype] = {"key": key, **sv.aggregate([b for d, b in blocks.items() if lo <= d <= hi]),
                          "green": _green(by_day, solar, [d for d in blocks if lo <= d <= hi])}
    periods["since_freeze"] = {**sv.aggregate(list(blocks.values())), "green": _green(by_day, solar, list(blocks))}
    by_control = {t: sv.aggregate([b for b in blocks.values() if b.get("control") == t]) for t in sv.CONTROL_TAGS}
    ledger = await control_ledger.async_update(hass, coordinator, conn, final=final, by_day=by_day,
                                                blocks=blocks, controllers=ctrls, today=today, now=now,
                                                tz=tz, ssm=ssm)   # #652: savings per function
    await price_cost_tracker.async_update(hass, coordinator, final=final, by_day=by_day, tz=tz,   # #643 PR 2
                                          exclude=price_cost_tracker.shifted_days(coordinator, tz))
    await energy_statistics.async_update(hass, coordinator, final=final, by_day=by_day,
                                         blocks=blocks, tz=tz)   # #646 §9: statistics totals
    await hybrid_cost_tracker.async_update(hass, coordinator, final=final, by_day=by_day, tz=tz)   # #644 PR 2
    await backtest_runner.async_update(hass, coordinator, conn, final=final, by_day=by_day,
                                       tz=tz, now=now)                # #646 §4: backtest
    await cooldown_learner.async_update(hass, coordinator, conn, by_day=by_day, tz=tz, now=now)  # #655
    await heat_arrival_tracker.async_update(hass, coordinator, conn, now=now, tz=tz)
    for ptype, functions in ledger.pop("comparison").items():
        periods[ptype]["functions"] = functions
    month = periods["month"]
    res = {
        "state": month["saved_kwh"] if month["shown"] else None,
        "status": month["status"], "confidence": month["confidence"],
        "baseline": meta(base), "periods": periods, "by_control": by_control,
        "days": [{"day": d, **{k: b.get(k) for k in ("saved_kwh", "saved_pct", "cop", "cop_base", "control", "reason")}}
                 for d, b in sorted(blocks.items())[-RECENT_DAYS:]],
        "provisional": await _provisional(conn, [d for d in days if d not in final and d > last], by_day, judged,
                                          ctrls, now, tz),
        "controllers": ledger.pop("controllers"), "ledger": ledger,
        "ts": round(now),
    }
    coordinator.savings = res
    return res


def _price_ready(hass: HomeAssistant, coordinator: Any) -> bool:
    """A fixed tariff, or a price sensor with a number (zero and negative too)."""
    src = control_ledger.price_source(coordinator)
    if src is None or src["kind"] == "fixed":
        return src is not None
    state = hass.states.get(src["entity"])
    return state is not None and price_cost_tracker.state_price(state) is not None


async def async_setup_savings(hass: HomeAssistant, coordinator: Any) -> Callable[[], None] | None:
    db = getattr(coordinator, "db", None)
    if db is None or not isinstance(getattr(db, "_conn", None), aiosqlite.Connection):
        return None
    done = priced = busy = False   # last refresh succeeded / had a price; one is running
    ran = dt_util.now()            # start of the last refresh

    async def _tick(_now: Any = None) -> None:
        nonlocal done, priced, busy, ran
        if busy:
            return
        busy, ran = True, dt_util.now()
        ready, done = _price_ready(hass, coordinator), False
        try:
            await async_refresh(hass, coordinator)
            done, priced = True, ready
        except DB_ERRORS as err:
            _LOGGER.warning("savings and costs not worked out, next try in 2 minutes: %s", err)
        finally:
            busy = False

    async def _retry(_now: Any = None) -> None:
        # #1557: after a restart the price sensor can start later than DCM, or
        # the database was busy. Do not wait for the next refresh in 6 h.
        # #1970: nor for yesterday, once the reports of 03:00 are built.
        now = dt_util.now()
        if ran < now.replace(hour=3, minute=10, second=0, microsecond=0) <= now or not done or (not priced and _price_ready(hass, coordinator)):
            await _tick()

    await _tick()
    stops = [async_track_time_interval(hass, _tick, EVERY, cancel_on_shutdown=True),
             async_track_time_interval(hass, _retry, PRICE_CHECK, cancel_on_shutdown=True)]

    def _stop() -> None:
        for stop in stops:
            stop()

    return _stop


async def diagnostics(coordinator: Any) -> dict[str, Any] | None:
    res = getattr(coordinator, "savings", None)
    if not isinstance(res, dict):
        return None
    base = await coordinator.db.async_get_model_state(BASELINE_KEY)
    from .storage import control_savings_store as cstore  # noqa: PLC0415
    return {"summary": {k: v for k, v in res.items() if k != "days"}, "days": res.get("days"), "baseline": base,
            "ledger": await cstore.stats(coordinator.db._require()),   # #652
            "energy_totals": getattr(coordinator, "energy_totals", None)}   # #646 §9
