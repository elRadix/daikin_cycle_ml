"""Regression replay for a redundant Heat write found in beta.2 diagnostics."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml import control
from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.engine import control_tracker as ct
from tests.test_574_blueprint_support import _setup

FIXTURE = Path(__file__).parent / "fixtures/diagnostics/replays/room_start_stop_shutdown_beta2.json"


@pytest.fixture
def replay() -> dict[str, Any]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _identity(replay: dict[str, Any]) -> dict[str, Any]:
    return {key: replay[key] for key in ("automation", "entity", "blueprint")}


@pytest.mark.parametrize("reported_start", ["on", "heat"])
async def test_completed_climate_start_stop_does_not_restore_on_shutdown(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, replay: dict[str, Any],
    reported_start: str,
) -> None:
    entry = await _setup(hass)
    tracker = control.tracker_of(entry.runtime_data)
    climate_calls = async_mock_service(hass, "climate", "set_hvac_mode")
    numeric_calls = async_mock_service(hass, "number", "set_value")
    steps = replay["events"]
    when = 1_000.0
    monkeypatch.setattr(control, "time", SimpleNamespace(time=lambda: when))
    for step in steps[:2]:
        when = 1_000.0 + step["relative_s"]
        change = {key: step[key] for key in ("kind", "old", "new")}
        if change["kind"] == "start":
            change["new"] = reported_start
        await hass.services.async_call(DOMAIN, "report_action", {
            **_identity(replay), **change,
        }, blocking=True)
    await hass.services.async_call(DOMAIN, "report_action", {
        "automation": "automation.user_2", "blueprint": "damped_lwt_comfort_trim",
        "entity": "number.user_2", "kind": "step", "old": 0, "new": 2,
    }, blocking=True)

    when = 1_000.0 + steps[2]["relative_s"]
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done()
    assert climate_calls == []
    assert [call.data["value"] for call in numeric_calls] == [0.0]
    assert tracker.state["held"] == {}
    start = tracker.state["controllers"][replay["automation"]]["actions"][-1]
    assert (start["kind"], start["new"]) == ("start", "heat")


async def test_existing_legacy_hold_is_reconciled_without_a_write(
    hass: HomeAssistant, replay: dict[str, Any],
) -> None:
    entry = await _setup(hass)
    tracker = control.tracker_of(entry.runtime_data)
    await tracker.async_unload()
    calls = async_mock_service(hass, "climate", "set_hvac_mode")
    state = ct.new_state()
    hold = {"automation": replay["automation"], "blueprint": replay["blueprint"],
            "since": 1000, "ts": 4600, **replay["persisted_hold"]}
    state["held"] = {
        replay["entity"]: hold,
        "climate.user_2": {**hold, "normal": "off"},
        "climate.user_3": {**hold, "kind": "stop", "value": "off"},
    }
    await Store(hass, control.STORE_VERSION, f"{DOMAIN}.control_{entry.entry_id}").async_save(state)
    await tracker.async_setup()
    assert calls == []
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done()
    assert [(call.data["entity_id"], call.data["hvac_mode"]) for call in calls] == [
        ("climate.user_2", "off"), ("climate.user_3", "heat"),
    ]
