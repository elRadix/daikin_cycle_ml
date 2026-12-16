"""Offline HA reload preserves selected pre-v14 history and user options."""

from __future__ import annotations

import json
import shutil
import sqlite3
import time
from pathlib import Path
from typing import TypeAlias

import pytest
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import Event, HomeAssistant, callback
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.diagnostics import async_get_config_entry_diagnostics
from custom_components.daikin_cycle_ml.storage.migration import _per_entry_db_path
from tests.test_1012_card_settings_persistence import FIX, real_reload  # noqa: F401
from tests.test_v14_migration import _write_legacy

_CYCLE = "SELECT id, start_ts, end_ts, duration_s, mode, dT_max, dT_avg FROM cycles WHERE id = 42"
_COP = "SELECT id, ts, cop, lwt, outdoor, flow_lmin, mode FROM cop_samples WHERE id = 43"
_Row: TypeAlias = tuple[int | float | str, ...]


def _rows(path: Path) -> tuple[_Row, _Row]:
    conn = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
    try:
        cycle, cop = conn.execute(_CYCLE).fetchone(), conn.execute(_COP).fetchone()
        assert cycle is not None and cop is not None
        return cycle, cop
    finally:
        conn.close()


def _seed(original: Path, target: Path, cycle: _Row, sample: _Row) -> bytes:
    _write_legacy(original)
    conn = sqlite3.connect(original)
    try:
        conn.execute(
            "INSERT INTO cycles (id, start_ts, end_ts, duration_s, mode, dT_max, dT_avg) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)", cycle,
        )
        conn.execute(
            "INSERT INTO cop_samples (id, ts, cop, lwt, outdoor, flow_lmin, mode, power_stable) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 1)", sample,
        )
        conn.commit()
    finally:
        conn.close()
    snapshot = original.read_bytes()
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(original, target)
    assert target.read_bytes() == snapshot
    assert _rows(target) == (cycle, sample)
    return snapshot


@pytest.mark.usefixtures("real_reload")
async def test_offline_reload_preserves_pre_v14_history_and_options(
    hass: HomeAssistant, tmp_path: Path,
) -> None:
    source_sensor = "sensor.altherma_nc0_history"
    fixture = json.loads(await hass.async_add_executor_job(FIX.read_text))
    hass.states.async_set(source_sensor, "Online", fixture["source"]["attributes"])
    sentinel = "nc0-synthetic-api-key-do-not-export"
    options = {
        "compressor_rps_threshold": 3,
        "price_factor": 1.23456,
        "ref_indoor_c": 20.5,
    }
    entry = MockConfigEntry(
        domain=DOMAIN, title="nc0_previous_history",
        data={"source_sensor": source_sensor, "model": "erga08evh7", "api_key": sentinel},
        options=options,
    )
    entry.add_to_hass(hass)
    entry_baseline = (dict(entry.data), dict(entry.options), entry.version, entry.minor_version)
    original = tmp_path / "pre-v14-source.sqlite"
    target = _per_entry_db_path(hass, entry.entry_id)
    start = float(int(time.time()) - 3600)
    cycle = (42, start, start + 900, 900, "heating", 4.5, 3.25)
    sample = (43, start + 300, 3.5, 34.0, 7.0, 12.0, "heating")
    snapshot = await hass.async_add_executor_job(_seed, original, target, cycle, sample)

    equipment_calls: list[tuple[str, str]] = []

    @callback
    def track_equipment_call(event: Event) -> None:
        domain = event.data["domain"]
        if domain in {
            "climate", "water_heater", "number", "input_number", "switch",
            "select", "mqtt", "daikin_onecta",
        }:
            equipment_calls.append((domain, event.data["service"]))

    unsubscribe = hass.bus.async_listen(EVENT_CALL_SERVICE, track_equipment_call)
    loaded = False
    try:
        loaded = await hass.config_entries.async_setup(entry.entry_id)
        assert loaded
        await hass.async_block_till_done()
        prior = entry.runtime_data
        assert await hass.async_add_executor_job(_rows, target) == (cycle, sample)

        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        assert entry.runtime_data is not prior
        assert await hass.async_add_executor_job(_rows, target) == (cycle, sample)
        assert (dict(entry.data), dict(entry.options), entry.version, entry.minor_version) == entry_baseline

        diagnostics = await async_get_config_entry_diagnostics(hass, entry)
        assert sentinel not in json.dumps(diagnostics, default=str)
        assert diagnostics["entry"]["options"]["ref_indoor_c"] == 20.5
    finally:
        try:
            if loaded:
                assert await hass.config_entries.async_unload(entry.entry_id)
                await hass.async_block_till_done()
        finally:
            unsubscribe()

    assert await hass.async_add_executor_job(_rows, target) == (cycle, sample)
    assert await hass.async_add_executor_job(original.read_bytes) == snapshot
    assert (dict(entry.data), dict(entry.options), entry.version, entry.minor_version) == entry_baseline
    assert not equipment_calls
