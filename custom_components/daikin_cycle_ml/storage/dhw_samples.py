"""#651 phase 1: tank temperature series (one row per minute while a tank
is connected). Data migration v36 adds the table to existing databases;
rows older than the cycle retention are pruned with the cycles."""
from __future__ import annotations

import asyncio
import sqlite3
from asyncio import sleep
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any

import aiosqlite

from .safe_connection import is_busy as _busy
from . import dhw_history_journal as history_journal
from . import write_admission

# A rollup can hold the WAL writer for several seconds (#1457). Keep
# individual waits short for cancellation. Eight 100 ms busy waits plus
# 4.1 s of backoff stay within the shared connection's 5 s busy budget.
SAMPLE_RETRY_DELAYS_S = (0.05, 0.15, 0.30, 0.60, 1.0, 1.0, 1.0)
SAMPLE_BUSY_TIMEOUT_S = 0.1
SAMPLE_WRITE_BUDGET_S = 5.0

Sample = tuple[float, float, int]


class SampleBusy(sqlite3.OperationalError):
    """The live INSERT was rejected before a commit could be attempted."""


MIGRATION_MARKER = "data_migration_v36_completed"
BACKFILL_MARKER = "dhw_tank_backfill_completed"
HISTORY_OWNER_KEY = history_journal.OWNER_KEY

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
    if not had:
        await conn.execute(DDL)
    changed = await history_journal.ensure_schema(conn)
    if not had or changed:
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



async def insert_history(path: str, readings: Sequence[Sample], hourly: Sequence[Sample],
                         current: Callable[[], bool], *, owner: Mapping[str, Any] | None = None) -> tuple[int, int] | None:
    """Insert raw and reconstructed minutes atomically, preserving live values."""
    counts = await history_journal.write(path, (readings, hourly), current, owner=owner)
    return (counts[0], counts[1]) if counts is not None else None


async def restore_bound_history(path: str, rows: Sequence[Sample], current: Callable[[], bool], *, owner: Mapping[str, Any] | None = None) -> int | None:
    """Repair only while the same historical probe is still selected."""
    counts = await history_journal.write(path, (rows,), current, repair=True, owner=owner)
    return len(rows) if counts is not None else None


async def insert_live(
    path: str, row: Sample, on_commit: Callable[[list[Sample]], None],
    pending: list[Sample],
) -> None:
    """Store one live observation without borrowing the shared DB transaction."""
    deadline = asyncio.get_running_loop().time() + SAMPLE_WRITE_BUDGET_S
    gate = write_admission.for_path(path)
    try:
        async with asyncio.timeout(SAMPLE_WRITE_BUDGET_S):
            await gate.acquire()
    except TimeoutError as err:
        raise SampleBusy("database is locked: local writer admission timed out") from err
    try:
        async with aiosqlite.connect(path, timeout=SAMPLE_BUSY_TIMEOUT_S) as conn:
            # #1557: no full disk flush while this sample holds the write lock
            await conn.execute("PRAGMA synchronous = NORMAL")
            table = await history_journal.read_table(conn)
            try:
                accepted = await _execute_live_insert(conn, row, table, deadline)
            except sqlite3.OperationalError as err:
                if _busy(err):
                    raise SampleBusy(str(err)) from err
                raise
            restored: list[Sample] = []
            if pending:
                # Fill gaps and upgrade held rows with frozen observations.
                # A real persisted observation (including the current minute)
                # always wins over a retried copy.
                await conn.executemany(
                    "INSERT INTO dhw_tank_samples (ts, temp, flags) VALUES (?, ?, ?) "
                    "ON CONFLICT(ts) DO UPDATE SET temp=excluded.temp, flags=excluded.flags "
                    f"WHERE excluded.flags & 20 = 4 AND NOT EXISTS (SELECT 1 FROM {table} "
                    "WHERE ts=excluded.ts AND flags & 20 = 4)", pending)
                restored = await fetch(conn, min(row[0], min(s[0] for s in pending)))
            elif not accepted:
                # The incoming value was held/future-derived. Rebuild the
                # cache suffix from the retained observed row, not that value.
                restored = await fetch(conn, row[0])
            # Once COMMIT is submitted it can complete despite caller cancellation.
            # Finish that bounded operation and its cache update before unwinding.
            async def finish() -> None:
                await conn.commit()
                on_commit(restored)

            completion = asyncio.gather(finish(), return_exceptions=True)
            cancelled = False
            while not completion.done():
                try:
                    await asyncio.shield(completion)
                except asyncio.CancelledError:
                    # A second shutdown cancellation cannot interrupt COMMIT either.
                    cancelled = True
            if cancelled:
                raise asyncio.CancelledError
            (failure,) = completion.result()
            if isinstance(failure, BaseException):
                raise failure
    finally:
        gate.release()


async def _execute_live_insert(conn: aiosqlite.Connection, row: tuple[float, float, int], table: str,
                               deadline: float) -> bool:
    """Retry a rejected single-row write; an observed row outranks a held value."""
    ts, temp, flags = row
    args = (int(ts), temp, flags, int(ts), flags)
    # The predicate is part of the write transaction, not a racy prior read.
    # OBSERVED is 4 and HOURLY is 16: a direct observation is flags & 20 = 4.
    sql = ("INSERT OR REPLACE INTO dhw_tank_samples (ts, temp, flags) SELECT ?, ?, ? "
           f"WHERE NOT EXISTS (SELECT 1 FROM {table} WHERE ts = ? AND flags & 20 = 4 AND ? & 20 != 4)")
    clock = asyncio.get_running_loop().time
    def budget() -> float:
        remaining = deadline - clock() - SAMPLE_BUSY_TIMEOUT_S
        if remaining <= 0:
            raise SampleBusy("database is locked: live write budget exhausted")
        return remaining
    for delay in SAMPLE_RETRY_DELAYS_S:
        budget()
        try:
            cur = await conn.execute(sql, args)
        except sqlite3.OperationalError as err:
            # The low byte identifies the primary code (also covers
            # extended BUSY and LOCKED codes). Do not retry other errors.
            if not _busy(err):
                raise
            await sleep(min(delay, budget()))
        else:
            break
    else:
        budget()
        cur = await conn.execute(sql, args)
    accepted = bool(cur.rowcount != 0)
    await cur.close()
    return accepted


async def fetch(conn: Any, since: float, *, until: float | None = None) -> list[tuple[float, float, int]]:
    """Ordered tank history, optionally bounded by the observation cutoff."""
    table = await history_journal.read_table(conn)
    sql = f"SELECT ts, temp, flags FROM {table} WHERE ts >= ?"
    args = (int(since),) if until is None else (int(since), until)
    if until is not None:
        sql += " AND ts <= ?"  # indexed range, never scan later observations
    async with conn.execute(sql + " ORDER BY ts", args) as cur:
        return [(float(r[0]), float(r[1]), int(r[2])) for r in await cur.fetchall()]


async def last_at_or_above(conn: Any, temp: float, *, until: float | None = None) -> float | None:
    """Last genuine tank report at the threshold; a held/hourly value is not proof."""
    table = await history_journal.read_table(conn)
    async with conn.execute(f"SELECT MAX(ts) FROM {table} WHERE temp >= ? AND flags & 20 = 4 "
                            "AND (? IS NULL OR ts <= ?)", (temp, until, until)) as cur:
        row = await cur.fetchone()
    return float(row[0]) if row and row[0] is not None else None


async def unobserved_span(conn: Any) -> tuple[float, float] | None:
    """First and last minute without a genuine OBSERVED flag (4, not HOURLY 16): imported rows, and
    live rows from before that flag existed."""
    table = await history_journal.read_table(conn)
    async with conn.execute(f"SELECT MIN(ts), MAX(ts) FROM {table} WHERE flags & 20 != 4") as cur:
        first, last = await cur.fetchone()
    return None if first is None else (float(first), float(last))


async def drop_frozen(conn: Any, stuck_s: float) -> int:
    """#1530: remove unobserved rows that hold one value for ``stuck_s`` or
    longer. A real tank cools, so these are one stale value stretched out."""
    table = await history_journal.read_table(conn)
    cur = await conn.execute(
        # Group the full ordered history before dropping observed rows.
        # An observation or missing interval breaks the frozen stretch.
        "WITH ordered AS (SELECT ts, temp, (flags & 20 = 4) AS observed, "
        "LAG(ts) OVER w AS prior_ts, LAG(temp) OVER w AS prior_temp, "
        "LAG(flags & 20 = 4) OVER w AS prior_observed "
        f"FROM {table} WINDOW w AS (ORDER BY ts)), "
        "g AS (SELECT ts, temp, observed, SUM(CASE WHEN prior_ts IS NULL OR "
        "ts - prior_ts > 120 OR temp != prior_temp OR observed != prior_observed "
        "THEN 1 ELSE 0 END) OVER (ORDER BY ts) AS run FROM ordered), "
        "s AS (SELECT run FROM g WHERE observed = 0 GROUP BY run HAVING MAX(ts) - MIN(ts) >= ? "
        "AND COUNT(*) * 120 >= ?) "
        "DELETE FROM dhw_tank_samples WHERE ts IN (SELECT g.ts FROM g JOIN s ON g.run = s.run)",
        (stuck_s, stuck_s))
    await cur.close()
    async with conn.execute("SELECT changes()") as cur:       # rowcount is -1 after WITH
        (n,) = await cur.fetchone()
    await conn.commit()
    return int(n)


async def restore_history(conn: Any, rows: Iterable[Sample]) -> int:
    """Recorder readings into the table; a live observed row always wins, and
    an existing row keeps its own reheat and holiday flags. Replace the old
    hourly/observed provenance with that of the recorder reading."""
    data = [(int(ts), float(t), int(f)) for ts, t, f in rows]
    cur = await conn.executemany(
        "INSERT INTO dhw_tank_samples (ts, temp, flags) VALUES (?, ?, ?) ON CONFLICT(ts) DO UPDATE "
        "SET temp = excluded.temp, flags = (dhw_tank_samples.flags & ~20) | (excluded.flags & 20) "
        "WHERE dhw_tank_samples.flags & 20 != 4", data)
    await cur.close()
    await conn.commit()
    return len(data)


async def prune(conn: Any, before: float) -> int:
    async with conn.execute("SELECT 1 FROM dhw_tank_samples WHERE ts < ? LIMIT 1", (int(before),)) as cur:
        if await cur.fetchone() is None:
            return 0
    try:
        cur = await conn.execute("DELETE FROM dhw_tank_samples WHERE ts < ?", (int(before),))
    except sqlite3.OperationalError as err:
        if not _busy(err):
            raise
        return 0            # another writer was busy: the next round prunes
    n = cur.rowcount or 0
    await cur.close()
    await conn.commit()
    return int(n)


async def stats(conn: Any) -> dict[str, Any]:
    table = await history_journal.read_table(conn)
    async with conn.execute(f"SELECT COUNT(*), MIN(ts), MAX(ts) FROM {table}") as cur:
        n, first, last = await cur.fetchone()
    return {"rows": int(n), "first_ts": first, "last_ts": last}


async def heating_runs(conn: Any, since: float) -> list[tuple[float, float]]:
    """The finished space-heating runs that ended after ``since``."""
    async with conn.execute("SELECT start_ts, end_ts FROM cycles WHERE mode = 'heating' AND end_ts IS NOT NULL "
                            "AND end_ts >= ? ORDER BY start_ts", (since,)) as cur:
        return [(float(a), float(b)) for a, b in await cur.fetchall()]


async def dhw_runs(conn: Any, since: float) -> list[tuple[float, float, bool]]:
    """Hot-water runs (start, end, electric heater) from the cycles table:
    the reheats of the recorder backfill."""
    async with conn.execute(
        "SELECT start_ts, end_ts, buh_used FROM cycles WHERE mode = 'dhw' "
        "AND end_ts IS NOT NULL AND end_ts >= ? ORDER BY start_ts", (since,)
    ) as cur:
        return [(float(r[0]), float(r[1]), bool(r[2])) for r in await cur.fetchall()]


async def dhw_cycles(conn: Any, since: float, *, all_runs: bool = False,
                     until: float | None = None) -> list[dict[str, Any]]:
    """#642: hot-water runs with heat (kWh), COP and outdoor temperature.
    ``all_runs`` adds the short transient ones: their heat is in the tank too.
    ``until`` excludes a cycle whose recorded or calculated end is still future."""
    async with conn.execute(
        "SELECT start_ts, duration_s, thermal_kw_avg, cop_avg, outdoor_temp, buh_used FROM cycles "
        "WHERE mode = 'dhw' AND end_ts IS NOT NULL AND start_ts >= ? AND (? OR COALESCE(is_transient, 0) = 0) "
        "AND (? IS NULL OR (end_ts <= ? AND start_ts + COALESCE(duration_s, 0) <= ?)) "
        "ORDER BY start_ts", (since, all_runs, until, until, until)
    ) as cur:
        rows = await cur.fetchall()
    return [{"start_ts": float(r[0]), "end_ts": float(r[0]) + float(r[1] or 0),
             "kwh": float(r[2]) * float(r[1] or 0) / 3600.0 if r[2] is not None else None,
             "cop": r[3], "outdoor": r[4], "compressor_only": r[5] == 0} for r in rows]


async def meter_change(conn: Any, start: float, middle: float, end: float) -> float | None:
    """Previous minus recent DHW electricity from comparable, meter-backed weeks.

    Trapezoidal integration between adjacent pump reports within each run.
    Never extrapolate missing intervals or call this causal savings.
    """
    async with conn.execute(
        "SELECT c.start_ts,c.end_ts,s.ts,CASE WHEN s.power_basis='meter' AND s.power_w>0 "
        "AND s.is_transition_artifact=0 AND s.is_reconstructed=0 AND COALESCE(s.boiler_active,0)=0 "
        "AND c.is_reconstructed=0 AND NOT EXISTS (SELECT 1 FROM dhw_cop_meter_gaps g "
        "WHERE g.ts BETWEEN c.start_ts AND c.end_ts) THEN s.power_w ELSE 0 END "
        "FROM cycles c LEFT JOIN cop_samples s ON s.ts BETWEEN c.start_ts AND c.end_ts AND s.mode='dhw' "
        "WHERE c.mode='dhw' AND c.start_ts<? AND (c.end_ts IS NULL OR c.end_ts>?) "
        "ORDER BY c.start_ts,s.ts", (end, start)
    ) as cur:
        rows = await cur.fetchall()
    energy = [0.0, 0.0]
    previous: tuple[float, float] | None = None
    covered = 0.0
    run = -1.0
    run_end = -1.0
    for first, last, ts, watts in rows:
        index = int(first >= middle)
        if (ts is None or last is None or first < start or last > (end if index else middle)
                or last <= first or not 0 < watts <= 100000):
            return None
        if first != run:
            if first < run_end or ts - first > 300 or covered < 0.9 * (run_end - run):
                return None
            previous = None
            covered = 0.0
            run, run_end = first, last
        if previous is not None:
            seconds = ts - previous[0]
            if not 0 < seconds <= 360:
                return None
            covered += seconds
            energy[index] += (watts + previous[1]) * seconds / 7200000
        previous = ts, watts
    if not all(energy) or covered < 0.9 * (run_end - run):
        return None
    return round(energy[0] - energy[1], 2)
