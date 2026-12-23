"""#1570: correct the COP of hot-water runs of which part was not measured, once.

An idle backup-heater meter that reads below zero stopped the COP samples.
The run kept the average of the samples before that: the first, cooler and
more efficient part. The energy counters did run on, so when the run is
(nearly) all the hot water of its day, the day's heat and electricity give
its COP. Otherwise the COP is unknown and removed.
"""
from __future__ import annotations

import json
from typing import Any

from homeassistant.util import dt as dt_util

MARKER = "data_migration_dhw_partial_cop_v1_completed"
SAMPLE_S = 330.0          # time between two COP samples
MIN_COVERAGE = 0.7
MIN_SHARE = 0.9           # of the day's hot-water heat
MAX_COP = 10.0


def _day_cop(raw: str | None, heat_kwh: float) -> float | None:
    data = json.loads(raw) if raw else None
    if not isinstance(data, dict):
        return None
    heat, power = data.get("th_kwh"), data.get("el_kwh")
    if not isinstance(heat, (int, float)) or not isinstance(power, (int, float)) or heat <= 0 or power <= 0:
        return None
    cop = heat / power
    return round(cop, 2) if heat_kwh >= MIN_SHARE * heat and 1 <= cop <= MAX_COP else None


async def repair(conn: Any) -> dict[str, int]:
    """Runs corrected from the day's energy, and runs left without a COP."""
    async with conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'") as cur:
        tables = {r[0] for r in await cur.fetchall()}
    if not {"cycles", "cop_samples", "dhw_cop_meter_gaps", "daily_stats"} <= tables:
        return {"corrected": 0, "cleared": 0}
    async with conn.execute(
        "SELECT c.id, c.start_ts, c.duration_s, c.thermal_kw_avg, "
        "(SELECT COUNT(*) FROM cop_samples s WHERE s.mode = 'dhw' AND s.ts BETWEEN c.start_ts AND c.end_ts) "
        "FROM cycles c WHERE c.mode = 'dhw' AND c.cop_avg IS NOT NULL AND c.end_ts IS NOT NULL "
        "AND COALESCE(c.buh_used, 0) = 0 AND EXISTS "
        "(SELECT 1 FROM dhw_cop_meter_gaps g WHERE g.ts BETWEEN c.start_ts AND c.end_ts)"
    ) as cur:
        rows = await cur.fetchall()
    updates: list[tuple[float | None, int]] = []
    for cycle_id, start, seconds, kw, samples in rows:
        if not seconds or samples * SAMPLE_S >= MIN_COVERAGE * seconds:
            continue
        day = dt_util.as_local(dt_util.utc_from_timestamp(float(start))).date().isoformat()
        async with conn.execute("SELECT data_json FROM daily_stats WHERE day = ? AND mode = 'dhw'", (day,)) as cur:
            found = await cur.fetchone()
        updates.append((_day_cop(found[0] if found else None, float(kw or 0) * seconds / 3600.0), cycle_id))
    await conn.executemany("UPDATE cycles SET cop_avg = ? WHERE id = ?", updates)
    await conn.commit()
    corrected = sum(cop is not None for cop, _ in updates)
    return {"corrected": corrected, "cleared": len(updates) - corrected}
