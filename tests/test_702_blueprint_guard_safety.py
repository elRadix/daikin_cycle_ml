"""#702: operating-phase and pause ownership checks in the real HA blueprints."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from homeassistant.core import HomeAssistant
from tests.test_574_blueprints import DCM, HASS, TRIM, _automation_attrs, _run, _setup, _stop, _vals

OFFSET = "number.hp_leaving_water_offset"
PHASES = ["defrost", "dhw", "learning", "idle", "steady"]


def _phase_attrs(phase: str) -> dict[str, Any]:
    return _automation_attrs(automation={
        "mode": phase if phase in ("dhw", "idle") else "heating", "defrost": phase == "defrost",
        "running": phase != "idle", "safe_to_adjust": phase in ("steady", "learning"), "curve_learning": phase == "learning",
    })


@HASS
@pytest.mark.parametrize("phase", PHASES)
@pytest.mark.parametrize(("offset", "correction"), [("5", 4), ("-5", -4)])
async def test_trim_bounds_correction_respects_operating_guards(
    hass: HomeAssistant, tmp_path: Path, freezer: Any, phase: str, offset: str, correction: float,
) -> None:
    hass.states.async_set(OFFSET, offset)
    calls = await _setup(hass, tmp_path, TRIM, {"min_offset": -3, "max_offset": 3,
                         "pause_while_learning": True, "cooldown_hours": 0.5}, _phase_attrs(phase))
    freezer.tick(1801)  # intentionally beyond cooldown: this is not the earlier #676 bug
    await _run(hass)
    expected = {correction} if phase == "steady" or (phase == "idle" and correction > 0) else set()
    assert set(_vals(calls["number.set_value"], "value")) == expected
    await _stop(hass)


@HASS
@pytest.mark.parametrize("phase", ["defrost", "dhw", "learning"])
@pytest.mark.parametrize("target", ["28", "34.5", "23"])
async def test_esp_watchdog_only_refreshes_unchanged_target_when_trim_is_paused(
    hass: HomeAssistant, tmp_path: Path, freezer: Any, phase: str, target: str,
) -> None:
    hass.states.async_set("number.esp_lwt_target", target)
    calls = await _setup(hass, tmp_path, TRIM, {"backend": "espaltherma_v2",
                         "esp_target_entity": "number.esp_lwt_target", "esp_working_memory": True,
                         "min_offset": -3, "max_offset": 3, "min_lwt": 20,
                         "pause_while_learning": True, "cooldown_hours": 0.5}, _phase_attrs(phase))
    freezer.tick(1801)
    await _run(hass)
    assert set(_vals(calls["number.set_value"], "value")) == {float(target)}
    assert not calls["daikin_cycle_ml.report_action"]
    await _stop(hass)


@HASS
@pytest.mark.parametrize("confirmed", [True, False])
async def test_learning_guard_never_resumes_an_automation_without_a_pause_record(
    hass: HomeAssistant, tmp_path: Path, confirmed: bool,
) -> None:
    active, disabled = "automation.active", "automation.user_disabled"
    helper, sensor = "input_boolean.dcm_paused", "sensor.dcm_control"
    hass.states.async_set(active, "on")
    hass.states.async_set(disabled, "off")
    hass.states.async_set(helper, "off")
    attrs = _automation_attrs(automation={"curve_learning": True, "curve_advice": "no_data"})
    attrs["entity_map"]["sensor"]["control"] = sensor
    calls = await _setup(hass, tmp_path, "learning_phase_guard.yaml", {"automations": [active, disabled],
                         "paused_helper": helper}, attrs)
    turn_off = async_mock_service(hass, "automation", "turn_off")
    turn_on = async_mock_service(hass, "automation", "turn_on")
    set_helper = async_mock_service(hass, "input_boolean", "turn_on")
    clear_helper = async_mock_service(hass, "input_boolean", "turn_off")
    await _run(hass)
    assert turn_off[0].data["entity_id"] == [active]
    assert set_helper
    hass.states.async_set(active, "off")
    hass.states.async_set(helper, "on")
    if confirmed:
        hass.states.async_set(sensor, "ok", {"controllers": {"automation.bp": {"paused": [active]}}})
    attrs["automation"].update(curve_learning=False, curve_advice="keep")
    hass.states.async_set(DCM, "running", attrs)
    await _run(hass)
    assert _vals(turn_on, "entity_id") == ([[active]] if confirmed else [])
    assert _vals(clear_helper, "entity_id") in ([helper], [[helper]])
    warnings = calls["persistent_notification.create"]
    if confirmed:
        assert not warnings
        assert calls["daikin_cycle_ml.report_action"][-1].data["kind"] == "resume"
    else:
        assert "could not verify" in warnings[0].data["message"]
        assert calls["daikin_cycle_ml.report_action"][-1].data["kind"] == "pause"
        # Simulate the helper acknowledging the reset. No repeated warning.
        hass.states.async_set(helper, "off")
        await _run(hass)
        assert len(warnings) == 1
    await _stop(hass)
