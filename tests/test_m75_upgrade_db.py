"""M7.5: upgrading a v1.40.x install to beta keeps its history.

The real prod-1 database (tests/fixtures/db, dumped 2026-12-06 from a
v1.40.x install, before data migrations v36 / v37) is put where the
integration keeps it; then the integration is set up, refreshed, unloaded
and set up again (a restart). Every row of every existing table survives,
the beta tables (``dhw_tank_samples`` v36, ``control_savings`` v37) and their
markers appear, and the second start changes nothing.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.storage.migration import _per_entry_db_path
from homeassistant.core import HomeAssistant
from tests.test_574_blueprint_support import FIX, SRC
from tools import ingest_db

DB_FIX = Path(__file__).parent / "fixtures/db/epra12eav3_20261206.sql.gz"
OLD_TABLES = ("alerts", "cop_hourly", "cop_samples", "cycles", "daily_stats", "daily_summary",
              "features", "period_reports")


def _counts(path: Path) -> dict[str, int]:
    conn = sqlite3.connect(str(path))
    try:
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in sorted(names)
                if not t.startswith("sqlite_")}
    finally:
        conn.close()


def _markers(path: Path) -> set[str]:
    conn = sqlite3.connect(str(path))
    try:
        return {r[0] for r in conn.execute("SELECT key FROM model_state WHERE key LIKE 'data_migration_%'")}
    finally:
        conn.close()


def _remove(path: Path) -> None:
    for p in (path, path.with_name(path.name + "-wal"), path.with_name(path.name + "-shm")):
        p.unlink(missing_ok=True)


async def test_upgrade_keeps_history_and_adds_the_beta_tables(hass: HomeAssistant) -> None:
    attrs = json.loads(FIX.read_text())["source"]["attributes"]
    hass.states.async_set(SRC, "Online", attrs)
    entry = MockConfigEntry(domain=DOMAIN, data={"source_sensor": SRC, "model": "epra12eav3"},
                            options={"compressor_rps_threshold": 3})
    entry.add_to_hass(hass)
    path = _per_entry_db_path(hass, entry.entry_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    _remove(path)                    # R393: testing_config/.storage survives between runs
    ingest_db.load(DB_FIX, path).close()
    before = _counts(path)
    assert "dhw_tank_samples" not in before and "control_savings" not in before    # a pre-beta database
    assert all(before[t] > 0 for t in OLD_TABLES), before

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    first = _counts(path)
    for t in OLD_TABLES:
        assert first[t] >= before[t], (t, before[t], first[t])                # nothing lost
    assert first["cycles"] == before["cycles"]
    assert first["cop_samples"] >= before["cop_samples"]
    assert {"dhw_tank_samples", "control_savings"} <= set(first)
    assert {"data_migration_v36_completed", "data_migration_v37_completed"} <= _markers(path)

    # a restart: the migrations do not run again and nothing is lost
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    second = _counts(path)
    for t in OLD_TABLES:
        assert second[t] >= first[t], (t, first[t], second[t])
    assert second["cycles"] == first["cycles"]
    _remove(path)
