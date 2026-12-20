"""#651 phase 1: tank temperature series (one row per minute while a tank
is connected). Data migration v36 adds the table to existing databases;
rows older than the cycle retention are pruned with the cycles."""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any

MIGRATION_MARKER = "data_migration_v36_completed"
BACKFILL_MARKER = "dhw_tank_backfill_completed"

DDL = (
    "CREATE TABLE IF NOT EXISTS dhw_tank_samples ("
    "ts INTEGER PRIMARY KEY, temp REAL NOT NULL, flags INTEGER NOT NULL DEFAULT 0)"
)


async def migrate_v36(conn: Any) -> bool:
    """Create the table on a database from before #651; True when it was
    missing. Idempotent (CREATE ... IF NOT EXISTS)."""
    async with conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='dhw_tank_samples'"
    ) as cur:
        had = await cur.fetchone() is not None
    await conn.execute(DDL)
    await conn.commit()
    return not had


async def insert(conn: Any, rows: Iterable[tuple[float, float, int]], *, preserve_existing: bool = False) -> int:
    data = [(int(ts), float(t), int(f)) for ts, t, f in rows]
    if not data:
        return 0
    policy = "IGNORE" if preserve_existing else "REPLACE"
    cur = await conn.executemany(
        f"INSERT OR {policy} INTO dhw_tank_samples (ts, temp, flags) VALUES (?, ?, ?)", data)
    n = cur.rowcount
    await cur.close()
    await conn.commit()
    return int(n)


async def fetch(conn: Any, since: float) -> list[tuple[float, float, int]]:
    async with conn.execute(
        "SELECT ts, temp, flags FROM dhw_tank_samples WHERE ts >= ? ORDER BY ts", (int(since),)
    ) as cur:
        return [(float(r[0]), float(r[1]), int(r[2])) for r in await cur.fetchall()]


async def last_at_or_above(conn: Any, temp: float) -> float | None:
    """#642: when the tank last read ``temp`` °C or more (legionella)."""
    async with conn.execute("SELECT MAX(ts) FROM dhw_tank_samples WHERE temp >= ?", (temp,)) as cur:
        row = await cur.fetchone()
    return float(row[0]) if row and row[0] is not None else None


async def prune(conn: Any, before: float) -> int:
    cur = await conn.execute("DELETE FROM dhw_tank_samples WHERE ts < ?", (int(before),))
    n = cur.rowcount or 0
    await cur.close()
    await conn.commit()
    return int(n)


async def stats(conn: Any) -> dict[str, Any]:
    async with conn.execute("SELECT COUNT(*), MIN(ts), MAX(ts) FROM dhw_tank_samples") as cur:
        n, first, last = await cur.fetchone()
    return {"rows": int(n), "first_ts": first, "last_ts": last}


async def dhw_runs(conn: Any, since: float) -> list[tuple[float, float, bool]]:
    """Hot-water runs (start, end, electric heater) from the cycles table:
    the reheats of the recorder backfill."""
    async with conn.execute(
        "SELECT start_ts, end_ts, buh_used FROM cycles WHERE mode = 'dhw' "
        "AND end_ts IS NOT NULL AND end_ts >= ? ORDER BY start_ts", (since,)
    ) as cur:
        return [(float(r[0]), float(r[1]), bool(r[2])) for r in await cur.fetchall()]


async def dhw_cycles(conn: Any, since: float) -> list[dict[str, Any]]:
    """#642: hot-water runs with heat (kWh), COP and outdoor temperature."""
    async with conn.execute(
        "SELECT start_ts, duration_s, thermal_kw_avg, cop_avg, outdoor_temp, buh_used FROM cycles "
        "WHERE mode = 'dhw' AND end_ts IS NOT NULL AND start_ts >= ? AND COALESCE(is_transient, 0) = 0 "
        "ORDER BY start_ts", (since,)
    ) as cur:
        rows = await cur.fetchall()
    return [{"start_ts": float(r[0]), "end_ts": float(r[0]) + float(r[1] or 0),
             "kwh": float(r[2]) * float(r[1] or 0) / 3600.0 if r[2] is not None else None,
             "cop": r[3], "outdoor": r[4], "compressor_only": r[5] == 0} for r in rows]
