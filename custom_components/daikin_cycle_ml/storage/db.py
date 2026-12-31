"""SQLite persistence for Daikin Cycle ML (Batch 6a). Pure Python."""
from __future__ import annotations

import asyncio
import contextlib
import datetime as _dt
import inspect
import json
import logging
import math
import sqlite3
import threading
import time
from collections import deque
from collections.abc import AsyncIterator, Mapping, Sequence
from pathlib import Path
from typing import Any, Literal

import aiosqlite

from ..const import DAILY_SUMMARY_BACKFILL_KEY, MAX_COP, MAX_THERMAL_KW
from ..engine.cycle_events import is_run_segment
from ..engine.physics import COP_FLOOR
from ..engine.quality_scorer import LEGACY_QUALITY_VERSION, quality_version
from ..ml.features import VECTOR_LEN, extract_feature_vector
from . import clock_days, dhw_history_journal, quality_now, run_lengths, write_admission
from . import reports as report_dates
from .cop_provenance import INDEPENDENT_HEAT
from .safe_connection import SafeConnection

_LOGGER = logging.getLogger(__name__)

_SCHEMA_PATH = Path(__file__).with_name("schema.sql")

def _time_now() -> float:
    return time.time()

_MIN_SPLIT_DURATION_S = 60.0  # v18: skip split if first DHW sample too early
_R446_RUN_GAP_S = 900.0  # v18 R446: samples within 900s = same run
_R446_MIN_RUN_S = 900.0  # v18 R446: minimum run duration to synthesize
_R446B_MERGE_GAP_S = 120.0
# #353 A3c: cop samples that hit "database is locked" are kept and retried
# on the next insert instead of being dropped (bounded: ~4h at 1/min).
PENDING_COP_SAMPLES_MAX = 240
# Bound raw rows protected by the learner journal during a persistent ML fault.
PENDING_CYCLE_LEARNING_MAX = 256
# #353 A3c: nightly VACUUM only when at least this share of pages is free.
VACUUM_MIN_FREE_RATIO = 0.20

# Archived totals cannot be rebuilt after their source cycles are pruned.
_FINALIZED_DAY_PREFIX = "retention.finalized_day."
_UNFINALIZED_DAY = (
    "NOT EXISTS (SELECT 1 FROM model_state "
    f"WHERE key = '{_FINALIZED_DAY_PREFIX}' || daily_summary.day)"
)


def _next_day_start(day_start: float, tz: _dt.tzinfo | None = None) -> float:
    """#570: local midnight after ``day_start``: 23, 24 or 25 h later."""
    day = report_dates.local_day(day_start, tz)
    return day_start + report_dates.day_length_s(day, tz)


def _open_cycle_row(
    open_cycle: dict[str, Any] | None,
    day_start: float,
    cap_ts: float,
    modes: tuple[str, ...] | None,
    tz: _dt.tzinfo | None = None,
) -> dict[str, Any] | None:
    """Synthetic cycles row for the detector's running cycle (or None)."""
    if not isinstance(open_cycle, dict):
        return None
    st = open_cycle.get("start_ts")
    if isinstance(st, bool) or not isinstance(st, (int, float)) or st <= 0:
        return None
    mode = str(open_cycle.get("mode") or "unknown")
    if modes and mode not in modes:
        return None
    if not (float(st) < _next_day_start(day_start, tz)
            and cap_ts > max(float(st), day_start)):
        return None
    return {
        "start_ts": float(st), "end_ts": None, "duration_s": None,
        "mode": mode, "dT_max": None, "rps_avg": None,
        "quality_score": None, "buh_used": 0, "defrost_used": 0,
        "is_transient": 0,
    }


def _is_locked(err: BaseException) -> bool:
    """#353: SQLITE_BUSY from another connection holding the write lock."""
    return isinstance(err, sqlite3.OperationalError) and (
        "locked" in str(err).lower() or "busy" in str(err).lower()
    )  # v18 R446b: gap < 2x MODE_DEBOUNCE_S



def _runtime_duration(value: Any) -> float | None:
    """Reject malformed persisted durations before numeric conversion."""
    if type(value) not in (int, float) or not 0 <= value <= 2**53 - 1:
        return None
    return float(value)


def _safe_float_or_none(
    v: Any, *, lo: float | None = None, hi: float | None = None
) -> float | None:
    """R555/R557 (v1.15.0): defensive float coercion for DB insert.

    Rejects: bool, non-numeric, NaN, Inf, out-of-range -> returns None
    (SQLite stores NULL instead of TEXT garbage or impossible numeric
    values). A single bad sensor tick currently persists as TEXT in a
    REAL column, breaking every downstream float(r[...]) consumer for up
    to retention_days (365 for cop_samples).

    Ranges chosen from real Daikin Altherma specs + margin:
      lwt/r1t/r4t  -30..100  (HT max 80C + 20 margin; -30 = frozen-glycol
                              fault; rejects -40.7 R5T sentinel if leaked)
      outdoor      -45..55   (Arctic -35 + margin; extreme summer +45 +
                              margin; catches -99 corrupted sensors)
      flow_lmin      0..150  (max realistic ~60 L/min commercial; rejects
                              negative and 2000-style garbage)
    """
    if isinstance(v, bool):
        return None
    if not isinstance(v, (int, float)):
        return None
    f = float(v)
    if not math.isfinite(f):
        return None
    if lo is not None and f < lo:
        return None
    if hi is not None and f > hi:
        return None
    return f


def _safe_label(v: Any, allowed: tuple[str, ...]) -> str | None:
    """#1222: a known provenance label, else NULL (unknown)."""
    return v if isinstance(v, str) and v in allowed else None


def _safe_bool_int(v: Any) -> int:
    """Coerce to 0/1. Only recognized truthy values become 1 (R555).

    bool(MagicMock()) is True, bool("no") is True -> both must NOT be 1.
    Strings: "on"/"true"/"1"/"yes" (case-insensitive) -> 1; else -> 0.
    Numbers: non-zero -> 1; zero -> 0.
    Anything else -> 0.
    """
    if isinstance(v, bool):
        return 1 if v else 0
    if isinstance(v, str):
        return 1 if v.strip().upper() in ("ON", "TRUE", "1", "YES") else 0
    if isinstance(v, (int, float)):
        return 1 if v != 0 else 0
    return 0


def _safe_boiler_mode(v: Any) -> str:
    """Whitelist boiler_mode. Only '', 'heat', 'dhw', 'both' pass through."""
    if not isinstance(v, str):
        return ""
    s = v.strip()
    if s in ("", "heat", "dhw", "both"):
        return s
    return ""


# #419: rebuilding runs lost on a restart from the COP samples
BACKFILL_CHAIN_GAP_S = 900.0     # samples of one run: <= 15 min apart
BACKFILL_MIN_RUN_S = 600.0       # ignore fragments shorter than 10 min
BACKFILL_EDGE_S = 1200.0         # last sample <= 20 min before next cycle


def _lost_runs(
    windows: list[tuple[float, float]],
    samples: list[tuple[float, str, float]],
) -> list[tuple[float, float, str, list[float]]]:
    """Runs of uncovered samples between stored cycles (see v32)."""
    if len(windows) < 2:
        return []
    merged: list[list[float]] = []
    for st, en in sorted(windows):
        if merged and st <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], en)
        else:
            merged.append([st, en])
    runs: list[tuple[float, float, str, list[float]]] = []
    for (_, prev_end), (next_start, _) in zip(merged, merged[1:]):
        gap = [x for x in samples if prev_end < x[0] < next_start]
        chain: list[tuple[float, str, float]] = []
        for x in [*gap, None]:
            mode = None if x is None else x[1]
            known = {m for _, m, _ in chain if m != "unknown"}
            if chain and (
                x is None
                or x[0] - chain[-1][0] > BACKFILL_CHAIN_GAP_S
                or (mode != "unknown" and known and mode not in known)
            ):
                start, end = chain[0][0], chain[-1][0]
                if next_start - end <= BACKFILL_EDGE_S and x is None:
                    end = next_start
                if end - start >= BACKFILL_MIN_RUN_S:
                    runs.append((
                        start, end,
                        next(iter(known)) if known else "unknown",
                        [c for _, _, c in chain],
                    ))
                chain = []
            if x is not None:
                chain.append(x)
    return runs


class DatabaseClosed(RuntimeError):
    """No connection: before the start, or while the integration unloads."""


class CycleDB:
    """Thin async wrapper around aiosqlite with schema bootstrap."""

    # #443: cop_samples.boiler_active seen once (column is never dropped)
    _boiler_col_known: bool = False

    def __init__(
        self,
        path: str | Path,
        *,
        journal_mode: str = "delete",
        report_tz: _dt.tzinfo | None = None,
    ) -> None:
        self._path = str(path)
        self.report_tz = report_tz
        self._journal_mode: str = journal_mode
        self._conn: aiosqlite.Connection | None = None
        self._pending_cop_samples: deque[dict[str, Any]] = deque(
            maxlen=PENDING_COP_SAMPLES_MAX
        )
        self._cop_locked_logged = False
        self._cop_write_lock = asyncio.Lock()
        self._model_write_lock = asyncio.Lock()
        self.last_vacuum: dict[str, Any] = {}

    @property
    def pending_cop_samples(self) -> int:
        """#353 A3c: cop samples waiting for a retry after a lock."""
        return len(self._pending_cop_samples)

    @property
    def path(self) -> str:
        return self._path

    @property
    def is_open(self) -> bool:
        return self._conn is not None

    def _require(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise DatabaseClosed("CycleDB not opened — call async_open() first")
        return self._conn

    async def async_open(self) -> None:
        if self._conn is not None:
            return
        self._conn = await aiosqlite.connect(self._path, factory=SafeConnection)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA foreign_keys=ON")
        if self._journal_mode == "wal":
            # v1.12.2 (#113): WAL for prod durability + concurrent reads.
            # busy_timeout=5000 matches Python sqlite3 default; external
            # readers get up to 5s to acquire lock before OperationalError.
            await self._conn.execute("PRAGMA journal_mode = WAL")
            await self._conn.execute("PRAGMA synchronous = NORMAL")
            await self._conn.execute("PRAGMA busy_timeout = 5000")

    async def async_initialize(self) -> None:
        if self._conn is None:
            await self.async_open()
        conn = self._require()
        # Read schema off the event loop (HA blocking-I/O check).
        schema = await asyncio.to_thread(_SCHEMA_PATH.read_text)
        await conn.executescript(schema)
        await conn.commit()
        # Recover an interrupted tank history import before any planner or DHW reader.
        await dhw_history_journal.recover_pending(conn, path=self._path)

        # v1.12.0 (#105, #107): schema v16 migration. Idempotent.
        # - is_transient: adds column + backfills historical transients
        # - thermal_kw_avg: adds column (NULL for historical, populated
        #   going forward via INSERT in async_insert_cycle)
        from ..const import (
            TRANSIENT_MAX_DURATION_S,
            TRANSIENT_NEAR_MAX_DT_K,
            TRANSIENT_NEAR_MAX_DURATION_S,
            TRANSIENT_NEAR_MIN_RPS,
        )
        cursor = await conn.execute("PRAGMA table_info(cycles)")
        existing_cols = {row[1] for row in await cursor.fetchall()}
        await cursor.close()
        if "is_transient" not in existing_cols:
            await conn.execute(
                "ALTER TABLE cycles ADD COLUMN "
                "is_transient INTEGER DEFAULT 0"
            )
        if "thermal_kw_avg" not in existing_cols:
            await conn.execute(
                "ALTER TABLE cycles ADD COLUMN thermal_kw_avg REAL"
            )
        # v1.20.1 #292: R710 transient_count column for daily_summary.
        # Idempotent via PRAGMA guard. Fresh installs get it from
        # schema.sql (CREATE TABLE IF NOT EXISTS handles new DBs).
        cursor_ds = await conn.execute("PRAGMA table_info(daily_summary)")
        ds_cols = {row[1] for row in await cursor_ds.fetchall()}
        await cursor_ds.close()
        # Tag historical rows in place without rewriting any scores or reports.
        for table, columns in (("cycles", existing_cols), ("daily_summary", ds_cols)):
            if "quality_version" not in columns:
                await conn.execute(
                    f"ALTER TABLE {table} ADD COLUMN quality_version INTEGER NOT NULL DEFAULT 2"
                )
        if "transient_count" not in ds_cols:
            await conn.execute(
                "ALTER TABLE daily_summary ADD COLUMN "
                "transient_count INTEGER NOT NULL DEFAULT 0"
            )
        # #436: runs overlapping the day (filled by rollup; v33 re-rolls).
        if "runs" not in ds_cols:
            await conn.execute(
                "ALTER TABLE daily_summary ADD COLUMN "
                "runs INTEGER NOT NULL DEFAULT 0"
            )
        # v1.20.1 #289: dhw_tank_temp column for legionella BUH
        # exemption. Historical cycles stay NULL (fallback to penalty).
        if "dhw_tank_temp" not in existing_cols:
            await conn.execute(
                "ALTER TABLE cycles ADD COLUMN dhw_tank_temp REAL"
            )
        # #421: BUH (step-weighted) and defrost seconds per cycle for the
        # proportional quality penalties. Older cycles stay NULL.
        for col in ("buh_s", "defrost_s"):
            if col not in existing_cols:
                await conn.execute(f"ALTER TABLE cycles ADD COLUMN {col} REAL")

        # #1579: the alert in every language (JSON); older alerts stay NULL.
        async with conn.execute("PRAGMA table_info(alerts)") as cur_al:
            alert_cols = {row[1] for row in await cur_al.fetchall()}
        if "texts" not in alert_cols:
            await conn.execute("ALTER TABLE alerts ADD COLUMN texts TEXT DEFAULT NULL")

        # Older records did not carry continuation metadata. Preserve
        # their historical treatment rather than guessing from duration.
        if "is_run_segment" not in existing_cols:
            await conn.execute(
                "ALTER TABLE cycles ADD COLUMN is_run_segment INTEGER NOT NULL DEFAULT 0"
            )

        # v1.12.4 (v18): DHW backfill columns + indices.
        # Idempotent via PRAGMA table_info guard; fresh installs
        # get these from schema.sql, so this returns 0 on new DBs.
        await self.async_migrate_schema_to_v18()

        # Idempotent backfill: only touches is_transient=0 rows
        # matching the classification rule. Zero rows after first run.
        await conn.execute(
            f"""UPDATE cycles SET is_transient = 1
                WHERE is_transient = 0
                  AND (
                    (duration_s IS NOT NULL
                     AND duration_s < {TRANSIENT_MAX_DURATION_S})
                    OR (duration_s IS NOT NULL
                        AND duration_s < {TRANSIENT_NEAR_MAX_DURATION_S}
                        AND dT_max IS NOT NULL
                        AND dT_max < {TRANSIENT_NEAR_MAX_DT_K}
                        AND rps_max IS NOT NULL
                        AND rps_max >= {TRANSIENT_NEAR_MIN_RPS})
                  )"""
        )
        await conn.commit()


    async def async_close(self) -> None:
        if self._conn is None:
            return
        if self._pending_cop_samples:
            # No new sample is guaranteed during shutdown. Cap the SQLite
            # lock wait independently of the connection's ordinary timeout.
            try:
                await self._conn.execute("PRAGMA busy_timeout = 1000")
                await self.async_flush_pending_cop_samples()
            except Exception:
                _LOGGER.exception("COP shutdown flush failed")
            if self._pending_cop_samples:
                _LOGGER.warning(
                    "Closing database with %d unsaved queued COP sample(s)",
                    len(self._pending_cop_samples),
                )
        connection = self._conn
        await connection.close()
        self._conn = None
        # The close future can resolve before the worker consumes its stop
        # sentinel. Join off the HA loop so teardown cannot race thread exit.
        # Older aiosqlite versions used the connection itself as the worker.
        worker = getattr(connection, "_thread", connection)
        if isinstance(worker, threading.Thread):
            await asyncio.to_thread(worker.join)


    async def async_fetch_recent_cycles_for_hydration(
        self, limit: int = 500,
    ) -> list[dict[str, Any]]:
        # v1.4.2: newest cycles, chronological.
        conn = self._require()
        cur = await conn.execute(
            "SELECT start_ts, end_ts, duration_s, mode, dT_max, dT_avg, "
            "rps_max, rps_avg, outdoor_temp, buh_used, defrost_used, "
            "quality_score, quality_version, label, cluster_id, cop_avg, "
            "cop_sample_count, cop_sample_stdev, cop_confidence, "
            "thermal_kw_avg, is_transient, is_run_segment "
            "FROM cycles ORDER BY start_ts DESC LIMIT ?",
            (limit,),
        )
        raw = await cur.fetchall()
        await cur.close()
        raw_list = list(raw)
        cols = (
            "start_ts", "end_ts", "duration_s", "mode", "dT_max",
            "dT_avg", "rps_max", "rps_avg", "outdoor_temp",
            "buh_used", "defrost_used", "quality_score", "quality_version", "label",
            "cluster_id", "cop_avg", "cop_sample_count",
            "cop_sample_stdev", "cop_confidence",
            "thermal_kw_avg", "is_transient", "is_run_segment",
        )
        return [dict(zip(cols, r)) for r in reversed(raw_list)]

    async def async_backfill_quality_scores(self, scorer: Any) -> int:
        # v1.4.2: backfill NULL quality_score.
        conn = self._require()
        # Issue #313: include `quality_score = 0` so legacy cycles written
        # by pre-HACS code get re-scored on the next startup. Additive and
        # idempotent: once re-scored, the WHERE clause no longer matches.
        # `dhw_tank_temp` is required by the #289 legionella BUH waiver in
        # score_cycle; omitting it silently applied -10 to legitimate
        # legionella runs (buh_used=1, tank>=60).
        cur = await conn.execute(
            "SELECT id, start_ts, end_ts, duration_s, mode, dT_max, "
            "dT_avg, rps_max, rps_avg, outdoor_temp, buh_used, "
            "defrost_used, dhw_tank_temp, quality_version FROM cycles "
            "WHERE quality_score IS NULL OR quality_score = 0"
        )
        rows = await cur.fetchall()
        await cur.close()
        if not rows:
            return 0
        cols = (
            "id", "start_ts", "end_ts", "duration_s", "mode",
            "dT_max", "dT_avg", "rps_max", "rps_avg", "outdoor_temp",
            "buh_used", "defrost_used", "dhw_tank_temp", "quality_version",
        )
        updates = 0
        for r in rows:
            rec = dict(zip(cols, r))
            try:
                score = scorer(rec)
            except Exception:
                _LOGGER.debug("scorer failed", exc_info=True)
                continue
            if isinstance(score, bool) or not isinstance(score, int):
                continue
            cur2 = await conn.execute(
                "UPDATE cycles SET quality_score = ? WHERE id = ?",
                (score, rec["id"]),
            )
            await cur2.close()
            updates += 1
        if updates:
            await conn.commit()
        return updates

    async def async_prune_cop_hourly(
        self, retention_days: int = 365,
    ) -> int:
        # v1.4.2: prune cop_hourly older than retention_days.
        conn = self._require()
        cutoff = int((time.time() - float(retention_days) * 86400.0) // 3600)
        async def prune(writer: aiosqlite.Connection) -> int:
            async with writer.execute("DELETE FROM cop_hourly WHERE ts_hour < ?", (cutoff,)) as cur:
                deleted = int(cur.rowcount or 0)
            await writer.commit()
            return deleted

        if self._journal_mode == "wal" and self._path != ":memory:" and not conn.in_transaction:
            async with aiosqlite.connect(self._path, timeout=10.0) as writer:
                await writer.execute("PRAGMA synchronous = NORMAL")
                return await prune(writer)
        return await prune(conn)

    async def async_insert_cycle(self, record: dict[str, Any]) -> int | None:
        conn = self._require()
        cid = await self._insert_cycle(record, conn)
        await conn.commit()
        return cid

    async def _insert_cycle(
        self, record: dict[str, Any], conn: aiosqlite.Connection,
    ) -> int | None:
        cur = await conn.execute(
            """INSERT OR IGNORE INTO cycles
               (start_ts, end_ts, duration_s, mode, dT_max, dT_avg,
                rps_max, rps_avg, outdoor_temp, buh_used, defrost_used,
                quality_score, label,
                cop_avg, cop_sample_count, cop_sample_stdev,
                cop_confidence, thermal_kw_avg, is_transient,
                boiler_contribution_samples,
                boiler_heat_samples, boiler_dhw_samples,
                dhw_tank_temp, buh_s, defrost_s, is_run_segment, quality_version)
               SELECT ?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?
               WHERE NOT EXISTS (SELECT 1 FROM absorbed_cycle_starts WHERE start_ts = ?)""",
            (
                record.get("start_ts"),
                record.get("end_ts"),
                record.get("duration_s"),
                record.get("mode"),
                record.get("dT_max"),
                record.get("dT_avg"),
                record.get("rps_max"),
                record.get("rps_avg"),
                record.get("outdoor_temp"),
                int(bool(record.get("buh_used", 0))),
                int(bool(record.get("defrost_used", 0))),
                record.get("quality_score"),
                record.get("label"),
                record.get("cop_avg"),
                record.get("cop_sample_count"),
                record.get("cop_sample_stdev"),
                record.get("cop_confidence"),
                record.get("thermal_kw_avg"),
                int(bool(record.get("is_transient", 0))),
                int(record.get("boiler_contribution_samples", 0) or 0),
                int(record.get("boiler_heat_samples", 0) or 0),
                int(record.get("boiler_dhw_samples", 0) or 0),
                record.get("dhw_tank_temp"),
                record.get("buh_s"),
                record.get("defrost_s"),
                int(is_run_segment(record)),
                record.get("quality_version", LEGACY_QUALITY_VERSION),
                record.get("start_ts"),
            ),
        )
        try:
            rowcount = cur.rowcount
            lastrowid = cur.lastrowid
        finally:
            await cur.close()
        if rowcount == 0:
            return None
        return int(lastrowid) if lastrowid else None


    async def async_migrate_features_to_v12(self) -> int:
        """Add v11 column if absent and backfill 0.0. Idempotent."""
        conn = self._require()
        cur = await conn.execute("PRAGMA table_info(features)")
        cols = {row[1] for row in await cur.fetchall()}
        await cur.close()
        if "v11" not in cols:
            await conn.execute(
                "ALTER TABLE features ADD COLUMN v11 REAL DEFAULT 0.0"
            )
        await conn.execute("UPDATE features SET v11 = 0.0 WHERE v11 IS NULL")
        await conn.commit()
        return 0

    async def async_migrate_cop_samples_to_v13(self) -> int:
        """Add mode column to cop_samples if absent. Idempotent."""
        conn = self._require()
        cur = await conn.execute("PRAGMA table_info(cop_samples)")
        cols = {row[1] for row in await cur.fetchall()}
        await cur.close()
        if "mode" not in cols:
            await conn.execute(
                "ALTER TABLE cop_samples ADD COLUMN mode TEXT DEFAULT NULL"
            )
            await conn.commit()
        return 0

    async def async_integrity_check(self) -> bool:
        """Run PRAGMA integrity_check + foreign_key_check. True if healthy."""
        try:
            conn = self._require()
            cur = await conn.execute("PRAGMA integrity_check")
            rows = list(await cur.fetchall())
            await cur.close()
            if not rows or rows[0][0] != "ok":
                return False
            cur = await conn.execute("PRAGMA foreign_key_check")
            fk_rows = list(await cur.fetchall())
            await cur.close()
            return len(fk_rows) == 0
        except Exception:
            _LOGGER.warning("integrity_check failed", exc_info=True)
            return False

    async def async_migrate_features_to_v11(self) -> int:
        """Pad 8-dim feature vectors with [0.0, 0.0, 0.0]. Idempotent."""
        conn = self._require()
        async with conn.execute(
            "SELECT cycle_id, vector_json FROM features"
        ) as cur:
            rows = await cur.fetchall()
        changed = 0
        for row in rows:
            cycle_id = int(row[0])
            try:
                vec = json.loads(row[1])
                json.dumps(vec, allow_nan=False)
            except (TypeError, ValueError):
                continue
            if not isinstance(vec, list) or len(vec) != 8:
                continue
            padded = list(vec) + [0.0] * (VECTOR_LEN - len(vec))
            await conn.execute(
                "UPDATE features SET vector_json=? WHERE cycle_id=?",
                (json.dumps(padded, allow_nan=False), cycle_id),
            )
            changed += 1
        if changed:
            await conn.commit()
        return changed

    async def async_migrate_cycles_to_v14(self) -> int:
        """Add cop_avg/cop_sample_count/cop_sample_stdev/cop_confidence to cycles."""
        conn = self._require()
        async with conn.execute("PRAGMA table_info(cycles)") as cur:
            rows = await cur.fetchall()
        existing = {r[1] for r in rows}
        added = 0
        for name, decl in (
            ("cop_avg", "REAL"),
            ("cop_sample_count", "INTEGER"),
            ("cop_sample_stdev", "REAL"),
            ("cop_confidence", "TEXT"),
        ):
            if name in existing:
                continue
            await conn.execute(
                f"ALTER TABLE cycles ADD COLUMN {name} {decl}"
            )
            added += 1
        if added:
            await conn.commit()
        return added

    async def async_migrate_cop_samples_source_v14(self) -> bool:
        """Add source column to cop_samples (interval / tick / cycle_close)."""
        conn = self._require()
        async with conn.execute("PRAGMA table_info(cop_samples)") as cur:
            rows = await cur.fetchall()
        existing = {r[1] for r in rows}
        if "source" in existing:
            return True
        await conn.execute(
            "ALTER TABLE cop_samples ADD COLUMN source TEXT DEFAULT 'interval'"
        )
        await conn.commit()
        return True

    async def async_create_cop_hourly_v14(self, *, _writer: aiosqlite.Connection | None = None) -> bool:
        """Create cop_hourly rollup table for long-horizon stooklijn (T3)."""
        conn = self._require() if _writer is None else _writer
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS cop_hourly (
                ts_hour INTEGER NOT NULL,
                mode TEXT NOT NULL,
                n_samples INTEGER NOT NULL,
                cop_mean REAL,
                cop_p10 REAL,
                cop_p50 REAL,
                cop_p90 REAL,
                cop_std REAL,
                lwt_mean REAL,
                outdoor_mean REAL,
                outdoor_min REAL,
                outdoor_max REAL,
                flow_mean REAL,
                updated_ts REAL NOT NULL,
                PRIMARY KEY (ts_hour, mode)
            )
            """
        )
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_cop_hourly_ts ON cop_hourly(ts_hour)"
        )
        if _writer is None:
            await conn.commit()
        return True

    async def async_migrate_to_v14(self) -> tuple[int, bool, bool]:
        """Orchestrate v14. Returns (cycles_cols_added, source_ok, hourly_ok)."""
        cycles_added = await self.async_migrate_cycles_to_v14()
        source_ok = await self.async_migrate_cop_samples_source_v14()
        hourly_ok = await self.async_create_cop_hourly_v14()
        return cycles_added, source_ok, hourly_ok

    async def async_migrate_to_v17(self) -> dict[str, int]:
        """v1.12.2 data migration: reclassify unknown-mode cycles with
        valid compressor data (#112) and backfill thermal_kw_avg from
        features.vector_json[11] (#114). Idempotent (marker-guarded).

        Runs from _async_setup_database AFTER v11-v15 migrations, so
        vector_json is guaranteed current (12-dim). Do NOT call from
        async_initialize — that runs before v11-v15.
        """
        conn = self._require()
        cur = await conn.execute(
            "SELECT 1 FROM model_state "
            "WHERE key='data_migration_v1_12_2'"
        )
        try:
            already = await cur.fetchone()
        finally:
            await cur.close()
        if already:
            return {"skipped": 1}

        # #112: reclassify unknown-mode cycles with real compressor data
        cur = await conn.execute(
            "UPDATE cycles SET mode='heating' "
            "WHERE mode='unknown' "
            "AND rps_max IS NOT NULL AND rps_max > 0 "
            "AND dT_max IS NOT NULL AND dT_max > 0 "
            "AND duration_s IS NOT NULL AND duration_s > 300"
        )
        try:
            mode_fixed = int(cur.rowcount or 0)
        finally:
            await cur.close()

        # #114: backfill thermal_kw_avg from features.vector_json[11]
        cur = await conn.execute(
            "UPDATE cycles SET thermal_kw_avg = ("
            "  SELECT CAST(json_extract(f.vector_json, '$[11]') AS REAL) "
            "  FROM features f WHERE f.cycle_id = cycles.id"
            ") WHERE thermal_kw_avg IS NULL "
            "AND EXISTS (SELECT 1 FROM features f "
            "            WHERE f.cycle_id = cycles.id) "
            "AND json_valid((SELECT f.vector_json FROM features f "
            "                WHERE f.cycle_id = cycles.id)) "
            "AND json_array_length((SELECT f.vector_json FROM features f "
            "                      WHERE f.cycle_id = cycles.id)) > 11"
        )
        try:
            thermal_filled = int(cur.rowcount or 0)
        finally:
            await cur.close()

        # #112b: rebuild daily_summary for days with mode='unknown'
        cur = await conn.execute(
            "SELECT DISTINCT day FROM daily_summary WHERE mode='unknown'"
        )
        try:
            affected_days = [r[0] for r in await cur.fetchall()]
        finally:
            await cur.close()
        for day in affected_days:
            try:
                await conn.execute(
                    "DELETE FROM daily_summary "
                    f"WHERE day=? AND mode='unknown' AND {_UNFINALIZED_DAY}",
                    (day,),
                )
            except Exception:
                _LOGGER.exception(
                    "v17 DS unknown-delete failed for day=%s", day
                )
            try:
                await self.async_rollup_day(day)
            except Exception:
                _LOGGER.exception(
                    "v17 DS rebuild failed for day=%s", day
                )

        # Marker prevents re-run
        await conn.execute(
            "INSERT OR REPLACE INTO model_state "
            "(key, value_json, updated_ts) "
            "VALUES ('data_migration_v1_12_2', ?, ?)",
            (
                '{"completed": true, "mode_fixed": '
                + str(mode_fixed)
                + ', "thermal_filled": '
                + str(thermal_filled)
                + "}",
                time.time(),
            ),
        )
        await conn.commit()
        return {
            "mode_reclassified": mode_fixed,
            "thermal_backfilled": thermal_filled,
            "ds_days_rebuilt": len(affected_days),
        }

    async def async_migrate_schema_to_v18(self) -> dict[str, int]:
        """v1.12.4 (v18): add DHW backfill columns + indices.

        Idempotent (PRAGMA-guarded). Called from async_initialize() so
        pre-v1.12.4 DBs get columns on next startup. Fresh installs get
        them from schema.sql directly, so this returns 0 counts.
        """
        conn = self._require()
        added: dict[str, int] = {"cycles": 0, "cop_samples": 0}

        async with conn.execute("PRAGMA table_info(cycles)") as cur:
            existing = {r[1] for r in await cur.fetchall()}
        for name, decl in (
            ("mode_original", "TEXT"),
            ("parent_cycle_id", "INTEGER"),
            ("is_dhw_tail", "INTEGER DEFAULT 0"),
            ("is_reconstructed", "INTEGER DEFAULT 0"),
        ):
            if name in existing:
                continue
            await conn.execute(
                f"ALTER TABLE cycles ADD COLUMN {name} {decl}"
            )
            added["cycles"] += 1

        async with conn.execute("PRAGMA table_info(cop_samples)") as cur:
            existing = {r[1] for r in await cur.fetchall()}
        for name, decl in (
            ("mode_original", "TEXT"),
            ("is_transition_artifact", "INTEGER DEFAULT 0"),
        ):
            if name in existing:
                continue
            await conn.execute(
                f"ALTER TABLE cop_samples ADD COLUMN {name} {decl}"
            )
            added["cop_samples"] += 1

        await conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_cop_samples_artifact "
            "ON cop_samples(is_transition_artifact)"
        )
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_cycles_reconstructed "
            "ON cycles(is_reconstructed)"
        )

        if added["cycles"] or added["cop_samples"]:
            await conn.commit()
        return added

    async def async_migrate_to_v18(self) -> dict[str, Any]:
        """v1.12.4 (v18): DHW historical backfill + aggregate rebuild.

        Marker-guarded idempotent. Called from _async_setup_database
        AFTER v17. Each step fills in per-phase; skeleton returns all-zero
        stats until Phase 9 flips completed=True and adds marker write.

        Step plan:
          1. R445a-c  -- 3-shape classifier (relabel/split/tail)
          2. R445d    -- in-cycle unknown samples relabel
          3. R445e    -- dynamic Carnot artifact flag
          4. R446     -- synthesize orphan DHW runs
          5. R446b    -- merge adjacent same-mode splits
          6. Amend 7  -- aggregate backfill (NULL -> COUNT(*))
          7. R447     -- DELETE+rebuild cop_hourly (exclude artifacts)
          8. R448     -- daily_summary rebuild from corrected cycles

        R449 energy_acc rebuild DEFERRED (preserve HWM chain).
        """
        marker = await self.async_get_model_state(
            "data_migration_v1_12_4"
        )
        if marker and marker.get("completed"):
            return {"skipped": 1}

        stats: dict[str, Any] = {
            "shape_a_relabelled": 0,
            "shape_b_split": 0,
            "shape_c_tail_marked": 0,
            "unknown_in_dhw_fixed": 0,
            "artifacts_flagged": 0,
            "cycles_synthesized": 0,
            "splits_merged": 0,
            "cop_aggregates_backfilled": 0,
            "hours_rebuilt": 0,
            "days_rebuilt": 0,
            "energy_acc_rebuilt": False,
            "completed": True,
        }

        # Phase 4 FIRST (R445e): flag artifacts so R445a-c can exclude them
        stats["artifacts_flagged"] = await self._flag_carnot_artifacts()

        # Phase 2 (R445a-c): 3-shape classifier (artifact-filtered)
        r445abc = await self._classify_and_fix_cycle_shapes()
        stats["shape_a_relabelled"] = r445abc["shape_a_relabelled"]
        stats["shape_b_split"] = r445abc["shape_b_split"]
        stats["shape_c_tail_marked"] = r445abc["shape_c_tail_marked"]

        # Phase 3 (R445d): in-cycle unknown relabel
        stats["unknown_in_dhw_fixed"] = await self._relabel_in_cycle_unknowns()
        # Phase 5: R446 orphan DHW synthesis
        stats["cycles_synthesized"] = await self._synthesize_orphan_dhw_runs()
        # Phase 6: R446b merge adjacent same-mode splits
        stats["splits_merged"] = await self._merge_adjacent_same_mode_cycles()
        # Phase 7: Amend 7 aggregate backfill
        stats["cop_aggregates_backfilled"] = await self._backfill_null_aggregates()
        # Phase 8: R447 cop_hourly DELETE+rebuild
        stats["hours_rebuilt"] = await self._rebuild_cop_hourly_for_affected_hours()
        # Phase 9: R448 daily_summary rebuild
        stats["days_rebuilt"] = await self._rebuild_daily_summary_for_affected_days()

        # v1.12.4 Phase 9b: write marker (idempotent, marker-guarded)
        await self.async_set_model_state(
            "data_migration_v1_12_4", stats
        )
        return stats

    async def _classify_and_fix_cycle_shapes(self) -> dict[str, int]:
        """R445a-c: 3-shape classifier for DHW contamination in cycles.

        For each non-dhw, non-transient cycle:
          ratio = dhw_samples / total_samples
          - ratio == 1.0    -> Shape A: relabel to dhw
          - 0.30 <= r < 1.0 -> Shape B: split at first dhw sample
          - 0 < r < 0.30    -> Shape C: mark is_dhw_tail=1
          - r == 0          -> skip

        #133 constraint: aggregates use COUNT(*) from cop_samples.
        """
        conn = self._require()
        stats = {
            "shape_a_relabelled": 0,
            "shape_b_split": 0,
            "shape_c_tail_marked": 0,
        }
        cur = await conn.execute(
            "SELECT id, start_ts, end_ts, mode FROM cycles "
            "WHERE is_transient = 0 "
            "AND end_ts IS NOT NULL "
            "AND start_ts IS NOT NULL "
            "AND parent_cycle_id IS NULL "
            "AND mode != 'dhw' "
            "ORDER BY start_ts"
        )
        try:
            rows = await cur.fetchall()
        finally:
            await cur.close()

        for cycle_id, start_ts, end_ts, mode in rows:
            cur = await conn.execute(
                "SELECT COUNT(*), "
                "SUM(CASE WHEN mode='dhw' THEN 1 ELSE 0 END) "
                "FROM cop_samples WHERE ts BETWEEN ? AND ? "
                "AND is_transition_artifact = 0",
                (start_ts, end_ts),
            )
            try:
                row = await cur.fetchone()
                total, dhw_n = row if row else (0, 0)
            finally:
                await cur.close()
            total, dhw_n = int(total or 0), int(dhw_n or 0)
            if total == 0 or dhw_n == 0:
                continue
            ratio = dhw_n / total
            if ratio >= 1.0:
                await self._relabel_cycle_to_dhw(cycle_id, mode)
                stats["shape_a_relabelled"] += 1
            elif ratio >= 0.30:
                cur = await conn.execute(
                    "SELECT MIN(ts) FROM cop_samples "
                    "WHERE ts BETWEEN ? AND ? AND mode='dhw' "
                    "AND is_transition_artifact = 0",
                    (start_ts, end_ts),
                )
                try:
                    srow = await cur.fetchone()
                    split_ts = srow[0] if srow else None
                finally:
                    await cur.close()
                if split_ts is None:  # pragma: no cover - dhw_n > 0 guarantees value
                    continue
                if split_ts <= start_ts + _MIN_SPLIT_DURATION_S:
                    continue
                await self._split_cycle_at_dhw_start(
                    cycle_id, start_ts, end_ts, split_ts, mode
                )
                stats["shape_b_split"] += 1
            else:
                await self._mark_cycle_dhw_tail(cycle_id)
                stats["shape_c_tail_marked"] += 1
        await conn.commit()
        return stats

    async def _sample_aggregates(
        self,
        start_ts: float,
        end_ts: float,
        mode: str | None = None,
        exclude_artifacts: bool = False,
    ) -> tuple[float | None, int]:
        """Compute (cop_avg, sample_count) from cop_samples in a window.

        #133: uses COUNT(*) from cop_samples, not cycles.cop_sample_count.

        Optional mode filter ensures count matches the samples that fed
        the cycle's aggregate COP. Optional artifact exclusion drops
        samples flagged is_transition_artifact=1 by v18 migration; the
        historical correction (#133b) always passes exclude_artifacts=True,
        the forward path leaves it False (fresh samples have flag=0).
        """
        conn = self._require()
        sql = (
            "SELECT AVG(cop), COUNT(cop) FROM cop_samples "
            "WHERE ts BETWEEN ? AND ? AND cop IS NOT NULL"
        )
        params: list[float | str] = [start_ts, end_ts]
        if mode is not None:
            sql += " AND mode = ?"
            params.append(mode)
        if exclude_artifacts:
            sql += (
                " AND (is_transition_artifact IS NULL "
                "OR is_transition_artifact = 0)"
            )
        if await self._cop_samples_has_boiler_col():
            # #443: co-fire samples carry the boiler's heat in the COP
            sql += " AND (boiler_active IS NULL OR boiler_active = 0)"
        cur = await conn.execute(sql, params)
        try:
            row = await cur.fetchone()
        finally:
            await cur.close()
        if row is None:  # pragma: no cover
            return (None, 0)
        return (row[0], int(row[1] or 0))

    async def _cop_samples_has_boiler_col(self) -> bool:
        """True when cop_samples has the v22 boiler_active column."""
        if self._boiler_col_known:
            return True
        conn = self._require()
        async with conn.execute("PRAGMA table_info(cop_samples)") as cur:
            cols = {r[1] for r in await cur.fetchall()}
        self._boiler_col_known = "boiler_active" in cols
        return self._boiler_col_known

    async def _relabel_cycle_to_dhw(
        self, cycle_id: int, original_mode: str
    ) -> None:
        """Shape A: pure relabel with aggregate recompute."""
        conn = self._require()
        cur = await conn.execute(
            "SELECT start_ts, end_ts FROM cycles WHERE id=?", (cycle_id,)
        )
        try:
            row = await cur.fetchone()
        finally:
            await cur.close()
        if row is None:  # pragma: no cover - cycle_id from prior SELECT loop
            return
        cop_avg, cop_count = await self._sample_aggregates(row[0], row[1])
        await conn.execute(
            "UPDATE cycles SET "
            "mode_original = COALESCE(mode_original, ?), "
            "mode = 'dhw', "
            "cop_avg = ?, "
            "cop_sample_count = ? "
            "WHERE id = ?",
            (original_mode, cop_avg, cop_count, cycle_id),
        )

    async def _split_cycle_at_dhw_start(
        self,
        parent_id: int,
        start_ts: float,
        end_ts: float,
        split_ts: float,
        original_mode: str,
    ) -> None:
        """Shape B: split at first DHW sample into parent + child."""
        conn = self._require()
        parent_avg, parent_count = await self._sample_aggregates(
            start_ts, split_ts
        )
        parent_duration = int(split_ts - start_ts)
        await conn.execute(
            "UPDATE cycles SET "
            "mode_original = COALESCE(mode_original, ?), "
            "end_ts = ?, "
            "duration_s = ?, "
            "cop_avg = ?, "
            "cop_sample_count = ?, "
            "is_reconstructed = 1 "
            "WHERE id = ?",
            (
                original_mode, split_ts, parent_duration,
                parent_avg, parent_count, parent_id,
            ),
        )
        child_avg, child_count = await self._sample_aggregates(
            split_ts, end_ts
        )
        child_duration = int(end_ts - split_ts)
        await conn.execute(
            "INSERT INTO cycles "
            "(start_ts, end_ts, duration_s, mode, mode_original, "
            "parent_cycle_id, cop_avg, cop_sample_count, "
            "is_reconstructed) "
            "VALUES (?, ?, ?, 'dhw', 'dhw', ?, ?, ?, 1)",
            (
                split_ts, end_ts, child_duration,
                parent_id, child_avg, child_count,
            ),
        )

    async def async_get_median_dhw_gap(self) -> float:
        """Bereken de mediane gap (seconden) tussen DHW en de daaropvolgende heating."""
        query = """
            WITH pairs AS (
                SELECT c2.start_ts - c1.end_ts as gap_s
                FROM cycles c1
                JOIN cycles c2 ON c2.id = c1.id + 1
                WHERE c1.mode = 'dhw' AND c2.mode = 'heating'
                  AND (c2.start_ts - c1.end_ts) < 3600
                ORDER BY c2.start_ts DESC LIMIT 20
            )
            SELECT gap_s FROM pairs ORDER BY gap_s ASC;
        """
        try:
            conn = self._require()
            rows = list(await (await conn.execute(query)).fetchall())
            if not rows:
                return 300.0
            gaps = [r[0] for r in rows if r[0] is not None]
            if not gaps:
                return 300.0
            mid = len(gaps) // 2
            median = gaps[mid] if len(gaps) % 2 else (gaps[mid - 1] + gaps[mid]) / 2
            return max(300.0, float(median) * 2.5)
        except Exception:
            return 300.0

    async def _mark_cycle_dhw_tail(self, cycle_id: int) -> None:
        """Shape C: mark tail, no split."""
        conn = self._require()
        await conn.execute(
            "UPDATE cycles SET is_dhw_tail = 1 WHERE id = ?",
            (cycle_id,),
        )

    async def _relabel_in_cycle_unknowns(self) -> int:
        """R445d: relabel unknown samples that fall inside a cycle window.

        Uses cycle.mode as ground truth. Skips if no cycle covers the
        sample, or if the covering cycle's mode is NULL/'unknown'.

        Runs AFTER R445a-c (Phase 2) so cycles are already corrected.
        Uses single UPDATE-with-EXISTS for O(1) SQL passes (fleet has
        ~83 unknowns all-time; per-sample loop unnecessary).
        """
        conn = self._require()
        cur = await conn.execute(
            """
            UPDATE cop_samples
            SET mode_original = COALESCE(mode_original, mode),
                mode = (
                    SELECT cycles.mode FROM cycles
                    WHERE cycles.start_ts <= cop_samples.ts
                      AND cycles.end_ts >= cop_samples.ts
                      AND cycles.mode IS NOT NULL
                      AND cycles.mode != 'unknown'
                    ORDER BY cycles.start_ts DESC
                    LIMIT 1
                )
            WHERE mode = 'unknown'
              AND EXISTS (
                  SELECT 1 FROM cycles
                  WHERE cycles.start_ts <= cop_samples.ts
                    AND cycles.end_ts >= cop_samples.ts
                    AND cycles.mode IS NOT NULL
                    AND cycles.mode != 'unknown'
              )
            """
        )
        try:
            updated = int(cur.rowcount or 0)
        finally:
            await cur.close()
        await conn.commit()
        return updated

    async def _flag_carnot_artifacts(self) -> int:
        """R445e: flag physically impossible COP values as transition artifacts.

        Carnot = (lwt + 273.15) / (lwt - outdoor).
        Flag when:
          - cop < 0.05 * Carnot (below realistic floor)
          - cop > 0.55 * Carnot (above datasheet-derived ceiling, k=0.447 max)
          - lwt <= outdoor (negative/zero delta-T, division guard -> always flag)
          - lwt or outdoor is NULL (cannot evaluate, flag conservatively)

        Live evidence: sample 2712, lwt=30.9, out=8.8 -> Carnot=13.76,
        cop=16.486, ratio=1.198 >> 0.55 bound. Confirms threshold.
        """
        conn = self._require()
        cur = await conn.execute(
            """
            UPDATE cop_samples
            SET is_transition_artifact = 1
            WHERE is_transition_artifact = 0
              AND cop IS NOT NULL
              AND (
                lwt IS NULL
                OR outdoor IS NULL
                OR lwt <= outdoor
                OR cop < 0.05 * ((lwt + 273.15) / (lwt - outdoor))
                OR cop > 0.55 * ((lwt + 273.15) / (lwt - outdoor))
              )
            """
        )
        try:
            flagged = int(cur.rowcount or 0)
        finally:
            await cur.close()
        await conn.commit()
        return flagged

    async def _synthesize_orphan_dhw_runs(self) -> int:
        """R446: synthesize missing DHW cycles from orphan sample runs.

        Finds dhw samples not covered by any existing cycle window, groups
        them into runs (gap <= _R446_RUN_GAP_S), filters runs >= _R446_MIN_RUN_S,
        and INSERTs synthetic cycles with is_reconstructed=1.

        thermal_kw_avg is set to NULL: cop_samples has no R4T/R5T column,
        so cold-side temperature (needed for thermal formula) is unavailable.
        Deferred to v1.13.0 #129 (features rewrite).

        Runs AFTER R445d/R445e (samples clean + artifact-filtered).
        Uses INSERT OR IGNORE (UNIQUE(start_ts) -> idempotent).
        """
        conn = self._require()
        cur = await conn.execute(
            "SELECT ts FROM cop_samples s "
            "WHERE s.mode = 'dhw' "
            "AND NOT EXISTS ("
            "  SELECT 1 FROM cycles c "
            "  WHERE c.start_ts <= s.ts AND c.end_ts >= s.ts"
            ") "
            "ORDER BY s.ts"
        )
        try:
            timestamps = [float(r[0]) for r in await cur.fetchall()]
        finally:
            await cur.close()
        if not timestamps:
            return 0

        runs: list[tuple[float, float]] = []
        run_start = timestamps[0]
        run_last = timestamps[0]
        for ts in timestamps[1:]:
            if ts - run_last <= _R446_RUN_GAP_S:
                run_last = ts
            else:
                runs.append((run_start, run_last))
                run_start = ts
                run_last = ts
        runs.append((run_start, run_last))

        synthesized = 0
        for r_start, r_end in runs:
            if r_end - r_start < _R446_MIN_RUN_S:
                continue
            cur = await conn.execute(
                "SELECT AVG(cop), COUNT(cop) FROM cop_samples "
                "WHERE ts BETWEEN ? AND ? AND cop IS NOT NULL "
                "AND is_transition_artifact = 0",
                (r_start, r_end),
            )
            try:
                agg = await cur.fetchone()
            finally:
                await cur.close()
            cop_avg = agg[0] if agg is not None else None
            cop_count = int(agg[1] or 0) if agg is not None else 0
            duration = int(r_end - r_start)
            cur = await conn.execute(
                "INSERT OR IGNORE INTO cycles "
                "(start_ts, end_ts, duration_s, mode, mode_original, "
                "cop_avg, cop_sample_count, is_reconstructed) "
                "VALUES (?, ?, ?, 'dhw', 'dhw', ?, ?, 1)",
                (r_start, r_end, duration, cop_avg, cop_count),
            )
            try:
                inserted = cur.rowcount
            finally:
                await cur.close()
            synthesized += int(inserted or 0)
        await conn.commit()
        return synthesized

    async def _merge_adjacent_same_mode_cycles(self) -> int:
        """R446b: merge adjacent same-mode cycles split by transients.

        Criteria (pair must satisfy ALL):
          - (next.start_ts - prev.end_ts) < _R446B_MERGE_GAP_S (120s)
          - same mode
          - both is_transient = 0
          - is_reconstructed: any (0/1/mixed OK)

        Merge: keep prev.id, extend end_ts to last.end_ts,
        recompute aggregates from samples (R133), set is_reconstructed=1,
        DELETE next cycle + its features row (explicit, no CASCADE).

        Iterative within one pass (chains collapse). Idempotent.
        """
        conn = self._require()
        cur = await conn.execute(
            "SELECT id, start_ts, end_ts, mode, is_transient "
            "FROM cycles WHERE end_ts IS NOT NULL ORDER BY start_ts"
        )
        try:
            rows = await cur.fetchall()
        finally:
            await cur.close()

        merge_ops: list[tuple[int, float, float, list[int]]] = []
        keep_id: int | None = None
        keep_start: float = 0.0
        keep_end: float = 0.0
        keep_mode: str | None = None
        pending_deletes: list[int] = []

        def _flush() -> None:
            if pending_deletes and keep_id is not None:
                merge_ops.append(
                    (keep_id, keep_start, keep_end, list(pending_deletes))
                )

        for cid, s, e, m, trans in rows:
            if trans:
                _flush()
                keep_id = None
                pending_deletes = []
                continue
            if keep_id is None:
                keep_id, keep_start, keep_end, keep_mode = cid, s, e, m
                pending_deletes = []
            elif m == keep_mode and (s - keep_end) < _R446B_MERGE_GAP_S:
                pending_deletes.append(cid)
                keep_end = e
            else:
                _flush()
                keep_id, keep_start, keep_end, keep_mode = cid, s, e, m
                pending_deletes = []
        _flush()

        if not merge_ops:
            return 0

        merged_count = 0
        for kid, kstart, kend, deletes in merge_ops:
            merged_count += await self._apply_merge(
                kid, kstart, kend, deletes, conn=conn
            )
        await conn.commit()
        return merged_count

    async def _merged_cop(
        self,
        conn: Any,
        rows: list[aiosqlite.Row],
        ids: list[int],
        start: float,
        end: float,
        mode: str,
    ) -> tuple[float | None, int, float | None, str, float | None] | None:
        """Same-mode raw statistics, or an estimate from stored segment means.

        Raw samples and stored means may describe the same observations, so
        never add their counts together. The stored fallback weights the
        segment means by their known sample counts; those means can be
        power-weighted originally, so do not mark the result as high
        confidence. Without a usable count we cannot safely merge that
        stored measurement at all.
        """
        measured = [row for row in rows if row["cop_avg"] is not None]
        if any((row["cop_sample_count"] or 0) <= 0 for row in measured):
            return None
        stored_n = sum(int(row["cop_sample_count"]) for row in measured)
        ph = ",".join("?" * len(ids))
        # Count original-mode rows before discarding outliers and transition
        # artifacts. Removing a known bad sample doesn't mean history was
        # lost, and must not send us back to a possibly contaminated mean.
        async with conn.execute(
            "WITH matched AS (SELECT s.cop, s.lwt, "
            "s.cop > 0 AND s.cop <= ? AND COALESCE(s.is_transition_artifact, 0) = 0 AS valid "
            "FROM cop_samples AS s WHERE s.ts BETWEEN ? AND ? "
            "AND COALESCE(s.mode, 'unknown') = ? AND COALESCE(s.boiler_active, 0) = 0 "
            f"AND EXISTS (SELECT 1 FROM cycles c WHERE c.id IN ({ph}) "
            "AND COALESCE(c.mode, 'unknown') = ? AND s.ts BETWEEN c.start_ts AND c.end_ts)) "
            "SELECT COUNT(*), COUNT(CASE WHEN valid THEN cop END), "
            "AVG(CASE WHEN valid THEN cop END), AVG(CASE WHEN valid THEN cop * cop END), "
            "AVG(CASE WHEN valid THEN lwt END) FROM matched",
            (MAX_COP, start, end, mode, *ids, mode),
        ) as cur:
            available_n, n, mean, mean_sq, lwt = await cur.fetchone()
        if available_n < stored_n:
            mean = sum(row["cop_avg"] * row["cop_sample_count"] for row in measured) / stored_n
            # Pool within- and between-segment variance only when each
            # segment has a measured spread; otherwise the spread is unknown.
            if all(row["cop_sample_stdev"] is not None for row in measured):
                var = sum(
                    row["cop_sample_count"] * (
                        row["cop_sample_stdev"] ** 2 + (row["cop_avg"] - mean) ** 2
                    ) for row in measured
                ) / stored_n
                stdev = var ** 0.5
            else:
                stdev = None
            return mean, stored_n, stdev, "low" if stored_n >= 3 else "none", None

        if n == 0:
            return None, 0, None, "none", None
        stdev = max(0.0, mean_sq - mean * mean) ** 0.5
        confidence = "high" if n >= 12 else "medium" if n >= 6 else "low" if n >= 3 else "none"
        return mean, n, stdev, confidence, lwt

    async def _apply_merge(
        self,
        keeper_id: int,
        keeper_start: float,
        keeper_end: float,
        delete_ids: list[int],
        conn: Any,
        *,
        record_receipts: bool = False,
    ) -> int:
        """v1.12.9 (#131): merge primitive.

        Shared by v18 migration (_merge_adjacent_same_mode_cycles) and
        forward path (async_merge_cycle_forward). Caller owns commit
        when conn is passed in.
        """
        victim_ph = ",".join("?" * len(delete_ids))
        async with conn.execute(
            f"SELECT 1 FROM pending_cycle_learning WHERE cycle_id IN ({victim_ph}) LIMIT 1", delete_ids,
        ) as cur:
            if await cur.fetchone() is not None:
                # Any older enrollment is exact evidence for its own cycle,
                # not for the merged keeper; never discard it as a side effect.
                return 0
        ids = [keeper_id, *delete_ids]
        ph = ",".join("?" * len(ids))
        async with conn.execute(
            f"SELECT * FROM cycles WHERE id IN ({ph}) ORDER BY id = ? DESC",
            (*ids, keeper_id),
        ) as cur:
            rows: list[aiosqlite.Row] = list(await cur.fetchall())
        mode = rows[0]["mode"] or "unknown"
        matching = [r for r in rows if (r["mode"] or "unknown") == mode]
        cop = await self._merged_cop(conn, matching, ids, keeper_start, keeper_end, mode)
        if cop is None:
            return 0
        cop_avg, cop_count, cop_stdev, cop_confidence, lwt_avg = cop

        def _weighted(key: str) -> float | None:
            observed = [
                (float(r[key]), float(r["duration_s"])) for r in matching
                if r[key] is not None and (r["duration_s"] or 0) > 0
            ]
            if not observed:
                return None
            return sum(value * duration for value, duration in observed) / sum(
                duration for _, duration in observed
            )

        duration = int(keeper_end - keeper_start)
        rps_max = max((r["rps_max"] for r in matching if r["rps_max"] is not None), default=None)
        rps_avg = _weighted("rps_avg")
        dt_avg = _weighted("dT_avg")
        outdoor = _weighted("outdoor_temp")
        thermal = _weighted("thermal_kw_avg")

        # Keep the co-fire eligibility markers with the thermal evidence
        # from those same rows. The v18 upgrade can merge before these
        # columns exist; an absent counter is not historical evidence.
        boiler_counts: dict[str, int | None] = {}
        for name in ("boiler_contribution_samples", "boiler_heat_samples", "boiler_dhw_samples"):
            if name not in rows[0].keys():
                continue
            observed = [int(r[name]) for r in matching if r[name] is not None]
            total = sum(observed)
            # Known positive observations remain evidence even if some
            # counts are missing. Don't turn partial absence into zero.
            boiler_counts[name] = total if total or len(observed) == len(matching) else None
        boiler_updates = "".join(f"{name} = ?, " for name in boiler_counts)
        await conn.execute(
            "UPDATE cycles SET end_ts = ?, duration_s = ?, "
            "cop_avg = ?, cop_sample_count = ?, cop_sample_stdev = ?, cop_confidence = ?, "
            "rps_max = ?, rps_avg = ?, dT_avg = ?, outdoor_temp = ?, thermal_kw_avg = ?, "
            f"{boiler_updates}cluster_id = NULL, is_reconstructed = 1 WHERE id = ?",
            (keeper_end, duration, cop_avg, cop_count, cop_stdev, cop_confidence,
             rps_max, rps_avg, dt_avg, outdoor, thermal, *boiler_counts.values(), keeper_id),
        )
        # #400: carry BUH/defrost flags and the peak dT of absorbed
        # runs into the keeper; a defrost in the absorbed half was
        # silently dropped before.
        await conn.execute(
            "UPDATE cycles SET "
            f"buh_used = (SELECT MAX(COALESCE(buh_used, 0)) FROM cycles WHERE id IN ({ph})), "
            f"defrost_used = (SELECT MAX(COALESCE(defrost_used, 0)) FROM cycles WHERE id IN ({ph})), "
            # #571: and their BUH / defrost seconds (#421), else the run said
            # "BUH used, 0 min" (SUM stays NULL when no half was timed)
            f"buh_s = (SELECT SUM(buh_s) FROM cycles WHERE id IN ({ph})), "
            # A zero from a different segment is not a measurement of a
            # legacy defrost. Keep an unknown total unless some defrost
            # time was actually measured; positive measured time still adds up.
            "defrost_s = (SELECT CASE WHEN SUM(defrost_s) = 0 "
            "AND MAX(defrost_used = 1 AND defrost_s IS NULL) THEN NULL "
            f"ELSE SUM(defrost_s) END FROM cycles WHERE id IN ({ph})), "
            f"dT_max = COALESCE((SELECT MAX(dT_max) FROM cycles WHERE id IN ({ph})), dT_max) "
            "WHERE id = ?",
            (*ids, *ids, *ids, *ids, *ids, keeper_id),
        )
        # Do not keep the feature vector or cluster of only the first
        # segment. Rebuild any existing keeper vector from the merged record;
        # unavailable indoor/LWT measurements use the standard null encoding.
        async with conn.execute("SELECT * FROM cycles WHERE id = ?", (keeper_id,)) as cur:
            merged = await cur.fetchone()
        vector = extract_feature_vector(dict(merged), lwt_avg=lwt_avg, thermal_kw_avg=thermal or 0.0)
        await conn.execute(
            "UPDATE features SET vector_json = ? WHERE cycle_id = ?",
            (json.dumps(vector, allow_nan=False), keeper_id),
        )
        # Reparent receipts if an existing keeper is itself merged.
        await conn.execute(
            f"UPDATE absorbed_cycle_starts SET keeper_cycle_id = ? WHERE keeper_cycle_id IN ({victim_ph})",
            (keeper_id, *delete_ids),
        )
        if record_receipts:
            await conn.execute(
                "INSERT INTO absorbed_cycle_starts(start_ts, keeper_cycle_id) "
                f"SELECT start_ts, ? FROM cycles WHERE id IN ({victim_ph})",
                (keeper_id, *delete_ids),
            )
        deleted = 0
        for did in delete_ids:
            await conn.execute(
                "DELETE FROM features WHERE cycle_id = ?", (did,)
            )
            await conn.execute(
                "DELETE FROM cycles WHERE id = ?", (did,)
            )
            deleted += 1
        return deleted

    async def async_set_cycle_quality(self, cycle_id: int, score: int) -> None:
        """#648: store a merged run's new quality score."""
        conn = self._require()
        await conn.execute(
            "UPDATE cycles SET quality_score = ? WHERE id = ?", (int(score), int(cycle_id)),
        )
        await conn.commit()

    async def async_get_dhw_cycle_count(self) -> int:
        conn = self._require()
        cur = await conn.execute("SELECT COUNT(*) FROM cycles WHERE mode='dhw'")
        row = await cur.fetchone()
        return row[0] if row else 0

    async def async_get_cycle_by_start_ts(
        self, start_ts: float,
    ) -> dict[str, Any] | None:
        """#329b: fetch a cycle row by its exact start_ts."""
        conn = self._require()
        cur = await conn.execute(
            "SELECT * FROM cycles WHERE start_ts = ? LIMIT 1",
            (float(start_ts),),
        )
        try:
            row = await cur.fetchone()
        finally:
            await cur.close()
        return dict(row) if row else None

    async def async_merge_cycle_forward(self, new_id: int) -> int:
        """v1.12.9 (#131): bridge-aware forward merge after cycle insert.

        Called by coordinator right after async_insert_cycle. Detects the
        #131 pattern (transient cycle sandwiched between two same-mode
        non-transient cycles within _R446B_MERGE_GAP_S) and collapses to
        one keeper row.

        Returns the number of cycles absorbed (0 / 1 / 2). Safe re-run:
        returns 0 if new_id is not the latest cycle row (idempotency).
        """
        conn = self._require()
        deleted = await self._merge_cycle_forward(new_id, conn)
        if deleted:
            await conn.commit()
        return deleted

    async def _merge_cycle_forward(self, new_id: int, conn: aiosqlite.Connection) -> int:
        cur = await conn.execute(
            "SELECT id, start_ts, end_ts, mode, is_transient "
            "FROM cycles WHERE end_ts IS NOT NULL "
            "ORDER BY start_ts DESC LIMIT 3"
        )
        try:
            rows = await cur.fetchall()
        finally:
            await cur.close()

        if not rows:
            return 0
        new_row = rows[0]
        if new_row[0] != new_id:
            return 0
        if new_row[4]:
            return 0
        if len(rows) < 2:
            return 0

        new_s, new_e, new_m = new_row[1], new_row[2], new_row[3]
        prev_id, prev_s, prev_e, prev_m, prev_t = rows[1]
        gap = new_s - prev_e
        if gap < 0 or gap >= _R446B_MERGE_GAP_S:
            return 0
        if prev_m != new_m:
            return 0

        # Case A: prev is non-transient -> simple 2-cycle merge.
        if not prev_t:
            deleted = await self._apply_merge(
                prev_id, prev_s, new_e, [new_id], conn=conn, record_receipts=True
            )
            return deleted

        # Case B: prev is transient -> bridge only if pp is same-mode
        # non-transient and gap(prev, pp) < threshold.
        if len(rows) < 3:
            return 0
        pp_id, pp_s, pp_e, pp_m, pp_t = rows[2]
        if pp_t or pp_m != new_m:
            return 0
        if (prev_s - pp_e) >= _R446B_MERGE_GAP_S:
            return 0
        deleted = await self._apply_merge(
            pp_id, pp_s, new_e, [prev_id, new_id], conn=conn, record_receipts=True
        )
        return deleted

    async def _backfill_null_aggregates(self) -> int:
        """Amend 7: backfill cop_avg/cop_sample_count from samples.

        Targets cycles where cop_sample_count IS NULL or 0 (aggregation
        never ran or partial). Recomputes from cop_samples excluding
        artifacts (#133: COUNT/AVG from samples, never cached value).

        Skips cycles with 0 valid samples (leave NULL).
        """
        conn = self._require()
        cur = await conn.execute(
            "SELECT id, start_ts, end_ts FROM cycles "
            "WHERE (cop_sample_count IS NULL OR cop_sample_count = 0) "
            "AND start_ts IS NOT NULL AND end_ts IS NOT NULL"
        )
        try:
            rows = await cur.fetchall()
        finally:
            await cur.close()
        if not rows:
            return 0
        backfilled = 0
        for cid, s, e in rows:
            cur = await conn.execute(
                "SELECT AVG(cop), COUNT(cop) FROM cop_samples "
                "WHERE ts BETWEEN ? AND ? AND cop IS NOT NULL "
                "AND is_transition_artifact = 0",
                (s, e),
            )
            try:
                agg = await cur.fetchone()
            finally:
                await cur.close()
            avg = agg[0] if agg is not None else None
            cnt = int(agg[1] or 0) if agg is not None else 0
            if cnt < 1:
                continue
            await conn.execute(
                "UPDATE cycles SET cop_avg = ?, cop_sample_count = ? "
                "WHERE id = ?",
                (avg, cnt, cid),
            )
            backfilled += 1
        await conn.commit()
        return backfilled

    async def async_migrate_to_v1_12_5_sample_count_fix(self) -> dict[str, Any]:
        """#133b: recompute inflated cop_sample_count from real samples.

        Stored > real*1.5 -> UPDATE. Skip 0-sample (#136 Option B).
        Marker-guard on data_migration_v1_12_5_sample_count_fix.
        """
        marker = await self.async_get_model_state(
            "data_migration_v1_12_5_sample_count_fix"
        )
        if marker and isinstance(marker, dict) and marker.get("completed"):
            return {"skipped": 1}

        conn = self._require()
        cur = await conn.execute(
            "SELECT id, start_ts, end_ts, mode, cop_sample_count "
            "FROM cycles WHERE cop_sample_count IS NOT NULL "
            "AND cop_sample_count > 0 "
            "AND start_ts IS NOT NULL AND end_ts IS NOT NULL"
        )
        try:
            rows = await cur.fetchall()
        finally:
            await cur.close()

        stats: dict[str, Any] = {
            "examined": 0,
            "updated": 0,
            "skipped_no_change": 0,
            "skipped_no_samples": 0,
            "completed": True,
            "completed_ts": _time_now(),
        }
        for cid, s, e, mode, stored in rows:
            stats["examined"] += 1
            _, real = await self._sample_aggregates(
                s, e, mode=mode, exclude_artifacts=True
            )
            if real < 1:
                stats["skipped_no_samples"] += 1
                continue
            if stored <= real * 1.5:
                stats["skipped_no_change"] += 1
                continue
            await conn.execute(
                "UPDATE cycles SET cop_sample_count = ? WHERE id = ?",
                (real, cid),
            )
            stats["updated"] += 1
        await conn.commit()
        await self.async_set_model_state(
            "data_migration_v1_12_5_sample_count_fix", stats
        )
        return stats

    async def _thermal_from_sample(
        self, sample_row: Any, mode: str
    ) -> float | None:
        """v19: thermal_kw from one cop_sample via flow_dt.

        power_w and rps are NOT stored in cop_samples, so the live
        cascade (power_cop -> flow_dt -> rps_heuristic) reduces here
        to the flow_dt branch. For DHW this matches R486 exactly. For
        heating this is a systematic small deviation vs live
        (power_cop preferred when available).
        """
        flow = sample_row["flow_lmin"]
        if flow is None:
            return None
        flow_f = float(flow)
        try:
            r1t = sample_row["r1t"]
            r4t = sample_row["r4t"]
        except (KeyError, IndexError):
            r1t = r4t = None
        if r1t is not None and r4t is not None:
            if mode == "cooling":
                delta = float(r4t) - float(r1t)
            else:
                delta = float(r1t) - float(r4t)
            if flow_f <= 0:
                return 0.0
            kw = flow_f * 0.997 * 4.186 * delta / 60.0
            if kw < 0:
                return 0.0
            if kw > 14.0:
                return None
            return round(kw, 3)
        lwt = sample_row["lwt"]
        outdoor = sample_row["outdoor"]
        if lwt is None or outdoor is None:
            return None
        dt_k = float(lwt) - float(outdoor)
        if flow_f <= 0 or dt_k <= 0:
            return None
        return round(flow_f * 0.997 * 4.186 * dt_k / 60.0, 3)

    async def async_migrate_to_v19(self) -> dict[str, Any]:
        """v19: rebuild thermal_kw_avg from cop_samples (#169).

        - eligible samples: is_transition_artifact=0, flow/lwt/outdoor set
        - >=3 samples: recompute, sanity-gate (0, MAX_THERMAL_KW]
        - <3 samples: set NULL (insufficient evidence)
        - features.vector_json[11] overwritten from new thermal_kw_avg
        - daily_summary + cop_hourly rebuilt for touched days/hours
        - marker data_migration_v19_completed (idempotent + completed_ts)
        """
        marker = await self.async_get_model_state(
            "data_migration_v19_completed"
        )
        if marker and isinstance(marker, dict) and marker.get("completed"):
            return {"skipped": 1}

        t0 = _time_now()
        conn = self._require()

        cur = await conn.execute(
            "SELECT id, start_ts, end_ts, mode, thermal_kw_avg "
            "FROM cycles "
            "WHERE (thermal_kw_avg IS NULL OR thermal_kw_avg = 0.0) "
            "AND start_ts IS NOT NULL AND end_ts IS NOT NULL"
        )
        try:
            candidates = await cur.fetchall()
        finally:
            await cur.close()

        stats: dict[str, Any] = {
            "examined": 0,
            "recovered": 0,
            "nulled": 0,
            "features_updated": 0,
            "days_rebuilt": 0,
            "hours_rebuilt": 0,
            "completed": True,
            "completed_ts": _time_now(),
        }

        touched_days: set[str] = set()
        touched_hours: set[int] = set()

        for cid, start_ts, end_ts, mode, _old in candidates:
            stats["examined"] += 1
            cur = await conn.execute(
                "SELECT ts, flow_lmin, lwt, outdoor "
                "FROM cop_samples "
                "WHERE ts >= ? AND ts <= ? "
                "AND cop IS NOT NULL "
                "AND is_transition_artifact = 0",
                (start_ts, end_ts),
            )
            try:
                samples = await cur.fetchall()
            finally:
                await cur.close()

            vals: list[float] = []
            for s in samples:
                v = await self._thermal_from_sample(
                    s, mode or "heating"
                )
                if v is not None and 0.0 < v <= MAX_THERMAL_KW:
                    vals.append(v)

            if len(vals) >= 3:
                new_thermal: float | None = round(
                    sum(vals) / len(vals), 3
                )
                stats["recovered"] += 1
            else:
                new_thermal = None
                stats["nulled"] += 1

            await conn.execute(
                "UPDATE cycles SET thermal_kw_avg = ? WHERE id = ?",
                (new_thermal, cid),
            )

            cur = await conn.execute(
                "SELECT vector_json FROM features WHERE cycle_id = ?",
                (cid,),
            )
            try:
                frow = await cur.fetchone()
            finally:
                await cur.close()
            if frow is not None:
                try:
                    vec = json.loads(frow["vector_json"])
                    json.dumps(vec, allow_nan=False)
                except (TypeError, ValueError):
                    vec = None
                if isinstance(vec, list) and len(vec) >= 12:
                    vec[11] = (
                        float(new_thermal)
                        if new_thermal is not None else 0.0
                    )
                    await conn.execute(
                        "UPDATE features SET vector_json = ? "
                        "WHERE cycle_id = ?",
                        (json.dumps(vec, allow_nan=False), cid),
                    )
                    stats["features_updated"] += 1

            try:
                day = time.strftime(
                    "%Y-%m-%d", time.localtime(float(start_ts))
                )
                touched_days.add(day)
            except (ValueError, OSError, OverflowError):
                pass
            for s in samples:
                touched_hours.add(int(float(s["ts"]) // 3600))

        await conn.commit()

        if touched_days:
            for day in touched_days:
                await conn.execute(
                    f"DELETE FROM daily_summary WHERE day = ? AND {_UNFINALIZED_DAY}", (day,)
                )
            await conn.commit()
            for day in touched_days:
                try:
                    await self.async_rollup_day(day)
                except Exception:  # pragma: no cover - defensive
                    _LOGGER.exception(
                        "v19 daily rollup failed for day=%s", day
                    )
            stats["days_rebuilt"] = len(touched_days)

        if touched_hours:
            stats["hours_rebuilt"] = (
                await self._rebuild_cop_hourly_for_hours(
                    sorted(touched_hours)
                )
            )

        stats["duration_s"] = round(_time_now() - t0, 3)
        await self.async_set_model_state(
            "data_migration_v19_completed", stats
        )
        return stats

    async def async_migrate_to_v20(self) -> dict[str, Any]:
        """v20: add r1t + r4t columns to cop_samples (#188 #184)."""
        marker = await self.async_get_model_state(
            "data_migration_v20_completed"
        )
        if marker and isinstance(marker, dict) and marker.get("completed"):
            return {"skipped": 1}

        t0 = _time_now()
        conn = self._require()
        stats: dict[str, Any] = {"columns_added": []}

        cur = await conn.execute("PRAGMA table_info(cop_samples)")
        rows = await cur.fetchall()
        existing = {row[1] for row in rows}

        if "r1t" not in existing:
            await conn.execute(
                "ALTER TABLE cop_samples ADD COLUMN r1t REAL"
            )
            stats["columns_added"].append("r1t")
        if "r4t" not in existing:
            await conn.execute(
                "ALTER TABLE cop_samples ADD COLUMN r4t REAL"
            )
            stats["columns_added"].append("r4t")

        await conn.commit()
        stats["completed"] = True
        stats["duration_s"] = round(_time_now() - t0, 3)
        await self.async_set_model_state(
            "data_migration_v20_completed", stats
        )
        return stats

    async def async_migrate_to_v21(self) -> dict[str, Any]:
        """v21: add boiler_contribution_samples column to cycles (#218 hybrid)."""
        marker = await self.async_get_model_state(
            "data_migration_v21_completed"
        )
        if marker and isinstance(marker, dict) and marker.get("completed"):
            return {"skipped": 1}

        t0 = _time_now()
        conn = self._require()
        stats: dict[str, Any] = {"columns_added": []}

        cur = await conn.execute("PRAGMA table_info(cycles)")
        rows = await cur.fetchall()
        existing = {row[1] for row in rows}

        if "boiler_contribution_samples" not in existing:
            await conn.execute(
                "ALTER TABLE cycles ADD COLUMN "
                "boiler_contribution_samples INTEGER DEFAULT 0"
            )
            stats["columns_added"].append("boiler_contribution_samples")

        await conn.commit()
        stats["completed"] = True
        stats["duration_s"] = round(_time_now() - t0, 3)
        await self.async_set_model_state(
            "data_migration_v21_completed", stats
        )
        return stats

    async def async_migrate_to_v22(self) -> dict[str, Any]:
        """v22: ensure boiler_active column exists on cop_samples (#218 hybrid).

        The column is added by async_ensure_cop_samples_table() (which
        self-heals any pre-v22 DB). This migration just records the
        completion marker so we don't re-run the check on every startup.
        """
        marker = await self.async_get_model_state(
            "data_migration_v22_completed"
        )
        if marker and isinstance(marker, dict) and marker.get("completed"):
            return {"skipped": 1}

        t0 = _time_now()
        # ensure does CREATE IF NOT EXISTS + self-healing ALTER
        await self.async_ensure_cop_samples_table()

        stats: dict[str, Any] = {"completed": True}
        stats["duration_s"] = round(_time_now() - t0, 3)
        await self.async_set_model_state(
            "data_migration_v22_completed", stats
        )
        return stats

    async def async_migrate_to_v23(self) -> dict[str, Any]:
        """v23: add boiler_heat_samples + boiler_dhw_samples to cycles.

        M2 (v1.15.0) — issue #221 foundation. Splits aggregate
        boiler_contribution_samples into heat vs DHW counters so future
        analytics can distinguish "boiler helps during HP cycle due to
        heating demand" from "boiler takes over DHW demand".
        """
        marker = await self.async_get_model_state(
            "data_migration_v23_completed"
        )
        if marker and isinstance(marker, dict) and marker.get("completed"):
            return {"skipped": 1}

        t0 = _time_now()
        conn = self._require()
        stats: dict[str, Any] = {"columns_added": []}

        cur = await conn.execute("PRAGMA table_info(cycles)")
        rows = await cur.fetchall()
        existing = {row[1] for row in rows}

        for name, decl in (
            ("boiler_heat_samples", "INTEGER DEFAULT 0"),
            ("boiler_dhw_samples", "INTEGER DEFAULT 0"),
        ):
            if name in existing:
                continue
            await conn.execute(
                f"ALTER TABLE cycles ADD COLUMN {name} {decl}"
            )
            stats["columns_added"].append(name)

        await conn.commit()
        stats["completed"] = True
        stats["duration_s"] = round(_time_now() - t0, 3)
        await self.async_set_model_state(
            "data_migration_v23_completed", stats
        )
        return stats

    async def async_migrate_to_v24(self) -> dict[str, Any]:
        """v24: ensure boiler_mode column exists on cop_samples (M2 2b-2).

        Delegates to async_ensure_cop_samples_table (PRAGMA + ALTER for
        both boiler_active and boiler_mode). Marker prevents re-run on
        every startup; the runtime PRAGMA check inside async_ensure
        also self-heals at insert/fetch/rollup time for legacy DBs that
        missed the migration (crash mid-upgrade, external DB restore).
        """
        marker = await self.async_get_model_state(
            "data_migration_v24_completed"
        )
        if marker and isinstance(marker, dict) and marker.get("completed"):
            return {"skipped": 1}

        t0 = _time_now()
        await self.async_ensure_cop_samples_table()

        stats: dict[str, Any] = {"completed": True}
        stats["duration_s"] = round(_time_now() - t0, 3)
        await self.async_set_model_state(
            "data_migration_v24_completed", stats
        )
        return stats

    async def async_migrate_to_v25(self) -> dict[str, Any]:
        """v25: merge 4h hard-cap artifacts (pre-v1.15.1 fix side effects).

        The old MAX_CYCLE_DURATION_S = 4h truncated long runs, producing
        parent cycles with duration_s == 14400 and a child starting 1 tick
        (~30s) after parent end. Real 18h run (rogervdh / ESPAltherma)
        showed as 4h in Daily Summary.

        Merge rules (false positives are worse than leftovers):
        - parent: duration_s == 14400 AND end_ts - start_ts > 14400
        - child: start_ts in [parent.end_ts, parent.end_ts + 60]
        - child.mode == parent.mode (never merge DHW into heating)
        - chain-merges until no further child matches (multi-cap runs)

        Defrost during a cycle is a FLAG, not a split (matches ESPAltherma 2
        beta src/stats.h: defrosts++ is a count, runStartedAt unchanged) —
        combined via MAX() during merge.
        """
        marker = await self.async_get_model_state(
            "data_migration_v25_completed"
        )
        if marker and isinstance(marker, dict) and marker.get("completed"):
            return {"skipped": 1}

        t0 = _time_now()
        conn = self._require()
        stats: dict[str, Any] = {
            "merged": 0, "standalone": 0, "days_rerolled": [],
        }
        merged_days: set[str] = set()

        cur = await conn.execute(
            "SELECT id, start_ts, end_ts, mode FROM cycles "
            "WHERE duration_s = 14400 AND end_ts IS NOT NULL "
            "AND (end_ts - start_ts) > 14400 "
            "ORDER BY start_ts ASC"
        )
        capped = await cur.fetchall()

        for row in capped:
            pid = row["id"]
            p_start = row["start_ts"]
            p_end = row["end_ts"]
            p_mode = row["mode"] or "unknown"

            cur = await conn.execute(
                "SELECT 1 FROM cycles WHERE id = ?", (pid,)
            )
            if await cur.fetchone() is None:  # pragma: no cover
                continue  # pragma: no cover

            merged_any = False
            while True:
                cur = await conn.execute(
                    "SELECT id, start_ts, end_ts, mode, dT_max, rps_max, "
                    "buh_used, defrost_used FROM cycles "
                    "WHERE start_ts >= ? AND start_ts <= ? AND id != ? "
                    "AND COALESCE(mode,'unknown') = ? "
                    "ORDER BY start_ts ASC LIMIT 1",
                    (p_end, p_end + 60, pid, p_mode),
                )
                child = await cur.fetchone()
                if child is None:
                    break

                child_end = child["end_ts"] if child["end_ts"] else p_end
                new_dur = int(child_end - p_start)

                await conn.execute(
                    "UPDATE cycles SET end_ts = ?, duration_s = ?, "
                    "dT_max = MAX(COALESCE(dT_max, 0), COALESCE(?, 0)), "
                    "rps_max = MAX(COALESCE(rps_max, 0), COALESCE(?, 0)), "
                    "buh_used = MAX(COALESCE(buh_used, 0), COALESCE(?, 0)), "
                    "defrost_used = MAX(COALESCE(defrost_used, 0), "
                    "COALESCE(?, 0)) "
                    "WHERE id = ?",
                    (
                        child_end, new_dur,
                        child["dT_max"], child["rps_max"],
                        child["buh_used"], child["defrost_used"],
                        pid,
                    ),
                )
                await conn.execute(
                    "UPDATE features SET cycle_id = ? WHERE cycle_id = ?",
                    (pid, child["id"]),
                )
                await conn.execute(
                    "DELETE FROM cycles WHERE id = ?", (child["id"],)
                )
                merged_days.add(time.strftime(
                    "%Y-%m-%d", time.localtime(p_start)
                ))
                if child_end:  # pragma: no cover
                    merged_days.add(time.strftime(
                        "%Y-%m-%d", time.localtime(child_end)
                    ))
                p_end = child_end
                stats["merged"] += 1
                merged_any = True

            if not merged_any:
                stats["standalone"] += 1

        await conn.commit()

        for day in sorted(merged_days):
            try:
                await self.async_rollup_day(day)
                stats["days_rerolled"].append(day)
            except Exception as err:
                _LOGGER.warning(
                    "v25 rollup failed for %s: %s", day, err
                )

        stats["completed"] = True
        stats["duration_s"] = round(_time_now() - t0, 3)
        await self.async_set_model_state(
            "data_migration_v25_completed", stats
        )
        return stats

    async def _rebuild_cop_hourly_for_hours(
        self, hours: list[int]
    ) -> int:
        """v19: rebuild cop_hourly for explicit hour buckets.

        Mirrors async_rollup_cop_hourly UPSERT body but scoped to the
        given hours (not a now-relative window).
        """
        if not hours:
            return 0
        await self.async_ensure_cop_samples_table()
        await self.async_create_cop_hourly_v14()
        conn = self._require()
        placeholders = ",".join("?" * len(hours))
        async with conn.execute(
            "SELECT ts, cop, lwt, outdoor, flow_lmin, mode "
            "FROM cop_samples "
            f"WHERE CAST(ts / 3600 AS INTEGER) IN ({placeholders}) "
            "AND is_transition_artifact = 0 "
            # #443: same pure-HP filter as async_rollup_cop_hourly
            "AND (boiler_active IS NULL OR boiler_active = 0)",
            hours,
        ) as cur:
            rows = await cur.fetchall()
        if not rows:
            return 0

        buckets: dict[tuple[int, str], list[Any]] = {}
        for r in rows:
            ts_hour = int(float(r["ts"]) // 3600)
            mode = r["mode"] or "unknown"
            buckets.setdefault((ts_hour, mode), []).append(r)

        upserted = 0
        for (ts_hour, mode), samples in buckets.items():
            cops = sorted(float(s["cop"]) for s in samples)
            n = len(cops)
            if n == 0:  # pragma: no cover - buckets always have >=1 sample
                continue
            mean = sum(cops) / n
            lwts = [
                float(s["lwt"]) for s in samples
                if s["lwt"] is not None
            ]
            outdoors = [
                float(s["outdoor"]) for s in samples
                if s["outdoor"] is not None
            ]
            flows = [
                float(s["flow_lmin"]) for s in samples
                if s["flow_lmin"] is not None
            ]
            std = (
                (sum((c - mean) ** 2 for c in cops) / n) ** 0.5
                if n > 1 else 0.0
            )
            await conn.execute(
                "INSERT INTO cop_hourly ("
                "ts_hour, mode, n_samples, cop_mean, cop_p10, cop_p50, "
                "cop_p90, cop_std, lwt_mean, outdoor_mean, outdoor_min, "
                "outdoor_max, flow_mean, updated_ts) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(ts_hour, mode) DO UPDATE SET "
                "n_samples=excluded.n_samples, "
                "cop_mean=excluded.cop_mean, "
                "cop_p10=excluded.cop_p10, "
                "cop_p50=excluded.cop_p50, "
                "cop_p90=excluded.cop_p90, "
                "cop_std=excluded.cop_std, "
                "lwt_mean=excluded.lwt_mean, "
                "outdoor_mean=excluded.outdoor_mean, "
                "outdoor_min=excluded.outdoor_min, "
                "outdoor_max=excluded.outdoor_max, "
                "flow_mean=excluded.flow_mean, "
                "updated_ts=excluded.updated_ts",
                (
                    ts_hour, mode, n, mean,
                    self._percentile(cops, 0.10),
                    self._percentile(cops, 0.50),
                    self._percentile(cops, 0.90),
                    std,
                    (sum(lwts) / len(lwts)) if lwts else None,
                    (sum(outdoors) / len(outdoors)) if outdoors else None,
                    min(outdoors) if outdoors else None,
                    max(outdoors) if outdoors else None,
                    (sum(flows) / len(flows)) if flows else None,
                    _time_now(),
                ),
            )
            upserted += 1
        await conn.commit()
        return upserted

    async def _rebuild_cop_hourly_for_affected_hours(self) -> int:
        """R447: DELETE + rebuild cop_hourly buckets touched by migration.

        Only rebuilds hours spanned by cycles that migration changed
        (non-artifact + is_reconstructed + is_transient + all cycle
        modifications made so far). Excludes is_transition_artifact=1.
        n_samples = COUNT(*) from samples (#133).
        """
        conn = self._require()
        cur = await conn.execute(
            "SELECT DISTINCT CAST(cop_samples.ts / 3600 AS INTEGER) AS h "
            "FROM cop_samples "
            "WHERE is_transition_artifact = 1 "
            "   OR mode_original IS NOT NULL"
        )
        try:
            hours = [int(r[0]) for r in await cur.fetchall()]
        finally:
            await cur.close()
        if not hours:
            return 0
        rebuilt = 0
        for h in hours:
            await conn.execute(
                "DELETE FROM cop_hourly WHERE ts_hour = ?", (h,)
            )
            cur = await conn.execute(
                "SELECT mode, COUNT(*) AS n, AVG(cop) AS avg "
                "FROM cop_samples "
                "WHERE CAST(ts / 3600 AS INTEGER) = ? "
                "AND is_transition_artifact = 0 "
                "AND cop IS NOT NULL AND mode IS NOT NULL "
                "GROUP BY mode",
                (h,),
            )
            try:
                rows = await cur.fetchall()
            finally:
                await cur.close()
            for mode, n, avg in rows:
                await conn.execute(
                    "INSERT INTO cop_hourly "
                    "(ts_hour, mode, n_samples, cop_mean, updated_ts) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (h, mode, int(n), avg, _time_now()),
                )
            rebuilt += 1
        await conn.commit()
        return rebuilt

    async def _rebuild_daily_summary_for_affected_days(self) -> int:
        """R448: DELETE + rebuild daily_summary rows for touched days.

        Rebuilds from corrected cycles (after all prior modifications).
        Uses existing async_rollup_day logic.
        """
        conn = self._require()
        # v1.19.7 #260: also rebuild days touched by cross-midnight
        # cycles (both source and target) so pro-rata attribution
        # applies to the full cycle.
        cur = await conn.execute(
            "SELECT DISTINCT day FROM ("
            "  SELECT date(start_ts, 'unixepoch') AS day FROM cycles "
            "  WHERE is_reconstructed = 1 "
            "     OR mode_original IS NOT NULL "
            "     OR is_dhw_tail = 1 "
            "  UNION "
            "  SELECT date(start_ts, 'unixepoch') AS day FROM cycles "
            "  WHERE end_ts IS NOT NULL "
            "    AND date(start_ts, 'unixepoch') != date(end_ts, 'unixepoch') "
            "  UNION "
            "  SELECT date(end_ts, 'unixepoch') AS day FROM cycles "
            "  WHERE end_ts IS NOT NULL "
            "    AND date(start_ts, 'unixepoch') != date(end_ts, 'unixepoch') "
            ")"
        )
        try:
            days = [r[0] for r in await cur.fetchall() if r[0]]
        finally:
            await cur.close()
        if not days:
            return 0
        for day in days:
            await conn.execute(
                f"DELETE FROM daily_summary WHERE day = ? AND {_UNFINALIZED_DAY}", (day,)
            )
        await conn.commit()
        for day in days:
            try:
                await self.async_rollup_day(day)
            except Exception:  # pragma: no cover - defensive, rollup idempotent
                _LOGGER.exception(
                    "v18 R448 rebuild failed for day=%s", day
                )
        return len(days)

    async def async_migrate_to_v26(self) -> dict[str, Any]:
        """v1.19.7 #12: null thermal_kw_avg for short cycles (<90s)."""
        m = await self.async_get_model_state("data_migration_v26_completed")
        if m and isinstance(m, dict) and m.get("completed"):
            return {"nulled_short_cycles": 0, "completed": True}
        conn = self._require()
        cur = await conn.execute(
            "UPDATE cycles SET thermal_kw_avg = NULL "
            "WHERE duration_s < 90 AND thermal_kw_avg IS NOT NULL"
        )
        await conn.commit()
        n = cur.rowcount or 0
        await cur.close()
        await self.async_set_model_state(
            "data_migration_v26_completed",
            {"completed": True, "nulled_short_cycles": n},
        )
        return {"nulled_short_cycles": n, "completed": True}


    async def async_migrate_to_v27(self) -> dict[str, Any]:
        """v1.19.7 #260/#261: fix overlapping cycle pairs + rebuild summaries.

        Idempotent via data_migration_v27_completed marker.
        """
        marker = await self.async_get_model_state(
            "data_migration_v27_completed"
        )
        if marker and isinstance(marker, dict) and marker.get("completed"):
            return {"skipped": 1}

        conn = self._require()
        cur = await conn.execute(
            "SELECT a.id, a.start_ts, a.end_ts, b.start_ts "
            "FROM cycles a "
            "JOIN cycles b ON b.start_ts > a.start_ts "
            "  AND b.start_ts < a.end_ts "
            "WHERE a.end_ts IS NOT NULL "
            "  AND (a.parent_cycle_id IS NULL OR a.parent_cycle_id = 0) "
            "  AND (b.parent_cycle_id IS NULL OR b.parent_cycle_id = 0) "
            "ORDER BY a.start_ts ASC"
        )
        try:
            overlaps = await cur.fetchall()
        finally:
            await cur.close()

        fixed = 0
        affected_days: set[str] = set()
        for a_id, a_start, a_end, b_start in overlaps:
            new_dur = int(b_start - a_start)
            if new_dur <= 0:  # pragma: no cover — query guarantees > 0
                continue
            await conn.execute(
                "UPDATE cycles SET end_ts = ?, duration_s = ? WHERE id = ?",
                (float(b_start), new_dur, int(a_id)),
            )
            fixed += 1
            for ts in (a_start, a_end, b_start):
                affected_days.add(
                    time.strftime("%Y-%m-%d", time.localtime(float(ts)))
                )
        await conn.commit()

        for day in affected_days:
            try:
                await self.async_rollup_day(day)
            except Exception:
                _LOGGER.exception("v27 rollup failed for day=%s", day)

        try:
            await self._rebuild_daily_summary_for_affected_days()
        except Exception:
            _LOGGER.exception("v27 rebuild affected days failed")

        stats = {
            "overlap_fixed": fixed,
            "days_rebuilt": len(affected_days),
            "completed": True,
        }
        await self.async_set_model_state(
            "data_migration_v27_completed", stats
        )
        return stats

    async def async_migrate_to_v28(self) -> dict[str, Any]:
        """v1.19.9 #123: re-classify historical cop_samples (0.65 factor).

        Pre-v1.19.9 ran _flag_carnot_artifacts (0.55 Carnot factor) only
        during migrations. Impossible samples between migrations stayed
        unmarked. v1.19.9 introduced per-insert classification (0.65
        factor, 1.5x Carnot reject). This migration reclassifies all
        historical samples:

          accept + was_flagged -> unflag (0.55 was too strict)
          flag   + not flagged -> flag (0.65 catches more)
          reject + not flagged -> flag + count rejected (audit trail)
          unchanged cases -> no-op

        Idempotent via data_migration_v28_completed marker.
        """
        marker = await self.async_get_model_state(
            "data_migration_v28_completed"
        )
        if marker and isinstance(marker, dict) and marker.get("completed"):
            return {"skipped": 1}

        from ..engine.physics import classify_cop_sample

        conn = self._require()
        cur = await conn.execute(
            "SELECT id, cop, lwt, outdoor, mode, is_transition_artifact "
            "FROM cop_samples "
            "WHERE mode IN ('heating', 'dhw') "
            "  AND lwt IS NOT NULL AND outdoor IS NOT NULL"
        )
        try:
            rows = await cur.fetchall()
        finally:
            await cur.close()

        scanned = 0
        unflagged = 0
        flagged = 0
        rejected = 0

        for r in rows:
            scanned += 1
            sample_id, cop, lwt, outdoor, mode, was_flagged = r
            cls = classify_cop_sample(mode, lwt, outdoor, cop)
            if cls == "not_applicable":
                continue

            new_flag = 1 if cls in ("flag", "reject") else 0
            old_flag = int(was_flagged or 0)
            if new_flag == old_flag:
                continue

            await conn.execute(
                "UPDATE cop_samples SET is_transition_artifact = ? "
                "WHERE id = ?",
                (new_flag, sample_id),
            )
            if new_flag == 1:
                if cls == "reject":
                    rejected += 1
                else:
                    flagged += 1
            else:
                unflagged += 1

        await conn.commit()

        stats = {
            "scanned": scanned,
            "unflagged": unflagged,
            "flagged": flagged,
            "rejected": rejected,
            "completed": True,
        }
        await self.async_set_model_state(
            "data_migration_v28_completed", stats
        )
        _LOGGER.info(
            "v28 migration: scanned=%d unflagged=%d flagged=%d rejected=%d",
            scanned, unflagged, flagged, rejected,
        )
        return stats


    async def async_migrate_to_v29(self) -> dict[str, Any]:
        """v1.20.1 #292: rebuild daily_summary with R709+R710 semantics."""
        marker_state = await self.async_get_model_state(
            "data_migration_v29_completed"
        )
        if marker_state and isinstance(marker_state, dict) \
                and marker_state.get("completed"):
            return {"skipped": 1}

        days_rebuilt = await self._rebuild_all_daily_summary()
        stats = {"days_rebuilt": days_rebuilt, "completed": True}
        await self.async_set_model_state(
            "data_migration_v29_completed", stats
        )
        _LOGGER.info("v29 migration: days_rebuilt=%d", days_rebuilt)
        return stats


    async def async_migrate_to_v31(self) -> dict[str, Any]:
        """#415: rebuild cop_hourly rows that no longer match their samples.

        prod-1 kept two heating hours (n 1, mean 16.5 / 16.1) written on
        2026-10-31 while their hours now hold 10 normal samples: the
        rollup only re-rolls recent hours and v30 only hours with flagged
        samples. Every row whose count or mean differs from its unflagged
        samples is rebuilt; a row without samples is deleted.
        """
        return await self._repair_cop_hourly("data_migration_v31_completed", "v31")

    async def async_migrate_to_v35(self) -> dict[str, Any]:
        """#605: rebuild the hours the roll-up cut at its window edge.

        The roll-up window started mid-hour, so the hour turning 30 days
        old was re-rolled from its newest samples only. Same repair as
        v31 for mismatching hours, but preserve aggregates where raw
        samples for that hour and mode are no longer available."""
        return await self._repair_cop_hourly(
            "data_migration_v35_completed", "v35", preserve_summary_only=True,
        )

    async def _repair_cop_hourly(
        self, marker_key: str, tag: str, *, preserve_summary_only: bool = False,
    ) -> dict[str, Any]:
        """Rebuild cop_hourly rows that differ from their samples, once."""
        marker = await self.async_get_model_state(marker_key)
        if isinstance(marker, dict) and marker.get("completed"):
            return {"skipped": 1}
        await self.async_ensure_cop_samples_table()
        await self.async_create_cop_hourly_v14()
        conn = self._require()
        async with conn.execute(
            "SELECT CAST(ts / 3600 AS INTEGER), COALESCE(mode, 'unknown'), "
            "COUNT(*), AVG(cop) FROM cop_samples "
            "WHERE COALESCE(is_transition_artifact, 0) = 0 "
            # same pure-HP filter as the roll-up (#443)
            "AND COALESCE(boiler_active, 0) = 0 GROUP BY 1, 2"
        ) as cur:
            actual = {(int(r[0]), r[1]): (int(r[2]), float(r[3]))
                      for r in await cur.fetchall()}
        async with conn.execute(
            "SELECT ts_hour, mode, n_samples, cop_mean FROM cop_hourly"
        ) as cur:
            stored = [(int(r[0]), r[1], int(r[2]), float(r[3]))
                      for r in await cur.fetchall()]
        raw_keys: set[tuple[int, str]] = set()
        if preserve_summary_only:
            # Distinguish pruned/unavailable raw data from raw samples that
            # are known to be present but all ineligible for aggregation.
            async with conn.execute(
                "SELECT DISTINCT CAST(ts / 3600 AS INTEGER), COALESCE(mode, 'unknown') "
                "FROM cop_samples"
            ) as cur:
                raw_keys = {(int(r[0]), r[1]) for r in await cur.fetchall()}
        orphans: list[tuple[int, str]] = []
        rebuild: set[int] = set()
        for hour, mode, n, mean in stored:
            got = actual.get((hour, mode))
            if got is None:
                if not preserve_summary_only or (hour, mode) in raw_keys:
                    orphans.append((hour, mode))
            elif got[0] != n or abs(got[1] - mean) > 1e-6:
                rebuild.add(hour)
        for hour, mode in orphans:
            await conn.execute(
                "DELETE FROM cop_hourly WHERE ts_hour = ? AND mode = ?",
                (hour, mode),
            )
        hours = sorted(rebuild)
        for i in range(0, len(hours), 500):
            chunk = hours[i:i + 500]
            if not preserve_summary_only:
                ph = ",".join("?" * len(chunk))
                await conn.execute(
                    f"DELETE FROM cop_hourly WHERE ts_hour IN ({ph})", chunk
                )
            # v35 upserts rebuilt modes without dropping a sibling mode
            # whose aggregate has outlived its raw samples.
            await self._rebuild_cop_hourly_for_hours(chunk)
        await conn.commit()
        stats = {"hours_rebuilt": len(hours), "rows_deleted": len(orphans),
                 "completed": True}
        await self.async_set_model_state(marker_key, stats)
        _LOGGER.info("%s migration: %s", tag, stats)
        return stats

    async def async_migrate_to_v32(self) -> dict[str, Any]:
        """#419: rebuild runs lost on an HA restart from the COP samples.

        Before #417 an HA restart during a run dropped the part before the
        restart: no cycle row, but COP samples kept being written while the
        compressor ran (prod-1: 11-02, 11-15, 11-16, 11-18 up to 11 h). Only
        samples BETWEEN two stored cycles and outside every cycle window
        are used (a trailing run may still be open). Samples at most
        BACKFILL_CHAIN_GAP_S apart and of one mode form a run; a run of at
        least BACKFILL_MIN_RUN_S becomes a cycle with is_reconstructed = 1.
        A run whose last sample is within BACKFILL_EDGE_S of the next cycle
        continued into it (the restart) and ends there. The days touched
        are re-rolled.
        """
        marker = await self.async_get_model_state("data_migration_v32_completed")
        if isinstance(marker, dict) and marker.get("completed"):
            return {"skipped": 1}
        await self.async_ensure_cop_samples_table()
        conn = self._require()
        async with conn.execute(
            "SELECT start_ts, end_ts FROM cycles WHERE end_ts IS NOT NULL "
            "ORDER BY start_ts"
        ) as cur:
            windows = [(float(r[0]), float(r[1])) for r in await cur.fetchall()]
        async with conn.execute(
            "SELECT ts, COALESCE(mode, 'unknown'), cop FROM cop_samples "
            "WHERE cop > 0 ORDER BY ts"
        ) as cur:
            samples = [(float(r[0]), r[1], float(r[2])) for r in await cur.fetchall()]
        runs = _lost_runs(windows, samples)
        days: set[str] = set()
        for start, end, mode, cops in runs:
            await conn.execute(
                "INSERT OR IGNORE INTO cycles (start_ts, end_ts, duration_s, "
                "mode, cop_avg, cop_sample_count, is_transient, "
                "is_reconstructed) VALUES (?, ?, ?, ?, ?, ?, 0, 1)",
                (start, end, int(end - start), mode,
                 sum(cops) / len(cops), len(cops)),
            )
            first = _dt.date.fromisoformat(report_dates.local_day(start, self.report_tz))
            end_day = report_dates.local_day(end, self.report_tz)
            last = _dt.date.fromisoformat(end_day)
            offset = int(end == report_dates.day_start_ts(end_day, self.report_tz))
            for n in range((last - first).days + 1 - offset):
                days.add((first + _dt.timedelta(days=n)).isoformat())
        await conn.commit()
        rerolled = 0
        for day in sorted(days):
            # A reconstructed run does not prove complete coverage for all
            # modes and event counts. Never replace an existing historical day.
            async with conn.execute(
                "SELECT 1 FROM daily_summary WHERE day = ? LIMIT 1", (day,),
            ) as cur:
                already_summarized = await cur.fetchone() is not None
            if not already_summarized and await self.async_rollup_day(day, preserve_history=True):
                rerolled += 1
        stats = {
            "runs_rebuilt": len(runs),
            "minutes_rebuilt": round(sum(e - s for s, e, _, _ in runs) / 60.0, 1),
            "days_rerolled": rerolled,
            "completed": True,
        }
        await self.async_set_model_state("data_migration_v32_completed", stats)
        _LOGGER.info("v32 migration (lost runs): %s", stats)
        return stats

    async def async_rescore_all_cycles(self, rescorer: Any) -> dict[str, Any]:
        """#421: rescore every stored cycle once with ``rescorer``.

        ``rescorer(rows, events_by_day) -> {id: score | None}`` (see
        engine.quality_scorer.rescore_history). daily_summary is re-rolled
        so quality averages follow. Marker
        ``data_migration_quality_v2_completed``.
        """
        marker = await self.async_get_model_state("data_migration_quality_v2_completed")
        if isinstance(marker, dict) and marker.get("completed"):
            return {"skipped": 1}
        conn = self._require()
        async with conn.execute(
            "SELECT id, start_ts, end_ts, duration_s, mode, dT_max, buh_used, "
            "buh_s, defrost_used, defrost_s, dhw_tank_temp, is_transient, "
            "is_reconstructed, is_run_segment, quality_score, quality_version FROM cycles "
            "WHERE end_ts IS NOT NULL ORDER BY start_ts"
        ) as cur:
            rows = [dict(r) for r in await cur.fetchall()]
        events = await self.async_runtime_events_by_day()
        scores = rescorer(rows, events)
        changed = 0
        for row in rows:
            new = scores.get(row["id"], row["quality_score"])
            if new != row["quality_score"]:
                await conn.execute(
                    "UPDATE cycles SET quality_score = ? WHERE id = ?",
                    (new, row["id"]),
                )
                changed += 1
        await conn.commit()
        days = await self._rebuild_all_daily_summary()
        stats = {"cycles": len(rows), "changed": changed, "days_rebuilt": days,
                 "completed": True}
        await self.async_set_model_state("data_migration_quality_v2_completed", stats)
        _LOGGER.info("quality rescore (#421): %s", stats)
        return stats

    async def async_cycle_off_gaps(self) -> dict[str, list[float]]:
        """#415: pause before each stored cycle, per mode (seconds).

        Pause = start of the cycle - end of the previous cycle (any mode,
        transients included, as at close time); only non-transient cycles
        contribute, matching AdaptiveThresholds.observe_cycle.
        """
        conn = self._require()
        async with conn.execute(
            "SELECT start_ts, end_ts, mode, is_transient FROM cycles "
            "WHERE start_ts IS NOT NULL AND end_ts IS NOT NULL "
            "AND start_ts <= end_ts AND end_ts <= ? ORDER BY start_ts ASC",
            (time.time(),),
        ) as cur:
            rows = await cur.fetchall()
        out: dict[str, list[float]] = {}
        prev_end: float | None = None
        for start, end, mode, transient in rows:
            if prev_end is not None and not transient:
                gap = float(start) - prev_end
                if gap >= 0:
                    out.setdefault(mode or "unknown", []).append(gap)
            # A nested overlap cannot make the prior occupied interval end early.
            prev_end = float(end) if prev_end is None else max(prev_end, float(end))
        return out

    async def async_migrate_to_v30(self) -> dict[str, Any]:
        """#408 B/C: flag legacy COP outliers, rebuild affected hours and
        every daily_summary day with the current semantics.

        Samples stored before the #391 / #394 gates (COP > MAX_COP, or
        heating / DHW below COP_FLOOR) were never flagged, so cop_hourly
        kept hours with means of 0.47 or 16.5. Hours whose only samples
        are flagged are deleted, the rest rebuilt. daily_summary is
        re-rolled so older days get the #401 / #408 min/max rules.
        """
        marker = await self.async_get_model_state("data_migration_v30_completed")
        if isinstance(marker, dict) and marker.get("completed"):
            return {"skipped": 1}
        await self.async_ensure_cop_samples_table()
        await self.async_create_cop_hourly_v14()
        conn = self._require()
        cur = await conn.execute(
            "UPDATE cop_samples SET is_transition_artifact = 1 "
            "WHERE COALESCE(is_transition_artifact, 0) = 0 AND ("
            "cop > ? OR (COALESCE(mode, 'unknown') IN ('heating', 'dhw') "
            "AND cop < ?))",
            (float(MAX_COP), float(COP_FLOOR)),
        )
        flagged = int(cur.rowcount or 0)
        await cur.close()
        await conn.commit()
        async with conn.execute(
            "SELECT DISTINCT CAST(ts / 3600 AS INTEGER) FROM cop_samples "
            "WHERE is_transition_artifact = 1"
        ) as c2:
            hours = [int(h[0]) for h in await c2.fetchall()]
        for i in range(0, len(hours), 500):
            chunk = hours[i:i + 500]
            ph = ",".join("?" * len(chunk))
            await conn.execute(
                f"DELETE FROM cop_hourly WHERE ts_hour IN ({ph})", chunk
            )
            await conn.commit()
            await self._rebuild_cop_hourly_for_hours(chunk)
        await conn.commit()
        days = await self._rebuild_all_daily_summary()
        stats = {
            "flagged_samples": flagged, "hours_rebuilt": len(hours),
            "days_rebuilt": days, "completed": True,
        }
        await self.async_set_model_state("data_migration_v30_completed", stats)
        _LOGGER.info("v30 migration: %s", stats)
        return stats

    async def async_migrate_to_v33(self) -> dict[str, Any]:
        """#436: fill daily_summary.runs for every stored day (re-roll once).

        Marker ``data_migration_v33_completed``.
        """
        marker = await self.async_get_model_state("data_migration_v33_completed")
        if isinstance(marker, dict) and marker.get("completed"):
            return {"skipped": 1}
        days = await self._rebuild_all_daily_summary()
        stats = {"days_rebuilt": days, "completed": True}
        await self.async_set_model_state("data_migration_v33_completed", stats)
        _LOGGER.info("v33 migration (daily runs): %s", stats)
        return stats

    async def async_migrate_to_v34(self) -> dict[str, Any]:
        """#473: back-fill heat, power and compressor speed of older samples.

        thermal_kw = flow / 60 x (R1T - R4T) x 4.186, power_w = thermal_kw /
        COP x 1000, rps = rps_avg of the stored run that contains the sample
        (approximate). Only fill missing power and speed; never replace
        sample values when deriving heat. is_reconstructed = 1. Skipped
        (left NULL): no flow, R1T <= R4T, no COP, transition artefacts,
        boiler active. Marker
        ``data_migration_v34_completed``.
        """
        marker = await self.async_get_model_state("data_migration_v34_completed")
        if isinstance(marker, dict) and marker.get("completed"):
            return {"skipped": 1}
        await self.async_ensure_cop_samples_table()
        conn = self._require()
        cur = await conn.execute(
            "UPDATE cop_samples SET "
            "thermal_kw = flow_lmin / 60.0 * (r1t - r4t) * 4.186, "
            "power_w = COALESCE(power_w, flow_lmin / 60.0 * (r1t - r4t) * 4.186 / cop * 1000.0), "
            "rps = COALESCE(rps, (SELECT c.rps_avg FROM cycles c WHERE c.start_ts <= cop_samples.ts "
            "AND COALESCE(c.end_ts, c.start_ts) >= cop_samples.ts "
            "ORDER BY c.start_ts DESC LIMIT 1)), "
            "is_reconstructed = 1 "
            "WHERE thermal_kw IS NULL AND flow_lmin > 0 AND r1t > r4t AND cop > 0 "
            "AND COALESCE(is_transition_artifact, 0) = 0 AND COALESCE(boiler_active, 0) = 0"
        )
        rows = int(cur.rowcount or 0)
        await cur.close()
        await conn.commit()
        stats = {"samples_reconstructed": rows, "completed": True}
        await self.async_set_model_state("data_migration_v34_completed", stats)
        _LOGGER.info("v34 migration (sample heat / power / speed): %s", stats)
        return stats

    async def async_migrate_to_v38(self) -> dict[str, Any]:
        """#1222: power basis and observed stability columns; older samples
        stay unknown (their legacy power_stable flag never qualifies them)."""
        from .cop_provenance import migrate_v38
        stats = await migrate_v38(self)
        _LOGGER.info("v38 migration (COP sample power provenance): %s", stats)
        return stats

    async def async_hmax_samples(self, since_ts: float) -> list[tuple[Any, ...]] | None:
        """#473: (ts, outdoor, water, thermal_kw, rps, is_reconstructed) of
        heating samples with heat and speed, for learning the maximum heat.

        None means the read failed or the database is closed; an empty
        list means the query succeeded and no eligible rows exist."""
        if self._conn is None:
            return None
        try:
            cur = await self._conn.execute(
                "SELECT ts, outdoor, COALESCE(lwt, r1t), thermal_kw, rps, "
                "COALESCE(is_reconstructed, 0) FROM cop_samples "
                # #1222: measured water-side heat only (flow and a positive dT)
                f"WHERE ts >= ? AND ts <= ? AND mode = 'heating' AND {INDEPENDENT_HEAT} AND rps > 0 "
                "AND COALESCE(is_transition_artifact, 0) = 0 AND COALESCE(boiler_active, 0) = 0",
                (float(since_ts), time.time()),
            )
            try:
                rows = await cur.fetchall()
            finally:
                await cur.close()
        except sqlite3.Error:
            _LOGGER.warning("Hmax sample read failed; retaining previous learned capacity", exc_info=True)
            return None
        return [tuple(r) for r in rows]

    async def _summary_cycle_days(self, *, include_open: bool = False) -> list[str]:
        """Days touched by retained cycles in HA's reporting timezone."""
        sql = ("SELECT DISTINCT start_ts, end_ts FROM cycles WHERE start_ts <= ? "
               "AND (end_ts IS NULL OR (end_ts <= ? AND start_ts <= end_ts))")
        if not include_open:
            sql += " AND end_ts IS NOT NULL"
        now = time.time()
        async with self._require().execute(sql, (now, now)) as cur:
            rows = await cur.fetchall()
        days: set[str] = set()
        for start_ts, end_ts in rows:
            try:
                first = report_dates.local_day(float(start_ts), self.report_tz)
                start_day = _dt.date.fromisoformat(first)
                if end_ts is None:
                    days.add(first)
                    continue
                stop = float(end_ts)
                last = report_dates.local_day(stop, self.report_tz)
                end_day = _dt.date.fromisoformat(last)
                n_days = (end_day - start_day).days
                # A cycle ending at local midnight does not touch the new day.
                if stop == report_dates.day_start_ts(last, self.report_tz):
                    n_days -= 1
            except (TypeError, ValueError, OverflowError, OSError):
                continue  # Ignore legacy records outside the calendar range.
            days.update((start_day + _dt.timedelta(days=i)).isoformat() for i in range(n_days + 1))
        return sorted(days)

    async def _rebuild_all_daily_summary(self) -> int:
        """Rebuild only local days intersected by sufficiently retained cycles."""
        days = await self._summary_cycle_days(include_open=True)
        rebuilt = 0
        for day in days:
            if await self.async_rollup_day(day, preserve_history=True):
                rebuilt += 1
        return rebuilt

    async def async_migrate_cop_samples_mode_default_v15(self) -> int:
        # v1.6.5 R298: NULL mode -> 'unknown'. Idempotent.
        await self.async_ensure_cop_samples_table()
        conn = self._require()
        cur = await conn.execute(
            "UPDATE cop_samples SET mode = 'unknown' WHERE mode IS NULL"
        )
        try:
            updated = int(cur.rowcount or 0)
        finally:
            await cur.close()
        await conn.commit()
        return updated

    async def async_insert_features(
        self, cycle_id: int, vector: list[float]
    ) -> None:
        conn = self._require()
        await conn.execute(
            "INSERT OR REPLACE INTO features (cycle_id, vector_json) VALUES (?,?)",
            (int(cycle_id), json.dumps(list(vector), allow_nan=False)),
        )
        await conn.commit()

    @contextlib.asynccontextmanager
    async def _cycle_learning_transaction(self) -> AsyncIterator[aiosqlite.Connection]:
        """Keep unrelated writes on the primary connection out of this commit."""
        self._require()
        if self._path == ":memory:":
            raise ValueError("the learner journal requires a durable SQLite database")
        async with aiosqlite.connect(self._path) as conn:
            conn.row_factory = aiosqlite.Row
            await conn.execute("PRAGMA foreign_keys=ON")
            await conn.execute("PRAGMA synchronous = NORMAL")  # #1557: as the main connection
            try:
                await conn.execute("BEGIN IMMEDIATE")
                yield conn
                await conn.commit()
            except (Exception, asyncio.CancelledError):
                await conn.rollback()
                raise

    @property
    def supports_cycle_learning_journal(self) -> bool:
        return self._path != ":memory:"

    async def async_cycle_learning_ack(self) -> int | None:
        ack = await self.async_get_model_state("cycle_learning_ack_v1")
        return ack.get("cycle_id") if isinstance(ack, dict) else None

    async def async_insert_cycle_with_learning(
        self, record: dict[str, Any], observation: dict[str, Any],
    ) -> tuple[int | None, int]:
        """Commit a new raw cycle, resolve forward merge, and enroll only a keeper."""
        async with self._cycle_learning_transaction() as conn:
            cid = await self._insert_cycle(record, conn)
            if cid is None or record.get("is_transient"):
                return cid, 0
            absorbed = await self._merge_cycle_forward(cid, conn)
            if not absorbed:
                counts = await conn.execute_fetchall("SELECT COUNT(*) FROM pending_cycle_learning")
                if counts[0][0] >= PENDING_CYCLE_LEARNING_MAX:
                    raise RuntimeError("cycle learning journal full; raw-only recording required")
                await conn.execute(
                    "INSERT INTO pending_cycle_learning(cycle_id, observation_json) VALUES (?, ?)",
                    (cid, json.dumps(observation, allow_nan=False)),
                )
            return cid, absorbed

    async def async_cycle_learning_absorbed(self, start_ts: float) -> bool:
        """Whether a retry's exact start belongs to a retained merge keeper."""
        async with self._require().execute(
            "SELECT 1 FROM absorbed_cycle_starts WHERE start_ts = ?", (start_ts,),
        ) as cur:
            return await cur.fetchone() is not None

    async def async_pending_cycle_learning(self) -> list[tuple[int, dict[str, Any]]]:
        """Only explicit forward enrollments, in insertion order."""
        async with self._require().execute(
            "SELECT cycle_id, observation_json FROM pending_cycle_learning ORDER BY cycle_id"
        ) as cur:
            return [(row[0], json.loads(row[1])) for row in await cur.fetchall()]

    async def async_finish_cycle_learning(
        self, cid: int, baseline: dict[str, Any], adaptive: dict[str, Any],
    ) -> bool:
        """Consume the exact enrollment and write both learners, or do neither."""
        from ..const import MODEL_STATE_ADAPTIVE

        async with self._cycle_learning_transaction() as conn:
            async with conn.execute("DELETE FROM pending_cycle_learning WHERE cycle_id = ?", (cid,)) as cur:
                if cur.rowcount != 1:
                    return False
            now = time.time()
            await conn.executemany(
                "INSERT OR REPLACE INTO model_state(key, value_json, updated_ts) VALUES (?, ?, ?)",
                [("baseline_state", json.dumps(baseline, allow_nan=False), now),
                 (MODEL_STATE_ADAPTIVE, json.dumps(adaptive, allow_nan=False), now),
                 ("cycle_learning_ack_v1", json.dumps({"cycle_id": cid}), now)],
            )
        return True

    async def async_publish_relearn_models(
        self, baseline: dict[str, Any], adaptive: dict[str, Any] | None,
    ) -> None:
        """Commit a rebuilt baseline and its duration learner together."""
        from ..const import MODEL_STATE_ADAPTIVE

        now = time.time()
        rows = [("baseline_state", json.dumps(baseline), now)]
        if adaptive is not None:
            rows.append((MODEL_STATE_ADAPTIVE, json.dumps(adaptive), now))

        async def write(conn: aiosqlite.Connection) -> None:
            await conn.execute("BEGIN IMMEDIATE")
            try:
                await conn.executemany(
                    "INSERT OR REPLACE INTO model_state(key, value_json, updated_ts) VALUES (?, ?, ?)",
                    rows,
                )
                await conn.commit()
            except (Exception, asyncio.CancelledError):
                await conn.rollback()
                raise

        if self._path == ":memory:":
            await write(self._require())
        else:
            # Don't let an unrelated operation on the normal connection
            # commit a partial learner pair during this write.
            async with aiosqlite.connect(self._path) as conn:
                await conn.execute("PRAGMA synchronous = NORMAL")  # #1557
                await write(conn)

    async def async_commit_unpaired_energy(
        self, key: str, expected: dict[str, Any] | None, value: dict[str, Any],
    ) -> bool:
        """CAS one complete day checkpoint using an isolated writer."""
        if self._path == ":memory:":
            return False
        async with aiosqlite.connect(self._path, timeout=0.1) as conn:
            await conn.execute("PRAGMA synchronous = NORMAL")  # #1557: as the main connection
            try:
                await conn.execute("BEGIN IMMEDIATE")
                async with conn.execute(
                    "SELECT value_json FROM model_state WHERE key=?", (key,)
                ) as cur:
                    row = await cur.fetchone()
                old = json.loads(row[0]) if row else None
                if old == value:
                    await conn.rollback()
                    return True  # successful write with uncertain acknowledgement
                if old != expected or (row is not None and old is None):
                    await conn.rollback()
                    return False
                await conn.execute(
                    "INSERT OR REPLACE INTO model_state(key,value_json,updated_ts) VALUES(?,?,?)",
                    (key, json.dumps(value, allow_nan=False), time.time()),
                )
                await conn.commit()
                return True
            except (Exception, asyncio.CancelledError):
                await conn.rollback()
                raise

    async def async_set_model_state(self, key: str, value: Any) -> None:
        # Native journal writes use a separate connection. A concurrent read
        # can make SQLite reject a write immediately instead of waiting for
        # busy_timeout. Keep saves ordered while the reader finishes. Only
        # retry a rejected statement, never a commit or an equipment action.
        sql = "INSERT OR REPLACE INTO model_state (key, value_json, updated_ts) VALUES (?,?,?)"
        async with self._model_write_lock:
            conn = self._require()
            args = (key, json.dumps(value), time.time())
            # A shared WAL reader can hold an obsolete snapshot. Its upgrade
            # to a writer then fails at once, and again on every retry, even
            # with a busy timeout. A writer of its own has no old snapshot
            # (#1557). A caller with an open transaction keeps the shared one:
            # it would wait for itself.
            if self._journal_mode == "wal" and self._path != ":memory:" and (
                    not conn.in_transaction or key.startswith(("runtime_acc.", "energy_acc."))):
                async with write_admission.for_path(self._path):
                    async with aiosqlite.connect(self._path, timeout=10.0) as writer:
                        # #1557: as the main WAL connection. Without it every
                        # save holds the write lock during a full disk flush.
                        await writer.execute("PRAGMA synchronous = NORMAL")
                        await writer.execute(sql, args)
                        await writer.commit()
                return
            try:
                await conn.execute(sql, args)
            except sqlite3.OperationalError as err:
                if not _is_locked(err):
                    raise
                # Yield to queued readers without depending on the HA clock.
                await asyncio.sleep(0)
                await conn.execute(sql, args)
            await conn.commit()

    async def async_get_max_cop_sample_ts(self, *, at_or_before: float | None = None) -> float | None:
        """Return the newest eligible timestamp, or None if empty."""
        if self._conn is None:
            return None
        sql = "SELECT MAX(ts) FROM cop_samples"
        params: tuple[float, ...] = ()
        if at_or_before is not None:
            sql += " WHERE ts <= ?"
            params = (at_or_before,)
        cursor = await self._conn.execute(sql, params)
        row = await cursor.fetchone()
        if row is None or row[0] is None:
            return None
        return float(row[0])

    async def async_runtime_events_by_day(
        self, *, preserve_unknown_defrost: bool = False,
    ) -> dict[str, dict[str, Any]]:
        """#400: per-day BUH minutes + defrost events from runtime_acc.<day>.

        These are the same accumulators the live *Today* sensors use, so
        per-day event charts match the Today block. The summary consumer can
        request null for legacy or invalid counts without changing alert input.
        """
        conn = self._require()
        async with conn.execute(
            "SELECT key, value_json FROM model_state "
            "WHERE key LIKE 'runtime_acc.%'"
        ) as cur:
            rows = await cur.fetchall()
        out: dict[str, dict[str, Any]] = {}
        for key, raw in rows:
            day = str(key)[len("runtime_acc."):]
            try:
                v = json.loads(raw)
            except (TypeError, ValueError):
                continue
            if not isinstance(v, dict):
                continue
            buh_s = _runtime_duration(v.get("buh_total_s"))
            if buh_s is None:
                buh_s = max(
                    _runtime_duration(v.get("buh_step1_s")) or 0.0,
                    _runtime_duration(v.get("buh_step2_s")) or 0.0,
                )
            dfr = v.get("defrost_count")
            count = dfr if type(dfr) is int and 0 <= dfr <= 2**53 - 1 else None
            bd = _runtime_duration(v.get("buh_defrost_s"))
            out[day] = {
                "buh_min": round(buh_s / 60.0, 1),
                "buh_defrost_min": round(min(bd or 0.0, buh_s) / 60.0, 1),
                "defrost_events": count if preserve_unknown_defrost else (count or 0),
            }
        return out

    async def async_get_model_state(self, key: str, default: Any = None) -> Any:
        conn = self._require()
        async with conn.execute(
            "SELECT value_json FROM model_state WHERE key=?", (key,)
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            return default
        try:
            return json.loads(row[0])
        except (TypeError, ValueError):
            return default

    async def async_insert_alert(
        self,
        alert_type: str,
        severity: str,
        message: str,
        *,
        ts: float | None = None,
        texts: dict[str, str] | None = None,
    ) -> int | None:
        conn = self._require()
        ts_val = float(ts) if ts is not None else time.time()
        cur = await conn.execute(
            """INSERT OR IGNORE INTO alerts
               (ts, alert_type, severity, message, aggregated_count, texts)
               VALUES (?,?,?,?,1,?)""",
            (ts_val, alert_type, severity, message,
             json.dumps(texts, ensure_ascii=False) if texts else None),
        )
        try:
            await conn.commit()
            rowcount = cur.rowcount
            lastrowid = cur.lastrowid
        finally:
            await cur.close()
        if rowcount == 0:
            return None
        return int(lastrowid) if lastrowid else None

    async def async_fetch_cycles(self, days: int = 30) -> list[dict[str, Any]]:
        conn = self._require()
        cutoff = time.time() - float(days) * 86400.0
        async with conn.execute(
            "SELECT * FROM cycles WHERE start_ts >= ? ORDER BY start_ts ASC",
            (cutoff,),
        ) as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def async_label_cycle(self, cycle_id: int, label: str) -> bool:
        conn = self._require()
        cur = await conn.execute(
            "UPDATE cycles SET label=? WHERE id=?", (label, int(cycle_id))
        )
        try:
            await conn.commit()
            rowcount = int(cur.rowcount)
        finally:
            await cur.close()
        return rowcount > 0

    # ---------- Batch 11b-1: retention + rollup ----------

    async def async_rollup_day(
        self, day: str, *, modes: tuple[str, ...] | None = None,
        open_cycle: dict[str, Any] | None = None,
        preserve_history: bool = False,
        _writer: aiosqlite.Connection | None = None,
    ) -> int:
        """Full-recompute daily_summary for one local day (idempotent).

        ``open_cycle`` ({"start_ts", "mode"}): the detector's running cycle.
        Cycle rows are only written on close, so without it a run that is
        still going (e.g. 22:00 -> now, past midnight) is missing from
        daily_summary until it ends. It contributes runtime and the
        longest within-day portion only; count / quality / BUH / defrost
        follow when the cycle closes and both days are re-rolled. Historical
        upgrades replace an entire day only if retained runtime and cycle
        counts can account for the original summary. Never replace a
        finalized or partially retained day using an incomplete raw set.
        """
        conn = self._require() if _writer is None else _writer
        if (_writer is None and self._journal_mode == "wal" and self._path != ":memory:"
                and not conn.in_transaction):
            # A live DHW history cursor can leave the primary connection on
            # an obsolete snapshot. Reserve a fresh independent writer;
            # explicit caller/maintenance transactions retain ownership.
            async with write_admission.for_path(self._path):
                async with self._cycle_learning_transaction() as writer:
                    return await self.async_rollup_day(day, modes=modes, open_cycle=open_cycle,
                                                       preserve_history=preserve_history, _writer=writer)
        try:
            start_ts = report_dates.day_start_ts(day, self.report_tz)
        except (ValueError, TypeError):
            return 0
        async with conn.execute(
            "SELECT 1 FROM model_state WHERE key = ?", (_FINALIZED_DAY_PREFIX + day,),
        ) as cur:
            if await cur.fetchone() is not None:
                return 0
        end_ts = _next_day_start(start_ts, self.report_tz)   # #570: a DST day is 23 or 25 h
        # v1.19.7 #260: overlap query — include cycles whose active
        # window intersects [start_ts, end_ts). Pre-fix used `end_ts
        # within day`, attributing cross-midnight cycles fully to the
        # end-day (e.g. 16h run counted 100% on Oct 27).
        # v1.19.8 #262: include open cycles (end_ts IS NULL) so a
        # long run is visible in daily_summary BEFORE it closes.
        # cap_ts = min(now, day_end) bounds pro-rata so past days
        # do not accrue runtime beyond their own day boundary.
        now = time.time()
        cap_ts = min(now, end_ts)
        sql = (
            "SELECT start_ts, end_ts, duration_s, mode, dT_max, rps_avg, "
            "quality_score, quality_version, buh_used, defrost_used, is_transient FROM cycles "
            "WHERE start_ts < ? AND start_ts <= ? AND COALESCE(end_ts, ?) > ? "
            "AND (end_ts IS NULL OR (end_ts <= ? AND start_ts <= end_ts))"
        )
        params: list[Any] = [end_ts, now, cap_ts, start_ts, now]
        if modes:
            sql += " AND COALESCE(mode,'unknown') IN ("
            sql += ",".join("?" * len(modes)) + ")"
            params.extend(modes)
        async with conn.execute(sql, params) as cur:
            rows: list[Any] = list(await cur.fetchall())
        live = _open_cycle_row(open_cycle, start_ts, cap_ts, modes, self.report_tz)
        if live is not None:
            rows.append(live)
        if not rows:
            return 0
        agg: dict[str, dict[str, Any]] = {}
        raw_count = raw_seconds = 0
        for r in rows:
            mode = r["mode"] or "unknown"
            a = agg.setdefault(mode, {
                "cycles": 0, "total_duration_s": 0,
                "duration_min": None, "duration_max": None,
                "quality_versions": set(),
                "quality_sum": 0, "dt_max_sum": 0.0, "rps_sum": 0.0,
                "buh_count": 0, "defrost_count": 0,
                "transient_count": 0, "runs": 0,
            })
            is_transient = int(r["is_transient"] or 0)
            starts_on_day = start_ts <= float(r["start_ts"]) < end_ts
            # v1.19.7 #260: pro-rata attribution for each day the cycle overlaps.
            c_start = r["start_ts"]
            c_end = r["end_ts"]
            if c_end is None:
                c_end = cap_ts
            ov_start = max(float(c_start), start_ts)
            ov_end = min(float(c_end), end_ts)
            ov_s = int(max(0.0, ov_end - ov_start))
            # Legacy summaries could count transients. Include the retained
            # pulses when checking coverage, but not in rebuilt run metrics.
            raw_count += int(starts_on_day and r is not live)
            raw_seconds += ov_s
            if is_transient == 1:
                if starts_on_day:
                    a["transient_count"] += 1
                continue
            a["total_duration_s"] += ov_s
            # #436: every run with time on this day (incl. the open one and
            # a run crossing midnight) divides the day's runtime; counting
            # only runs started that day made the average exceed the longest.
            if ov_s > 0:
                a["runs"] += 1
            # #400: longest = longest within-day portion of any run that
            # overlaps the day, so duration_max <= total_duration_s even
            # for a run that crosses midnight.
            if ov_s > 0 and (a["duration_max"] is None or ov_s > a["duration_max"]):
                a["duration_max"] = ov_s
            # R709: cycle count, quality, duration_min/max, buh/defrost,
            # dt/rps sums attributed to START day only. The live open
            # cycle is counted when it closes (not yet known: transient,
            # quality, flags).
            if not starts_on_day or r is live:
                continue
            a["cycles"] += 1
            # #408 C: same within-day semantics as duration_max, so
            # duration_min <= duration_max also for cross-midnight runs.
            if ov_s > 0 and (a["duration_min"] is None or ov_s < a["duration_min"]):
                a["duration_min"] = ov_s
            q = r["quality_score"]
            if isinstance(q, (int, float)):
                a["quality_sum"] += int(q)
                a["quality_versions"].add(r["quality_version"])
            dt = r["dT_max"]
            if isinstance(dt, (int, float)):
                a["dt_max_sum"] += float(dt)
            rps = r["rps_avg"]
            if isinstance(rps, (int, float)):
                a["rps_sum"] += float(rps)
            if r["buh_used"]:
                a["buh_count"] += 1
            if r["defrost_used"]:
                a["defrost_count"] += 1
        if preserve_history:
            async with conn.execute(
                "SELECT COALESCE(SUM(cycles + transient_count),0), "
                "COALESCE(SUM(total_duration_s),0) FROM daily_summary WHERE day = ?", (day,),
            ) as cur:
                prior_count, prior_seconds = await cur.fetchone()
            if prior_count > raw_count or prior_seconds > raw_seconds:
                return 0

        async def _write() -> None:
            now = time.time()
            for mode, a in agg.items():
                await conn.execute(
                    """INSERT INTO daily_summary
                       (day, mode, cycles, total_duration_s, duration_min,
                        duration_max, quality_sum, dt_max_sum, rps_sum,
                        buh_count, defrost_count, transient_count, updated_ts,
                        runs, quality_version)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(day, mode) DO UPDATE SET
                         cycles = excluded.cycles,
                         total_duration_s = excluded.total_duration_s,
                         duration_min = excluded.duration_min,
                         duration_max = excluded.duration_max,
                         quality_sum = excluded.quality_sum,
                         quality_version = excluded.quality_version,
                         dt_max_sum = excluded.dt_max_sum,
                         rps_sum = excluded.rps_sum,
                         buh_count = excluded.buh_count,
                         defrost_count = excluded.defrost_count,
                         transient_count = excluded.transient_count,
                         updated_ts = excluded.updated_ts,
                         runs = excluded.runs""",
                    (
                        day, mode, a["cycles"], a["total_duration_s"],
                        a["duration_min"], a["duration_max"],
                        a["quality_sum"], a["dt_max_sum"], a["rps_sum"],
                        a["buh_count"], a["defrost_count"],
                        a["transient_count"], now, a["runs"],
                        quality_version(a["quality_versions"]),
                    ),
                )

        if preserve_history:
            await conn.execute("SAVEPOINT rebuild_daily_summary")
            try:
                await conn.execute("DELETE FROM daily_summary WHERE day = ?", (day,))
                await _write()
            except BaseException:
                await conn.execute("ROLLBACK TO rebuild_daily_summary")
                raise
            finally:
                await conn.execute("RELEASE rebuild_daily_summary")
        else:
            await _write()
        if _writer is None:
            await conn.commit()
        return len(agg)


    async def async_backfill_daily_summary(self) -> int:
        """One-time backfill: populate daily_summary from existing cycles.

        Guarded by model_state[DAILY_SUMMARY_BACKFILL_KEY]. Returns number
        of distinct days written. Silent no-op if already run.
        """
        try:
            done = await self.async_get_model_state(
                DAILY_SUMMARY_BACKFILL_KEY
            )
        except Exception:
            done = None
        if done:
            return 0
        days = await self._summary_cycle_days()
        written = 0
        failed = False
        for day in days:
            try:
                n = await self.async_rollup_day(day, preserve_history=True)
                if n > 0:
                    written += 1
            except Exception:
                _LOGGER.exception("backfill rollup failed for day=%s", day)
                failed = True
        if failed:
            return written  # retry missing days on startup; retain existing history
        try:
            await self.async_set_model_state(
                DAILY_SUMMARY_BACKFILL_KEY,
                {"done": True, "days": written},
            )
        except Exception:
            _LOGGER.exception("backfill flag persist failed")
        return written


    async def async_backfill_daily_summary_recent(self, days: int = 7) -> int:
        """v1.19.8 #262: re-roll last N local days on every startup.

        Unlike async_backfill_daily_summary (which is one-time and
        guarded by a persistent marker), this runs on every setup to
        heal any daily_summary rows that diverged from underlying
        cycles due to the pre-v1.19.8 forward-merge early-return bug
        (coordinator._process_new_cycle skipped _maybe_rollup_day).

        Also catches any future aggregate drift: cheap (<=7 rollup
        queries), idempotent, safe to call on every startup.

        Returns the number of days successfully re-rolled.
        """
        rebuilt = 0
        local_today = _dt.date.fromisoformat(report_dates.local_day(time.time(), self.report_tz))
        for offset in range(int(days)):
            date = local_today - _dt.timedelta(days=offset)
            day = date.isoformat()
            try:
                # #1450 (from main): do not re-roll a closed day on startup
                # when the HA calendar and the host clock split it
                # differently; its samples may already belong to a
                # neighbouring legacy (host-clock) summary. Live rollups use
                # the HA boundaries.
                if offset and self.report_tz is not None and any(
                    _dt.datetime.combine(d, _dt.time.min, tzinfo=self.report_tz).timestamp()
                    != _dt.datetime.combine(d, _dt.time.min).timestamp()
                    for d in (date, date + _dt.timedelta(days=1))
                ):
                    continue
                await self.async_rollup_day(day)
                rebuilt += 1
            except Exception:  # pragma: no cover - defensive
                _LOGGER.exception(
                    "recent backfill failed for day=%s", day
                )
        await clock_days.repair(self)  # #1574, once
        return rebuilt

    async def async_prune_model_state(
        self, *, retention_days: int = 400,
    ) -> int:
        """Prune energy_acc.<day> / runtime_acc.<day> older than cutoff.

        v1.12.0 (#106): keys use the ISO date suffix for retention
        (not updated_ts) because every persist tick re-touches the key.
        Date-suffix compare is immutable. Returns rows deleted.
        """
        conn = self._require()
        local_today = _dt.date.fromisoformat(report_dates.local_day(time.time(), self.report_tz))
        cutoff_day = (local_today - _dt.timedelta(days=retention_days)).isoformat()
        async def prune(writer: aiosqlite.Connection) -> int:
            cur = await writer.execute(
                "DELETE FROM model_state "
                "WHERE (key LIKE 'energy_acc.%' "
                "       AND substr(key, 12) < ?) "
                "   OR (key LIKE 'runtime_acc.%' "
                "       AND substr(key, 13) < ?)",
                (cutoff_day, cutoff_day),
            )
            try:
                return int(cur.rowcount or 0)
            finally:
                await cur.close()

        # #1975: a reader on the shared WAL connection can keep an old
        # snapshot even after the preceding prune commits. Never upgrade it
        # to a writer for an independent retention operation. Preserve a
        # caller's existing transaction; do not commit/retry it implicitly.
        if self._journal_mode == "wal" and self._path != ":memory:" and not conn.in_transaction:
            async with self._model_write_lock, aiosqlite.connect(self._path, timeout=10.0) as writer:
                await writer.execute("PRAGMA synchronous = NORMAL")
                n = await prune(writer)
                await writer.commit()
                return n
        return await prune(conn)

    async def _async_prune_cop_samples(self, cutoff: float) -> int:
        """Prune samples and meter gaps together, without upgrading a WAL reader."""
        conn = self._require()

        async def prune(writer: aiosqlite.Connection) -> int:
            async with writer.execute("DELETE FROM cop_samples WHERE ts < ?", (cutoff,)) as cur:
                deleted = int(cur.rowcount or 0)
            async with writer.execute("DELETE FROM dhw_cop_meter_gaps WHERE ts < ?", (cutoff,)):
                pass
            return deleted

        if self._journal_mode == "wal" and self._path != ":memory:" and not conn.in_transaction:
            async with aiosqlite.connect(self._path, timeout=10.0) as writer:
                await writer.execute("PRAGMA synchronous = NORMAL")
                await self.async_ensure_cop_samples_table(_writer=writer)
                deleted = await prune(writer)
                await writer.commit()
                return deleted
        await self.async_ensure_cop_samples_table()
        return await prune(conn)

    async def _maintenance_cycle_alerts(
        self, conn: aiosqlite.Connection, *, now: float, zone: _dt.tzinfo | None,
        cutoff: float, alert_cutoff: float, isolated: bool,
    ) -> tuple[int, int, int, int, int]:
        """Roll up and remove only finalized raw history, in the caller's transaction."""
        # Open cycles can still change archived daily totals; closed pending
        # learner observations cannot. Roll up complete days as usual and
        # protect only the pending cycle IDs from deletion below.
        async with conn.execute(
            "SELECT MIN(start_ts) FROM cycles WHERE end_ts IS NULL AND start_ts < ?",
            (cutoff,),
        ) as cur:
            open_row = await cur.fetchone()
        open_start = open_row[0] if open_row is not None else None
        if open_start is not None:
            cutoff = report_dates.day_start_ts(report_dates.local_day(open_start, zone), zone)

        async with conn.execute(
            "SELECT id, start_ts, end_ts FROM cycles WHERE end_ts < ?",
            (cutoff,),
        ) as cur:
            rows = list(await cur.fetchall())

        # The end date alone misses part of any midnight-spanning run.
        affected_days: set[str] = set()
        for row in rows:
            day = _dt.date.fromisoformat(report_dates.local_day(row["start_ts"], zone))
            # end_ts is exclusive, so a run ending exactly at midnight
            # doesn't contribute to the next day.
            end_ts = row["end_ts"]
            while report_dates.day_start_ts(day.isoformat(), zone) < end_ts:
                affected_days.add(day.isoformat())
                day += _dt.timedelta(days=1)

        days_rolled_up = cycles_rolled_up = features_deleted = cycles_deleted = 0
        if rows:
            for day_str in sorted(affected_days):
                try:
                    if isolated:
                        days_rolled_up += await self.async_rollup_day(day_str, _writer=conn)
                    else:
                        days_rolled_up += await self.async_rollup_day(day_str)
                except Exception:
                    if isolated:
                        raise
                    _LOGGER.exception("rollup failed for day=%s; retaining raw cycles", day_str)
                    break
            else:
                # In the independent transaction, summaries, finalization
                # markers and raw row deletions commit together. The legacy
                # shared-connection path keeps the earlier durable markers.
                if affected_days:
                    await conn.executemany(
                        "INSERT OR IGNORE INTO model_state(key, value_json, updated_ts) "
                        "VALUES (?, 'true', ?)",
                        [(_FINALIZED_DAY_PREFIX + day, now) for day in sorted(affected_days)],
                    )
                    if not isolated:
                        await conn.commit()

                # Exclude records inserted after taking the rollup snapshot.
                params = (cutoff, max(row["id"] for row in rows))
                cur = await conn.execute(
                    "DELETE FROM features WHERE cycle_id IN "
                    "(SELECT id FROM cycles WHERE end_ts < ? AND id <= ? "
                    "AND id NOT IN (SELECT cycle_id FROM pending_cycle_learning))",
                    params,
                )
                features_deleted = cur.rowcount or 0
                await cur.close()

                cur = await conn.execute(
                    "DELETE FROM cycles WHERE end_ts < ? AND id <= ? "
                    "AND id NOT IN (SELECT cycle_id FROM pending_cycle_learning)", params,
                )
                cycles_deleted = cur.rowcount or 0
                await cur.close()
                cycles_rolled_up = len(rows)

        # Defensive: catch manually-removed cycle rows
        cur = await conn.execute(
            "DELETE FROM features WHERE cycle_id NOT IN "
            "(SELECT id FROM cycles)"
        )
        features_deleted += cur.rowcount or 0
        await cur.close()

        cur = await conn.execute(
            "DELETE FROM alerts WHERE ts < ?", (alert_cutoff,)
        )
        alerts_deleted = cur.rowcount or 0
        await cur.close()

        return days_rolled_up, cycles_rolled_up, features_deleted, cycles_deleted, alerts_deleted

    async def async_run_maintenance(
        self,
        *,
        cycle_retention_days: int = 90,
        alert_retention_days: int = 90,  # matches const.DEFAULT_ALERT_RETENTION_DAYS
        cop_retention_days: int = 365,
        model_state_retention_days: int = 400,
        vacuum: bool = True,
        vacuum_min_free_ratio: float = 0.0,
        open_cycle_start: float | None = None,
    ) -> dict[str, int]:
        """Finalize complete local days, prune, optionally vacuum.

        #353 A3c: with ``vacuum_min_free_ratio`` > 0 the VACUUM runs only
        when that share of pages is free (nothing to reclaim -> no lock).
        """
        conn = self._require()
        isolated = self._journal_mode == "wal" and self._path != ":memory:"

        def idle_primary() -> None:
            if isolated and conn.in_transaction:
                raise sqlite3.OperationalError("maintenance deferred: primary connection has an active transaction")

        idle_primary()
        await self.async_flush_pending_cop_samples(_isolated=isolated)
        idle_primary()
        now = time.time()
        zone = self.report_tz
        eligible_day = _dt.date.fromisoformat(report_dates.local_day(now, zone)) - _dt.timedelta(
            days=max(0, cycle_retention_days)
        )
        if open_cycle_start is not None:
            # The live detector may not have written a cycle row yet.
            open_day = _dt.date.fromisoformat(report_dates.local_day(open_cycle_start, zone))
            eligible_day = min(eligible_day, open_day)
        cutoff = report_dates.day_start_ts(eligible_day.isoformat(), zone)
        alert_cutoff = now - float(alert_retention_days) * 86400.0

        if isolated:
            idle_primary()
            # BEGIN IMMEDIATE gets a fresh snapshot on a private connection,
            # without committing an unrelated task's shared transaction.
            async with write_admission.for_path(self._path):
                idle_primary()
                async with self._cycle_learning_transaction() as writer:
                    counts = await self._maintenance_cycle_alerts(
                        writer, now=now, zone=zone, cutoff=cutoff, alert_cutoff=alert_cutoff, isolated=True,
                    )
        else:
            counts = await self._maintenance_cycle_alerts(
                conn, now=now, zone=zone, cutoff=cutoff, alert_cutoff=alert_cutoff, isolated=False,
            )
            await conn.commit()
        days_rolled_up, cycles_rolled_up, features_deleted, cycles_deleted, alerts_deleted = counts

        cop_cutoff = time.time() - float(cop_retention_days) * 86400.0
        cop_deleted = 0
        try:
            idle_primary()
            cop_deleted = await self._async_prune_cop_samples(cop_cutoff)
        except Exception:
            if isolated:
                raise
            _LOGGER.exception("cop_samples prune failed")

        try:
            idle_primary()
            await self.async_prune_cop_hourly(
                retention_days=int(cop_retention_days),
            )
        except Exception:
            if isolated:
                raise
            _LOGGER.exception("cop_hourly prune failed")

        # v1.12.0 (#106): prune old energy/runtime accumulator keys.
        # model_state table otherwise grows ~2 keys/day forever.
        model_state_deleted = 0
        try:
            idle_primary()
            model_state_deleted = await self.async_prune_model_state(
                retention_days=int(model_state_retention_days),
            )
        except Exception:
            if isolated:
                raise
            _LOGGER.exception("model_state prune failed")

        if not isolated:
            await conn.commit()

        # 5. VACUUM outside any transaction
        if vacuum:
            free_ratio = await self.async_free_page_ratio()
            if free_ratio >= vacuum_min_free_ratio:
                ok = await self.async_vacuum()
                self.last_vacuum = {
                    "ts": time.time(), "ran": ok,
                    "free_ratio": round(free_ratio, 3),
                }
            else:
                self.last_vacuum = {
                    "ts": time.time(), "ran": False,
                    "skipped": "free_ratio_below_threshold",
                    "free_ratio": round(free_ratio, 3),
                }

        return {
            "days_rolled_up": days_rolled_up,
            "cycles_rolled_up": cycles_rolled_up,
            "cycles_deleted": cycles_deleted,
            "features_deleted": features_deleted,
            "alerts_deleted": alerts_deleted,
            "cop_deleted": cop_deleted,
            "model_state_deleted": model_state_deleted,
        }

    async def async_free_page_ratio(self) -> float:
        """#353 A3c: share of free pages (what VACUUM would reclaim)."""
        conn = self._require()
        try:
            async with conn.execute("PRAGMA page_count") as cur:
                row = await cur.fetchone()
            pages = int(row[0]) if row else 0
            async with conn.execute("PRAGMA freelist_count") as cur:
                row = await cur.fetchone()
            free = int(row[0]) if row else 0
        except sqlite3.Error:
            return 1.0
        return free / pages if pages > 0 else 0.0

    async def async_vacuum(self) -> bool:
        """Best-effort VACUUM via a fresh connection.

        VACUUM cannot run inside a transaction. Manipulating the
        main connection isolation_level corrupts aiosqlite state,
        so we open a short-lived autocommit connection instead.
        """
        if self._conn is None:
            return False
        try:
            async with aiosqlite.connect(
                self._path, isolation_level=None
            ) as vac:
                await vac.execute("VACUUM")
            return True
        except Exception as err:
            _LOGGER.warning("VACUUM skipped (best-effort): %s", err)
            return False

    async def async_daily_summary(
        self, days: int = 30, mode: str | None = None
    ) -> list[dict[str, Any]]:
        conn = self._require()
        local_today = _dt.date.fromisoformat(report_dates.local_day(time.time(), self.report_tz))
        cutoff_day = (local_today - _dt.timedelta(days=days)).isoformat()
        if mode:
            sql = (
                "SELECT * FROM daily_summary WHERE day >= ? AND day <= ? AND mode = ? "
                "ORDER BY day ASC"
            )
            params: tuple[Any, ...] = (cutoff_day, local_today.isoformat(), mode)
        else:
            sql = (
                "SELECT * FROM daily_summary WHERE day >= ? AND day <= ? "
                "ORDER BY day ASC, mode ASC"
            )
            params = (cutoff_day, local_today.isoformat())
        async with conn.execute(sql, params) as cur:
            rows = await cur.fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            n = d.get("cycles") or 0
            runs = d.get("runs") or 0
            # #436: runtime / runs on the day (rows before v33: cycles).
            # A continuing run contributes even on a day without any starts.
            d["duration_avg"] = round(d["total_duration_s"] / (runs or n), 2) if runs or n else None
            if n > 0:
                d["quality_avg"] = round(d["quality_sum"] / n, 2)
                d["dt_max_avg"] = round(d["dt_max_sum"] / n, 3)
                d["rps_avg"] = round(d["rps_sum"] / n, 3)
            else:
                d["quality_avg"] = None
                d["dt_max_avg"] = None
                d["rps_avg"] = None
            out.append(d)
        await self._carry_run_quality(conn, out)
        return out

    async def async_quality_now(self, rows: list[dict[str, Any]], options: Mapping[str, Any]) -> None:
        """#1574: add each older day's score under the current rule, and full run lengths."""
        await run_lengths.annotate(self, rows)
        await quality_now.annotate(self, rows, options)

    async def _carry_run_quality(self, conn: Any, rows: list[dict[str, Any]]) -> None:
        """#648: ``quality_run`` on a day no cycle started but a run covered.

        The score belongs to the day the run started (R709); a run of
        several days left the days after it without a score. The run with
        the most time on the day gives its score (closed runs only).
        """
        todo = [d for d in rows if not d.get("cycles") and d.get("runs")]
        for d in rows:
            d["quality_run"] = None
            d["quality_run_version"] = None
        if not todo:
            return
        bounds: dict[int, tuple[float, float]] = {}
        for d in todo:
            start = report_dates.day_start_ts(str(d["day"]), self.report_tz)
            bounds[id(d)] = (start, _next_day_start(start, self.report_tz))
        lo = min(b[0] for b in bounds.values())
        hi = max(b[1] for b in bounds.values())
        async with conn.execute(
            "SELECT start_ts, end_ts, mode, quality_score, quality_version, id FROM cycles "
            "WHERE end_ts IS NOT NULL AND start_ts < ? AND end_ts > ? "
            "AND end_ts <= ? AND start_ts <= end_ts "
            "AND COALESCE(is_transient, 0) = 0 AND quality_score IS NOT NULL",
            (hi, lo, time.time()),
        ) as cur:
            runs = [tuple(r) for r in await cur.fetchall()]
        for d in todo:
            d_start, d_end = bounds[id(d)]
            best: tuple[float, Any, int, Any] | None = None
            for r_start, r_end, r_mode, score, version, run_id in runs:
                if (r_mode or "unknown") != (d.get("mode") or "unknown"):
                    continue
                ov = min(float(r_end), d_end) - max(float(r_start), d_start)
                if ov > 0 and (best is None or ov > best[0]):
                    best = (ov, score, version, run_id)
            if best is not None:
                d["quality_run"] = int(best[1])
                d["quality_run_version"] = best[2]
                d["quality_run_id"] = best[3]

    async def async_update_cycle_cluster(  # pragma: no cover
        self, cycle_id: int, cluster_id: int
    ) -> bool:
        """Update cluster_id for a cycle. Lazy-migrates schema if needed."""
        path = getattr(self, "path", None)
        if path is None:
            return False
        try:
            async with aiosqlite.connect(path) as conn:
                try:
                    await conn.execute(
                        "UPDATE cycles SET cluster_id = ? WHERE id = ?",
                        (int(cluster_id), int(cycle_id)),
                    )
                except Exception:
                    # column missing -> migrate then retry
                    await conn.execute(
                        "ALTER TABLE cycles ADD COLUMN cluster_id INTEGER"
                    )
                    await conn.execute(
                        "UPDATE cycles SET cluster_id = ? WHERE id = ?",
                        (int(cluster_id), int(cycle_id)),
                    )
                await conn.commit()
            return True
        except Exception:
            _LOGGER.warning("update_cycle_cluster failed", exc_info=True)
            return False

    async def async_fetch_cycles_for_relearn(
        self, days: int = 90, *, closed_by: float | None = None,
    ) -> list[dict[str, Any]]:
        """#443: cycles of the last N days + the LWT mean of their features.

        ``closed_by`` restricts learning to already completed cycles; omitted
        for the historical cluster reassignment pass.

        ``lwt_avg`` lives only in the features vector (index of
        ``lwt_avg`` in FEATURE_NAMES); it is None when it was not measured.
        """
        from ..ml.features import FEATURE_NAMES

        lwt_i = FEATURE_NAMES.index("lwt_avg")
        conn = self._require()
        cutoff = (time.time() if closed_by is None else closed_by) - float(days) * 86400.0
        async with conn.execute(
            "SELECT c.*, f.vector_json AS _vec FROM cycles c "
            "LEFT JOIN features f ON f.cycle_id = c.id "
            "WHERE c.start_ts >= ? AND (? IS NULL OR "
            "(c.start_ts <= ? AND c.end_ts IS NOT NULL AND c.end_ts <= ? "
            "AND c.end_ts >= c.start_ts)) ORDER BY c.start_ts ASC",
            (cutoff, closed_by, closed_by, closed_by),
        ) as cur:
            rows = await cur.fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            raw = d.pop("_vec", None)
            lwt: float | None = None
            try:
                vec = json.loads(raw) if raw else None
                v = vec[lwt_i] if isinstance(vec, list) and len(vec) > lwt_i else None
                if isinstance(v, (int, float)) and v > 0 and math.isfinite(v):
                    lwt = float(v)
            except (TypeError, ValueError, OverflowError):
                lwt = None
            d["lwt_avg"] = lwt
            out.append(d)
        return out

    async def async_set_cluster_ids(
        self, pairs: list[tuple[int, int | None]],
    ) -> int:
        """#443: write cluster ids in one transaction. Returns rows written."""
        if not pairs:
            return 0
        await self.async_ensure_cluster_column()
        conn = self._require()
        await conn.executemany(
            "UPDATE cycles SET cluster_id = ? WHERE id = ?",
            [(cid, int(rid)) for rid, cid in pairs],
        )
        await conn.commit()
        return len(pairs)

    async def async_publish_kmeans(
        self, state: dict[str, Any], pairs: list[tuple[int, int | None]],
    ) -> int:
        """Publish the model and its cluster IDs in one SQLite transaction."""
        await self.async_ensure_cluster_column()
        payload = json.dumps(state)

        async def write(conn: aiosqlite.Connection) -> None:
            await conn.execute("BEGIN IMMEDIATE")
            try:
                await conn.execute(
                    "INSERT OR REPLACE INTO model_state(key, value_json, updated_ts) "
                    "VALUES ('kmeans_state', ?, ?)",
                    (payload, time.time()),
                )
                await conn.executemany(
                    "UPDATE cycles SET cluster_id = ? WHERE id = ?",
                    [(cluster_id, cycle_id) for cycle_id, cluster_id in pairs],
                )
                await conn.commit()
            except (Exception, asyncio.CancelledError):
                await conn.rollback()
                raise

        if self._path == ":memory:":
            await write(self._require())
        else:
            # Use a private connection so another coordinator DB operation
            # cannot commit a partial model/assignment transaction.
            async with aiosqlite.connect(self._path) as conn:
                await conn.execute("PRAGMA synchronous = NORMAL")  # #1557
                await write(conn)
        return len(pairs)

    async def async_repair_co_fire_cop(self) -> dict[str, int]:
        """#443: keep the boiler's heat out of stored COP values, once.

        - cop_hourly hours that hold boiler samples are rebuilt (the v19
          rebuild path had no boiler filter);
        - co-fire cycles get their cop_avg from their pure-HP samples
          (NULL when every sample had the boiler on).
        """
        await self.async_ensure_cop_samples_table()
        conn = self._require()
        async with conn.execute(
            "SELECT DISTINCT CAST(ts / 3600 AS INTEGER) FROM cop_samples "
            "WHERE boiler_active = 1"
        ) as cur:
            hours = [int(r[0]) for r in await cur.fetchall()]
        if hours:
            await conn.execute(
                "DELETE FROM cop_hourly WHERE ts_hour IN ("
                + ",".join("?" * len(hours)) + ")",
                hours,
            )
            await conn.commit()
        rebuilt = await self._rebuild_cop_hourly_for_hours(hours) if hours else 0
        async with conn.execute(
            "SELECT id, start_ts, end_ts, mode FROM cycles "
            "WHERE boiler_contribution_samples > 0 AND end_ts IS NOT NULL"
        ) as cur:
            cofire = list(await cur.fetchall())
        fixed = 0
        for row in cofire:
            avg, _n = await self._sample_aggregates(
                float(row["start_ts"]), float(row["end_ts"]), mode=row["mode"],
            )
            await conn.execute(
                "UPDATE cycles SET cop_avg = ? WHERE id = ?",
                (round(float(avg), 3) if avg is not None else None, int(row["id"])),
            )
            fixed += 1
        if fixed:
            await conn.commit()
        return {"hours": len(hours), "hours_rebuilt": rebuilt, "cycles": fixed}

    async def async_get_latest_feature_vector(self) -> dict[str, Any] | None:
        """#339 A2: feature vector of the most recent closed cycle."""
        conn = self._require()
        cur = await conn.execute(
            "SELECT c.id, f.vector_json FROM cycles AS c "
            "LEFT JOIN features AS f ON f.cycle_id = c.id "
            "WHERE c.end_ts <= ? AND c.start_ts <= c.end_ts ORDER BY c.end_ts DESC, c.id DESC LIMIT 1",
            (time.time(),),
        )
        row = await cur.fetchone()
        if row is None:
            return None
        try:
            vec = json.loads(row[1])
            # Python accepts legacy NaN/Infinity tokens; HA diagnostics need
            # strict JSON and invalid evidence must not be presented as measured.
            json.dumps(vec, allow_nan=False)
        except (TypeError, ValueError):
            return None
        return {"cycle_id": int(row[0]), "vector": vec}

    async def async_count_by_cluster(self) -> dict[int, int]:  # pragma: no cover
        """Return {cluster_id: count} for cycles with cluster assigned."""
        path = getattr(self, "path", None)
        if path is None:
            return {}
        try:
            async with aiosqlite.connect(path) as conn:
                cur = await conn.execute(
                    "SELECT cluster_id, COUNT(*) FROM cycles "
                    "WHERE cluster_id IS NOT NULL GROUP BY cluster_id"
                )
                rows = await cur.fetchall()
                return {int(r[0]): int(r[1]) for r in rows}
        except Exception:
            return {}

    async def async_ensure_cluster_column(self) -> bool:  # pragma: no cover
        """Ensure cycles.cluster_id exists (idempotent migration)."""
        path = getattr(self, "path", None)
        if path is None:
            return False
        try:
            async with aiosqlite.connect(path) as conn:
                cur = await conn.execute("PRAGMA table_info(cycles)")
                rows = await cur.fetchall()
                cols = {r[1] for r in rows}
                if "cluster_id" in cols:
                    return False
                await conn.execute(
                    "ALTER TABLE cycles ADD COLUMN cluster_id INTEGER"
                )
                await conn.commit()
                return True
        except Exception:
            return False

    async def async_count(self, table: str = "cycles") -> int:
        conn = self._require()
        allowed = (
            "cycles", "features", "model_state", "alerts",
            "daily_summary", "cop_samples",
        )
        if table not in allowed:
            raise ValueError(f"unknown table: {table}")
        async with conn.execute(f"SELECT COUNT(*) FROM {table}") as cur:
            row = await cur.fetchone()
        return int(row[0]) if row else 0

    async def async_ensure_cop_samples_table(self, *, _writer: aiosqlite.Connection | None = None) -> None:
        conn = self._require() if _writer is None else _writer
        # The normal path is read-only. Check the actual schema so explicit
        # repairs of old databases still work without unnecessary DDL/COMMIT.
        async with conn.execute("PRAGMA table_info(cop_samples)") as cur:
            columns = {row[1] for row in await cur.fetchall()}
        required = {"boiler_active", "boiler_mode", "thermal_kw", "power_w", "rps",
                    "is_reconstructed", "cop_source", "buh_active", "power_basis", "power_stability"}
        if required <= columns:
            async with conn.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE name IN "
                "('dhw_cop_meter_gaps', 'idx_cop_samples_ts', 'idx_cop_samples_outdoor')"
            ) as cur:
                row = await cur.fetchone()
            if row is not None and row[0] == 3:
                return
        # R549 (v112.7): this CREATE TABLE MUST match schema.sql column-for-column.
        # Only fires when async_ensure runs before async_initialize (tests, edge
        # paths). Production path has schema.sql run first, then this is a no-op.
        await conn.execute(
            "CREATE TABLE IF NOT EXISTS cop_samples ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT,"
            "ts REAL NOT NULL,"
            "cop REAL NOT NULL,"
            "lwt REAL,"
            "outdoor REAL,"
            "r1t REAL,"
            "r4t REAL,"
            "flow_lmin REAL,"
            "power_stable INTEGER DEFAULT 0,"
            "mode TEXT DEFAULT 'unknown',"
            "source TEXT DEFAULT 'interval',"
            "cop_source TEXT,"
            "mode_original TEXT,"
            "is_transition_artifact INTEGER DEFAULT 0,"
            "boiler_active INTEGER DEFAULT 0,"
            "boiler_mode TEXT DEFAULT '',"
            "thermal_kw REAL,"
            "power_w REAL,"
            "rps REAL,"
            "is_reconstructed INTEGER DEFAULT 0,"
            "buh_active INTEGER DEFAULT 0,"
            "power_basis TEXT,"
            "power_stability TEXT)"
        )
        await conn.execute("CREATE TABLE IF NOT EXISTS dhw_cop_meter_gaps (ts REAL PRIMARY KEY NOT NULL)")
        # Issue #218 (Block B): self-healing for pre-v22 DBs.
        # If table already existed without boiler_active, add it now.
        # Idempotent, ~1ms PRAGMA per call.
        cur = await conn.execute("PRAGMA table_info(cop_samples)")
        _cols = {row[1] for row in await cur.fetchall()}
        await cur.close()
        if "boiler_active" not in _cols:
            await conn.execute(
                "ALTER TABLE cop_samples ADD COLUMN "
                "boiler_active INTEGER DEFAULT 0"
            )
        if "boiler_mode" not in _cols:
            await conn.execute(
                "ALTER TABLE cop_samples ADD COLUMN "
                "boiler_mode TEXT DEFAULT ''"
            )
        # #473: heat, power and compressor speed per sample (learned max heat)
        for _col, _typ in (("thermal_kw", "REAL"), ("power_w", "REAL"), ("rps", "REAL"),
                           ("is_reconstructed", "INTEGER DEFAULT 0"), ("cop_source", "TEXT"),
                           # #239: backup heater on when the sample was taken
                           ("buh_active", "INTEGER DEFAULT 0"),
                           # #1222: power basis and observed stability (NULL = unknown)
                           ("power_basis", "TEXT"), ("power_stability", "TEXT")):
            if _col not in _cols:
                await conn.execute(f"ALTER TABLE cop_samples ADD COLUMN {_col} {_typ}")
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_cop_samples_ts "
            "ON cop_samples(ts)"
        )
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_cop_samples_outdoor "
            "ON cop_samples(outdoor)"
        )
        if _writer is None:
            await conn.commit()

    @staticmethod
    def _percentile(sorted_values: list[float], q: float) -> float:
        """Linear-interpolation percentile. q in [0,1]."""
        if not sorted_values:  # pragma: no cover - callers pass n>=1
            return 0.0
        n = len(sorted_values)
        if n == 1:
            return sorted_values[0]
        idx = q * (n - 1)
        lo = int(idx)
        hi = min(lo + 1, n - 1)
        frac = idx - lo
        return sorted_values[lo] * (1.0 - frac) + sorted_values[hi] * frac

    @staticmethod
    def _std(values: list[float], mean: float) -> float:
        """Population std. n<2 -> 0.0."""
        if len(values) < 2:
            return 0.0
        var = sum((v - mean) ** 2 for v in values) / len(values)
        return float(var ** 0.5)

    @staticmethod
    def _mean_or_none(values: list[float]) -> float | None:
        if not values:
            return None
        return sum(values) / len(values)

    async def async_rollup_cop_hourly(self, window_hours: int = 6) -> int:
        """Roll up cop_samples into cop_hourly. Idempotent UPSERT."""
        conn = self._require()
        if self._journal_mode == "wal" and self._path != ":memory:":
            # Scheduled rollup is not the owner of an existing primary
            # transaction. Defer rather than commit another task's work.
            if conn.in_transaction:
                return 0
            await self.async_flush_pending_cop_samples(_isolated=True)
            async with write_admission.for_path(self._path):
                if conn.in_transaction:
                    return 0
                # A primary reader may retain an obsolete WAL snapshot even
                # when in_transaction is false. Read and aggregate on a fresh
                # reserved writer, with one atomic commit for the full rollup.
                async with self._cycle_learning_transaction() as writer:
                    await self.async_ensure_cop_samples_table(_writer=writer)
                    await self.async_create_cop_hourly_v14(_writer=writer)
                    return await self._rollup_cop_hourly_on(writer, window_hours)
        await self.async_flush_pending_cop_samples()
        await self.async_ensure_cop_samples_table()
        await self.async_create_cop_hourly_v14()
        result = await self._rollup_cop_hourly_on(conn, window_hours)
        if result:
            await conn.commit()
        return result

    async def _rollup_cop_hourly_on(self, conn: Any, window_hours: int) -> int:
        now = time.time()
        # #605: start at a whole hour. A cutoff inside the oldest hour
        # re-rolled that hour from its newest samples only (prod-1: 68 of
        # 1348 hours lost up to 7 of 12 samples when they turned 30 days).
        cutoff = float(int((now - float(window_hours) * 3600.0) // 3600) * 3600)

        # Issue #218 (Block B): aggregate only pure-HP samples.
        # Co-fire samples are excluded to keep cop_hourly representative
        # of warmtepomp efficiency, not system (HP+boiler) efficiency.
        async with conn.execute(
            "SELECT ts, cop, lwt, outdoor, flow_lmin, mode, boiler_active "
            "FROM cop_samples WHERE ts >= ? AND ts <= ? "
            "AND (boiler_active IS NULL OR boiler_active = 0) "
            # #388: classifier-flagged samples (is_transition_artifact=1)
            # stay in the DB for audit but must not feed COP aggregates,
            # matching _rebuild_cop_hourly_for_hours.
            "AND COALESCE(is_transition_artifact, 0) = 0",
            (cutoff, now),
        ) as cur:
            rows = await cur.fetchall()

        if not rows:
            return 0

        buckets: dict[tuple[int, str], list[Any]] = {}
        for r in rows:
            ts_hour = int(float(r["ts"]) // 3600)
            mode = r["mode"] or "unknown"
            buckets.setdefault((ts_hour, mode), []).append(r)

        updates: list[tuple[Any, ...]] = []
        for (ts_hour, mode), samples in buckets.items():
            cops = sorted(float(s["cop"]) for s in samples)
            n = len(cops)
            mean = sum(cops) / n
            lwts = [
                float(s["lwt"]) for s in samples if s["lwt"] is not None
            ]
            outdoors = [
                float(s["outdoor"]) for s in samples
                if s["outdoor"] is not None
            ]
            flows = [
                float(s["flow_lmin"]) for s in samples
                if s["flow_lmin"] is not None
            ]
            updates.append(
                (
                    ts_hour,
                    mode,
                    n,
                    mean,
                    self._percentile(cops, 0.10),
                    self._percentile(cops, 0.50),
                    self._percentile(cops, 0.90),
                    self._std(cops, mean),
                    self._mean_or_none(lwts),
                    self._mean_or_none(outdoors),
                    min(outdoors) if outdoors else None,
                    max(outdoors) if outdoors else None,
                    self._mean_or_none(flows),
                    now,
                )
            )
        # Preserve the same snapshot, bucket order and single final commit.
        # Bounded batches avoid hundreds of SQLite worker round-trips.
        for offset in range(0, len(updates), 128):
            await conn.executemany(
                "INSERT INTO cop_hourly ("
                "ts_hour, mode, n_samples, cop_mean, cop_p10, cop_p50, "
                "cop_p90, cop_std, lwt_mean, outdoor_mean, outdoor_min, "
                "outdoor_max, flow_mean, updated_ts) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(ts_hour, mode) DO UPDATE SET "
                "n_samples=excluded.n_samples, "
                "cop_mean=excluded.cop_mean, "
                "cop_p10=excluded.cop_p10, "
                "cop_p50=excluded.cop_p50, "
                "cop_p90=excluded.cop_p90, "
                "cop_std=excluded.cop_std, "
                "lwt_mean=excluded.lwt_mean, "
                "outdoor_mean=excluded.outdoor_mean, "
                "outdoor_min=excluded.outdoor_min, "
                "outdoor_max=excluded.outdoor_max, "
                "flow_mean=excluded.flow_mean, "
                "updated_ts=excluded.updated_ts",
                updates[offset:offset + 128],
            )
        return len(updates)

    async def _drain_pending_cop_samples(self, conn: Any) -> None:
        """Flush a bounded batch while the COP writer lock is held."""
        deadline = time.monotonic() + 1.0
        while self._pending_cop_samples and time.monotonic() < deadline:
            try:
                await self._exec_cop_insert(conn, self._pending_cop_samples[0])
                await conn.commit()
            except Exception as err:
                if _is_locked(err):
                    raise
                _LOGGER.warning("dropping queued cop sample: %s", err)
            self._pending_cop_samples.popleft()
        if self._cop_locked_logged and not self._pending_cop_samples:
            _LOGGER.info("cop_samples writable again; queue flushed")
            self._cop_locked_logged = False

    async def async_flush_pending_cop_samples(self, *, _isolated: bool = False) -> int:
        """Best-effort retry without waiting for another compressor sample.

        Return the number still queued; a single SQLite lock failure ends
        this attempt, and each successful iteration checks the time budget.
        """
        if not self._pending_cop_samples:
            return 0
        async with self._cop_write_lock:
            try:
                if _isolated:
                    # Maintenance may have waited for the COP lock while
                    # another task opened a primary transaction. Never flush
                    # or commit it through that shared connection.
                    if self._require().in_transaction:
                        return len(self._pending_cop_samples)
                    async with write_admission.for_path(self._path):
                        if self._require().in_transaction:
                            return len(self._pending_cop_samples)
                        async with aiosqlite.connect(self._path, timeout=1.0) as writer:
                            await writer.execute("PRAGMA synchronous = NORMAL")
                            await self.async_ensure_cop_samples_table(_writer=writer)
                            await writer.commit()
                            await self._drain_pending_cop_samples(writer)
                else:
                    await self.async_ensure_cop_samples_table()
                    await self._drain_pending_cop_samples(self._require())
            except Exception as err:
                if not _is_locked(err):
                    _LOGGER.exception("Pending COP flush failed")
            return len(self._pending_cop_samples)

    def _queue_pending_cop_sample(self, sample: dict[str, Any]) -> None:
        if len(self._pending_cop_samples) == self._pending_cop_samples.maxlen:
            _LOGGER.warning("COP sample retry queue full; dropping the oldest unsaved sample")
        self._pending_cop_samples.append(dict(sample))
        if not self._cop_locked_logged:
            self._cop_locked_logged = True
            _LOGGER.warning(
                "cop_samples locked by another connection; %d sample(s) queued for retry",
                len(self._pending_cop_samples),
            )

    async def async_store_cop_sample(
        self, sample: dict[str, Any],
    ) -> Literal["stored", "queued", "failed"]:
        """Store or queue one sample, distinguishing durable writes from retries."""
        async with self._cop_write_lock:
            try:
                await self.async_ensure_cop_samples_table()
                conn = self._require()
                await self._drain_pending_cop_samples(conn)
                if self._pending_cop_samples:
                    self._queue_pending_cop_sample(sample)
                    return "queued"
                await self._exec_cop_insert(conn, sample)
                await conn.commit()
                return "stored"
            except sqlite3.OperationalError as err:
                if not _is_locked(err):
                    _LOGGER.exception("cop_sample insert failed")
                    return "failed"
                self._queue_pending_cop_sample(sample)
                return "queued"
            except Exception:
                _LOGGER.exception("cop_sample insert failed")
                return "failed"

    async def async_insert_cop_sample(self, sample: dict[str, Any]) -> bool:
        """Compatibility API: True means accepted (stored or queued)."""
        return await self.async_store_cop_sample(sample) != "failed"

    async def _exec_cop_insert(self, conn: Any, sample: dict[str, Any]) -> None:
        if sample.get("dhw_meter_gap") is True:
            await conn.execute("INSERT OR IGNORE INTO dhw_cop_meter_gaps(ts) VALUES (?)", (float(sample["ts"]),))
            return
        # v1.19.9 #123: accept is_transition_artifact from caller
        # (3-tier classifier flags suspect samples but keeps them
        # in DB for audit; default 0 preserves legacy behavior).
        await conn.execute(
            "INSERT INTO cop_samples "
            "(ts, cop, lwt, outdoor, r1t, r4t, flow_lmin, "
            "power_stable, mode, source, cop_source, boiler_active, boiler_mode, "
            "is_transition_artifact, thermal_kw, power_w, rps, buh_active, "
            "power_basis, power_stability) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                float(sample["ts"]),
                float(sample["cop"]),
                _safe_float_or_none(sample.get("lwt"), lo=-30.0, hi=100.0),
                _safe_float_or_none(sample.get("outdoor"), lo=-45.0, hi=55.0),
                _safe_float_or_none(sample.get("r1t"), lo=-30.0, hi=100.0),
                _safe_float_or_none(sample.get("r4t"), lo=-30.0, hi=100.0),
                _safe_float_or_none(sample.get("flow_lmin"), lo=0.0, hi=150.0),
                _safe_bool_int(sample.get("power_stable")),
                sample.get("mode") or "unknown",
                sample.get("source", "interval"),
                sample.get("cop_source"),
                _safe_bool_int(sample.get("boiler_active")),
                _safe_boiler_mode(sample.get("boiler_mode")),
                int(sample.get("is_transition_artifact", 0) or 0),
                _safe_float_or_none(sample.get("thermal_kw"), lo=0.0, hi=60.0),
                _safe_float_or_none(sample.get("power_w"), lo=0.0, hi=30000.0),
                _safe_float_or_none(sample.get("rps"), lo=0.0, hi=250.0),
                _safe_bool_int(sample.get("buh_active")),
                _safe_label(sample.get("power_basis"), ("meter", "from_cop")),
                _safe_label(sample.get("power_stability"), ("similar_endpoints", "step", "unknown")),
            ),
        )

    async def async_fetch_cop_samples(
        self, days: int = 30, *, include_boiler: bool = True,
        include_artifacts: bool = True, include_buh: bool = True,
        start_ts: float | None = None, end_ts: float | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch cop_samples in the last N days, or from an explicit start.

        start_ts overrides the N-day cutoff (for a local calendar day).
        end_ts optionally limits the end of the range, never past now.

        include_boiler=True (default): all samples (backward compat).
        include_boiler=False: only pure-HP samples (boiler_active=0).
        include_artifacts=False (#388): drop classifier-flagged samples
        (is_transition_artifact=1); use for every COP aggregate.
        include_buh=False (#239): drop samples taken while the backup heater
        ran (strict heat-pump COP: curve advice).
        """
        await self.async_ensure_cop_samples_table()
        conn = self._require()
        now = time.time()
        cutoff = now - float(days) * 86400.0 if start_ts is None else float(start_ts)
        where = "ts >= ? AND ts <= ?"
        params: list[Any] = [cutoff, now if end_ts is None else min(float(end_ts), now)]
        if not include_boiler:
            where += " AND (boiler_active IS NULL OR boiler_active = 0)"
        if not include_artifacts:
            where += " AND COALESCE(is_transition_artifact, 0) = 0"
        if not include_buh:
            where += " AND COALESCE(buh_active, 0) = 0"
        async with conn.execute(
            "SELECT ts, cop, lwt, outdoor, flow_lmin, power_stable, mode, "
            "boiler_active, cop_source FROM cop_samples WHERE " + where + " ORDER BY ts ASC",
            tuple(params),
        ) as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]


    async def async_fetch_cop_samples_between(
        self, start_ts: float, end_ts: float, *, include_boiler: bool = True,
        include_artifacts: bool = True,
    ) -> list[dict[str, Any]]:
        """Return cop_samples with start_ts <= ts <= end_ts.

        include_boiler=True (default): all samples.
        include_boiler=False: only pure-HP samples.
        include_artifacts=False (#388): drop classifier-flagged samples.
        """
        await self.async_ensure_cop_samples_table()
        conn = self._require()
        where = "ts >= ? AND ts <= ?"
        params: list[Any] = [float(start_ts), min(float(end_ts), time.time())]
        if not include_boiler:
            where += " AND (boiler_active IS NULL OR boiler_active = 0)"
        if not include_artifacts:
            where += " AND COALESCE(is_transition_artifact, 0) = 0"
        async with conn.execute(
            "SELECT ts, cop, lwt, outdoor, flow_lmin, power_stable, boiler_active "
            "FROM cop_samples WHERE " + where + " ORDER BY ts ASC",
            tuple(params),
        ) as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def async_mean_cop_since(
        self, starts: Sequence[float], end_ts: float,
    ) -> list[tuple[float | None, int]]:
        """(mean pure-HP COP, samples) to ``end_ts``, without flagged or co-fire
        samples. One scan in SQLite: a year of rows never reaches Python."""
        await self.async_ensure_cop_samples_table()
        cols = ", ".join("AVG(CASE WHEN ts >= ? THEN cop END), COUNT(CASE WHEN ts >= ? THEN cop END)" for _ in starts)
        params = [float(s) for s in starts for _ in range(2)]
        async with self._require().execute(
            f"SELECT {cols} FROM cop_samples WHERE ts >= ? AND ts <= ? "
            "AND typeof(cop) IN ('real', 'integer') AND cop > 0 "
            "AND COALESCE(is_transition_artifact, 0) = 0 AND COALESCE(boiler_active, 0) = 0",
            (*params, float(min(starts)), min(float(end_ts), time.time())),
        ) as cur:
            row = tuple(await cur.fetchone() or ())
        return [(None if row[i] is None else round(float(row[i]), 2), int(row[i + 1])) for i in range(0, len(row), 2)]

    async def async_avg_cop_between(
        self, start_ts: float, end_ts: float
    ) -> float | None:
        """Return mean cop over [start_ts, end_ts], or None if empty."""
        rows = await self.async_fetch_cop_samples_between(start_ts, end_ts)
        cops: list[float] = []
        for r in rows:
            c = r.get("cop")
            if isinstance(c, (int, float)):
                cops.append(float(c))
        if not cops:
            return None
        return sum(cops) / float(len(cops))

    async def async_query_cop_hourly(
        self, *, since_ts: float, until_ts: float | None = None,
        mode: str | None = None, limit: int | None = None,
    ) -> list[dict[str, Any]]:
        """Query cop_hourly rows in [since_ts, until_ts] window."""
        await self.async_create_cop_hourly_v14()
        conn = self._require()
        sql = (
            "SELECT ts_hour, mode, n_samples, cop_mean, cop_p10, "
            "cop_p50, cop_p90, cop_std, lwt_mean, outdoor_mean, "
            "outdoor_min, outdoor_max, flow_mean, updated_ts "
            "FROM cop_hourly WHERE ts_hour >= ? "
            # #415: never serve an hour outside the COP gates (a stale row
            # left from before the gates, see async_migrate_to_v31).
            "AND cop_mean <= ? AND NOT (mode IN ('heating', 'dhw') "
            "AND cop_mean < ?)"
        )
        params: list[Any] = [
            int(since_ts) // 3600, float(MAX_COP), float(COP_FLOOR),
        ]
        sql += " AND ts_hour <= ?"
        upper = time.time() if until_ts is None else min(until_ts, time.time())
        params.append(int(upper) // 3600)
        if mode is not None:
            sql += " AND mode = ?"
            params.append(mode)
        sql += " ORDER BY ts_hour ASC"
        if limit is not None:
            sql += " LIMIT ?"
            params.append(int(limit))
        async with conn.execute(sql, tuple(params)) as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def async_cop_hourly_stats(
        self, *, since_ts: float, mode: str | None = None,
    ) -> dict[str, Any]:
        """Bucket-weighted aggregate stats over window."""
        rows = await self.async_query_cop_hourly(
            since_ts=since_ts, mode=mode
        )
        n_hours = len(rows)
        if n_hours == 0:
            return {
                "n_hours": 0, "n_samples": 0,
                "cop_mean": None, "cop_p10": None, "cop_p90": None,
                "cop_min": None, "cop_max": None,
            }
        n_samples = sum(int(r["n_samples"]) for r in rows)
        weighted_sum = 0.0
        for r in rows:
            weighted_sum += float(r["cop_mean"]) * int(r["n_samples"])
        cop_mean = weighted_sum / float(n_samples)
        means = [float(r["cop_mean"]) for r in rows]
        # #415: sample-weighted mean of the hourly p10 / p90. The old
        # min(p10) / max(p90) let one single-sample hour (prod-1: 16.5)
        # set the week / month p90; now it weighs 1 sample of thousands.
        p10 = sum(float(r["cop_p10"]) * int(r["n_samples"]) for r in rows)
        p90 = sum(float(r["cop_p90"]) * int(r["n_samples"]) for r in rows)
        return {
            "n_hours": n_hours,
            "n_samples": n_samples,
            "cop_mean": cop_mean,
            "cop_p10": p10 / float(n_samples),
            "cop_p90": p90 / float(n_samples),
            "cop_min": min(means),
            "cop_max": max(means),
        }

    async def async_cop_hourly_by_mode(
        self, *, since_ts: float,
    ) -> dict[str, dict[str, Any]]:
        """Per-mode stats dict over window."""
        rows = await self.async_query_cop_hourly(since_ts=since_ts)
        modes = sorted({r["mode"] for r in rows})
        out: dict[str, dict[str, Any]] = {}
        for m in modes:
            out[m] = await self.async_cop_hourly_stats(
                since_ts=since_ts, mode=m
            )
        return out

    async def async_count_cop_samples(self) -> int:
        await self.async_ensure_cop_samples_table()
        conn = self._require()
        async with conn.execute(
            "SELECT COUNT(*) FROM cop_samples"
        ) as cur:
            row = await cur.fetchone()
        return int(row[0]) if row else 0

    async def async_count_cycles_since(self, since_ts: float) -> int:
        """Count valid completed cycles between since_ts and now."""
        if self._conn is None:
            return 0
        try:
            cur = await self._conn.execute(
                "SELECT COUNT(*) FROM cycles WHERE end_ts >= ? AND end_ts <= ? AND start_ts <= end_ts",
                (float(since_ts), time.time()),
            )
            row = await cur.fetchone()
            await cur.close()
            return int(row[0]) if row else 0
        except Exception:
            return 0

    async def async_avg_duration_since(self, since_ts: float) -> float | None:
        """Average duration_s of valid completed cycles between since_ts and now, or None."""
        if self._conn is None:
            return None
        try:
            cur = await self._conn.execute(
                "SELECT AVG(duration_s) FROM cycles WHERE end_ts >= ? AND end_ts <= ? AND start_ts <= end_ts",
                (float(since_ts), time.time()),
            )
            row = await cur.fetchone()
            await cur.close()
            if not row or row[0] is None:
                return None
            return float(row[0])
        except Exception:
            return None

    async def async_rps_since(
        self, since_ts: float, min_duration_s: float = 1200.0
    ) -> list[tuple[float | None, float | None]]:
        """#467: (rps_avg, rps_max) of steady heating / hot-water runs since
        since_ts, for learning the compressor speed range."""
        if self._conn is None:
            return []
        try:
            cur = await self._conn.execute(
                "SELECT rps_avg, rps_max FROM cycles "
                "WHERE end_ts >= ? AND end_ts <= ? AND start_ts <= end_ts AND duration_s >= ? "
                "AND COALESCE(is_transient, 0) = 0 "
                "AND mode IN ('heating', 'dhw') "
                "AND rps_max IS NOT NULL AND rps_max > 0",
                (float(since_ts), time.time(), float(min_duration_s)),
            )
            rows = await cur.fetchall()
            await cur.close()
        except sqlite3.Error:
            return []
        return [(r[0], r[1]) for r in rows]

    async def async_defrost_duration_since(
        self, since_ts: float
    ) -> float | None:
        """Sum measured defrost seconds from closed runs inside the window.

        Legacy flags do not tell us how long defrost lasted. For a run
        crossing the cutoff, a run-level total cannot tell us how much of
        that defrost occurred in the window, so do not attribute it here.
        """
        if self._conn is None:
            return None
        try:
            cur = await self._conn.execute(
                "SELECT SUM(defrost_s) FROM cycles "
                "WHERE defrost_used = 1 AND start_ts >= ? "
                "AND end_ts <= ? AND start_ts <= end_ts AND defrost_s >= 0",
                (float(since_ts), time.time()),
            )
            row = await cur.fetchone()
            await cur.close()
            if not row or row[0] is None:
                return None
            return float(row[0])
        except Exception:
            return None


    async def async_legionella_buh_since(self, since_ts: float) -> list[tuple[float, float]]:
        """#667: (start_ts, buh_s) of DHW runs that heated the tank to 60 °C+
        (the legionella cycle) with BUH, started at or after ``since_ts``."""
        if self._conn is None:
            return []
        cur = await self._conn.execute(
            "SELECT start_ts, buh_s FROM cycles WHERE mode = 'dhw' AND dhw_tank_temp >= 60 "
            "AND buh_s > 0 AND start_ts >= ?", (float(since_ts),))
        rows = await cur.fetchall()
        await cur.close()
        return [(float(a), float(b)) for a, b in rows]

    async def async_count_alerts_since(self, since_ts: float) -> int:
        """Count alerts between since_ts and now."""
        conn = self._require()
        # Keep legacy malformed timestamps visible (without a displayed date).
        async with conn.execute(
            "SELECT COUNT(*) FROM alerts WHERE ts >= ? AND (typeof(ts) = 'text' OR ts <= ?)",
            (float(since_ts), time.time()),
        ) as cur:
            row = await cur.fetchone()
        return int(row[0]) if row else 0

    async def async_fetch_alerts_since(
        self, since_ts: float, *, limit: int = 30,
    ) -> list[dict[str, Any]]:
        """Fetch alerts between since_ts and now, newest first."""
        conn = self._require()
        async with conn.execute(
            "SELECT ts, alert_type, severity, message, aggregated_count, texts "
            "FROM alerts WHERE ts >= ? AND (typeof(ts) = 'text' OR ts <= ?) ORDER BY ts DESC LIMIT ?",
            (float(since_ts), time.time(), int(limit)),
        ) as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def async_count_alerts_before(self, cutoff_ts: float) -> int:
        """Count alert rows with ts < cutoff_ts (retention candidates)."""
        if self._conn is None:
            return 0
        try:
            cur = await self._conn.execute(
                "SELECT COUNT(*) FROM alerts WHERE ts < ?", (float(cutoff_ts),)
            )
            row = await cur.fetchone()
            await cur.close()
            return int(row[0]) if row else 0
        except Exception:
            return 0

    async def async_count_cycles_before(self, cutoff_ts: float) -> int:
        """Count cycle rows past retention (end_ts not null and < cutoff)."""
        if self._conn is None:
            return 0
        try:
            cur = await self._conn.execute(
                "SELECT COUNT(*) FROM cycles "
                "WHERE end_ts IS NOT NULL AND end_ts < ?",
                (float(cutoff_ts),),
            )
            row = await cur.fetchone()
            await cur.close()
            return int(row[0]) if row else 0
        except Exception:
            return 0


# #605: which database call held the connection. prod-1 waited 26-30 s
# in a tick (13 late saves in 9 h) and the diagnostics named only the
# waiters. Every CycleDB coroutine is timed; a call that took at least
# SLOW_DB_OP_S is kept with the calls that were already running when it
# started ("busy_at_start" 0 = it found the connection free: the holder,
# not a waiter).
SLOW_DB_OP_S = 2.0
SLOW_DB_OPS_KEPT = 12


def _timed(name: str, fn: Any) -> Any:
    import functools

    @functools.wraps(fn)
    async def wrapper(self: CycleDB, *args: Any, **kwargs: Any) -> Any:
        inflight: list[str] = self.__dict__.setdefault("_inflight", [])
        busy = list(inflight)
        inflight.append(name)
        t0 = time.monotonic()
        try:
            return await fn(self, *args, **kwargs)
        finally:
            dur = time.monotonic() - t0
            with contextlib.suppress(ValueError):
                inflight.remove(name)
            if dur >= SLOW_DB_OP_S:
                slow: deque[dict[str, Any]] = self.__dict__.setdefault(
                    "_slow_ops", deque(maxlen=SLOW_DB_OPS_KEPT))
                slow.append({"op": name, "ts": round(time.time() - dur, 1),
                             "duration_s": round(dur, 2), "busy_at_start": busy[:5]})

    return wrapper


def _slow_ops(self: CycleDB) -> list[dict[str, Any]]:
    """#605: the slowest recent calls, oldest first."""
    return list(self.__dict__.get("_slow_ops", ()))


for _name, _fn in list(vars(CycleDB).items()):
    if _name.startswith("async_") and inspect.iscoroutinefunction(_fn):
        setattr(CycleDB, _name, _timed(_name, _fn))
CycleDB.slow_ops = property(_slow_ops)  # type: ignore[attr-defined]
