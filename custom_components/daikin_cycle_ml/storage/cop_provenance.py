"""#1222: where a COP sample's electrical power comes from and whether it was steady.

``power_basis``: ``meter`` (the configured power sensor reported it) or
``from_cop`` (heat / COP, so not independent of the COP). NULL: unknown.

``power_stability``: ``similar_endpoints`` (this and the previous sample's
meter readings are fresh, independently reported and one sample interval
apart, and differ by at most 10 %), ``step``
(they differ by more) or ``unknown``. Endpoints only, never proof of
continuous stability. NULL on rows stored before data migration v38.

The legacy ``power_stable`` column is kept for history. Before v38 the
source path stored 1 for every sample, so it never qualifies a row.
"""
from __future__ import annotations

import math
import sqlite3
from typing import Any

from ..const import COP_SAMPLE_INTERVAL_S

MIGRATION_MARKER = "data_migration_v38_completed"
COLUMNS = (("power_basis", "TEXT"), ("power_stability", "TEXT"))
STEP_SHARE = 0.10
# Extra time a sample may arrive late and still pair with the previous one.
PAIR_SLACK_S = 60.0

# Water-side heat measured on this sample (flow and a positive heating-side dT).
INDEPENDENT_HEAT = "flow_lmin > 0 AND thermal_kw > 0"
# Metered power with similar readings at both ends of the sample interval.
STEADY_METER = "power_basis = 'meter' AND power_stability = 'similar_endpoints'"


def _positive(value: Any) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value) and value > 0)


def classify(meter_w: Any, derived_w: Any, now: float,
             previous: tuple[float, float] | None) -> tuple[str | None, str]:
    """(power_basis, power_stability) of one sample.

    ``previous`` is (ts, meter W) of the last stored sample with a meter
    reading. The caller verifies distinct, fresh reports from the same meter.
    Only an adjacent sample can show a step or similar endpoints."""
    if not _positive(meter_w):
        return ("from_cop" if _positive(derived_w) else None), "unknown"
    if previous is None:
        return "meter", "unknown"
    ts, before = previous
    if not COP_SAMPLE_INTERVAL_S <= now - ts <= COP_SAMPLE_INTERVAL_S + PAIR_SLACK_S or not _positive(before):
        return "meter", "unknown"
    return "meter", ("step" if abs(float(meter_w) - before) > STEP_SHARE * before else "similar_endpoints")


async def add_columns(conn: Any) -> int:
    """Add the provenance columns where missing; existing rows stay NULL (unknown)."""
    async with conn.execute("PRAGMA table_info(cop_samples)") as cur:
        existing = {row[1] for row in await cur.fetchall()}
    added = 0
    for name, decl in COLUMNS:
        if name not in existing:
            await conn.execute(f"ALTER TABLE cop_samples ADD COLUMN {name} {decl}")
            added += 1
    return added


async def migrate_v38(db: Any) -> dict[str, Any]:
    """Data migration v38: older samples keep their values; their power basis
    and stability are unknown. Marker ``data_migration_v38_completed``."""
    marker = await db.async_get_model_state(MIGRATION_MARKER)
    if isinstance(marker, dict) and marker.get("completed"):
        return {"skipped": 1}
    await db.async_ensure_cop_samples_table()
    conn = db._require()
    added = await add_columns(conn)
    async with conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(power_stable = 1), 0) FROM cop_samples WHERE power_stability IS NULL"
    ) as cur:
        row = await cur.fetchone()
    await conn.commit()
    stats = {"columns_added": added, "unknown_rows": int(row[0]),
             "legacy_power_stable_rows": int(row[1]), "completed": True}
    await db.async_set_model_state(MIGRATION_MARKER, stats)
    return stats


async def summary(conn: Any) -> dict[str, Any]:
    """Diagnostics: sample counts per power basis and stability (NULL = unknown)."""
    try:
        async with conn.execute(
            "SELECT COALESCE(power_basis, 'unknown'), COALESCE(power_stability, 'unknown'), COUNT(*) "
            "FROM cop_samples GROUP BY 1, 2 ORDER BY 1, 2"
        ) as cur:
            rows = await cur.fetchall()
    except sqlite3.Error as err:
        return {"error": type(err).__name__}
    return {f"{basis}/{stability}": int(n) for basis, stability, n in rows}
