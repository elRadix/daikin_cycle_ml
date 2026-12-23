"""#1570: correct the COP of a hot-water run of which part was not measured, once.

A rejected backup-heater reading stops the COP samples, so the run kept the
average of the samples before that: the first, cooler and more efficient part.
The energy counters did run on. The day's heat and electricity are those of
the run only when it is the day's one hot-water run, lies within that day, is
all of its heat, and the backup heater is known to have been off. Every other
run keeps its value. The marker keeps the values from before.
"""
from __future__ import annotations

import json
from typing import Any

from homeassistant.util import dt as dt_util

MARKER = "data_migration_dhw_partial_cop_v1_completed"
SAMPLE_S = 330.0          # time between two COP samples
MIN_COVERAGE = 0.7
HEAT_MATCH = 0.05         # the run's heat against the day's hot-water heat
MAX_COP = 10.0


def _day_cop(raw: str | None, heat_kwh: float) -> float | None:
    data = json.loads(raw) if raw else None
    if not isinstance(data, dict):
        return None
    heat, power = data.get("th_kwh"), data.get("el_kwh")
    if not isinstance(heat, (int, float)) or not isinstance(power, (int, float)) or heat <= 0 or power <= 0:
        return None
    cop = heat / power
    return round(cop, 2) if abs(heat_kwh - heat) <= HEAT_MATCH * heat and 1 <= cop <= MAX_COP else None


def _day(ts: float) -> str:
    return dt_util.as_local(dt_util.utc_from_timestamp(ts)).date().isoformat()


async def repair(conn: Any) -> dict[str, Any]:
    """The runs corrected from the energy of their day: id, old and new COP."""
    async with conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'") as cur:
        tables = {r[0] for r in await cur.fetchall()}
    if not {"cycles", "cop_samples", "dhw_cop_meter_gaps", "daily_stats"} <= tables:
        return {"corrected": []}
    async with conn.execute(
        "SELECT c.id, c.start_ts, c.end_ts, c.duration_s, c.thermal_kw_avg, c.cop_avg, "
        "(SELECT COUNT(*) FROM cop_samples s WHERE s.mode = 'dhw' AND s.ts BETWEEN c.start_ts AND c.end_ts) "
        "FROM cycles c WHERE c.mode = 'dhw' AND c.cop_avg IS NOT NULL AND c.end_ts IS NOT NULL "
        "AND c.buh_used = 0 AND EXISTS "
        "(SELECT 1 FROM dhw_cop_meter_gaps g WHERE g.ts BETWEEN c.start_ts AND c.end_ts)"
    ) as cur:
        rows = await cur.fetchall()
    corrected: list[dict[str, Any]] = []
    for cycle_id, start, end, seconds, kw, before, samples in rows:
        day = _day(float(start))
        if not seconds or samples * SAMPLE_S >= MIN_COVERAGE * seconds or _day(float(end)) != day:
            continue
        async with conn.execute(
            "SELECT start_ts, COALESCE(end_ts, start_ts) FROM cycles WHERE mode = 'dhw' AND id != ? "
            "AND start_ts < ? AND COALESCE(end_ts, start_ts) > ?",
            (cycle_id, float(start) + 2 * 86400, float(start) - 2 * 86400),
        ) as cur:
            others = await cur.fetchall()
        if any(_day(float(a)) <= day <= _day(float(b)) for a, b in others):
            continue
        async with conn.execute("SELECT data_json FROM daily_stats WHERE day = ? AND mode = 'dhw'", (day,)) as cur:
            found = await cur.fetchone()
        cop = _day_cop(found[0] if found else None, float(kw or 0) * seconds / 3600.0)
        if cop is not None:
            corrected.append({"id": cycle_id, "before": before, "after": cop})
    await conn.executemany("UPDATE cycles SET cop_avg = ? WHERE id = ?", [(r["after"], r["id"]) for r in corrected])
    await conn.commit()
    return {"corrected": corrected}
