"""#495 PR 2: rebuild the building's day values for days before PR 1.

Days recorded before the live accumulator (``engine/building_day.py``)
have no room temperature and no signed space heat. They are rebuilt once
from history the integration already keeps:

- **space heat** from ``cop_samples``: flow x (R1T - R4T) of each heating
  sample (no boiler), weighted by the time to the next sample, capped at
  ``SAMPLE_CAP_S``. Samples are only written while the compressor runs, so
  the coverage is the measured share of the day and defrosts are missing:
  the heat-loss engine treats these days as ``reconstructed``;
- **room temperature** from each run's ``indoor_temp_avg`` (cycle features,
  the configured room sensor), spread over every day the run overlaps and
  weighted by the overlap;
- **room temperature** for days still without one (the room sensor was not
  stored in the runs, or set later): the hourly means of Home Assistant's
  long-term statistics of the configured room sensor (``fill_room``).

The fields are merged into the existing ``daily_stats`` "all" rows (also
finalised ones: they never had these values) with ``building_reconstructed``
set. Days that already have live values are left alone.
"""
from __future__ import annotations

import datetime as dt
import json
import time
from collections import defaultdict
from collections.abc import Iterator
from typing import Any

from ..const import (
    BUILDING_HEAT_GAPS_MARKER,
    BUILDING_MIDNIGHT_REPAIR_MARKER,
    COP_SAMPLE_INTERVAL_S,
)
from ..engine.building_day import INDOOR_RANGE, MAX_FLOW_LMIN, MAX_WATER_DT_K
from ..engine.thermal import _flow_dt_kw
from ..ml.features import FEATURE_NAMES
from .reports import _local_day, day_length_s, day_start_ts

SAMPLE_CAP_S = 900.0
# #1566: samples come every interval plus at most one 30 s tick. A longer gap
# between two heating samples of a run is where a defrost was; a gap above
# GAP_MAX_S is a stop
SAMPLE_STEP_S = COP_SAMPLE_INTERVAL_S + 30.0
GAP_MAX_S = 2400.0
MAX_EDGE_KW = 25.0
ROOM_STATS_MIN_H = 18          # hours of statistics a day needs for a room mean
_I_INDOOR = FEATURE_NAMES.index("indoor_temp_avg")


async def _heat_samples(conn: Any) -> list[Any]:
    async with conn.execute(
        "SELECT ts, mode, boiler_active, flow_lmin, r1t, r4t FROM cop_samples WHERE ts <= ? ORDER BY ts",
        (time.time(),),
    ) as cur:
        return list(await cur.fetchall())


def _sample_heat(rows: list[Any]) -> Iterator[tuple[float, float, float, bool]]:
    for i, r in enumerate(rows):
        if r["mode"] != "heating" or r["boiler_active"]:
            continue
        flow, lwt, rwt = r["flow_lmin"], r["r1t"], r["r4t"]
        if flow is None or lwt is None or rwt is None or not 0 < flow <= MAX_FLOW_LMIN:
            continue
        if abs(lwt - rwt) > MAX_WATER_DT_K:
            continue
        start = float(r["ts"])
        has_next = i + 1 < len(rows)
        gap = float(rows[i + 1]["ts"]) - start if has_next else SAMPLE_CAP_S
        duration = min(max(0.0, gap), SAMPLE_CAP_S)
        yield start, duration, _flow_dt_kw(float(flow), float(lwt) - float(rwt)), has_next and gap <= SAMPLE_CAP_S


def _heat_totals(rows: list[Any], *, split: bool, tz: dt.tzinfo | None = None) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = defaultdict(lambda: {"kwh": 0.0, "s": 0.0})
    for start, duration, power, _ in _sample_heat(rows):
        end = start + duration
        if not split:
            day = _local_day(start, tz)
            out[day]["kwh"] += power * duration / 3600.0
            out[day]["s"] += duration
            continue
        while start < end:
            day = _local_day(start, tz)
            boundary = min(end, day_start_ts(day, tz) + day_length_s(day, tz))
            if boundary <= start:  # pragma: no cover - guard against a clock edge
                break
            seconds = boundary - start
            out[day]["kwh"] += power * seconds / 3600.0
            out[day]["s"] += seconds
            start = boundary
    return out


def _heat_gaps(rows: list[Any], tz: dt.tzinfo | None = None) -> dict[str, dict[str, float]]:
    """#1566: per day the seconds and heat credited inside a gap between two
    heating samples (after the normal step, up to the cap): the only heat a
    defrost can have been counted as."""
    mode_at = {float(r["ts"]): r["mode"] for r in rows}
    times = sorted(mode_at)
    after = dict(zip(times, times[1:], strict=False))
    out: dict[str, dict[str, float]] = defaultdict(lambda: {"kwh": 0.0, "s": 0.0})
    for start, duration, power, _ in _sample_heat(rows):
        following = after.get(start)
        if following is None or mode_at[following] != "heating":
            continue
        if not SAMPLE_STEP_S < following - start <= GAP_MAX_S:
            continue
        t0, end = start + SAMPLE_STEP_S, start + duration
        while t0 < end:
            day = _local_day(t0, tz)
            boundary = min(end, day_start_ts(day, tz) + day_length_s(day, tz))
            if boundary <= t0:  # pragma: no cover - guard against a clock edge
                break
            out[day]["kwh"] += power * (boundary - t0) / 3600.0
            out[day]["s"] += boundary - t0
            t0 = boundary
    return out


def _gap_fields(gap: dict[str, float] | None) -> dict[str, float]:
    return {"heat_gap_s": int(gap["s"]) if gap else 0, "heat_gap_kwh": round(gap["kwh"], 3) if gap else 0.0}


def _same_samples(row: dict[str, Any], heat: dict[str, float] | None) -> bool:
    """The stored heat comes from these samples: equal, or apart by no more
    than the interval over midnight, that #698 moved to the next day or not."""
    kwh, seconds = _stored_heat(heat)
    apart = abs(row["heat_sh_s"] - seconds)
    return (kwh is not None and apart <= SAMPLE_CAP_S
            and abs(row["heat_sh_signed_kwh"] - kwh) <= apart / 3600.0 * MAX_EDGE_KW + 0.002)


async def add_heat_gaps(conn: Any, reports_state_key: str, *, tz: dt.tzinfo | None = None) -> dict[str, int]:
    """#1566: once, note the gaps on days rebuilt before they were kept. Only
    where the samples kept still give the stored heat; other days stay as
    written (the heat loss leaves them out when they had much defrost). The
    measured heat itself is never changed."""
    async with conn.execute("SELECT 1 FROM model_state WHERE key = ?", (BUILDING_HEAT_GAPS_MARKER,)) as cur:
        if await cur.fetchone():
            return {"days": 0, "unproven": 0}
    async with conn.execute("SELECT day, data_json FROM daily_stats WHERE mode = 'all'") as cur:
        days = {r["day"]: json.loads(r["data_json"]) for r in await cur.fetchall()}
    todo = {d: v for d, v in days.items()
            if v.get("building_reconstructed") and v.get("heat_sh_s") and "heat_gap_s" not in v}
    raw = await _heat_samples(conn) if todo else []
    totals, gaps = _heat_totals(raw, split=True, tz=tz), _heat_gaps(raw, tz)
    updates = [(json.dumps({**v, **_gap_fields(gaps.get(d))}, separators=(",", ":")), time.time(), d)
               for d, v in todo.items() if _same_samples(v, totals.get(d))]
    stats = {"days": len(updates), "unproven": len(todo) - len(updates)}
    await conn.executemany(
        "UPDATE daily_stats SET data_json = ?, updated_ts = ? WHERE day = ? AND mode = 'all'", updates)
    if updates:  # judge the days again
        await conn.execute("UPDATE model_state SET value_json = json_set(value_json, '$.expect_v', NULL) WHERE key = ?",
                           (reports_state_key,))
    await conn.execute("INSERT INTO model_state (key, value_json, updated_ts) VALUES (?, ?, ?)",
                       (BUILDING_HEAT_GAPS_MARKER, json.dumps({"completed": True, **stats}), time.time()))
    await conn.commit()
    return stats


def _stored_heat(heat: dict[str, float] | None) -> tuple[float | None, int]:
    return (round(heat["kwh"], 3), int(heat["s"])) if heat else (None, 0)


async def repair_midnight_heat(conn: Any, reports_state_key: str, *, tz: dt.tzinfo | None = None) -> dict[str, int]:
    """#698: transfer only verified midnight heat between reconstructed days.

    Each transfer needs raw data bracketing both days, an observed next
    sample across midnight, and an exact match to the original reconstructed
    kWh and seconds on both sides. Unproven intervals stay as written.
    """
    async with conn.execute(
        "SELECT 1 FROM model_state WHERE key = ?", (BUILDING_MIDNIGHT_REPAIR_MARKER,)
    ) as cur:
        if await cur.fetchone():
            return {"repaired_days": 0}
    raw = await _heat_samples(conn)
    transfers: list[tuple[str, str, float, float]] = []
    for start, duration, power, observed in _sample_heat(raw):
        day = _local_day(start, tz)
        midnight = day_start_ts(day, tz) + day_length_s(day, tz)
        after = start + duration - midnight
        if not observed or after <= 0.0:
            continue
        following = _local_day(midnight, tz)
        if raw[0]["ts"] >= day_start_ts(day, tz) or raw[-1]["ts"] <= midnight + day_length_s(following, tz):
            continue
        transfers.append((day, following, after, power * after / 3600.0))

    updates: list[tuple[str, float, str]] = []
    if transfers:
        old = _heat_totals(raw, split=False, tz=tz)
        async with conn.execute(
            "SELECT day, data_json FROM daily_stats WHERE mode = 'all' AND finalised = 1"
        ) as cur:
            stored = {r["day"]: json.loads(r["data_json"]) for r in await cur.fetchall()}
        async with conn.execute("SELECT key, value_json FROM model_state WHERE key LIKE 'runtime_acc.%'") as cur:
            runtime = {r["key"].split(".", 1)[1]: json.loads(r["value_json"]) for r in await cur.fetchall()}

        def matched(day: str) -> bool:
            data = stored.get(day) or {}
            live = (runtime.get(day) or {}).get("building") or {}
            return (bool(data.get("building_reconstructed")) and not live.get("heat_sh_s")
                    and not data.get("heat_off_s")
                    and (data.get("heat_sh_signed_kwh"), data.get("heat_sh_s", 0)) == _stored_heat(old.get(day)))

        deltas: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
        for day, following, seconds, kwh in transfers:
            if matched(day) and matched(following):
                deltas[day][0] -= kwh
                deltas[day][1] -= seconds
                deltas[following][0] += kwh
                deltas[following][1] += seconds

        for day, (kwh, seconds) in deltas.items():
            original = old.get(day) or {"kwh": 0.0, "s": 0.0}
            total_s = original["s"] + seconds
            corrected = _stored_heat({"kwh": original["kwh"] + kwh, "s": total_s} if total_s > 0 else None)
            if corrected != _stored_heat(old.get(day)):
                data = {**stored[day], "heat_sh_signed_kwh": corrected[0], "heat_sh_s": corrected[1]}
                updates.append((json.dumps(data, separators=(",", ":")), time.time(), day))

    stats = {"repaired_days": len(updates)}
    await conn.execute("SAVEPOINT building_midnight_heat")
    try:
        if updates:
            await conn.executemany(
                "UPDATE daily_stats SET data_json = ?, updated_ts = ? WHERE day = ? AND mode = 'all'", updates
            )
            # Preserve the invalidation if startup stops before rebuilding.
            await conn.execute(
                "UPDATE model_state SET value_json = json_set(value_json, '$.expect_v', NULL) WHERE key = ?",
                (reports_state_key,),
            )
        await conn.execute(
            "INSERT INTO model_state (key, value_json, updated_ts) VALUES (?, ?, ?)",
            (BUILDING_MIDNIGHT_REPAIR_MARKER, json.dumps({"completed": True, **stats}), time.time()),
        )
    except BaseException:
        await conn.execute("ROLLBACK TO building_midnight_heat")
        raise
    finally:
        await conn.execute("RELEASE building_midnight_heat")
    return stats


async def _room(conn: Any, tz: dt.tzinfo | None = None) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = defaultdict(lambda: {"sum": 0.0, "s": 0.0})
    async with conn.execute(
        "SELECT c.start_ts, c.end_ts, f.vector_json FROM cycles c "
        "JOIN features f ON f.cycle_id = c.id WHERE c.end_ts <= ? AND c.start_ts <= c.end_ts",
        (time.time(),),
    ) as cur:
        rows = await cur.fetchall()
    for r in rows:
        try:
            vec = json.loads(r["vector_json"])
            t_in = float(vec[_I_INDOOR])
        except (TypeError, ValueError, IndexError):
            continue
        if not INDOOR_RANGE[0] < t_in <= INDOOR_RANGE[1]:  # 0.0 = no room sensor
            continue
        t0, t1 = float(r["start_ts"]), float(r["end_ts"])
        while t0 < t1:  # spread the run over the days it covers
            day = _local_day(t0, tz)
            end = min(t1, day_start_ts(day, tz) + day_length_s(day, tz))
            if end <= t0:  # pragma: no cover - guard against a clock edge
                break
            out[day]["sum"] += t_in * (end - t0)
            out[day]["s"] += end - t0
            t0 = end
    return out


async def rebuild(conn: Any, *, tz: dt.tzinfo | None = None) -> dict[str, int]:
    """Merge rebuilt fields into the "all" day rows that have none yet."""
    raw = await _heat_samples(conn)
    heat, gaps, room = _heat_totals(raw, split=True, tz=tz), _heat_gaps(raw, tz), await _room(conn, tz)
    async with conn.execute("SELECT day, data_json FROM daily_stats WHERE mode = 'all'") as cur:
        rows = await cur.fetchall()
    updates: list[tuple[str, float, str]] = []
    for r in rows:
        data = json.loads(r["data_json"])
        if data.get("indoor_s") or data.get("heat_sh_s"):
            continue  # live values from the accumulator
        day = r["day"]
        h, t = heat.get(day), room.get(day)
        if not h and not t:
            continue
        data.update({
            "indoor_mean": round(t["sum"] / t["s"], 2) if t else None,
            "indoor_source": "cycles" if t else None,
            "indoor_s": int(t["s"]) if t else 0,
            "indoor_drift": None,
            "heat_sh_signed_kwh": round(h["kwh"], 3) if h else None,
            "heat_sh_s": int(h["s"]) if h else 0,
            **(_gap_fields(gaps.get(day)) if h else {}),
            "building_reconstructed": True,
        })
        updates.append((json.dumps(data, separators=(",", ":")), time.time(), day))
    await conn.executemany(
        "UPDATE daily_stats SET data_json = ?, updated_ts = ? WHERE day = ? AND mode = 'all'", updates
    )
    await conn.commit()
    return {"days": len(updates), "heat_days": len(heat), "room_days": len(room)}


def room_from_statistics(rows: Any, tz: dt.tzinfo | None = None) -> dict[str, dict[str, float]]:
    """Day means (time-weighted sum, seconds) from hourly statistics rows
    ({"start": ts or datetime, "mean": value}); days with fewer than
    ``ROOM_STATS_MIN_H`` hours are left out."""
    out: dict[str, dict[str, float]] = defaultdict(lambda: {"sum": 0.0, "s": 0.0})
    for r in rows or ():
        start, mean = r.get("start"), r.get("mean")
        ts = start.timestamp() if hasattr(start, "timestamp") else start
        if isinstance(mean, bool) or not isinstance(mean, (int, float)) or not isinstance(ts, (int, float)):
            continue
        if not INDOOR_RANGE[0] < float(mean) <= INDOOR_RANGE[1]:
            continue
        day = _local_day(float(ts), tz)
        # An hourly mean spanning a fractional local midnight cannot certify
        # either half-hour. Retain only complete local-day buckets.
        if float(ts) + 3600.0 > day_start_ts(day, tz) + day_length_s(day, tz):
            continue
        d = out[day]
        d["sum"] += float(mean) * 3600.0
        d["s"] += 3600.0
    return {k: v for k, v in out.items() if v["s"] >= ROOM_STATS_MIN_H * 3600.0}


# room values that a statistics mean replaces: none, or one rebuilt from the
# runs (only the run time, and from the sensor configured then) or an earlier
# fill (a room sensor changed since); live values of the accumulator stay
REPLACEABLE_ROOM = (None, "cycles", "statistics")
ROOM_FIELDS = ("indoor_mean", "indoor_source", "indoor_s", "indoor_drift")
HEAT_FIELDS = ("heat_sh_signed_kwh", "heat_sh_s", "heat_gap_s", "heat_gap_kwh")


def keep_rebuilt(new: dict[str, Any], old: Any) -> None:
    """#583: a day the report build makes again (not final yet) without live
    building values keeps the values rebuilt from history. Else the day the
    update was installed (no live accumulator yet) lost them at its next
    build, and the one-time rebuild never came back for it."""
    if not isinstance(old, dict):
        return
    kept = False
    if not new.get("heat_sh_s") and old.get("building_reconstructed") and old.get("heat_sh_s"):
        new.update({k: old[k] for k in HEAT_FIELDS if k in old})
        kept = True
    if not new.get("indoor_s") and old.get("indoor_s") and old.get("indoor_source") in REPLACEABLE_ROOM[1:]:
        new.update({k: old.get(k) for k in ROOM_FIELDS})
        kept = kept or bool(old.get("building_reconstructed"))
    elif new.get("indoor_source") == "controller" and old.get("indoor_source") == "statistics":
        new.update({k: old.get(k) for k in ROOM_FIELDS})  # the room sensor's history, not the unit's place
    if kept:
        new["building_reconstructed"] = True


async def fill_room(conn: Any, room: dict[str, dict[str, float]], *, replace_unit: bool = False) -> int:
    """Room means into the "all" day rows without a live room value; returns
    the days filled. ``replace_unit``: also over the unit's own reading (often
    a fixed 20.0), kept while no room sensor was set."""
    replaceable = REPLACEABLE_ROOM[1:] + (("controller",) if replace_unit else ())
    async with conn.execute("SELECT day, data_json FROM daily_stats WHERE mode = 'all'") as cur:
        rows = await cur.fetchall()
    updates: list[tuple[str, float, str]] = []
    for r in rows:
        data, t = json.loads(r["data_json"]), room.get(r["day"])
        if not t or (data.get("indoor_s") and data.get("indoor_source") not in replaceable):
            continue
        data.update({"indoor_mean": round(t["sum"] / t["s"], 2), "indoor_source": "statistics",
                     "indoor_s": int(t["s"]), "indoor_drift": None})
        updates.append((json.dumps(data, separators=(",", ":")), time.time(), r["day"]))
    await conn.executemany(
        "UPDATE daily_stats SET data_json = ?, updated_ts = ? WHERE day = ? AND mode = 'all'", updates
    )
    await conn.commit()
    return len(updates)
