"""v1.10.0 #75 - legacy DB correction service tests."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.daikin_cycle_ml.const import (
    DB_FILENAME,
    DB_FILENAME_TEMPLATE,
)
from custom_components.daikin_cycle_ml.services import (
    _handle_archive_legacy_db,
    _handle_assign_legacy_db,
    _handle_export_legacy_db,
)


def _make_call(entry_id: str, target: str | None = None) -> MagicMock:
    call = MagicMock()
    call.data = {"entry_id": entry_id}
    if target is not None:
        call.data["target_entry_id"] = target
    return call


@pytest.fixture
def svc_env(hass, tmp_path):
    hass.config.config_dir = str(tmp_path)
    (tmp_path / ".storage").mkdir()
    hass.config_entries.async_get_entry = MagicMock(return_value=None)
    return hass, tmp_path


def _db(tmp_path: Path, entry_id: str) -> Path:
    return tmp_path / ".storage" / DB_FILENAME_TEMPLATE.format(entry_id=entry_id)


def _create_full_db(path: Path) -> None:
    conn = sqlite3.connect(path)
    try:
        conn.execute("CREATE TABLE cycles (id INTEGER PRIMARY KEY, start_ts REAL)")
        conn.execute("CREATE TABLE features (id INTEGER PRIMARY KEY, cycle_id INTEGER)")
        conn.execute("CREATE TABLE cop_samples (id INTEGER PRIMARY KEY, ts REAL)")
        conn.execute("CREATE TABLE cop_hourly (ts_hour INTEGER, mode TEXT)")
        conn.execute("CREATE TABLE daily_summary (day TEXT, mode TEXT)")
        conn.execute("CREATE TABLE alerts (id INTEGER PRIMARY KEY, ts REAL)")
        conn.execute("CREATE TABLE model_state (key TEXT PRIMARY KEY, value_json TEXT)")
        conn.execute("INSERT INTO cycles (start_ts) VALUES (1.0)")
        conn.execute("INSERT INTO cycles (start_ts) VALUES (2.0)")
        conn.commit()
    finally:
        conn.close()


async def test_assign_source_equals_target(svc_env):
    hass, _ = svc_env
    call = _make_call("a", target="a")
    result = await _handle_assign_legacy_db(hass, call)
    assert result == {"ok": False, "reason": "source_equals_target"}


async def test_assign_target_not_found(svc_env):
    hass, _ = svc_env
    hass.config_entries.async_get_entry = MagicMock(return_value=None)
    call = _make_call("a", target="b")
    result = await _handle_assign_legacy_db(hass, call)
    assert result == {"ok": False, "reason": "target_entry_not_found"}


async def test_assign_no_source_db(svc_env):
    hass, _ = svc_env
    _mock_entries(hass, "a", "b")
    call = _make_call("a", target="b")
    result = await _handle_assign_legacy_db(hass, call)
    assert result["ok"] is False
    assert result["reason"] == "no_source_db"
    assert "source_path" in result


async def test_assign_target_already_has_db(svc_env):
    hass, tmp_path = svc_env
    _mock_entries(hass, "a", "b")
    _db(tmp_path, "a").write_bytes(b"source")
    _db(tmp_path, "b").write_bytes(b"target")
    call = _make_call("a", target="b")
    result = await _handle_assign_legacy_db(hass, call)
    assert result["ok"] is False
    assert result["reason"] == "target_already_has_db"
    assert "target_path" in result
    assert _db(tmp_path, "a").exists()
    assert _db(tmp_path, "b").exists()


async def test_assign_rename_failed(svc_env, monkeypatch):
    hass, tmp_path = svc_env
    _mock_entries(hass, "a", "b")
    _create_full_db(_db(tmp_path, "a"))

    def boom(_path, _target):
        raise OSError("publication failed")

    monkeypatch.setattr(Path, "hardlink_to", boom)
    call = _make_call("a", target="b")
    result = await _handle_assign_legacy_db(hass, call)
    assert result["ok"] is False
    assert result["reason"] == "rename_failed"
    assert "error" in result


async def test_assign_happy_path(svc_env, monkeypatch):
    from custom_components.daikin_cycle_ml import services

    hass, tmp_path = svc_env
    _mock_entries(hass, "a", "b")
    _create_full_db(_db(tmp_path, "a"))
    clear_mock = MagicMock()
    monkeypatch.setattr(services, "clear_legacy_db_multi_entry", clear_mock)
    call = _make_call("a", target="b")
    result = await _handle_assign_legacy_db(hass, call)
    assert result["ok"] is True
    assert result["source_entry_id"] == "a"
    assert result["target_entry_id"] == "b"
    assert "new_db_path" in result
    assert result["reload_required"] == ["a", "b"]
    assert not _db(tmp_path, "a").exists()
    assert _db(tmp_path, "b").exists()
    with closing(sqlite3.connect(_db(tmp_path, "b"))) as db:
        assert db.execute("SELECT COUNT(*) FROM cycles").fetchone() == (2,)
    assert clear_mock.call_count == 2


async def test_assign_includes_committed_uncheckpointed_rows(svc_env, monkeypatch):
    from custom_components.daikin_cycle_ml import services

    hass, tmp_path = svc_env
    _mock_entries(hass, "wal", "target")
    monkeypatch.setattr(services, "clear_legacy_db_multi_entry", MagicMock())
    path = _db(tmp_path, "wal")
    _create_uncheckpointed_db(path)

    result = await _handle_assign_legacy_db(hass, _make_call("wal", target="target"))
    assert result["ok"] is True
    target = Path(result["new_db_path"])
    with closing(sqlite3.connect(f"{target.as_uri()}?mode=ro&immutable=1", uri=True)) as db:
        assert db.execute("SELECT id FROM cycles ORDER BY id").fetchall() == [(10,), (20,)]
    assert not path.exists()
    assert not Path(f"{path}-wal").exists()
    assert not Path(f"{path}-shm").exists()


async def test_assign_keeps_source_when_target_appears_at_publish(svc_env, monkeypatch):
    hass, tmp_path = svc_env
    _mock_entries(hass, "a", "b")
    source = _db(tmp_path, "a")
    target = _db(tmp_path, "b")
    _create_full_db(source)
    link = Path.hardlink_to

    def competing_publish(path, snapshot):
        if path == target:
            path.write_bytes(b"other database")
        link(path, snapshot)

    monkeypatch.setattr(Path, "hardlink_to", competing_publish)
    result = await _handle_assign_legacy_db(hass, _make_call("a", target="b"))
    assert not result["ok"]
    assert result["reason"] == "target_already_has_db"
    assert target.read_bytes() == b"other database"
    with closing(sqlite3.connect(source)) as db:
        assert db.execute("SELECT COUNT(*) FROM cycles").fetchone() == (2,)


async def test_assign_rolls_back_publication_if_source_retirement_fails(svc_env, monkeypatch):
    hass, tmp_path = svc_env
    _mock_entries(hass, "a", "b")
    source = _db(tmp_path, "a")
    target = _db(tmp_path, "b")
    _create_full_db(source)
    unlink = Path.unlink

    def fail_retirement(path, *args, **kwargs):
        if path == source:
            raise OSError("source retirement failed")
        unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", fail_retirement)
    result = await _handle_assign_legacy_db(hass, _make_call("a", target="b"))
    assert not result["ok"]
    assert source.exists()
    assert not target.exists()


async def test_archive_no_db_file(svc_env):
    hass, _ = svc_env
    _mock_entries(hass, "a")
    call = _make_call("a")
    result = await _handle_archive_legacy_db(hass, call)
    assert result["ok"] is False
    assert result["reason"] == "no_db_file"
    assert "live_path" in result


async def test_archive_failure_preserves_source_and_can_retry(svc_env, monkeypatch):
    from custom_components.daikin_cycle_ml import services

    hass, tmp_path = svc_env
    _mock_entries(hass, "a")
    path = _db(tmp_path, "a")
    _create_full_db(path)
    clear = MagicMock()
    monkeypatch.setattr(services, "clear_legacy_db_multi_entry", clear)

    def boom(_path, _target):
        raise OSError("archive publication failed")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "hardlink_to", boom)
        result = await _handle_archive_legacy_db(hass, _make_call("a"))
    assert result["ok"] is False
    assert result["reason"] == "archive_failed"
    assert result["reload_required"] == ["a"]
    assert path.exists()
    assert not list(path.parent.glob("*.legacy-*"))
    assert not list(path.parent.glob(".dcm-archive-*"))
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT COUNT(*) FROM cycles").fetchone() == (2,)
    clear.assert_not_called()

    result = await _handle_archive_legacy_db(hass, _make_call("a"))
    assert result["ok"] is True
    assert not path.exists()


async def test_archive_happy_path(svc_env, monkeypatch):
    from custom_components.daikin_cycle_ml import services

    hass, tmp_path = svc_env
    _mock_entries(hass, "a")
    _create_full_db(_db(tmp_path, "a"))
    clear_mock = MagicMock()
    monkeypatch.setattr(services, "clear_legacy_db_multi_entry", clear_mock)
    call = _make_call("a")
    result = await _handle_archive_legacy_db(hass, call)
    assert result["ok"] is True
    assert result["entry_id"] == "a"
    assert "archived_path" in result
    assert result["reload_required"] == ["a"]
    archived = Path(result["archived_path"])
    assert archived.exists()
    with closing(sqlite3.connect(archived)) as db:
        assert db.execute("SELECT COUNT(*) FROM cycles").fetchone() == (2,)
    assert archived.name.startswith(DB_FILENAME + ".legacy-")
    assert not _db(tmp_path, "a").exists()
    clear_mock.assert_called_once_with(hass, "a")


def _mock_entries(hass, *entry_ids):
    entries = {}
    for entry_id in entry_ids:
        entry = MagicMock(domain="daikin_cycle_ml", entry_id=entry_id, setup_lock=asyncio.Lock())
        entry.async_unload = AsyncMock(return_value=True)
        entries[entry_id] = entry
    hass.config_entries.async_get_entry = MagicMock(side_effect=entries.get)
    return entries[entry_ids[0]]


def _create_uncheckpointed_db(path: Path) -> None:
    # Simulate a leftover WAL after a process exit, without giving SQLite's
    # last-connection cleanup a chance to checkpoint the new rows.
    subprocess.run([sys.executable, "-c", """
import os, sqlite3, sys
db = sqlite3.connect(sys.argv[1])
db.execute('PRAGMA journal_mode=WAL')
db.execute('PRAGMA wal_autocheckpoint=0')
db.execute('CREATE TABLE cycles (id INTEGER)')
db.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchall()
db.executemany('INSERT INTO cycles VALUES (?)', [(10,), (20,)])
db.commit()
os._exit(0)
""", str(path)], check=True)
    assert Path(f"{path}-wal").stat().st_size > 0


async def test_archive_includes_committed_uncheckpointed_rows(svc_env, monkeypatch):
    from custom_components.daikin_cycle_ml import services

    hass, tmp_path = svc_env
    entry = _mock_entries(hass, "wal")
    monkeypatch.setattr(services, "clear_legacy_db_multi_entry", MagicMock())
    path = _db(tmp_path, "wal")
    _create_uncheckpointed_db(path)

    result = await _handle_archive_legacy_db(hass, _make_call("wal"))
    assert result["ok"] is True
    archive = Path(result["archived_path"])
    # Immutable confirms the main file is usable without journal sidecars.
    with closing(sqlite3.connect(f"{archive.as_uri()}?mode=ro&immutable=1", uri=True)) as db:
        assert db.execute("SELECT id FROM cycles ORDER BY id").fetchall() == [(10,), (20,)]
        assert db.execute("PRAGMA journal_mode").fetchone() == ("delete",)
    assert not path.exists()
    assert not Path(f"{path}-wal").exists()
    assert not Path(f"{path}-shm").exists()
    entry.async_unload.assert_awaited_once_with(hass)


async def test_two_archives_in_same_second_do_not_overwrite(svc_env, monkeypatch):
    from custom_components.daikin_cycle_ml import services

    hass, tmp_path = svc_env
    _mock_entries(hass, "a", "b")
    monkeypatch.setattr(services, "clear_legacy_db_multi_entry", MagicMock())
    monkeypatch.setattr(services.time, "strftime", lambda *_args: "20261213-120000")
    for entry_id, expected in (("a", 1), ("b", 2)):
        with closing(sqlite3.connect(_db(tmp_path, entry_id))) as db:
            db.execute("CREATE TABLE evidence (marker INTEGER)")
            db.execute("INSERT INTO evidence VALUES (?)", (expected,))
            db.commit()

    first, second = await asyncio.gather(
        _handle_archive_legacy_db(hass, _make_call("a")),
        _handle_archive_legacy_db(hass, _make_call("b")),
    )
    assert first["ok"] and second["ok"]
    assert first["archived_path"] != second["archived_path"]
    for result, expected in ((first, 1), (second, 2)):
        with closing(sqlite3.connect(result["archived_path"])) as db:
            assert db.execute("SELECT marker FROM evidence").fetchall() == [(expected,)]


async def test_archive_collision_does_not_replace_existing_snapshot(svc_env, monkeypatch):
    from custom_components.daikin_cycle_ml import services

    hass, tmp_path = svc_env
    _mock_entries(hass, "a")
    path = _db(tmp_path, "a")
    _create_full_db(path)
    monkeypatch.setattr(services.time, "strftime", lambda *_args: "20261213-120000")
    monkeypatch.setattr(services, "uuid4", lambda: SimpleNamespace(hex="same-id"))
    earlier = path.with_name(f"{DB_FILENAME}.legacy-20261213-120000-a-same-id")
    earlier.write_bytes(b"earlier snapshot")
    result = await _handle_archive_legacy_db(hass, _make_call("a"))
    assert not result["ok"]
    assert earlier.read_bytes() == b"earlier snapshot"
    assert path.exists()


async def test_archive_unload_failure_keeps_live_db(svc_env):
    hass, tmp_path = svc_env
    entry = _mock_entries(hass, "a")
    entry.async_unload.return_value = False
    path = _db(tmp_path, "a")
    _create_full_db(path)
    result = await _handle_archive_legacy_db(hass, _make_call("a"))
    assert result == {"ok": False, "reason": "unload_failed"}
    assert path.exists()
    assert not list(path.parent.glob("*.legacy-*"))


async def test_archive_refuses_busy_sqlite_writer(svc_env, monkeypatch):
    from custom_components.daikin_cycle_ml import services

    hass, tmp_path = svc_env
    _mock_entries(hass, "a")
    path = _db(tmp_path, "a")
    _create_full_db(path)
    clear = MagicMock()
    monkeypatch.setattr(services, "clear_legacy_db_multi_entry", clear)
    with closing(sqlite3.connect(path)) as writer:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("INSERT INTO cycles (start_ts) VALUES (3.0)")
        result = await _handle_archive_legacy_db(hass, _make_call("a"))
        assert result["ok"] is False
        assert result["reason"] == "archive_failed"
        assert path.exists()
        assert not list(path.parent.glob("*.legacy-*"))
        writer.commit()
    assert clear.call_count == 0
    retry = await _handle_archive_legacy_db(hass, _make_call("a"))
    with closing(sqlite3.connect(retry["archived_path"])) as archive:
        assert archive.execute("SELECT COUNT(*) FROM cycles").fetchone() == (3,)


@pytest.mark.parametrize("assign", [False, True])
async def test_registered_db_move_action_unloads_and_reloads(
    hass, hass_admin_user, tmp_path, enable_custom_integrations, assign
):
    """Use HA's registered action, config-entry lifecycle and SQLite connection."""
    from homeassistant.config_entries import ConfigEntries, ConfigEntryDisabler, ConfigEntryState
    from homeassistant.core import Context
    from homeassistant.setup import async_setup_component
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    hass.config.config_dir = str(tmp_path)
    (tmp_path / ".storage").mkdir(exist_ok=True)
    entry = MockConfigEntry(
        domain="daikin_cycle_ml",
        entry_id="test_archive_reload",
        data={"model": "epra12eav3", "source_sensor": "sensor.althermasensors"},
    )
    entry.add_to_hass(hass)
    dest_entry = None
    if assign:
        dest_entry = MockConfigEntry(
            domain="daikin_cycle_ml",
            entry_id="test_assign_reload",
            data=entry.data,
            disabled_by=ConfigEntryDisabler.USER,
        )
        dest_entry.add_to_hass(hass)
    hass.states.async_set("sensor.althermasensors", "heating")
    assert await async_setup_component(hass, "daikin_cycle_ml", {})
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    old_db = entry.runtime_data.db
    assert old_db.is_open
    await old_db.async_set_model_state("archive_test_marker", {"saved": True})

    data = {"entry_id": entry.entry_id}
    action, path_key = "archive_legacy_db", "archived_path"
    if dest_entry:
        action, path_key = "assign_legacy_db", "new_db_path"
        data["target_entry_id"] = dest_entry.entry_id
    result = await hass.services.async_call(
        "daikin_cycle_ml", action, data,
        blocking=True, return_response=True, context=Context(user_id=hass_admin_user.id),
    )
    assert result["ok"] is True
    assert not old_db.is_open
    assert entry.state is ConfigEntryState.NOT_LOADED
    with closing(sqlite3.connect(result[path_key])) as archive:
        raw = archive.execute("SELECT value_json FROM model_state WHERE key='archive_test_marker'").fetchone()
        assert json.loads(raw[0]) == {"saved": True}
    if dest_entry:
        assert await hass.config_entries.async_set_disabled_by(dest_entry.entry_id, None)
        assert await ConfigEntries.async_reload(hass.config_entries, dest_entry.entry_id)
        await hass.async_block_till_done()
        assert await dest_entry.runtime_data.db.async_get_model_state("archive_test_marker") == {"saved": True}
        assert await hass.config_entries.async_unload(dest_entry.entry_id)

    assert await ConfigEntries.async_reload(hass.config_entries, entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data.db.is_open
    assert await entry.runtime_data.db.async_get_model_state("archive_test_marker") is None
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_export_no_db_file(svc_env):
    hass, _ = svc_env
    _mock_entries(hass, "a")
    call = _make_call("a")
    result = await _handle_export_legacy_db(hass, call)
    assert result["ok"] is False
    assert result["reason"] == "no_db_file"
    assert "live_path" in result


async def test_export_mkdir_failed(svc_env, monkeypatch):
    hass, tmp_path = svc_env
    _mock_entries(hass, "a")
    _db(tmp_path, "a").write_bytes(b"db")

    async def boom(_fn, *_args, **_kwargs):
        raise OSError("mkdir fail")

    monkeypatch.setattr(hass, "async_add_executor_job", boom)
    call = _make_call("a")
    result = await _handle_export_legacy_db(hass, call)
    assert result["ok"] is False
    assert result["reason"] == "mkdir_failed"
    assert "error" in result


async def test_export_table_error_populates_errors(svc_env):
    hass, tmp_path = svc_env
    _mock_entries(hass, "a")
    db_path = _db(tmp_path, "a")
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("CREATE TABLE cycles (id INTEGER PRIMARY KEY)")
        conn.execute("INSERT INTO cycles (id) VALUES (1)")
        conn.commit()
    finally:
        conn.close()
    call = _make_call("a")
    result = await _handle_export_legacy_db(hass, call)
    assert result["ok"] is True
    assert result["tables"]["cycles"] == 1
    assert "features" in result["errors"]
    assert "cop_hourly" in result["errors"]


async def test_export_happy_path(svc_env):
    hass, tmp_path = svc_env
    _mock_entries(hass, "a")
    db_path = _db(tmp_path, "a")
    _create_full_db(db_path)
    call = _make_call("a")
    result = await _handle_export_legacy_db(hass, call)
    assert result["ok"] is True
    assert result["entry_id"] == "a"
    out_dir = Path(result["export_dir"])
    assert out_dir.exists()
    assert out_dir.name.startswith("daikin_cycle_ml_export_a_")
    # All 7 tables exported
    assert set(result["tables"].keys()) == {
        "cycles",
        "features",
        "cop_samples",
        "cop_hourly",
        "daily_summary",
        "alerts",
        "model_state",
    }
    assert result["tables"]["cycles"] == 2
    # CSVs + manifest present
    assert (out_dir / "cycles.csv").exists()
    assert (out_dir / "manifest.json").exists()
    manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["entry_id"] == "a"
    assert manifest["tables"]["cycles"] == 2
    assert manifest["errors"] == {}


async def test_export_manifest_write_failed(svc_env, monkeypatch):
    hass, tmp_path = svc_env
    _mock_entries(hass, "a")
    db_path = _db(tmp_path, "a")
    _create_full_db(db_path)

    # First call (mkdir) succeeds via real executor.
    # Second call (CSV per table) succeeds.
    # Only manifest write should fail -> patch Path.write_text
    from pathlib import Path as _Path

    real_write_text = _Path.write_text

    def selective_boom(self, *args, **kwargs):
        if self.name == "manifest.json":
            raise OSError("manifest fail")
        return real_write_text(self, *args, **kwargs)

    monkeypatch.setattr(_Path, "write_text", selective_boom)
    call = _make_call("a")
    result = await _handle_export_legacy_db(hass, call)
    assert result["ok"] is False
    assert result["reason"] == "manifest_write_failed"
    assert "export_dir" in result


async def test_legacy_services_registered(hass):
    from custom_components.daikin_cycle_ml import services as svc

    await svc.async_register_services(hass)
    for name in (
        "assign_legacy_db",
        "archive_legacy_db",
        "export_legacy_db",
    ):
        assert hass.services.has_service("daikin_cycle_ml", name), name


async def test_archive_rejects_missing_entry(svc_env):
    hass, _ = svc_env
    assert await _handle_archive_legacy_db(hass, _make_call("absent")) == {
        "ok": False, "reason": "entry_not_found",
    }


async def test_assign_rejects_missing_source_entry(svc_env):
    hass, _ = svc_env
    _mock_entries(hass, "target")
    assert await _handle_assign_legacy_db(hass, _make_call("absent", "target")) == {
        "ok": False, "reason": "source_entry_not_found",
    }


@pytest.mark.parametrize(
    ("action", "lost_entry", "reason"),
    [
        ("archive", "source", "entry_not_found"),
        ("assign", "source", "source_entry_not_found"),
        ("assign", "target", "target_entry_not_found"),
    ],
)
async def test_db_move_aborts_when_entry_removed_before_lock(svc_env, action, lost_entry, reason):
    from custom_components.daikin_cycle_ml import services

    hass, tmp_path = svc_env
    source = _mock_entries(hass, "source", "target")
    target = hass.config_entries.async_get_entry("target")
    live_db = _db(tmp_path, "source")
    _create_full_db(live_db)

    # Model removal after the handler has looked up the entries but while
    # the worker is waiting for their setup locks.
    remaining = {"source": source, "target": target}
    del remaining[lost_entry]
    hass.config_entries.async_get_entry.side_effect = remaining.get
    result = (
        await services._async_archive_entry(hass, source, live_db)
        if action == "archive"
        else await services._async_assign_legacy_db(hass, source, target)
    )
    assert result == {"ok": False, "reason": reason}
    source.async_unload.assert_not_awaited()
    target.async_unload.assert_not_awaited()
    assert live_db.exists()
    assert not _db(tmp_path, "target").exists()


@pytest.mark.parametrize("fails_to_unload", ["source", "target"])
async def test_assign_does_not_move_if_entry_unload_fails(svc_env, fails_to_unload):
    hass, tmp_path = svc_env
    _mock_entries(hass, "source", "target")
    broken = hass.config_entries.async_get_entry(fails_to_unload)
    broken.async_unload.return_value = False
    live_db = _db(tmp_path, "source")
    _create_full_db(live_db)

    result = await _handle_assign_legacy_db(hass, _make_call("source", "target"))
    assert result == {
        "ok": False, "reason": "unload_failed", "entry_id": fails_to_unload,
        "reload_required": ["target"] if fails_to_unload == "source" else [],
    }
    assert live_db.exists()
    assert not _db(tmp_path, "target").exists()


@pytest.mark.parametrize(
    ("pragma", "result", "error"),
    [
        ("PRAGMA journal_mode=DELETE", ("wal",), "Could not close the live database journal"),
        ("PRAGMA quick_check(1)", ("integrity check failed",), "SQLite snapshot integrity check failed"),
    ],
)
async def test_archive_retains_source_if_sqlite_cannot_verify_move(svc_env, monkeypatch, pragma, result, error):
    hass, tmp_path = svc_env
    _mock_entries(hass, "source")
    source = _db(tmp_path, "source")
    _create_full_db(source)
    connect = sqlite3.connect

    class TestConnection(sqlite3.Connection):
        def execute(self, sql, parameters=(), /):
            if sql == pragma:
                return SimpleNamespace(fetchone=lambda: result)
            return super().execute(sql, parameters)

    with monkeypatch.context() as patch:
        patch.setattr(sqlite3, "connect", lambda *a, **kw: connect(*a, **kw, factory=TestConnection))
        result_error = await _handle_archive_legacy_db(hass, _make_call("source"))
    assert not result_error["ok"]
    assert result_error["reason"] == "archive_failed"
    assert result_error["error"] == error
    assert result_error["reload_required"] == ["source"]
    assert not list(source.parent.glob("*.legacy-*"))
    assert not list(source.parent.glob(".dcm-archive-*"))
    with closing(connect(source)) as db:
        assert db.execute("SELECT COUNT(*) FROM cycles").fetchone() == (2,)
