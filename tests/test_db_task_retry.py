"""#1739: a database task that could not start is tried again, without a restart."""
from __future__ import annotations

import sqlite3
from datetime import timedelta
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

import custom_components.daikin_cycle_ml as dcm
from custom_components.daikin_cycle_ml import curve_advice, dhw_usage, plan_builder, savings_tracker, solar_tracker
from custom_components.daikin_cycle_ml.storage.db import DatabaseClosed
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from tests.test_574_blueprint_support import _setup

TASKS = ((dhw_usage, "async_setup_dhw_usage"), (curve_advice, "async_setup_curve_advice"),
         (savings_tracker, "async_setup_savings"), (solar_tracker, "async_setup_solar"),
         (plan_builder, "async_setup_plan"))


async def _later(hass: HomeAssistant, tries: int = 1) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=tries * (dcm.DB_TASK_RETRY_S + 1)))
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_all_five_start_after_a_busy_database(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[str] = []

    def busy_once(module: Any, name: str) -> None:
        real, calls = getattr(module, name), []

        async def setup(hass: HomeAssistant, coordinator: Any) -> Any:
            calls.append(1)
            if len(calls) == 1:
                raise sqlite3.OperationalError("database is locked")
            stop = await real(hass, coordinator)
            started.append(name)
            return stop

        monkeypatch.setattr(module, name, setup)

    for module, name in TASKS:
        busy_once(module, name)
    entry = await _setup(hass)
    assert entry.runtime_data.dhw_tank is None and not started
    await _later(hass)
    assert sorted(started) == sorted(name for _, name in TASKS)
    assert entry.runtime_data.dhw_tank is not None
    await _later(hass, 2)
    assert len(started) == len(TASKS)      # started once, no further tries


async def _run_unload(entry: MockConfigEntry) -> None:
    for undo in entry._on_unload or []:
        undo()


async def test_warns_once_and_stops_with_the_entry(hass: HomeAssistant, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("INFO", "custom_components.daikin_cycle_ml")
    entry, calls = MockConfigEntry(domain="daikin_cycle_ml"), []

    async def setup(_hass: HomeAssistant, _coordinator: Any) -> Any:
        calls.append(1)
        raise sqlite3.OperationalError("database is locked")

    await dcm._async_setup_db_task(hass, None, entry, setup, "savings")
    await _later(hass)
    assert len(calls) == 2 and caplog.text.count("savings not started") == 1
    await _run_unload(entry)
    await _later(hass, 2)
    assert len(calls) == 2


@pytest.mark.parametrize("closed", [True, False])
async def test_unload_during_a_try_leaves_nothing_running(hass: HomeAssistant, closed: bool) -> None:
    entry, calls, stopped = MockConfigEntry(domain="daikin_cycle_ml"), [], []

    async def setup(_hass: HomeAssistant, _coordinator: Any) -> Any:
        calls.append(1)
        await _run_unload(entry)
        if closed:
            raise DatabaseClosed("closed")
        return lambda: stopped.append(1)

    await dcm._async_setup_db_task(hass, None, entry, setup, "savings")
    await _later(hass)
    assert len(calls) == 1 and len(stopped) == (0 if closed else 1)
