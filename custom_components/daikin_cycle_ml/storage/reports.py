"""Storage of the period reports (#508): reading the day sources in bulk and
writing / reading ``daily_stats`` and ``period_reports``.

The sources are read per date range (not per day), so a backfill over a
year of history stays a handful of queries. Local days follow the Home
Assistant time zone when supplied by the coordinator.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import time
from collections import defaultdict
from collections.abc import Callable
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..engine.period_reports import CP_WATER, MODES, runtime_event_totals
from ..engine.unpaired_energy import payload_for_day


def report_zone(hass: Any) -> dt.tzinfo | None:
    name = getattr(getattr(hass, "config", None), "time_zone", None)
    if not isinstance(name, str):
        return None
    try:
        return ZoneInfo(name)
    except (ValueError, ZoneInfoNotFoundError):
        return None


def local_day(ts: float, tz: dt.tzinfo | None = None) -> str:
    if tz is None:
        return time.strftime("%Y-%m-%d", time.localtime(ts))
    return dt.datetime.fromtimestamp(ts, tz).date().isoformat()


_local_day = local_day


def day_start_ts(day: str, tz: dt.tzinfo | None = None) -> float:
    if tz is None:
        return time.mktime(time.strptime(day, "%Y-%m-%d"))
    return dt.datetime.combine(dt.date.fromisoformat(day), dt.time(), tzinfo=tz).timestamp()


def day_length_s(day: str, tz: dt.tzinfo | None = None) -> float:
    """Elapsed seconds between successive local midnights."""
    nxt = (dt.date.fromisoformat(day) + dt.timedelta(days=1)).isoformat()
    return day_start_ts(nxt, tz) - day_start_ts(day, tz)


def hour_start_bounds(first_day: str, last_day: str, tz: dt.tzinfo | None = None) -> tuple[int, int]:
    """UTC hour keys whose bucket starts belong to these local days."""
    start = day_start_ts(first_day, tz)
    end = day_start_ts(last_day, tz) + day_length_s(last_day, tz)
    return math.ceil(start / 3600), math.ceil(end / 3600)


def _weather_from_runtime(data: dict[str, Any]) -> dict[str, Any] | None:
    seconds, total = data.get("outdoor_s"), data.get("outdoor_sum")
    if (not isinstance(seconds, (int, float)) or not isinstance(total, (int, float))
            or isinstance(seconds, bool) or isinstance(total, bool) or not 0 < seconds < math.inf):
        return None
    try:
        mean = total / seconds
    except OverflowError:
        return None
    if not math.isfinite(mean):
        return None
    return {"mean": mean, "min": data.get("outdoor_min"), "max": data.get("outdoor_max"), "source": "all_day"}


async def _runtime_days(conn: Any, last_day: str, include: Callable[[dict[str, Any]], bool]) -> list[str]:
    """Enumerate canonical dates from independently persisted runtime data."""
    async with conn.execute(
        "SELECT key, value_json FROM model_state WHERE key >= 'runtime_acc.0001-01-01' AND key <= ? ORDER BY key",
        ("runtime_acc." + last_day,),
    ) as cur:
        rows = await cur.fetchall()
    out = []
    for key, raw in rows:
        day = key.removeprefix("runtime_acc.")
        try:
            if dt.date.fromisoformat(day).isoformat() != day:
                continue
            data = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if isinstance(data, dict) and include(data):
            out.append(day)
    return out


async def runtime_weather_days(conn: Any, last_day: str = "9999-12-31") -> list[str]:
    """Dates with retained, usable runtime weather, independent of energy."""
    return await _runtime_days(conn, last_day, lambda data: _weather_from_runtime(data) is not None)


async def runtime_event_days(conn: Any, last_day: str = "9999-12-31") -> list[str]:
    """Dates with retained defrost or backup-heater activity."""
    return await _runtime_days(conn, last_day, lambda data: any(runtime_event_totals(data).values()))


async def fetch_sources(conn: Any, first_day: str, last_day: str,
                        *, sample_interval_s: float, tz: dt.tzinfo | None = None) -> dict[str, dict[str, Any]]:
    """Every source value per day (and per mode) between two local days."""
    t0, t1 = day_start_ts(first_day, tz), day_start_ts(last_day, tz) + day_length_s(last_day, tz)
    out: dict[str, dict[str, Any]] = defaultdict(lambda: {"modes": defaultdict(dict)})

    async with conn.execute(
        "SELECT day, mode, cycles, runs, total_duration_s, duration_min, duration_max, "
        "quality_sum, quality_version, dt_max_sum, rps_sum, buh_count, defrost_count, transient_count "
        "FROM daily_summary WHERE day >= ? AND day <= ?", (first_day, last_day),
    ) as cur:
        for r in await cur.fetchall():
            row = dict(r)
            out[row.pop("day")]["modes"][row.pop("mode")]["daily_summary"] = row

    async with conn.execute(
        "SELECT key, value_json FROM model_state WHERE (key >= ? AND key <= ?) "
        "OR (key >= ? AND key <= ?) OR (key >= ? AND key <= ?)",
        (f"energy_acc.{first_day}", f"energy_acc.{last_day}",
         f"runtime_acc.{first_day}", f"runtime_acc.{last_day}",
         f"unpaired_energy_acc.{first_day}", f"unpaired_energy_acc.{last_day}"),
    ) as cur:
        for r in await cur.fetchall():
            kind, day = r["key"].split(".", 1)
            try:
                val = json.loads(r["value_json"])
            except (TypeError, ValueError):
                continue
            if not isinstance(val, dict):
                continue
            if kind == "energy_acc":
                for m in MODES:
                    out[day]["modes"][m]["el_kwh"] = val.get(f"{m}_el_kwh")
                    out[day]["modes"][m]["th_kwh"] = val.get(f"{m}_th_kwh")
                    if val.get(f"{m}_boiler_heat_unattributed") is True:
                        out[day]["modes"][m]["boiler_heat_unattributed"] = True
            elif kind == "runtime_acc":
                out[day]["runtime_acc"] = val
            elif isinstance(tz, ZoneInfo):
                observed = payload_for_day(val, day, tz.key)
                if observed is not None:
                    for m, extra in observed["modes"].items():
                        out[day]["modes"][m]["unpaired_el_kwh"] = extra["el"]
                        out[day]["modes"][m]["unpaired_duration_s"] = extra["duration_s"]

    hourly: dict[tuple[str, str], dict[str, float]] = defaultdict(lambda: defaultdict(float))
    temps_run: dict[str, dict[str, Any]] = defaultdict(lambda: {"n": 0.0, "sum": 0.0, "min": None, "max": None})
    async with conn.execute(
        "SELECT ts_hour, mode, n_samples, lwt_mean, flow_mean, outdoor_mean, outdoor_min, outdoor_max "
        "FROM cop_hourly WHERE ts_hour >= ? AND ts_hour < ?", hour_start_bounds(first_day, last_day, tz),
    ) as cur:
        for r in await cur.fetchall():
            day = local_day(r["ts_hour"] * 3600, tz)
            n = float(r["n_samples"] or 0)
            if n <= 0:
                continue
            h = hourly[(day, r["mode"])]
            for k in ("lwt_mean", "flow_mean", "outdoor_mean"):
                if r[k] is not None:
                    h[k + "_sum"] += float(r[k]) * n
                    h[k + "_n"] += n
            tr = temps_run[day]
            if r["outdoor_mean"] is not None:
                tr["sum"] += float(r["outdoor_mean"]) * n
                tr["n"] += n
            for k, fn in (("outdoor_min", min), ("outdoor_max", max)):
                if r[k] is not None:
                    key = k.split("_")[1]
                    tr[key] = float(r[k]) if tr[key] is None else fn(tr[key], float(r[k]))
    for (day, mode), h in hourly.items():
        out[day]["modes"][mode]["hourly"] = {
            k: h[k + "_sum"] / h[k + "_n"] for k in ("lwt_mean", "flow_mean", "outdoor_mean") if h[k + "_n"]
        }

    smp: dict[tuple[str, str], dict[str, float]] = defaultdict(lambda: defaultdict(float))
    async with conn.execute(
        "SELECT ts, mode, r1t, lwt, r4t, flow_lmin, power_w, COALESCE(buh_active, 0) AS buh "
        "FROM cop_samples WHERE ts >= ? AND ts < ? AND COALESCE(is_transition_artifact, 0) = 0 "
        "AND COALESCE(boiler_active, 0) = 0", (t0, t1),
    ) as cur:
        for r in await cur.fetchall():
            mode = r["mode"] or "unknown"
            s = smp[(local_day(r["ts"], tz), mode)]
            s["n"] += 1
            s["buh_n"] += 1 if r["buh"] else 0
            leave = r["r1t"] if r["r1t"] is not None else r["lwt"]
            if r["r4t"] is not None:
                s["r4t_sum"] += float(r["r4t"])
                s["r4t_n"] += 1
                if leave is not None:
                    delta = float(leave) - float(r["r4t"])
                    s["dt_sum"] += delta
                    s["dt_n"] += 1
                    if mode in MODES and r["flow_lmin"] is not None:
                        flow = float(r["flow_lmin"])
                        transfer = -delta if mode == "cooling" else delta
                        if flow > 0 and transfer > 0 and math.isfinite(flow * transfer):
                            s["heat_kwh"] += flow / 60.0 * CP_WATER * transfer * sample_interval_s / 3600.0
                            s["heat_n"] += 1
            if r["power_w"] is not None:
                s["power_kwh"] += float(r["power_w"]) / 1000.0 * sample_interval_s / 3600.0
    for (day, mode), s in smp.items():
        out[day]["modes"][mode]["samples"] = {
            "n": s["n"], "buh_n": s["buh_n"],
            "r4t_mean": s["r4t_sum"] / s["r4t_n"] if s["r4t_n"] else None,
            "dt_mean": s["dt_sum"] / s["dt_n"] if s["dt_n"] else None,
            "heat_kwh": s["heat_kwh"] if s["dt_n"] and mode in MODES else None, "heat_n": s["heat_n"],
            "power_kwh": s["power_kwh"] or None,
        }

    async with conn.execute(
        "SELECT ts, alert_type FROM alerts WHERE ts >= ? AND ts < ?", (t0, t1),
    ) as cur:
        for r in await cur.fetchall():
            a = out[local_day(r["ts"], tz)].setdefault("alerts", {})
            a[r["alert_type"]] = a.get(r["alert_type"], 0) + 1

    for day in list(out):
        weather = _weather_from_runtime(out[day].get("runtime_acc") or {})
        if weather is not None:
            out[day]["temps"] = weather
        elif temps_run[day]["n"]:
            tr = temps_run[day]
            out[day]["temps"] = {"mean": tr["sum"] / tr["n"], "min": tr["min"], "max": tr["max"],
                                 "source": "running_hours"}
    return out


async def first_source_day(conn: Any, tz: dt.tzinfo | None = None) -> str | None:
    """The oldest local day any source still covers."""
    days: list[str] = []
    for sql in ("SELECT MIN(day) FROM daily_summary",
                "SELECT MIN(substr(key, 12)) FROM model_state WHERE key LIKE 'energy_acc.%'"):
        async with conn.execute(sql) as cur:
            row = await cur.fetchone()
            if row and row[0]:
                days.append(str(row[0]))
    if isinstance(tz, ZoneInfo):
        # A committed meter-only day may exist even when the ordinary energy
        # accumulator could not be written. Find its actual validated date,
        # not merely the oldest malformed model-state key.
        async with conn.execute(
            "SELECT key, value_json FROM model_state WHERE key LIKE 'unpaired_energy_acc.%' ORDER BY key"
        ) as cur:
            async for row in cur:
                day = row["key"].split(".", 1)[1]
                try:
                    value = json.loads(row["value_json"])
                except (TypeError, ValueError):
                    continue
                payload = payload_for_day(value, day, tz.key)
                if payload is not None and payload["modes"]:
                    days.append(day)
                    break
    async with conn.execute("SELECT MIN(ts_hour) FROM cop_hourly") as cur:
        row = await cur.fetchone()
        if row and row[0] is not None:
            days.append(local_day(int(row[0]) * 3600, tz))
    async with conn.execute("SELECT MIN(ts) FROM cop_samples WHERE ts <= ?", (time.time(),)) as cur:
        row = await cur.fetchone()
        if row and row[0] is not None:
            days.append(local_day(float(row[0]), tz))
    runtime_days = await _runtime_days(conn, "9999-12-31", lambda data:
                                       _weather_from_runtime(data) is not None or any(runtime_event_totals(data).values()))
    if runtime_days:
        days.append(runtime_days[0])
    return min(days) if days else None


async def upsert_days(conn: Any, rows: list[tuple[str, str, dict[str, Any], list[str], bool]]) -> None:
    now = time.time()
    await conn.executemany(
        "INSERT INTO daily_stats (day, mode, data_json, checks, finalised, updated_ts) VALUES (?,?,?,?,?,?) "
        "ON CONFLICT(day, mode) DO UPDATE SET data_json=excluded.data_json, checks=excluded.checks, "
        "finalised=excluded.finalised, updated_ts=excluded.updated_ts WHERE daily_stats.finalised = 0",
        [(d, m, json.dumps(data, separators=(",", ":")), ",".join(c), int(f), now) for d, m, data, c, f in rows],
    )
    await conn.commit()


async def set_day_data(conn: Any, rows: list[tuple[str, str, dict[str, Any]]]) -> None:
    """#547: rewrite the data of existing day rows, finalised or not. Only for
    derived blocks added later (``expect``); the measured values stay as built."""
    await conn.executemany(
        "UPDATE daily_stats SET data_json = ? WHERE day = ? AND mode = ?",
        [(json.dumps(data, separators=(",", ":")), d, m) for d, m, data in rows],
    )
    await conn.commit()


async def set_day_rows(conn: Any, rows: list[tuple[str, str, dict[str, Any], list[str]]]) -> None:
    """#570: rewrite data and checks of existing day rows, finalised or not
    (a corrected check; the measured values are passed through unchanged)."""
    await conn.executemany(
        "UPDATE daily_stats SET data_json = ?, checks = ? WHERE day = ? AND mode = ?",
        [(json.dumps(data, separators=(",", ":")), ",".join(c), d, m) for d, m, data, c in rows],
    )
    await conn.commit()


async def fetch_days(conn: Any, first_day: str, last_day: str, mode: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT day, mode, data_json, checks, finalised FROM daily_stats WHERE day >= ? AND day <= ?"
    args: list[Any] = [first_day, last_day]
    if mode:
        sql += " AND mode = ?"
        args.append(mode)
    async with conn.execute(sql + " ORDER BY day", args) as cur:
        rows = await cur.fetchall()
    return [{"day": r["day"], "mode": r["mode"], "data": json.loads(r["data_json"]),
             "checks": [c for c in (r["checks"] or "").split(",") if c], "finalised": bool(r["finalised"])}
            for r in rows]


async def finalised_days(conn: Any, first_day: str, last_day: str) -> set[str]:
    async with conn.execute(
        "SELECT DISTINCT day FROM daily_stats WHERE finalised = 1 AND day >= ? AND day <= ?",
        (first_day, last_day),
    ) as cur:
        return {r[0] for r in await cur.fetchall()}


PeriodRow = tuple[str, str, str, str, str, dict[str, Any], bool]


async def upsert_periods(conn: Any, rows: list[PeriodRow], *, force: bool = False) -> None:
    """Write (type, key, mode, first day, last day, data, finalised) rows.

    #1557: one statement for all prepared rows, so the write lock is not held
    while other periods are still being read and worked out. The caller commits.
    ``force``: rewrite a frozen period too (#547: a derived block added to its days)."""
    now = time.time()
    await conn.executemany(
        "INSERT INTO period_reports (period_type, period_key, mode, first_day, last_day, data_json, "
        "finalised, updated_ts) VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(period_type, period_key, mode) "
        "DO UPDATE SET first_day=excluded.first_day, last_day=excluded.last_day, data_json=excluded.data_json, "
        "finalised=excluded.finalised, "
        "updated_ts=excluded.updated_ts" + ("" if force else " WHERE period_reports.finalised = 0"),
        [(ptype, key, mode, first, last, json.dumps(data, separators=(",", ":")), int(final), now)
         for ptype, key, mode, first, last, data, final in rows],
    )


async def upsert_period(conn: Any, period_type: str, key: str, mode: str, first_day: str,
                        last_day: str, data: dict[str, Any], finalised: bool, *, force: bool = False) -> None:
    await upsert_periods(conn, [(period_type, key, mode, first_day, last_day, data, finalised)], force=force)


async def fetch_periods(conn: Any, period_type: str, keys: list[str] | None = None,
                        mode: str | None = None) -> list[dict[str, Any]]:
    sql = ("SELECT period_type, period_key, mode, first_day, last_day, data_json, finalised "
           "FROM period_reports WHERE period_type = ?")
    args: list[Any] = [period_type]
    if keys:
        sql += f" AND period_key IN ({','.join('?' * len(keys))})"
        args += keys
    if mode:
        sql += " AND mode = ?"
        args.append(mode)
    async with conn.execute(sql + " ORDER BY first_day, mode", args) as cur:
        rows = await cur.fetchall()
    return [{"period_type": r["period_type"], "period_key": r["period_key"], "mode": r["mode"],
             "first_day": r["first_day"], "last_day": r["last_day"],
             "data": json.loads(r["data_json"]), "finalised": bool(r["finalised"])} for r in rows]


async def report_days_through(conn: Any, today: str) -> list[str]:
    """Dates of saved daily reports, including days whose raw data was pruned."""
    async with conn.execute("SELECT DISTINCT day FROM daily_stats WHERE day <= ?", (today,)) as cur:
        return [r[0] for r in await cur.fetchall()]


async def prune_seasons(conn: Any, current_pairs: list[tuple[str, str]]) -> None:
    """Drop stale season key/mode pairs after all replacements are written."""
    await conn.execute(
        "DELETE FROM period_reports WHERE period_type = 'season' AND (period_key, mode) NOT IN "
        "(SELECT json_extract(value, '$[0]'), json_extract(value, '$[1]') FROM json_each(?))",
        (json.dumps(current_pairs),),
    )


async def clear(conn: Any) -> None:
    """Drop every stored day and period (rebuild)."""
    await conn.execute("DELETE FROM daily_stats")
    await conn.execute("DELETE FROM period_reports")


async def counts(conn: Any) -> dict[str, int]:
    out: dict[str, int] = {}
    for t in ("daily_stats", "period_reports"):
        async with conn.execute(f"SELECT COUNT(*) FROM {t}") as cur:
            row = await cur.fetchone()
            out[t] = int(row[0]) if row else 0
    return out
