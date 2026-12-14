"""Upgrade preservation using only disposable SQLite copies."""
from __future__ import annotations

import datetime as dt
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from custom_components.daikin_cycle_ml.const import DB_FILENAME, DB_FILENAME_TEMPLATE, DB_LEGACY_MARKER_FILENAME
from custom_components.daikin_cycle_ml.storage import migration
from custom_components.daikin_cycle_ml.storage.db import CycleDB


def _local_ts(y: int, mo: int, d: int, h: int, minute: int = 0) -> float:
    return time.mktime(dt.datetime(y, mo, d, h, minute).timetuple())


@pytest.mark.parametrize("version", [29, 33])
async def test_upgrade_preserves_archives_and_rebuilds_every_overlapping_day(
    tmp_path: Path, version: int,
) -> None:
    db = CycleDB(tmp_path / "historical.db")
    await db.async_initialize()
    try:
        conn = db._require()
        for day in ("2025-10-10", "2025-10-11", "2026-12-01", "2026-12-03"):
            await conn.execute(
                "INSERT INTO daily_summary(day, mode, cycles, total_duration_s, "
                "duration_max, updated_ts) VALUES (?, 'heating', 2, 7200, 3600, 0)",
                (day,),
            )
        await conn.commit()
        await db.async_set_model_state("retention.finalized_day.2025-10-11", True)
        # 12/01 has only half the archived raw cycles left. 12/03
        # has complete retained coverage to repair previously missing runs;
        # use 12/04 -> 12/05 to make the continuation its only activity.
        for start, end in (
            (_local_ts(2026, 12, 1, 8), _local_ts(2026, 12, 1, 9)),
            (_local_ts(2026, 12, 3, 8), _local_ts(2026, 12, 3, 9)),
            (_local_ts(2026, 12, 3, 12), _local_ts(2026, 12, 3, 13)),
            (_local_ts(2026, 12, 4, 23, 30), _local_ts(2026, 12, 5, 1)),
        ):
            assert await db.async_insert_cycle({
                "start_ts":start, "end_ts":end, "duration_s":end-start,
                "mode":"heating",
            })
        await db.async_rollup_day("2026-12-04")
        await db.async_rollup_day("2026-12-05")
        upgrade = getattr(db, f"async_migrate_to_v{version}")
        stats = await upgrade()
        assert stats["completed"] is True
        assert stats["days_rebuilt"] == 3
        async with conn.execute(
            "SELECT day, cycles, total_duration_s, runs FROM daily_summary ORDER BY day",
        ) as cur:
            assert [tuple(x) for x in await cur.fetchall()] == [
                ("2025-10-10", 2, 7200, 0), ("2025-10-11", 2, 7200, 0),
                ("2026-12-01", 2, 7200, 0), ("2026-12-03", 2, 7200, 2),
                ("2026-12-04", 1, 1800, 1), ("2026-12-05", 0, 3600, 1),
            ]
        assert await upgrade() == {"skipped": 1}
    finally:
        await db.async_close()


async def test_failed_upgrade_daily_rebuild_does_not_delete_old_summary(tmp_path: Path) -> None:
    db = CycleDB(tmp_path / "fail-rollup.db")
    await db.async_initialize()
    try:
        conn = db._require()
        start = _local_ts(2026, 12, 3, 8)
        assert await db.async_insert_cycle({
            "start_ts":start, "end_ts":start+3600, "duration_s":3600,
            "mode":"heating",
        })
        await db.async_rollup_day("2026-12-03")
        await conn.execute(
            "CREATE TRIGGER broken_summary BEFORE INSERT ON daily_summary "
            "BEGIN SELECT RAISE(FAIL, 'fixture write failure'); END"
        )
        await conn.commit()
        with pytest.raises(sqlite3.IntegrityError, match="fixture write failure"):
            await db.async_migrate_to_v33()
        async with conn.execute("SELECT total_duration_s FROM daily_summary") as cur:
            assert (await cur.fetchone())[0] == 3600
        assert await db.async_get_model_state("data_migration_v33_completed") is None
        await conn.execute("DROP TRIGGER broken_summary")
        assert (await db.async_migrate_to_v33())["completed"] is True
    finally:
        await db.async_close()


def _wal_fixture(path: Path) -> None:
    path.parent.mkdir(exist_ok=True)
    with closing(sqlite3.connect(path)) as db:
        db.setconfig(sqlite3.SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE, True)
        assert db.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
        db.execute("PRAGMA wal_autocheckpoint=0")
        db.execute("CREATE TABLE fixture(id INTEGER PRIMARY KEY)")
        db.execute("INSERT INTO fixture VALUES (1)")
        db.commit()
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
        db.execute("INSERT INTO fixture VALUES (2)")
        db.commit()
    assert path.with_name(path.name + "-wal").stat().st_size


def _read_ids(path: Path, *, standalone: bool = True) -> list[int]:
    options = "?mode=ro&immutable=1" if standalone else "?mode=ro"
    with closing(sqlite3.connect(path.as_uri() + options, uri=True)) as db:
        assert db.execute("PRAGMA quick_check").fetchone() == ("ok",)
        return [r[0] for r in db.execute("SELECT id FROM fixture ORDER BY id")]


@pytest.mark.parametrize("fail_retirement", [False, True])
async def test_bootstrap_publishes_all_commits_before_any_source_retirement(
    hass, tmp_path: Path, monkeypatch, fail_retirement: bool,
) -> None:
    monkeypatch.setattr(hass.config, "config_dir", str(tmp_path))
    storage = tmp_path / ".storage"
    source = storage / DB_FILENAME
    target = storage / DB_FILENAME_TEMPLATE.format(entry_id="fixture")
    _wal_fixture(source)
    entry = MagicMock(entry_id="fixture")
    monkeypatch.setattr(hass.config_entries, "async_entries", MagicMock(return_value=[entry]))
    retired: list[Path] = []
    actual_unlink = Path.unlink

    def observe_unlink(path: Path, *args, **kwargs):
        if path != source:
            return actual_unlink(path, *args, **kwargs)
        assert _read_ids(target) == [1, 2]
        safety_copy, = (tmp_path / ".daikin_backups").glob(f"{DB_FILENAME}.backup-*")
        assert _read_ids(safety_copy) == [1, 2]
        retired.append(path)
        # Retain this source in either branch even though it is disposable.
        if fail_retirement:
            raise OSError("fixture refuses retirement")
        return None

    actual_replace = Path.replace

    def assert_no_raw_file_move(path: Path, dest: Path):
        assert path != source, "bootstrap tried moving the main file without a SQLite snapshot"
        return actual_replace(path, dest)

    monkeypatch.setattr(Path, "unlink", observe_unlink)
    monkeypatch.setattr(Path, "replace", assert_no_raw_file_move)
    result = await migration.async_migrate_legacy_db(hass, entry)
    assert retired == [source]
    assert _read_ids(source, standalone=False) == [1, 2]
    assert result.backup_path is not None
    assert _read_ids(result.backup_path) == [1, 2]
    if fail_retirement:
        assert result.status == "error" and "refuses retirement" in (result.error or "")
        assert not target.exists()
        assert not (storage / DB_LEGACY_MARKER_FILENAME).exists()
    else:
        assert result.status == "single"
        assert _read_ids(target) == [1, 2]
        assert target.stat().st_ino != result.backup_path.stat().st_ino
        assert (storage / DB_LEGACY_MARKER_FILENAME).exists()


async def test_upgrade_does_not_infer_days_from_invalid_cycle_timestamps(tmp_path: Path) -> None:
    db = CycleDB(tmp_path / "invalid-times.db")
    await db.async_initialize()
    try:
        # Dates SQLite either cannot map to a local day or maps to year zero,
        # outside Python's Gregorian date range.
        bad_ranges = [
            (_local_ts(2026, 12, 3, 8), 1e20),
            (-62167132800.0, -62167129200.0),
        ]
        for start, end in bad_ranges:
            assert await db.async_insert_cycle({
                "start_ts":start, "end_ts":end, "duration_s":3600,
                "mode":"heating",
            })
        result = await db.async_migrate_to_v33()
        assert result["days_rebuilt"] == 0
        async with db._require().execute("SELECT COUNT(*) FROM daily_summary") as cur:
            assert (await cur.fetchone())[0] == 0
    finally:
        await db.async_close()
