"""Local defrost incidence for comparable heating cycles, never an equipment control."""
from __future__ import annotations

import math
import sqlite3
from collections import defaultdict
from typing import Any


def estimate(rows: list[tuple[float, int]], forecast: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Newest first. Reserve the newest quarter for comparison against a constant rate."""
    training: dict[int, list[int]] = defaultdict(list)
    recent: dict[int, list[int]] = defaultdict(list)
    cutoff = len(rows) // 4
    for i, (outdoor, event) in enumerate(rows):
        (recent if i < cutoff else training)[math.floor(outdoor / 2)].append(event)
    # Use one chronological split across all weather bands to prevent lookahead.
    supported = {k for k, v in training.items() if len(v) >= 30 and len(recent[k]) >= 10}
    if len(supported) < 2:
        return []
    baseline = sum(map(sum, training.values())) / sum(map(len, training.values()))
    scores = {}
    for band in supported:
        validation = recent[band]
        rate = sum(training[band]) / len(training[band])
        gain = sum((baseline-y)**2 - (rate-y)**2 for y in validation) / len(validation)
        if gain > 0 and abs(rate - sum(validation)/len(validation)) <= .15:
            scores[band] = {"cycle_fraction": round(rate, 3), "training": len(training[band]),
                            "holdout": len(validation), "brier_gain": round(gain, 5)}
    return [{"ts": point["ts"], **scores[band]} for point in forecast
            if point.get("src") == "forecast" and type(point.get("v")) in (float, int)
            and math.isfinite(point["v"]) and (band := math.floor(point["v"]/2)) in scores]


async def read(conn: Any, plan: dict[str, Any], now: float) -> list[dict[str, Any]]:
    """Do not count unavailable defrost measurements as negatives or old runs as current."""
    weather = (plan.get("input_freshness") or {}).get("weather") or {}
    if weather.get("status") in ("cached", "partial", "unavailable") or not plan.get("t_out"):
        return []
    try:
        async with conn.execute(
            "SELECT outdoor_temp, defrost_used FROM cycles WHERE start_ts >= ? AND end_ts <= ? "
            "AND mode = 'heating' AND end_ts - start_ts BETWEEN 1800 AND 3600 "
            "AND typeof(outdoor_temp) IN ('integer','real') AND outdoor_temp BETWEEN -30 AND 20 "
            "AND defrost_used IN (0,1) AND defrost_s BETWEEN 0 AND end_ts - start_ts "
            "AND (defrost_s > 0) = defrost_used AND is_reconstructed = 0 AND is_transient = 0 "
            "AND is_run_segment = 0 AND parent_cycle_id IS NULL AND buh_used = 0 "
            "AND boiler_heat_samples = 0 ORDER BY start_ts DESC LIMIT 2000", (now-90*86400, now),
        ) as cursor:
            rows = await cursor.fetchall()
    except sqlite3.OperationalError:
        # Legacy databases without explicit measurement durations stay unscored.
        return []
    return estimate(rows, plan["t_out"])
