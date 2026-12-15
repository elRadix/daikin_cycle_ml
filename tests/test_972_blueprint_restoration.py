"""Regression tests for owned blueprint restoration in mocked Home Assistant."""
import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml.engine import control_hold
from tests import test_643_preheat_bp as preheat
from tests.test_574_blueprints import HASS, _automation_attrs, _ctl, _run, _setup, _stop


@HASS
async def test_preheat_ceiling_with_real_hold_snapshot(hass, tmp_path, freezer):
    freezer.move_to("2026-12-10 09:01:15+00:00")
    offset = preheat.OFFSET
    hass.states.async_set(offset, "2", {"min": -10, "max": 10})
    state = {"held": {offset: {"automation": preheat.ME, "blueprint": "cheap_hours_preheat",
                               "kind":"hold", "value":2.0, "normal":0.0, "since": freezer().timestamp()-60}}}
    held = control_hold.view(state, freezer().timestamp())["held"]
    await preheat._ctrl(hass, held=held, last={"hold": freezer().timestamp()-60})
    calls = await _setup(hass,tmp_path,preheat.BP,{"run_mode":"act"},
                         preheat._attrs({"onecta":{"lwt_offset":offset}},preheat._shift(),room_c=24))
    await _run(hass)
    assert [c.data["value"] for c in calls["number.set_value"]] == [0]
    await _stop(hass)


@HASS
async def test_learning_guard_ask_skips_its_own_resume(hass, tmp_path, freezer):
    freezer.move_to("2026-12-10 09:01:15+00:00")
    guarded="automation.example_trim"
    hass.states.async_set(guarded,"off")
    attrs = _automation_attrs(automation={"curve_learning": False, "curve_advice":"keep"})
    sensor = attrs["entity_map"]["sensor"]["control"] = "sensor.dcm_control"
    await _setup(hass,tmp_path,"learning_phase_guard.yaml",{"automations":[guarded],"run_mode":"ask"},attrs)
    hass.states.async_set(sensor,"ok",{"controllers":{"automation.bp":{"paused":[guarded]}}})
    on=async_mock_service(hass,"automation","turn_on")
    await _run(hass)
    assert [c.data["entity_id"] for c in on] == [[guarded]]
    await _stop(hass)

@pytest.mark.parametrize(("remaining", "ready", "restores"), [(5, True, True), (40, False, True), (0, True, False)])
@HASS
async def test_mild_guard_restore_blocked_by_start_budget_or_readiness(hass,tmp_path,freezer,remaining,ready,restores):
    from tests.test_574_blueprints import GUARD
    freezer.move_to("2026-12-10 09:01:15+00:00")
    sw,budget = "switch.example_hp","number.example_budget"
    hass.states.async_set(sw,"off")
    hass.states.async_set(budget,str(remaining))
    stamp=hass.states.get(sw).last_changed.timestamp()
    attrs=_automation_attrs(controls=_ctl(p1p2={"heat_pump_switch":sw,"write_budget":budget}),automation={"room_c":19.0,"outdoor_c":4.0})
    sensor=attrs["entity_map"]["sensor"]["control"]="sensor.dcm_control"
    ctl={"controllers":{"automation.bp":{"hold":{"entity":sw,"changed_ts":stamp}}}}
    hass.states.async_set(sensor,"ok",{**ctl,"act_gate":{"automation.bp":{"allowed":ready}}})
    calls=await _setup(hass,tmp_path,GUARD,{"method":"switch","run_mode":"act","min_write_budget":10},attrs)
    await _run(hass)
    assert [c.data["entity_id"] for c in calls["switch.turn_on"]] == ([[sw]] if restores else [])
    await _stop(hass)
