"""Read the period reports (#508): one period with its comparison, trend,
history and days, the summary of the last finished month, and exports.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import time
from typing import Any

from ..engine import period_reports as pr
from ..engine import report_compare as rc
from ..engine import solar_share as ss
from ..engine.quality_scorer import MIXED_QUALITY_VERSION
from . import reports as store

HISTORY_DEFAULT = 12
TREND_METRICS = ("cop", "el_per_dd", "quality_mean", "run_mean_min", "starts_per_h")
_HISTORY_FIELDS = ("cop", "el_kwh", "th_kwh", "runtime_h", "cycles", "quality_mean",
                   "outdoor_mean", "lwt_mean", "buh_min", "defrost_count", "coverage_days")


async def available_keys(conn: Any, period_type: str, mode: str = pr.ALL) -> list[str]:
    """Period keys with a stored report, newest first."""
    async with conn.execute(
        "SELECT period_key FROM period_reports WHERE period_type = ? AND mode = ? "
        "ORDER BY first_day DESC", (period_type, mode),
    ) as cur:
        return [r[0] for r in await cur.fetchall()]


def _verified_solar(data: dict[str, Any]) -> dict[str, Any]:
    # Archived periods may outlive their source days and cannot be rebuilt.
    blk = data.get("solar")
    return {**data, "solar": ss.unknown()} if isinstance(blk, dict) and blk.get("v") != ss.SOLAR_VERSION else data


async def _period(conn: Any, period_type: str, key: str | None, mode: str) -> dict[str, Any] | None:
    if not key:
        return None
    rows = await store.fetch_periods(conn, period_type, [key], mode=mode)
    return {**rows[0], "data": _verified_solar(rows[0]["data"])} if rows else None


def _history_row(row: dict[str, Any], scheme: str) -> dict[str, Any]:
    data = row["data"]
    d = rc.derived(data, scheme)
    out = {"key": row["period_key"], "first_day": row["first_day"], "last_day": row["last_day"],
           "finalised": row["finalised"]}
    out.update({k: data.get(k) for k in _HISTORY_FIELDS})
    out.update({k: d.get(k) for k in ("dd", "el_per_dd", "starts_per_h", "buh_share_pct")})
    return out


RANGE = "range"
RANGE_MAX_DAYS = 3 * 366


def effective_range(start: str, end: str) -> tuple[str, str]:
    """Normalize the same inclusive date range for reads and refresh admission."""
    if end < start:
        start, end = end, start
    if (dt.date.fromisoformat(end) - dt.date.fromisoformat(start)).days + 1 > RANGE_MAX_DAYS:
        start = (dt.date.fromisoformat(end) - dt.timedelta(days=RANGE_MAX_DAYS - 1)).isoformat()
    return start, end


def range_reference(start: str, end: str, against: str) -> tuple[str, str] | None:
    """The range a date range is compared with: the same number of days just
    before it, or the same dates one year earlier (29 February: the 28th)."""
    a, b = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    if against == "previous":
        n = (b - a).days + 1
        return (a - dt.timedelta(days=n)).isoformat(), (a - dt.timedelta(days=1)).isoformat()
    if against == "last_year":
        return rc.last_year_key("day", start), rc.last_year_key("day", end)
    return None


async def _range_data(conn: Any, first: str, last: str, mode: str) -> tuple[dict[str, Any], list[dict[str, Any]]] | None:
    rows = await store.fetch_days(conn, first, last, mode)
    if not rows:
        return None
    n = (dt.date.fromisoformat(last) - dt.date.fromisoformat(first)).days + 1
    return pr.aggregate(rows, n_days_in_period=n), rows


async def get_range_report(conn: Any, *, start: str, end: str, mode: str = pr.ALL, against: str = "previous",
                           include_days: bool = False, scheme: str = "nl18",
                           tz: dt.tzinfo | None = None, today: str | None = None) -> dict[str, Any]:
    """A report over any dates, aggregated on the fly from the day rows (the
    Reports card's date range): the same figures as a stored period."""
    start, end = effective_range(start, end)
    out: dict[str, Any] = {"period_type": RANGE, "key": f"{start}..{end}", "mode": mode, "scheme": scheme,
                           "against": against, "available": [], "found": False}
    cur = await _range_data(conn, start, end, mode)
    if cur is None:
        return out
    data, rows = cur
    out.update({"found": True, "first_day": start, "last_day": end,
                "finalised": all(r["finalised"] for r in rows), "data": data, "derived": rc.derived(data, scheme)})
    ref_days = range_reference(start, end, against)
    ref = await _range_data(conn, ref_days[0], ref_days[1], mode) if ref_days else None
    out["reference"] = {"key": f"{ref_days[0]}..{ref_days[1]}" if ref_days else None, "found": ref is not None,
                        "first_day": ref_days[0] if ref_days else None, "last_day": ref_days[1] if ref_days else None}
    out["compare"] = rc.compare(data, ref[0] if ref else None, scheme,
                                running=today is not None and start <= today <= end)
    out["history"], out["trend"] = [], {}
    if mode == pr.ALL:
        by_mode: dict[str, Any] = {}
        for m in pr.MODES:
            part = await _range_data(conn, start, end, m)
            if part:
                d = part[0]
                by_mode[m] = {k: d.get(k) for k in ("el_kwh", "th_kwh", "cop", "runtime_h", "cycles", "quality_mean")}
        out["by_mode"] = by_mode
    if include_days:
        out["days"] = [{"day": r["day"], "checks": r["checks"], "finalised": r["finalised"], **_verified_solar(r["data"])} for r in rows]
        if start == end:
            out["hours"] = await day_hours(conn, start, mode, tz=tz)
    return out


async def get_report(conn: Any, *, period_type: str, key: str | None = None, mode: str = pr.ALL,
                     against: str = "previous", history: int = HISTORY_DEFAULT,
                     include_days: bool = False, scheme: str = "nl18",
                     season_start_month: int = 10, tz: dt.tzinfo | None = None,
                     today: str | None = None) -> dict[str, Any]:
    """Everything the Reports card shows for one period."""
    keys = await available_keys(conn, period_type, mode)
    key = key or (keys[0] if keys else None)
    cur = await _period(conn, period_type, key, mode)
    out: dict[str, Any] = {
        "period_type": period_type, "key": key, "mode": mode, "scheme": scheme,
        "against": against, "available": keys, "found": cur is not None,
    }
    if cur is None:
        return out
    out.update({"first_day": cur["first_day"], "last_day": cur["last_day"],
                "finalised": cur["finalised"], "data": cur["data"],
                "derived": rc.derived(cur["data"], scheme)})
    ref_key = rc.reference_key(period_type, cur["period_key"], against, season_start_month)
    ref = await _period(conn, period_type, ref_key, mode)
    out["reference"] = {"key": ref_key, "found": ref is not None,
                        "first_day": ref["first_day"] if ref else None,
                        "last_day": ref["last_day"] if ref else None}
    out["compare"] = rc.compare(cur["data"], ref["data"] if ref else None, scheme,
                                running=period_type == "day" and cur["period_key"] == today)

    rows = [r for r in await store.fetch_periods(conn, period_type, mode=mode)
            if r["first_day"] <= cur["first_day"]][-max(1, history):]
    hist = [_history_row(r, scheme) for r in rows]
    out["history"] = hist
    out["trend"] = {m: rc.trend([h.get(m) for h in hist]) for m in TREND_METRICS}
    if pr.report_quality_version(r["data"] for r in rows) == MIXED_QUALITY_VERSION:
        out["trend"]["quality_mean"] = None
        # The card plots this series directly. Leave incompatible points
        # empty without changing the saved period or its own detail view.
        for point, row in zip(hist, rows):
            if pr.report_quality_version((cur["data"], row["data"])) == MIXED_QUALITY_VERSION:
                point["quality_mean"] = None

    if mode == pr.ALL:
        by_mode = {}
        for r in await store.fetch_periods(conn, period_type, [cur["period_key"]]):
            if r["mode"] != pr.ALL:
                d = r["data"]
                by_mode[r["mode"]] = {k: d.get(k) for k in ("el_kwh", "th_kwh", "cop", "runtime_h",
                                                            "cycles", "quality_mean")}
        out["by_mode"] = by_mode
    if include_days:
        out["days"] = [{"day": r["day"], "checks": r["checks"], "finalised": r["finalised"], **_verified_solar(r["data"])}
                       for r in await store.fetch_days(conn, cur["first_day"], cur["last_day"], mode)]
        if period_type == "day":
            out["hours"] = await day_hours(conn, cur["first_day"], mode, tz=tz)
    return out


HOUR_MEANS = ("cop_mean", "lwt_mean", "outdoor_mean", "flow_mean")


async def day_hours(conn: Any, day: str, mode: str = pr.ALL,
                    sample_interval_s: float = 300.0, *, tz: dt.tzinfo | None = None) -> list[dict[str, Any]]:
    """Read UTC rollup buckets starting on this local date, without splitting
    those spanning midnight. Weight means by samples and take true extrema."""
    start = store.day_start_ts(day, tz)
    sql = ("SELECT ts_hour, mode, n_samples, cop_mean, lwt_mean, outdoor_mean, outdoor_min, outdoor_max, flow_mean "
           "FROM cop_hourly WHERE ts_hour >= ? AND ts_hour < ?")
    args: list[Any] = list(store.hour_start_bounds(day, day, tz))
    if mode != pr.ALL:
        sql += " AND mode = ?"
        args.append(mode)
    async with conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'cop_hourly'") as cur:
        if await cur.fetchone() is None:   # a database without cop_hourly has no hours
            return []
    async with conn.execute(sql + " ORDER BY ts_hour", args) as cur:
        rows = await cur.fetchall()
    hours: dict[int, dict[str, Any]] = {}
    for r in rows:
        ts = int(r["ts_hour"]) * 3600
        n = int(r["n_samples"] or 0)
        acc = hours.setdefault(ts, {"n": 0, "modes": [], "outdoor_min": None, "outdoor_max": None,
                                    **{f: [0.0, 0] for f in HOUR_MEANS}})
        acc["n"] += n
        acc["modes"].append(r["mode"])
        for f in HOUR_MEANS:
            v = r[f]
            if v is not None and n:
                acc[f][0] += float(v) * n
                acc[f][1] += n
        for f, reduce in (("outdoor_min", min), ("outdoor_max", max)):
            v = r[f]
            if v is not None and n:
                old = acc[f]
                acc[f] = float(v) if old is None else reduce(old, float(v))
    out = []
    for ts in sorted(hours):
        a = hours[ts]
        if tz is None:
            host_local = time.localtime(ts)
            local_time, utc_offset = time.strftime("%H:%M", host_local), time.strftime("%z", host_local)
        else:
            local = dt.datetime.fromtimestamp(ts, tz)
            local_time, utc_offset = local.strftime("%H:%M"), local.strftime("%z")
        row = {"hour": int((ts - start) // 3600), "ts": ts, "local_time": local_time,
               "utc_offset": f"{utc_offset[:3]}:{utc_offset[3:]}",
               "modes": sorted(set(a["modes"])), "samples": a["n"],
               "outdoor_min": a["outdoor_min"], "outdoor_max": a["outdoor_max"],
               "run_min": round(min(60.0, a["n"] * sample_interval_s / 60.0), 1)}
        for f in HOUR_MEANS:
            s, w = a[f]
            row[f] = round(s / w, 2) if w else None
        out.append(row)
    return out


async def last_month_summary(conn: Any, scheme: str, today: str) -> dict[str, Any] | None:
    """Headline of the newest finished month, for the sensor and automations."""
    finished = [r for r in await store.fetch_periods(conn, "month", mode=pr.ALL) if r["last_day"] < today]
    if not finished:
        return None
    row = finished[-1]
    data = row["data"]
    out: dict[str, Any] = {
        "period": row["period_key"], "finalised": row["finalised"],
        "cop": data.get("cop"), "el_kwh": data.get("el_kwh"), "th_kwh": data.get("th_kwh"),
        "runtime_h": data.get("runtime_h"), "outdoor_mean": data.get("outdoor_mean"),
        # coverage_days is the share of the month's days with data (1 = all);
        # #605: the day counts next to it, so "1" is not read as one day
        "coverage_days": data.get("coverage_days"),
        "days_with_data": data.get("n_days_data"), "days_in_period": data.get("n_days"),
        "el_per_dd": rc.derived(data, scheme).get("el_per_dd"), "scheme": scheme,
    }
    for against in ("previous", "last_year"):
        ref = await _period(conn, "month", rc.reference_key("month", row["period_key"], against), pr.ALL)
        cmp = rc.compare(data, ref["data"] if ref else None, scheme)
        metrics = cmp["metrics"]
        out[f"cop_vs_{against}_pct"] = (metrics.get("cop") or {}).get("delta_pct")
        # #605: the verdict judges the COP at the same outdoor temperature
        # when both months share bands; the plain COP change of a colder
        # month next to a "watch" verdict read as a fault
        out[f"cop_matched_vs_{against}_pct"] = (metrics.get("cop_matched") or {}).get("delta_pct")
        out[f"el_per_dd_vs_{against}_pct"] = (metrics.get("el_per_dd") or {}).get("delta_pct")
        out[f"verdict_vs_{against}"] = cmp["verdicts"].get("overall")
        # #605: which metrics made the verdict (all but "good")
        out[f"verdict_by_vs_{against}"] = {
            k: v for k, v in (cmp["verdicts"] or {}).items() if k != "overall" and v != rc.GOOD}
    return out


def _flat(row: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in row.items():
        if isinstance(v, dict):
            for k2, v2 in v.items():
                out[f"{k}.{k2}"] = v2 if not isinstance(v2, (dict, list)) else str(v2)
        elif isinstance(v, list):
            out[k] = ",".join(str(x) for x in v)
        else:
            out[k] = v
    return out


async def export(conn: Any, *, table: str, period_type: str | None = None, mode: str | None = None,
                 first_day: str | None = None, last_day: str | None = None,
                 fmt: str = "json") -> dict[str, Any]:
    """``daily_stats`` (``table="days"``) or ``period_reports`` as JSON or CSV."""
    if table == "days":
        rows = [{"day": r["day"], "mode": r["mode"], "finalised": r["finalised"], "checks": r["checks"],
                 **_verified_solar(r["data"])}
                for r in await store.fetch_days(conn, first_day or "0000-00-00", last_day or "9999-12-31", mode)]
    else:
        rows = []
        for ptype in ([period_type] if period_type else list(pr.PERIOD_TYPES)):
            for r in await store.fetch_periods(conn, ptype, mode=mode):
                if (first_day and r["last_day"] < first_day) or (last_day and r["first_day"] > last_day):
                    continue
                rows.append({"period_type": r["period_type"], "period_key": r["period_key"],
                             "mode": r["mode"], "first_day": r["first_day"], "last_day": r["last_day"],
                             "finalised": r["finalised"], **_verified_solar(r["data"])})
    out: dict[str, Any] = {"table": table, "format": fmt, "count": len(rows)}
    if fmt == "csv":
        flat = [_flat(r) for r in rows]
        cols: list[str] = []
        for r in flat:
            cols += [k for k in r if k not in cols]
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=cols)
        writer.writeheader()
        writer.writerows(flat)
        out["content"] = buf.getvalue()
    else:
        out["rows"] = rows
    return out
