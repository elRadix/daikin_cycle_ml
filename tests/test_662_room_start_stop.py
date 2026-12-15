"""#662: room temperature start / stop 1.2.1, replayed on the reported pattern.

- below the turnover point it starts only 0.5 K under it and after the
  minimum off time (no stop / start at the boundary);
- report_action logs the state before the change (it logged the new one);
- heating that a person turned off stays off, and the Control log says so
  once per stop (kind user_off).
"""
from __future__ import annotations

from typing import Any

import pytest

from homeassistant.core import Context, HomeAssistant, ServiceCall

from tests.test_574_blueprints import DCM, HASS, ROOM, ROOM_CTL, _automation_attrs, _run, _setup, _stop, _vals

CONTROL = "sensor.dcm_control"


def _attrs(**auto: Any) -> dict[str, Any]:
    attrs = _automation_attrs(controls=ROOM_CTL, automation=auto)
    attrs["entity_map"]["sensor"]["control"] = CONTROL
    return attrs


def _controllers(hass: HomeAssistant, last: dict[str, float]) -> None:
    hass.states.async_set(CONTROL, "blueprint", {"controllers": {"automation.bp": {"last": last}}})


@HASS
async def test_662_no_start_at_the_turnover_boundary(hass: HomeAssistant, tmp_path: Any, freezer: Any) -> None:
    """Reported: stopped at 7.2 °C outdoor (turnover 7.1), started again 5 min
    later at 7.0 °C. Now: no start until 0.5 K under the turnover point and
    the minimum off time (45 min) has passed."""
    hass.states.async_set("climate.hp_room", "off")           # stopped by the automation
    _controllers(hass, {})
    attrs = _attrs(room_c=21.0, outdoor_c=7.0, turnover_c=7.1)
    calls = await _setup(hass, tmp_path, ROOM, {}, attrs)
    freezer.tick(300)
    await _run(hass)
    assert not calls["climate.set_hvac_mode"]                 # 0.1 K under: no start
    attrs["automation"]["outdoor_c"] = 6.5
    hass.states.async_set(DCM, "idle", attrs)
    await _run(hass)
    assert not calls["climate.set_hvac_mode"]                 # 0.6 K under, but off for only 5 min
    freezer.tick(45 * 60)
    await _run(hass)
    assert set(_vals(calls["climate.set_hvac_mode"], "hvac_mode")) == {"heat"}   # (the time trigger may run too)
    await _stop(hass)


@HASS
async def test_662_report_logs_the_state_before_the_change(hass: HomeAssistant, tmp_path: Any, freezer: Any) -> None:
    hass.states.async_set("climate.hp_room", "heat")
    _controllers(hass, {})
    attrs = _attrs(room_c=21.6, outdoor_c=10.0, turnover_c=8.0)
    calls = await _setup(hass, tmp_path, ROOM, {}, attrs)

    async def _set_mode(call: ServiceCall) -> None:           # the thermostat follows at once
        hass.states.async_set("climate.hp_room", call.data["hvac_mode"])
    hass.services.async_register("climate", "set_hvac_mode", _set_mode)
    freezer.tick(2 * 3600)
    await _run(hass)
    assert hass.states.get("climate.hp_room").state == "off"
    rep = calls["daikin_cycle_ml.report_action"][0].data
    assert rep["kind"] == "stop" and rep["old"] == "heat" and rep["new"] == "off"
    await _stop(hass)


@HASS
async def test_662_off_by_a_person_is_logged_once(hass: HomeAssistant, tmp_path: Any, freezer: Any) -> None:
    hass.states.async_set("climate.hp_room", "off", context=Context(user_id="person"))
    _controllers(hass, {})
    attrs = _attrs(room_c=19.0, outdoor_c=5.0, turnover_c=8.0)
    calls = await _setup(hass, tmp_path, ROOM, {}, attrs)
    freezer.tick(2 * 3600)
    await _run(hass)
    assert not calls["climate.set_hvac_mode"]                 # stays off
    reps = calls["daikin_cycle_ml.report_action"]
    assert reps and {r.data["kind"] for r in reps} == {"user_off"} and "turned off by a person" in reps[0].data["reason"]
    n = len(reps)
    _controllers(hass, {"user_off": 4e9})                      # recorded by the integration
    freezer.tick(300)
    await _run(hass)
    assert len(calls["daikin_cycle_ml.report_action"]) == n    # said once per stop
    assert not calls["climate.set_hvac_mode"]
    await _stop(hass)


@HASS
@pytest.mark.parametrize(
    ("target", "inputs", "service", "value"),
    [
        ("climate.hp_room", {}, "climate.set_hvac_mode", "heat"),
        ("switch.hp", {"control_mode": "switch", "switch_entity": "switch.hp"}, "switch.turn_on", "on"),
    ],
)
async def test_room_start_reports_the_mode_it_commanded(
    hass: HomeAssistant, tmp_path: Any, freezer: Any,
    target: str, inputs: dict[str, Any], service: str, value: str,
) -> None:
    hass.states.async_set(target, "off")
    _controllers(hass, {})
    calls = await _setup(hass, tmp_path, ROOM, inputs, _attrs(room_c=19.0, outdoor_c=5.0))
    freezer.tick(7200)
    await _run(hass)
    assert calls[service] and calls[service][-1].data["entity_id"] == [target]
    reports = [call.data for call in calls["daikin_cycle_ml.report_action"] if call.data["kind"] == "start"]
    assert reports and all((r["old"], r["new"], r["version"]) == ("off", value, "1.5.3") for r in reports)
    if service == "climate.set_hvac_mode":
        assert calls[service][-1].data["hvac_mode"] == value
    await _stop(hass)
