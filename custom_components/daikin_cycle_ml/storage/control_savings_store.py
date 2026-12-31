"""#652 phase 1: the ``control_savings`` table (one row per controller and day).

Created by data migration v37 on a database from before #652.
"""
from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from typing import Any

MIGRATION_MARKER = "data_migration_v37_completed"

DDL = (
    "CREATE TABLE IF NOT EXISTS control_savings ("
    "day TEXT NOT NULL, controller TEXT NOT NULL, blueprint TEXT, role TEXT, "
    "kwh_delta REAL, cost_delta REAL, method TEXT NOT NULL, confidence TEXT, "
    "actions INTEGER NOT NULL DEFAULT 0, followed INTEGER NOT NULL DEFAULT 0, "
    "share REAL, data_json TEXT, PRIMARY KEY (day, controller))"
)
COLUMNS = ("day", "controller", "blueprint", "role", "kwh_delta", "cost_delta", "method", "confidence",
           "actions", "followed", "share")


async def exists(conn: Any) -> bool:
    """Read-only table discovery; callers that display data never migrate."""
    async with conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='control_savings'"
    ) as cur:
        return await cur.fetchone() is not None


async def migrate_v37(conn: Any) -> bool:
    """Create the table on a database from before #652; True when it was
    missing. Idempotent (CREATE ... IF NOT EXISTS)."""
    # Already migrated: do not upgrade a shared WAL read snapshot into a
    # schema writer on every savings calculation (#1975).
    if await exists(conn):
        return False
    await conn.execute(DDL)
    await conn.commit()
    return True


async def upsert(conn: Any, rows: Iterable[Mapping[str, Any]]) -> int:
    """Write rows; the keys outside the columns go to ``data_json``."""
    data = [(*(r.get(c) for c in COLUMNS),
             json.dumps({k: v for k, v in r.items() if k not in COLUMNS}, separators=(",", ":")))
            for r in rows]
    if not data:
        return 0
    await conn.executemany(
        f"INSERT OR REPLACE INTO control_savings ({','.join(COLUMNS)}, data_json) "
        f"VALUES ({','.join('?' * (len(COLUMNS) + 1))})", data)
    await conn.commit()
    return len(data)


async def fetch(conn: Any, first_day: str, last_day: str) -> list[dict[str, Any]]:
    async with conn.execute(
        f"SELECT {','.join(COLUMNS)}, data_json FROM control_savings WHERE day >= ? AND day <= ? "
        "ORDER BY day, controller", (first_day, last_day)) as cur:
        rows = await cur.fetchall()
    return [{**json.loads(r[-1] or "{}"), **dict(zip(COLUMNS, r[:-1], strict=True))} for r in rows]


async def days(conn: Any) -> set[str]:
    async with conn.execute("SELECT DISTINCT day FROM control_savings") as cur:
        return {r[0] for r in await cur.fetchall()}


async def stats(conn: Any) -> dict[str, Any]:
    async with conn.execute("SELECT COUNT(*), MIN(day), MAX(day), COUNT(DISTINCT controller) "
                            "FROM control_savings") as cur:
        n, first, last, ctrls = await cur.fetchone()
    return {"rows": int(n), "first_day": first, "last_day": last, "controllers": int(ctrls)}
