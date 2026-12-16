"""Observe the installed HA Store against temporary files only, not a live instance."""

import json
import logging
from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers import storage
from homeassistant.util.file import WriteError


class _DiskStore(storage.Store[dict[str, int]]):
    """Use HA's real disk methods, not the pytest HA fixture's in-memory Store."""

    # Captured at collection, before the fixture patches Store itself.
    _async_load = storage.Store._async_load
    _async_write_data = storage.Store._async_write_data


def _setup_store(hass: HomeAssistant, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _DiskStore:
    monkeypatch.setattr(hass.config, "config_dir", str(tmp_path))
    return _DiskStore(hass, 1, "dcm_nc0_test", atomic_writes=True)


def _disk_payload(path: Path) -> object:
    return json.loads(path.read_bytes())["data"]


async def test_stopping_returns_same_save_value_but_only_pending_data(
    hass: HomeAssistant, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = _setup_store(hass, tmp_path, monkeypatch)
    disk = tmp_path / ".storage" / "dcm_nc0_test"
    assert Path(store.path) == disk
    assert await store.async_load() is None
    assert not disk.exists()

    saved = await store.async_save({"revision": 1})
    assert saved is None
    assert await hass.async_add_executor_job(_disk_payload, disk) == {"revision": 1}

    with monkeypatch.context() as stopping:
        stopping.setattr(hass, "state", CoreState.stopping)
        assert await store.async_save({"revision": 2}) is saved
        # The same Store returns the pending payload, independently of disk.
        assert await store.async_load() == {"revision": 2}
        assert await hass.async_add_executor_job(_disk_payload, disk) == {"revision": 1}

    # Remove the deferred listener without using a mocked Store remove method.
    await store.async_save({"revision": 3})
    assert await hass.async_add_executor_job(_disk_payload, disk) == {"revision": 3}


async def test_caught_atomic_write_failure_has_no_durable_ack(
    hass: HomeAssistant,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    store = _setup_store(hass, tmp_path, monkeypatch)
    disk = tmp_path / ".storage" / "dcm_nc0_test"
    assert await store.async_save({"revision": 1}) is None
    with (
        caplog.at_level(logging.ERROR, logger=storage.__name__),
        patch.object(storage, "write_utf8_file_atomic", side_effect=WriteError("injected fixture failure")) as write,
    ):
        assert await store.async_save({"revision": 2}) is None
    write.assert_called_once()
    assert "injected fixture failure" in caplog.text
    assert await hass.async_add_executor_job(_disk_payload, disk) == {"revision": 1}
    assert await _DiskStore(hass, 1, store.key, atomic_writes=True).async_load() == {"revision": 1}


async def test_missing_and_corrupt_file_both_load_none(
    hass: HomeAssistant, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    store = _setup_store(hass, tmp_path, monkeypatch)
    disk = tmp_path / ".storage" / "dcm_nc0_test"
    assert not disk.exists()
    assert await store.async_load() is None
    assert await store.async_save({"revision": 1}) is None
    await hass.async_add_executor_job(disk.write_bytes, b"not-json")
    with caplog.at_level(logging.ERROR, logger=storage.__name__):
        assert await _DiskStore(hass, 1, store.key, atomic_writes=True).async_load() is None
    assert not disk.exists()
    [quarantined] = disk.parent.glob("dcm_nc0_test.corrupt.*")
    assert await hass.async_add_executor_job(quarantined.read_bytes) == b"not-json"
    assert "Unrecoverable error decoding storage" in caplog.text
