"""#574 blueprints 1.1.0: report every write, keep state in Daikin Cycle ML
(no helpers) and step back while another official blueprint has control."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from pytest_homeassistant_custom_component.common import async_mock_service

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from tests.test_574_blueprints import (
    CURVE,
    DCM,
    HASS,
    ROOM,
    ROOM_CTL,
    SYNC,
    TRIM,
    _automation_attrs,
    _ctl,
    _run,
    _script,
    _setup,
    _stop,
    _vals,
)

CONTROL = "sensor.dcm_control"


def _with_control(attrs: dict[str, Any]) -> dict[str, Any]:
    attrs["entity_map"]["sensor"]["control"] = CONTROL
    return attrs


def _controller(hass: HomeAssistant, me: str, **ctrl: Any) -> None:
    hass.states.async_set(CONTROL, "blueprint", {"controllers": {me: ctrl}})


@HASS
async def test_trim_reports_its_step(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    hass.states.async_set("number.hp_leaving_water_offset", "2")
    freezer.tick(7200)
    calls = await _setup(hass, tmp_path, TRIM, {"cooldown_hours": 0.5, "max_offset": 3}, _automation_attrs())
    await _run(hass)
    rep = calls["daikin_cycle_ml.report_action"][0].data
    assert rep["automation"] == "automation.bp" and rep["blueprint"] == "damped_lwt_comfort_trim"
    assert rep["version"] == "1.9.1" and rep["kind"] == "step"          # #596: 1.2.1 reads the advice as a change; #625: 1.3.0; #629: 1.4.0; #634: 1.5.0; #666: 1.5.1; #659: 1.6.0; #645: 1.7.0, 1.8.0; #653: 1.9.0; #676 (main 1.5.2): 1.9.1
    assert rep["entity"] == "number.hp_leaving_water_offset"
    assert (rep["old"], rep["new"], rep["at_limit"]) == (2, 3, True)
    assert rep["cooldown_h"] == 0.5 and rep["target"] == 21
    await _stop(hass)


@HASS
async def test_trim_cooldown_from_the_reported_last_step(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    hass.states.async_set("number.hp_leaving_water_offset", "0")
    freezer.tick(7200)                     # the entity itself changed long ago
    _controller(hass, "automation.bp", last={"step": dt_util.utcnow().timestamp() - 600})
    calls = await _setup(hass, tmp_path, TRIM, {"cooldown_hours": 1}, _with_control(_automation_attrs()))
    await _run(hass)
    assert not calls["number.set_value"]   # last step 10 min ago (kept across a restart)
    freezer.tick(3600)
    await _run(hass)
    assert _vals(calls["number.set_value"], "value") == [1]
    await _stop(hass)


@HASS
async def test_trim_blocked_by_another_blueprint_writes_nothing(hass: HomeAssistant, tmp_path: Path,
                                                               freezer: Any) -> None:
    hass.states.async_set("number.hp_leaving_water_offset", "0")
    freezer.tick(7200)
    attrs = _automation_attrs(automation={"blocked": ["automation.bp"]})
    calls = await _setup(hass, tmp_path, TRIM, {"cooldown_hours": 0.5}, attrs)
    await _run(hass)
    assert not calls["number.set_value"] and not calls["daikin_cycle_ml.report_action"]


@HASS
async def test_room_blocked_does_not_stop_but_restarts_what_it_stopped(hass: HomeAssistant, tmp_path: Path,
                                                                       freezer: Any) -> None:
    hass.states.async_set("climate.hp_room", "heat")
    freezer.tick(7200)
    attrs = _with_control(_automation_attrs(controls=ROOM_CTL, automation={
        "room_c": 21.6, "outdoor_c": 10.0, "blocked": ["automation.bp"]}))
    calls = await _setup(hass, tmp_path, ROOM, {}, attrs)
    await _run(hass)
    assert not calls["climate.set_hvac_mode"]            # blocked: no stop
    # it stopped the heating itself before another blueprint took control
    hass.states.async_set("climate.hp_room", "off")
    now = dt_util.utcnow().timestamp()
    _controller(hass, "automation.bp", last={"stop": now - 7200, "start": now - 9000})
    attrs["automation"]["room_c"] = 20.5
    hass.states.async_set(DCM, "idle", attrs)
    freezer.tick(3600)
    await _run(hass)
    assert set(_vals(calls["climate.set_hvac_mode"], "hvac_mode")) == {"heat"}   # the tick may fire it too
    rep = calls["daikin_cycle_ml.report_action"][-1].data
    assert rep["kind"] == "start" and rep["entity"] == "climate.hp_room"


@HASS
async def test_guard_reports_hold(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    hass.states.async_set("select.hc_quiet_quiet_mode", "Always off")
    freezer.tick(7200)
    attrs = _automation_attrs(controls=_ctl(p1p2={"quiet_mode": "select.hc_quiet_quiet_mode"}),
                              automation={"room_c": 22.0, "outdoor_c": 12.0, "turnover_c": 8.0})
    calls = await _setup(hass, tmp_path, "mild_weather_turnover_guard.yaml", {}, attrs)
    await _run(hass)
    assert _vals(calls["select.select_option"], "option") == ["Always on"]
    rep = calls["daikin_cycle_ml.report_action"][0].data
    assert rep["kind"] == "hold" and rep["blueprint"] == "mild_weather_turnover_guard"


@HASS
async def test_guard_blocked_does_not_hold(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    hass.states.async_set("select.hc_quiet_quiet_mode", "Always off")
    freezer.tick(7200)
    attrs = _automation_attrs(controls=_ctl(p1p2={"quiet_mode": "select.hc_quiet_quiet_mode"}),
                              automation={"room_c": 22.0, "outdoor_c": 12.0, "turnover_c": 8.0,
                                          "blocked": ["automation.bp"]})
    calls = await _setup(hass, tmp_path, "mild_weather_turnover_guard.yaml", {}, attrs)
    await _run(hass)
    assert not calls["select.select_option"]


@HASS
async def test_learning_guard_without_helper_resumes_what_it_paused(hass: HomeAssistant, tmp_path: Path) -> None:
    hass.states.async_set("automation.trim", "on")
    hass.states.async_set("automation.room", "on")
    attrs = _with_control(_automation_attrs(automation={"curve_learning": True, "curve_advice": "no_data"}))
    calls = await _setup(hass, tmp_path, "learning_phase_guard.yaml", {
        "automations": ["automation.trim", "automation.room"]}, attrs)
    off = async_mock_service(hass, "automation", "turn_off")
    on = async_mock_service(hass, "automation", "turn_on")
    await _run(hass)
    assert off[0].data["entity_id"] == ["automation.trim", "automation.room"]
    rep = calls["daikin_cycle_ml.report_action"][0].data
    assert rep["kind"] == "pause" and rep["paused"] == ["automation.trim", "automation.room"]
    # Daikin Cycle ML remembers that only the trim was paused by this guard
    _controller(hass, "automation.bp", paused=["automation.trim"])
    attrs["automation"].update(curve_learning=False, curve_advice="keep")
    hass.states.async_set(DCM, "running", attrs)
    await _run(hass)
    assert on[0].data["entity_id"] == ["automation.trim"]
    assert calls["daikin_cycle_ml.report_action"][-1].data["kind"] == "resume"


async def test_sync_reported_last_sync_holds_seven_days(hass: HomeAssistant, tmp_path: Path) -> None:
    for i, v in enumerate((-10, 15, 35, 25)):
        hass.states.async_set(f"number.hc_fs_1_0{i}", str(v))
    hass.states.async_set("number.hc_bridge_write_budget", "80")
    _controller(hass, "script.bp", last={"sync": dt_util.utcnow().timestamp() - 2 * 86400})
    attrs = _with_control(_automation_attrs(controls=_ctl(p1p2={
        **CURVE, "write_budget": "number.hc_bridge_write_budget"})))
    calls = await _setup(hass, tmp_path, SYNC, {"low_amb_lwt": 33}, attrs, domain="script")
    await _script(hass)
    assert "wait 7 days" in calls["daikin_cycle_ml.notify"][0].data["message"]
    assert not calls["number.set_value"]
