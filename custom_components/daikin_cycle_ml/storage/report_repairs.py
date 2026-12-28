"""One-time, narrowly scoped corrections to retained reports (#700)."""
from __future__ import annotations

import datetime as dt
import json
from bisect import bisect_left, bisect_right
from typing import Any

from ..engine import day_expect as de
from ..engine import period_reports as pr
from . import reports as store

CLOCK_DAYS_KEY = "clock_days_v1"
COOLING_FORECAST_REPAIR_KEY = "cooling_forecast_repaired"
_FORECAST_INPUTS = (
    "el_kwh", "el_judged_kwh", "forecast_el_kwh", "forecast_judged_kwh",
    "forecast_error_pct", "forecast_source",
)


async def _repair_period_scores(conn: Any, days: list[str]) -> None:
    for kind in pr.PERIOD_TYPES:
        for period in await store.fetch_periods(conn, kind, mode=pr.ALL):
            first, last = period["first_day"], period["last_day"]
            removed = bisect_right(days, last) - bisect_left(days, first)
            target = period["data"].get("expect")
            if not removed or not isinstance(target, dict):
                continue
            expects = [
                {key: value for key, value in e.items() if key in _FORECAST_INPUTS}
                for row in await store.fetch_days(conn, first, last, pr.ALL)
                if isinstance(e := row["data"].get("expect"), dict)
            ]
            scored = sum(e.get("forecast_error_pct") is not None for e in expects)
            # If the existing score used different or missing days, its
            # surviving inputs cannot safely replace the complete aggregate.
            if target.get("forecast_days") != scored + removed:
                continue
            try:
                forecast_stats = de.aggregate(expects) or {}
            except (TypeError, ValueError, KeyError):
                continue  # another historical score is missing its original inputs
            target.update({key: value for key, value in forecast_stats.items() if key.startswith("forecast_")})
            await store.upsert_period(conn, kind, period["period_key"], pr.ALL, first, last,
                                      period["data"], period["finalised"], force=True)


async def repair_cooling_forecast_scores(conn: Any, before_day: str) -> None:
    """Repair the forecast verdict only when cooling and the scored log survive.

    This is for finalized days older than the raw-source range, not a rebuild
    of weather history, heat loss, energy, or period bounds.
    """
    updates: list[tuple[str, str, dict[str, Any]]] = []
    async with conn.execute(
        "SELECT a.day, a.data_json, c.data_json AS cooling, f.value_json AS log "
        "FROM daily_stats a "
        "JOIN daily_stats c ON a.day = c.day AND c.mode = 'cooling' AND c.finalised = 1 "
        "JOIN model_state f ON f.key = 'forecast_log.' || a.day "
        "WHERE a.mode = 'all' AND a.finalised = 1 AND a.day < ? "
        "AND json_valid(a.data_json) AND json_valid(c.data_json) AND json_valid(f.value_json) "
        "ORDER BY a.day",
        (before_day,),
    ) as cur:
        rows = await cur.fetchall()
    for r in rows:
        day_data, cooling, log = (json.loads(r[key]) for key in ("data_json", "cooling", "log"))
        if not (isinstance(day_data, dict) and isinstance(cooling, dict) and isinstance(log, dict)):
            continue
        if de.exclude_archived_cooling_forecast(day_data.get("expect"), cooling, log):
            updates.append((r["day"], pr.ALL, day_data))
    if updates:
        # Keep the corrected verdict and its period scores atomic, including
        # cancellation: a second run can still find the old score after failure.
        await conn.execute("SAVEPOINT cooling_forecast_repair")
        try:
            await conn.executemany("UPDATE daily_stats SET data_json = ? WHERE day = ? AND mode = ?",
                                   [(json.dumps(data, separators=(",", ":")), day, mode) for day, mode, data in updates])
            await _repair_period_scores(conn, [day for day, _, _ in updates])
        except BaseException:
            await conn.execute("ROLLBACK TO cooling_forecast_repair")
            raise
        finally:
            await conn.execute("RELEASE cooling_forecast_repair")


async def sync_clock_days(conn: Any, tz: dt.tzinfo | None) -> list[str]:
    """The run time of finished clock-change days as ``clock_days`` counted it
    again (25 or 23 hours); returns the days whose report changed."""
    changed = []
    for day in sorted({r["day"] for r in await store.fetch_days(conn, "0000-00-00", "9999-99-99", pr.ALL)}):
        if store.day_length_s(day, tz) == 86400:
            continue
        async with conn.execute("SELECT mode, total_duration_s FROM daily_summary WHERE day = ?", (day,)) as cur:
            counted = {str(r[0]): int(r[1] or 0) for r in await cur.fetchall()}
        rows = {r["mode"]: r["data"] for r in await store.fetch_days(conn, day, day)}
        delta = 0
        for mode, data in rows.items():
            if mode != pr.ALL and counted.get(mode, 0) > 0:
                delta += counted[mode] - int(data["runtime_s"])
                data["runtime_s"] = counted[mode]
        if not delta:
            continue
        whole = rows[pr.ALL]
        whole["runtime_s"] = int(whole["runtime_s"]) + delta
        whole["duty_pct"] = round(100.0 * whole["runtime_s"] / store.day_length_s(day, tz), 1)
        for data in rows.values():
            if data.get("runs"):
                data["run_mean_min"] = round(data["runtime_s"] / 60.0 / data["runs"], 1)
        await store.set_day_data(conn, [(day, mode, data) for mode, data in rows.items()])
        changed.append(day)
    return changed
