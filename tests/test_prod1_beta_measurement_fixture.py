"""Replay storage patterns from the Prod 1 audit using selected times and invented measurements."""
from __future__ import annotations

import gzip
import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from custom_components.daikin_cycle_ml.storage import db as db_mod
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from tools import ingest_db

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "db"
FIXTURE = FIXTURE_DIR / "prod1_beta_measurement_replay.sql.gz"
BASE = 1797498000  # UTC hour containing the selected heating observations
HOUR = BASE // 3600


def test_fixture_contains_only_selected_timestamps_and_synthetic_measurements() -> None:
    index = json.loads((FIXTURE_DIR / "INDEX.json").read_text())
    [entry] = [row for row in index["files"] if row["file"] == FIXTURE.name]
    assert entry["origin"] == "field_timestamps_synthetic_values"
    # Pin the complete reviewed payload, including columns not projected below.
    digest = hashlib.sha256(gzip.decompress(FIXTURE.read_bytes())).hexdigest()
    assert digest == "ee731090606509d005a7b25f44674c0a9d85073d534546f9bf11a44506ca8392"
    conn = ingest_db.load(FIXTURE)
    try:
        assert conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert conn.execute(
            "SELECT name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall() == [("cop_hourly",), ("cop_samples",)]
        assert conn.execute(
            "SELECT id, ts, cop, mode, source, cop_source, is_transition_artifact "
            "FROM cop_samples ORDER BY id"
        ).fetchall() == [
            (1, 1797498045.0511217, 3.0, "heating", "interval", "espaltherma_heat_output", 0),
            (2, 1797498347.051327, 5.0, "heating", "interval", None, 0),
            (3, 1797501436.0501263, 16.0, "heating", "interval", None, 1),
            (4, 1797502036.0507808, 2.5, "dhw", "interval", "espaltherma_heat_output", 0),
        ]
        for table, count in entry["rows"].items():
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == (count,)
    finally:
        conn.close()


@pytest.mark.asyncio
async def test_repair_keeps_cop_separate_and_rolls_up_only_eligible_samples(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "synthetic.db"
    ingest_db.load(FIXTURE, path).close()
    monkeypatch.setattr(db_mod.time, "time", lambda: BASE + 7200)
    database = CycleDB(path)
    await database.async_initialize()
    try:
        assert await database.async_migrate_to_v35() == {
            "hours_rebuilt": 1, "rows_deleted": 0, "completed": True,
        }
        assert await database.async_migrate_to_v35() == {"skipped": 1}
        assert await database.async_rollup_cop_hourly(window_hours=2) == 2
    finally:
        await database.async_close()

    with sqlite3.connect(path) as conn:
        assert conn.execute(
            "SELECT ts_hour, mode, n_samples, cop_mean FROM cop_hourly ORDER BY ts_hour"
        ).fetchall() == [(HOUR, "heating", 2, 4.0), (HOUR + 1, "dhw", 1, 2.5)]
        assert conn.execute(
            "SELECT cop, cop_source, 1000 * thermal_kw / power_w FROM cop_samples "
            "WHERE id = ?", (1,),
        ).fetchone() == (3.0, "espaltherma_heat_output", 4.0)
        assert conn.execute(
            "SELECT COUNT(*) FROM cop_samples WHERE is_transition_artifact = 1"
        ).fetchone() == (1,)
