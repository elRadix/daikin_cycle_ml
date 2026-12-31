"""Quarantine history writes until the selected probe survives canonical COMMIT.

The legacy three-column tank table is unchanged. The pending journal keeps
preimages visible to DCM readers and compensates only still-owned writes.
A later INSERT/UPDATE/DELETE (even an identical live observation) removes
ownership. An unresolved batch is recovered before restart exposes readers.
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any, TypeVar
from uuid import uuid4

import aiosqlite

Sample = tuple[float, float, int]
_T = TypeVar("_T")
_ACTIVE: dict[str, asyncio.Event] = {}
OWNER_KEY = "dhw_history_owner_v1"

JOURNAL = (
    "CREATE TABLE IF NOT EXISTS dhw_history_pending ("
    "ts INTEGER PRIMARY KEY, prior_temp REAL, prior_flags INTEGER, "
    "batch TEXT NOT NULL, written_temp REAL NOT NULL, written_flags INTEGER NOT NULL, "
    "CHECK ((prior_temp IS NULL) = (prior_flags IS NULL)))"
)
VIEW = (
    "CREATE VIEW IF NOT EXISTS dhw_tank_samples_visible AS "
    "SELECT s.ts, CASE WHEN p.ts IS NULL THEN s.temp ELSE p.prior_temp END AS temp, "
    "CASE WHEN p.ts IS NULL THEN s.flags ELSE p.prior_flags END AS flags "
    "FROM dhw_tank_samples s LEFT JOIN dhw_history_pending p USING(ts) "
    "WHERE p.ts IS NULL OR p.prior_temp IS NOT NULL"
)
TRIGGERS = tuple(
    f"CREATE TRIGGER IF NOT EXISTS dhw_history_pending_{action.lower()} "
    f"AFTER {action} ON dhw_tank_samples BEGIN "
    f"DELETE FROM dhw_history_pending WHERE ts={origin}.ts; END"
    for action, origin in (("INSERT", "NEW"), ("UPDATE", "OLD"), ("DELETE", "OLD"))
)


async def ensure_schema(conn: aiosqlite.Connection) -> bool:
    """Version 36 remains a three-column table; add only quarantine metadata."""
    async with conn.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE name IN ("
        "'dhw_history_pending','dhw_tank_samples_visible','dhw_history_pending_insert',"
        "'dhw_history_pending_update','dhw_history_pending_delete')"
    ) as cur:
        row = await cur.fetchone()
    if row is not None and row[0] == 5:
        return False
    await conn.execute(JOURNAL)
    await conn.execute(VIEW)
    for sql in TRIGGERS:
        await conn.execute(sql)
    return True


async def read_table(conn: aiosqlite.Connection) -> str:
    """Legacy DDL-only callers remain supported; incomplete quarantine fails closed."""
    async with conn.execute(
        "SELECT name FROM sqlite_master WHERE name IN ("
        "'dhw_history_pending','dhw_tank_samples_visible','dhw_history_pending_insert',"
        "'dhw_history_pending_update','dhw_history_pending_delete')"
    ) as cur:
        names = {row[0] for row in await cur.fetchall()}
    if not names:
        return "dhw_tank_samples"
    if names == {"dhw_history_pending", "dhw_tank_samples_visible", "dhw_history_pending_insert",
                 "dhw_history_pending_update", "dhw_history_pending_delete"}:
        return "dhw_tank_samples_visible"
    raise sqlite3.DatabaseError("incomplete DHW history quarantine schema")


async def recover_pending(conn: aiosqlite.Connection, *, path: str | None = None) -> None:
    """Called before database readers start; no writes for an ordinary startup."""
    # Reload must not recover a batch still owned by an older active task.
    if path is not None and (active := _ACTIVE.get(path)) is not None:
        await asyncio.wait_for(active.wait(), timeout=10.0)
    async with conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='dhw_history_pending'"
    ) as cur:
        if await cur.fetchone() is None:
            return
    async with conn.execute("SELECT 1 FROM dhw_history_pending LIMIT 1") as cur:
        if await cur.fetchone() is None:
            return
    await _finish(conn, None, accept=False)


async def _finish(conn: aiosqlite.Connection, batch: str | None, *, accept: bool,
                  owner: Mapping[str, Any] | None = None) -> bool:
    """Publish or restore only this batch's still-owned rows atomically."""
    await conn.execute("BEGIN IMMEDIATE")
    try:
        if accept and owner is not None:
            async with conn.execute("SELECT value_json FROM model_state WHERE key=?", (OWNER_KEY,)) as cur:
                old = await cur.fetchone()
            if old is not None:
                saved = json.loads(old[0])
                accept = (isinstance(saved, dict) and saved.get("probe") == owner.get("probe")
                          and saved.get("entity") == owner.get("entity")
                          and saved.get("attribute") == owner.get("attribute"))
            if accept:
                # The receipt and visibility transition are one durable COMMIT.
                await conn.execute(
                    "INSERT OR IGNORE INTO model_state(key,value_json,updated_ts) VALUES(?,?,?)",
                    (OWNER_KEY, json.dumps(dict(owner)), time.time()),
                )
        if not accept:
            # Snapshot before trigger-driven invalidation on the actual restore.
            await conn.execute(
                "CREATE TEMP TABLE dhw_history_recovery AS SELECT p.* "
                "FROM dhw_history_pending p JOIN dhw_tank_samples s USING(ts) "
                "WHERE (? IS NULL OR p.batch=?) "
                "AND s.temp=p.written_temp AND s.flags=p.written_flags", (batch, batch),
            )
            await conn.execute(
                "DELETE FROM dhw_tank_samples WHERE ts IN "
                "(SELECT ts FROM dhw_history_recovery WHERE prior_temp IS NULL)"
            )
            await conn.execute(
                "INSERT OR REPLACE INTO dhw_tank_samples(ts,temp,flags) "
                "SELECT ts,prior_temp,prior_flags FROM dhw_history_recovery "
                "WHERE prior_temp IS NOT NULL"
            )
            await conn.execute("DROP TABLE dhw_history_recovery")
        await conn.execute(
            "DELETE FROM dhw_history_pending WHERE ? IS NULL OR batch=?", (batch, batch)
        )
        await conn.commit()
        return accept
    except (Exception, asyncio.CancelledError):
        await conn.rollback()
        raise


async def _settle(awaitable: Awaitable[_T]) -> tuple[_T, bool]:
    """A cancelled SQLite COMMIT can still succeed; wait for its real outcome."""
    task = asyncio.ensure_future(awaitable)
    cancelled = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled = True
    return task.result(), cancelled


async def _disposition(path: str, batch: str, *, accept: bool, owner: Mapping[str, Any] | None = None) -> bool:
    async with aiosqlite.connect(path, timeout=5.0) as writer:
        await writer.execute("PRAGMA synchronous = NORMAL")
        return await _finish(writer, batch, accept=accept, owner=owner)


async def _stage(
    writer: aiosqlite.Connection,
    batches: Sequence[Sequence[Sample]], batch: str, *, repair: bool,
) -> list[int]:
    """Freeze eligibility and prior values under the private writer lock."""
    await writer.execute(
        "CREATE TEMP TABLE dhw_history_stage(ts INTEGER PRIMARY KEY,temp REAL NOT NULL,flags INTEGER NOT NULL,lane INTEGER NOT NULL)"
    )
    sql = "INSERT OR IGNORE INTO dhw_history_stage VALUES(?,?,?,?)"
    if repair:
        sql = (
            "INSERT INTO dhw_history_stage VALUES(?,?,?,?) ON CONFLICT(ts) DO UPDATE "
            "SET temp=excluded.temp,flags=(dhw_history_stage.flags & ~20) | (excluded.flags & 20) "
            "WHERE dhw_history_stage.flags & 20 != 4"
        )
    for lane, rows in enumerate(batches):
        await writer.executemany(
            sql,
            [(int(ts), float(temp), int(flags), lane) for ts, temp, flags in rows],
        )
    await writer.execute(
        "CREATE TEMP TABLE dhw_history_eligible AS "
        "SELECT q.ts,s.temp AS prior_temp,s.flags AS prior_flags,q.temp AS written_temp, "
        "CASE WHEN s.ts IS NULL THEN q.flags ELSE (s.flags & ~20) | (q.flags & 20) END AS written_flags, "
        "q.lane FROM dhw_history_stage q LEFT JOIN dhw_tank_samples s USING(ts) "
        "WHERE s.ts IS NULL OR (? AND s.flags & 20 != 4)", (repair,),
    )
    async with writer.execute(
        "SELECT lane,COUNT(*) FROM dhw_history_eligible GROUP BY lane"
    ) as cur:
        counts = dict(await cur.fetchall())
    await writer.execute(
        "INSERT OR REPLACE INTO dhw_tank_samples(ts,temp,flags) "
        "SELECT ts,written_temp,written_flags FROM dhw_history_eligible"
    )
    # Triggers invalidate *previous* ownership. Record this batch only after
    # actual canonical writes, before the same durable transaction commits.
    await writer.execute(
        "INSERT INTO dhw_history_pending "
        "SELECT ts,prior_temp,prior_flags,?,written_temp,written_flags FROM dhw_history_eligible", (batch,),
    )
    return [int(counts.get(lane, 0)) for lane in range(len(batches))]


async def write(
    path: str, batches: Sequence[Sequence[Sample]], current: Callable[[], bool], *, repair: bool = False,
    owner: Mapping[str, Any] | None = None,
) -> list[int] | None:
    """Commit canonical rows as quarantined; validate only after actual COMMIT."""
    if not current() or path in _ACTIVE:
        return None
    if not any(batches):
        return [0] * len(batches)
    active = _ACTIVE[path] = asyncio.Event()
    batch = uuid4().hex
    try:
        async with aiosqlite.connect(path, timeout=5.0) as writer:
            await writer.execute("PRAGMA synchronous = NORMAL")
            # A prior failed cleanup leaves its rows hidden. Retry recovery
            # before starting a new batch, never recover an active import.
            await recover_pending(writer)
            await writer.execute("BEGIN IMMEDIATE")
            try:
                counts = await _stage(writer, batches, batch, repair=repair)
                if not current():
                    await writer.rollback()
                    return None
                _, cancelled = await _settle(writer.commit())
            except (Exception, asyncio.CancelledError):
                await writer.rollback()
                raise
            try:
                accept = not cancelled and current()
            except (Exception, asyncio.CancelledError):
                await _settle(_disposition(path, batch, accept=False))
                raise
            # Actual data COMMIT has completed. Metadata publication is a
            # later visibility step, not a substitute for that source check.
            published, finish_cancelled = await _settle(_disposition(path, batch, accept=accept, owner=owner if any(counts) else None))
            if cancelled or finish_cancelled:
                raise asyncio.CancelledError
            # Source may switch after the canonical rows were validated but
            # while publication metadata was committed. Keep those already
            # valid observations, but never complete the replacement's import.
            return counts if published and current() else None
    finally:
        _ACTIVE.pop(path, None)
        active.set()
