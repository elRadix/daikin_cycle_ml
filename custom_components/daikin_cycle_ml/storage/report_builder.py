"""Build the period reports (#508): days from their sources, then the weeks,
months, years and heating seasons those days belong to.

Days are frozen (``finalised``) two days after they end, once late cycle
closes and rollups have landed; a period is frozen once all its days are.
A frozen row is never rewritten except by a rebuild that clears it.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import time
from collections import defaultdict
from collections.abc import Mapping
from typing import Any

import aiosqlite

from ..engine import day_expect as de
from ..engine import day_forecast as df
from ..engine import heat_loss as hl
from ..engine import period_reports as pr
from ..engine import steady_heat
from . import building_history as bh
from . import report_repairs as repairs
from . import reports as store

REPORTS_STATE_KEY = "reports_state"
RUNTIME_WEATHER_REPAIR_KEY = "leading_runtime_weather_v1"
RUNTIME_EVENTS_REPAIR_KEY = "missing_runtime_event_days_v1"
SEASON_MODE_KEYS_VERSION = 1
FINALISE_AFTER_DAYS = 2
OUTLIER_HISTORY_DAYS = 120


def _shift(day: str, days: int) -> str:
    return (dt.date.fromisoformat(day) + dt.timedelta(days=days)).isoformat()


async def _period_rows(conn: Any, ptype: str, key: str, today: str, final_limit: str,
                       season_start_month: int) -> list[store.PeriodRow]:
    """One period's rows per mode, read and worked out without writing."""
    p_first, p_last = pr.period_bounds(ptype, key, season_start_month)
    n_days = len(pr.day_range(p_first, min(p_last, today)))
    by_mode: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in await store.fetch_days(conn, p_first, min(p_last, today)):
        by_mode[row["mode"]].append(row)
    final = p_last <= final_limit and all(r["finalised"] for r in by_mode.get(pr.ALL, []))
    return [(ptype, key, mode, p_first, p_last, pr.aggregate(mrows, n_days_in_period=n_days), final)
            for mode, mrows in by_mode.items()]


def season_refresh_needed(state: Mapping[str, Any], month: int) -> bool:
    """A changed season calendar or a cache from before mode reconciliation."""
    return state.get("season_start_month") != month or state.get("season_modes_v") != SEASON_MODE_KEYS_VERSION


async def _refresh_seasons(db: Any, today: str, final_limit: str, season_start_month: int) -> set[tuple[str, str]]:
    """Replace even frozen seasons, using saved days (not pruned raw data)."""
    conn = db._require()
    day_keys = await store.report_days_through(conn, today)
    keys = sorted({pr.period_key("season", day, season_start_month) for day in day_keys})
    if not keys:
        # Without saved days there is no evidence for replacing existing reports.
        return set()
    rows = [row for key in keys for row in await _period_rows(conn, "season", key, today, final_limit, season_start_month)]
    # A commit on the shared connection invalidates every nested savepoint
    # (#2018). Keep preparation outside the short, private write transaction.
    path = getattr(db, "path", None)
    if path and path != ":memory:":
        async with aiosqlite.connect(path) as writer:
            await _replace_seasons(writer, rows)
    else:
        await _replace_seasons(conn, rows)
    return {("season", key) for key in keys}


async def _replace_seasons(conn: Any, rows: list[store.PeriodRow]) -> None:
    await conn.execute("SAVEPOINT season_mode_refresh")
    try:
        await store.upsert_periods(conn, rows, force=True)
        await store.prune_seasons(conn, [(row[1], row[2]) for row in rows])
    except BaseException:
        await conn.execute("ROLLBACK TO season_mode_refresh")
        raise
    finally:
        await conn.execute("RELEASE season_mode_refresh")



async def _recover_runtime_weather(conn: Any, first: str, sample_interval_s: float, tz: dt.tzinfo | None = None) -> set[str]:
    """Fill missing pre-cursor day reports without rewriting curated periods."""
    candidates = await store.runtime_weather_days(conn, _shift(first, -1))
    if not candidates:
        return set()
    existing = set(await store.report_days_through(conn, candidates[-1]))
    missing = [d for d in candidates if d not in existing]
    if not missing:
        return set()
    sources = await store.fetch_sources(conn, _shift(missing[0], -2), missing[-1], sample_interval_s=sample_interval_s, tz=tz)
    temps = {d: s.get("temps") or {} for d, s in sources.items()}
    rebuilt = []
    for day in missing:
        src = sources.get(day) or {}
        if src.get("modes") or (temps.get(day) or {}).get("source") != "all_day":
            continue  # This is a weather-only repair, not a reconstruction of other evidence.
        day_len = store.day_length_s(day, tz)
        row = pr.build_all_row(day, {}, src, temps, day_len)
        rebuilt.append((day, row, pr.check_all_row(row, {}, civil_day_len_s=day_len if tz is not None else None)))
    if not rebuilt:
        return set()
    added: set[str] = set()
    await conn.execute("SAVEPOINT leading_runtime_weather")
    try:
        for day, row, checks in rebuilt:
            # Even a day saved by another writer since discovery is not overwritten.
            async with conn.execute(
                "INSERT INTO daily_stats (day, mode, data_json, checks, finalised, updated_ts) VALUES (?,?,?,?,1,?) "
                "ON CONFLICT(day, mode) DO NOTHING",
                (day, pr.ALL, json.dumps(row, separators=(",", ":")), ",".join(checks), time.time()),
            ) as cur:
                if cur.rowcount != 1:
                    continue
            # Deliberately do not rebuild an archived week/month/year/season
            # from an incomplete set of retained dates.
            data = pr.aggregate([{"data": row, "checks": checks}], n_days_in_period=1)
            await store.upsert_period(conn, "day", day, pr.ALL, day, day, data, True)
            added.add(day)
    except BaseException:
        await conn.execute("ROLLBACK TO leading_runtime_weather")
        raise
    finally:
        await conn.execute("RELEASE leading_runtime_weather")
    return added


async def _recover_runtime_events(conn: Any, first: str, today: str, final_limit: str, season_start_month: int,
                                  sample_interval_s: float, tz: dt.tzinfo | None) -> set[str]:
    """Repair event-only days skipped by an older cursor, without overwriting archive totals."""
    candidates = await store.runtime_event_days(conn, _shift(first, -1))
    if not candidates:
        return set()
    existing = set(await store.report_days_through(conn, candidates[-1]))
    # A saved day index can outlive its day detail; it already contributed to periods.
    existing.update(row["period_key"] for row in await store.fetch_periods(conn, "day", mode=pr.ALL))
    missing = [d for d in candidates if d not in existing]
    if not missing:
        return set()
    sources = await store.fetch_sources(conn, _shift(missing[0], -2), missing[-1],
                                        sample_interval_s=sample_interval_s, tz=tz)
    temps = {d: s.get("temps") or {} for d, s in sources.items()}
    added: set[str] = set()
    deltas: dict[tuple[str, str], dict[str, int | float]] = defaultdict(dict)
    await conn.execute("SAVEPOINT missing_runtime_events")
    try:
        for day in missing:
            src = sources.get(day) or {}
            if src.get("modes"):
                continue  # Do not freeze an event-only row over richer source evidence.
            totals = pr.runtime_event_totals(src.get("runtime_acc") or {})
            if not any(totals.values()):
                continue
            day_len = store.day_length_s(day, tz)
            row = pr.build_all_row(day, {}, src, temps, day_len)
            checks = pr.check_all_row(row, {}, civil_day_len_s=day_len if tz is not None else None)
            async with conn.execute(
                "INSERT INTO daily_stats (day, mode, data_json, checks, finalised, updated_ts) VALUES (?,?,?,?,1,?) "
                "ON CONFLICT(day, mode) DO NOTHING",
                (day, pr.ALL, json.dumps(row, separators=(",", ":")), ",".join(checks), time.time()),
            ) as cur:
                if cur.rowcount != 1:
                    continue
            data = pr.aggregate([{"data": row, "checks": checks}], n_days_in_period=1)
            await store.upsert_period(conn, "day", day, pr.ALL, day, day, data, True)
            added.add(day)
            for period in pr.periods_of_day(day, season_start_month):
                if period[0] != "day":
                    delta = deltas[period]
                    for metric, value in totals.items():
                        delta[metric] = delta.get(metric, 0) + value
        for (ptype, key), delta in deltas.items():
            existing_rows = await store.fetch_periods(conn, ptype, [key], mode=pr.ALL)
            if not existing_rows:
                await store.upsert_periods(conn, await _period_rows(conn, ptype, key, today, final_limit, season_start_month))
                continue
            (original,) = existing_rows
            data = dict(original["data"])
            for metric, value in delta.items():
                total = (data.get(metric) or 0) + value
                data[metric] = int(total) if metric == "defrost_count" else round(total, 1)
            await store.upsert_period(conn, ptype, key, pr.ALL, original["first_day"], original["last_day"],
                                      data, original["finalised"], force=True)
    except BaseException:
        await conn.execute("ROLLBACK TO missing_runtime_events")
        raise
    finally:
        await conn.execute("RELEASE missing_runtime_events")
    return added


async def build_reports(db: Any, *, today: str, full: bool = False, season_start_month: int = 10,
                        sample_interval_s: float = 300.0, tz: dt.tzinfo | None = None) -> dict[str, Any]:
    """Build or refresh the reports; returns what was built."""
    await db.async_ensure_cop_samples_table()  # self-healing columns (buh_active)
    await db.async_create_cop_hourly_v14()
    conn = db._require()
    state = await db.async_get_model_state(REPORTS_STATE_KEY) or {}
    state = state if isinstance(state, dict) else {}
    full = full or state.get("rebuild_pending") is True
    final_limit = _shift(today, -FINALISE_AFTER_DAYS)
    refresh_seasons = not full and season_refresh_needed(state, season_start_month)
    oldest = await store.first_source_day(conn, tz)
    repair_needed = not state.get(repairs.COOLING_FORECAST_REPAIR_KEY)
    recover_weather = not state.get(RUNTIME_WEATHER_REPAIR_KEY)
    recover_events = not state.get(RUNTIME_EVENTS_REPAIR_KEY)
    if oldest is None:
        seasons = await _refresh_seasons(db, today, final_limit, season_start_month) if refresh_seasons else set()
        if repair_needed:
            await repairs.repair_cooling_forecast_scores(conn, today)
        if refresh_seasons or repair_needed or recover_weather or recover_events:
            await conn.commit()
            if refresh_seasons:
                state = {**state, "season_start_month": season_start_month, "season_modes_v": SEASON_MODE_KEYS_VERSION}
            await db.async_set_model_state(REPORTS_STATE_KEY, {
                **state, repairs.COOLING_FORECAST_REPAIR_KEY: True, RUNTIME_WEATHER_REPAIR_KEY: True,
                RUNTIME_EVENTS_REPAIR_KEY: True,
                **({"last_success_ts": time.time()} if seasons else {}),
            })
        return {"days": 0, "periods": len(seasons)}
    if full:
        # A requested rebuild can be interrupted after its day batch commits.
        # Retain the explicit rebuild intent until the periods and cursor are
        # also committed, so a later normal refresh completes it after restart.
        if not state.get("rebuild_pending"):
            state = {**state, "rebuild_pending": True}
            await db.async_set_model_state(REPORTS_STATE_KEY, state)
        await store.clear(conn)
    if full or not state.get("last_final_day"):
        first = oldest
    else:
        first = max(oldest, _shift(str(state["last_final_day"]), 1))
    first = min(first, _shift(today, -FINALISE_AFTER_DAYS))
    first = max(first, oldest)
    recovered = (await _recover_runtime_events(conn, first, today, final_limit, season_start_month,
                                               sample_interval_s, tz)
                 if recover_events and not full and state.get("last_final_day") else set())
    if recover_weather and not full and state.get("last_final_day"):
        recovered.update(await _recover_runtime_weather(conn, first, sample_interval_s, tz))
    days = pr.day_range(first, today)
    done = set() if full else await store.finalised_days(conn, first, today)
    sources = await store.fetch_sources(conn, _shift(first, -2), today, sample_interval_s=sample_interval_s, tz=tz)
    temps = {d: s.get("temps") or {} for d, s in sources.items()}

    history: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for row in await store.fetch_days(conn, _shift(first, -OUTLIER_HISTORY_DAYS), _shift(first, -1)):
        data = row["data"]
        if row["mode"] in pr.MODES and not set(row["checks"]) & pr.ENERGY_CHECKS:
            if data.get("cop") is not None and data.get("outdoor_run_mean") is not None:
                history[row["mode"]].append((float(data["cop"]), float(data["outdoor_run_mean"])))

    # #583: values rebuilt from history survive a day built again
    stored = {} if full else {r["day"]: r["data"] for r in await store.fetch_days(conn, first, today, pr.ALL)}
    rows: list[tuple[str, str, dict[str, Any], list[str], bool]] = []
    built: list[str] = []
    for day in days:
        if day in done:
            continue
        src = sources.get(day) or {}
        day_len = store.day_length_s(day, tz)
        modes: dict[str, dict[str, Any]] = {}
        for mode in pr.MODES:
            msrc = (src.get("modes") or {}).get(mode) or {}
            row = pr.build_mode_row(msrc, sample_interval_s=sample_interval_s)
            if not (row["runtime_s"] or row["el_kwh"] or row["samples"] or row.get("boiler_heat_unattributed")
                    or row.get("unpaired_duration_s")):
                continue
            checks = pr.check_mode_row(row, day_len)
            if not checks and pr.check_outlier(row["cop"], row["outdoor_run_mean"], history[mode][-OUTLIER_HISTORY_DAYS:]):
                checks.append("outlier")
            if not set(checks) & pr.ENERGY_CHECKS and row["cop"] is not None and row["outdoor_run_mean"] is not None:
                history[mode].append((row["cop"], row["outdoor_run_mean"]))
            row["checks"] = checks
            modes[mode] = row
        all_row = pr.build_all_row(day, modes, src, temps, day_len)
        bh.keep_rebuilt(all_row, stored.get(day))
        all_checks = pr.check_all_row(all_row, modes, civil_day_len_s=day_len if tz is not None else None)
        if (not modes and all_row["outdoor_mean"] is None
                and not (all_row["defrost_count"] or all_row["defrost_min"] or all_row["buh_min"])):
            continue
        final = day <= final_limit
        for mode, row in modes.items():
            checks = row.pop("checks")
            rows.append((day, mode, row, checks, final))
        rows.append((day, pr.ALL, all_row, all_checks, final))
        built.append(day)
    if rows:
        await store.upsert_days(conn, rows)

    # Day rows commit before period rows. If a batch write was refused after
    # the daily commit, the successful cursor is still old. Such finalized
    # days must participate in period publication on retry, even though their
    # measured values must not be rewritten. Ordinary cursor overlaps do not.
    missed = {d for d in done if d > str(state.get("last_final_day") or "")}
    periods = {p for day in set(built) | missed for p in pr.periods_of_day(day, season_start_month)}
    # #570: days stored with an older COP check are rechecked once (their
    # periods and expectations follow, frozen ones included)
    rechecked = [] if full else await recheck_stored_days(conn, state)
    periods.update(p for day in rechecked for p in pr.periods_of_day(day, season_start_month))
    clock_days = await repairs.sync_clock_days(conn, tz) if not full and not state.get(repairs.CLOCK_DAYS_KEY) else []
    periods.update(p for day in clock_days for p in pr.periods_of_day(day, season_start_month))
    # #547: expected against actual for the days just built; once for the
    # whole history when the expect block is new or changed
    expect_backfill = state.get("expect_v") != de.EXPECT_VERSION or bool(rechecked)
    expect_from = oldest if full or expect_backfill else first
    for day in await apply_expect(conn, expect_from, today, tz):
        periods.update(pr.periods_of_day(day, season_start_month))
    if not state.get("day_periods"):
        # day reports (#542) for the days built before the "day" period type
        for row in await store.fetch_days(conn, oldest, today, pr.ALL):
            periods.add(("day", row["day"]))
    if refresh_seasons:
        periods = {p for p in periods if p[0] != "season"}
    period_rows: list[store.PeriodRow] = []
    for ptype, key in sorted(periods):
        period_rows += await _period_rows(conn, ptype, key, today, final_limit, season_start_month)
    await store.upsert_periods(conn, period_rows, force=expect_backfill or bool(clock_days))
    await conn.commit()
    if refresh_seasons:
        periods.update(await _refresh_seasons(db, today, final_limit, season_start_month))
    if repair_needed and not full:
        await repairs.repair_cooling_forecast_scores(conn, oldest)
    await conn.commit()

    # Every day up to final_limit has been looked at (a day without any
    # source has nothing to store); the next build starts after it.
    out = {"days": len(built) + len(recovered), "periods": len(periods | {("day", d) for d in recovered}),
           "first_day": first, "last_day": today,
           "last_final_day": final_limit, "day_periods": True, "expect_v": de.EXPECT_VERSION,
           "checks_v": pr.CHECKS_VERSION, "season_start_month": season_start_month,
           "season_modes_v": SEASON_MODE_KEYS_VERSION, repairs.COOLING_FORECAST_REPAIR_KEY: True,
           RUNTIME_WEATHER_REPAIR_KEY: True, RUNTIME_EVENTS_REPAIR_KEY: True, repairs.CLOCK_DAYS_KEY: True}
    last_success = (time.time() if periods or recovered else state.get("last_success_ts"))
    await db.async_set_model_state(REPORTS_STATE_KEY, {**out, "last_success_ts": last_success})
    return out


HourRows = dict[str, list[tuple[float | None, float | None, float | None]]]


async def hourly_cop_by_day(conn: Any, first: str, last: str, tz: dt.tzinfo | None = None) -> HourRows:
    """#547: heating hours of cop_hourly (outdoor, COP, samples) per local day."""
    start, end = store.hour_start_bounds(first, last, tz)
    out: HourRows = defaultdict(list)
    async with conn.execute(
        "SELECT ts_hour, outdoor_mean, cop_mean, n_samples FROM cop_hourly "
        "WHERE mode = 'heating' AND ts_hour >= ? AND ts_hour < ? "
        "AND cop_mean IS NOT NULL AND outdoor_mean IS NOT NULL",
        (start, end),
    ) as cur:
        for ts_hour, t, cop, n in await cur.fetchall():
            out[store.local_day(int(ts_hour) * 3600, tz)].append((t, cop, n))
    return out


def trailing_models(by_day: dict[str, dict[str, dict[str, Any]]], window: list[str],
                    day: str, hourly: HourRows | None = None,
                    cap_kwh_k: float | None = None) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """#547: the heat-loss fit, the COP model and the hot-water model of
    ``day`` from the day rows of ``window`` (the days before it). ``hourly``:
    cop_hourly rows per day; the COP bands the meter does not cover come from
    them, scaled to the meter (:func:`day_expect.combine_cop`)."""
    d0 = dt.date.fromisoformat(day)
    fit = hl.fit([((d0 - dt.date.fromisoformat(w)).days, de.fit_row(w, by_day[w][pr.ALL]["data"], by_day[w]))
                  for w in window if pr.ALL in by_day[w]], cap_kwh_k)
    cop_m = de.cop_model(de.with_outdoor(by_day[w]["heating"], by_day[w].get(pr.ALL))
                         for w in window if "heating" in by_day[w])
    if hourly:
        start = _shift(day, -de.WINDOW_D)
        cop_m = de.combine_cop(cop_m, de.hourly_bands(
            h for d, rows in hourly.items() if start <= d < day for h in rows))
    dhw_since = _shift(day, -7 * de.DHW_WEEKS)
    dhw_m = de.dhw_model({w: float(by_day[w]["dhw"]["data"].get("el_kwh") or 0.0) for w in window
                          if w >= dhw_since and "dhw" in by_day[w] and de.valid_row(by_day[w]["dhw"])})
    return fit, cop_m, dhw_m


ERROR_WINDOW_D = 14
FORECAST_LOG_PREFIX = "forecast_log."


async def _forecast_logs(conn: Any, first: str, last: str) -> dict[str, dict[str, Any]]:
    """#547 A PR 4: the day-ahead weather forecasts logged for ``first``..``last``."""
    out: dict[str, dict[str, Any]] = {}
    async with conn.execute(
        "SELECT key, value_json FROM model_state WHERE key >= ? AND key <= ?",
        (FORECAST_LOG_PREFIX + first, FORECAST_LOG_PREFIX + last),
    ) as cur:
        for key, raw in await cur.fetchall():
            try:
                val = json.loads(raw)
            except (TypeError, ValueError):
                continue
            if isinstance(val, dict):
                out[key[len(FORECAST_LOG_PREFIX):]] = val
    return out


CAPACITY_KEY = "building_capacity_kwh_k"  # #570: written by the coordinator from the home profile


async def capacity_k(conn: Any) -> float | None:
    """#570: the house's stored heat per K of room temperature, if known."""
    async with conn.execute("SELECT value_json FROM model_state WHERE key = ?", (CAPACITY_KEY,)) as cur:
        row = await cur.fetchone()
    try:
        val = json.loads(row[0]) if row else None
    except (TypeError, ValueError):
        return None
    return float(val) if isinstance(val, (int, float)) and not isinstance(val, bool) and val > 0 else None


async def expect_models(conn: Any, today: str, tz: dt.tzinfo | None = None) -> dict[str, Any]:
    """#547 A PR 2: what today's forecast uses: the models from the days
    before today, yesterday's row and the forecast quality of the last 14 days."""
    first = _shift(today, -de.WINDOW_D)
    by_day: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for row in await store.fetch_days(conn, first, _shift(today, -1)):
        by_day[row["day"]][row["mode"]] = row
    hourly = await hourly_cop_by_day(conn, first, _shift(today, -1), tz)
    fit, cop_m, dhw_m = trailing_models(by_day, sorted(by_day), today, hourly, await capacity_k(conn))
    since = _shift(today, -ERROR_WINDOW_D)
    recent = [e for d in sorted(by_day) if d >= since
              if isinstance(e := ((by_day[d].get(pr.ALL) or {}).get("data") or {}).get("expect"), dict)]
    score = steady_heat.prospective_score({d: modes for d, modes in by_day.items() if d >= since},
                                          await _forecast_logs(conn, since, _shift(today, -1)), tz or dt.UTC)
    yday = ((by_day.get(_shift(today, -1)) or {}).get(pr.ALL) or {}).get("data") or {}
    suns = [float(v) for d in sorted(by_day) if d >= since
            if isinstance(v := (((by_day[d].get(pr.ALL) or {}).get("data") or {}).get("sun_h")), (int, float))]
    # #570: the unit hardly stopped on the last days (forecast floor)
    duty = [float(v) for d in sorted(by_day)[-7:]
            if isinstance(v := (((by_day[d].get(pr.ALL) or {}).get("data") or {}).get("duty_pct")), (int, float))]
    return {"fit": fit, "cop": cop_m, "dhw": dhw_m, "recent": de.aggregate(recent), "forecast_validation": score,
            "continuous": len(duty) >= 3 and sum(duty) / len(duty) >= df.CONTINUOUS_DUTY_PCT,
            # the sunniest of the last 14 days stands in for a clear day (#547 PR 4)
            "sun_clear_h": max(suns) if suns else None,
            "yesterday": {"expect": yday.get("expect"), "sun_h": yday.get("sun_h"),
                          "t_out": de.t_out_of(yday), "indoor_mean": yday.get("indoor_mean")}}


async def recheck_stored_days(conn: Any, state: dict[str, Any]) -> list[str]:
    """#570: redo the COP check of every stored day once per CHECKS_VERSION.
    Returns the days whose rows changed."""
    if state.get("checks_v") == pr.CHECKS_VERSION:
        return []
    by_day: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for row in await store.fetch_days(conn, "0000-00-00", "9999-99-99"):
        by_day[row["day"]][row["mode"]] = row
    updates: list[tuple[str, str, dict[str, Any], list[str]]] = []
    changed: list[str] = []
    for day, rows in sorted(by_day.items()):
        new = pr.recheck_day(rows)
        diff = [(day, m, data, checks) for m, (data, checks) in new.items()
                if data != rows[m]["data"] or checks != rows[m]["checks"]]
        if diff:
            updates.extend(diff)
            changed.append(day)
    if updates:
        await store.set_day_rows(conn, updates)
    return changed


async def apply_expect(conn: Any, first: str, today: str, tz: dt.tzinfo | None = None) -> list[str]:
    """#547 A PR 1: the ``expect`` block of every finished day from ``first``,
    each from the ``WINDOW_D`` days before it only. Returns the days written."""
    rows = await store.fetch_days(conn, _shift(first, -de.WINDOW_D - 1), _shift(today, -1))
    by_day: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for row in rows:
        by_day[row["day"]][row["mode"]] = row
    days = sorted(by_day)
    logs = await _forecast_logs(conn, first, today)
    hourly = await hourly_cop_by_day(conn, _shift(first, -de.WINDOW_D - 1), _shift(today, -1), tz)
    updates: list[tuple[str, str, dict[str, Any]]] = []
    cap = await capacity_k(conn)
    lo = 0
    for i, day in enumerate(days):
        start = _shift(day, -de.WINDOW_D)
        while days[lo] < start:
            lo += 1
        all_row = by_day[day].get(pr.ALL)
        if day < first or all_row is None:
            continue
        fit, cop_m, dhw_m = trailing_models(by_day, days[lo:i], day, hourly, cap)
        prev = (by_day.get(_shift(day, -1)) or {}).get(pr.ALL)
        data = dict(all_row["data"])
        data["expect"] = de.day_metrics(day, by_day[day], fit, cop_m, dhw_m, (prev or {}).get("data"),
                                        logs.get(day), cap)
        all_row["data"] = data
        updates.append((day, pr.ALL, data))
        if len(updates) % 30 == 0:
            await asyncio.sleep(0)  # a long backfill keeps the event loop responsive
    if updates:
        await store.set_day_data(conn, updates)
    return [d for d, _, _ in updates]
