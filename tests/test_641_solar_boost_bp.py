"""#641 PR 4: the Solar boost blueprint in Home Assistant, one test per way
to boost and per guard. Control entities are the ones the detection finds
(Onecta leaving water offset and room thermostat, the P1/P2 DHW boost
switch from the bridge dump)."""
from __future__ import annotations

import datetime as dt
import time
from pathlib import Path
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from homeassistant.core import HomeAssistant
from tests.test_574_blueprints import DCM, HASS, _automation_attrs, _run, _setup, _stop

BP = "solar_boost.yaml"
ME = "automation.bp"
CTRL = "sensor.dcm_control"
OFFSET = "number.hp_leaving_water_offset"
ROOM = "climate.hp_room_temperature"


@pytest.fixture(autouse=True)
def _freeze_between_periodic_triggers(freezer: Any) -> None:
    """Manual _run calls must not race the blueprint's real two-minute tick.

    The test services capture commands without updating the device or hold
    state. Only the grid timer test explicitly advances time.
    """
    freezer.move_to("2026-01-15T12:01:15+00:00")


def _solar(want: bool = True, reason: str | None = None, extra_k: float = 0.6, soc: float | None = None) -> dict[str, Any]:
    now = time.time()
    return {"want": want, "reason": reason, "soc": soc,
            "boost": {"start": now - 60, "end": now + 3 * 3600, "extra_k": extra_k, "boost_kwh": 1.5,
                      "heat_kwh": 6.0, "window_spare_kwh": 4.2, "minutes": 180, "size_factor": 1.0,
                      "text": "Solar boost: +0.6 K, 4.2 kWh spare solar until 15:30."}}


def _attrs(controls: dict[str, Any], solar: dict[str, Any] | None, room_c: float = 20.0) -> dict[str, Any]:
    a = _automation_attrs(automation={"solar_boost": solar, "room_c": room_c})
    a["controls"] = {"backends": [], "onecta": {}, "p1p2": {}, "espaltherma_v2": {}, **controls}
    a["entity_map"]["sensor"]["control"] = CTRL
    return a


async def _ctrl(hass: HomeAssistant, held: list[dict[str, Any]] | None = None, allowed: bool = True,
                advice: list[dict[str, Any]] | None = None, last: dict[str, float] | None = None) -> None:
    hass.states.async_set(CTRL, "ok", {"held": held or [], "advice": advice or [],
                                       "act_gate": {ME: {"allowed": allowed}},
                                       "controllers": {ME: {"last": last or {}}}})


def _reports(calls: dict[str, list[Any]]) -> list[dict[str, Any]]:
    return [dict(c.data) for c in calls["daikin_cycle_ml.report_action"]]


@HASS
async def test_offset_up_held_and_released_after_the_minimum_time(hass: HomeAssistant, tmp_path: Path) -> None:
    hass.states.async_set(OFFSET, "0", {"min": -10, "max": 10})
    await _ctrl(hass)
    attrs = _attrs({"onecta": {"lwt_offset": OFFSET}}, _solar())
    calls = await _setup(hass, tmp_path, BP, {"run_mode": "act"}, attrs)
    await _run(hass)
    assert [c.data["value"] for c in calls["number.set_value"]] == [2.0]
    rep = _reports(calls)[-1]
    assert rep["kind"] == "hold" and rep["restore"] == 0.0 and rep["new"] == 2.0 and rep["blueprint"] == "solar_boost"
    assert rep["max_hold_h"] == 3.5 and "4.2 kWh" in rep["reason"] and calls["daikin_cycle_ml.notify"]
    # the window is over 10 min after the start: the minimum boost time keeps it
    held = [{"entity": OFFSET, "automation": ME, "normal": 0.0}]
    await _ctrl(hass, held=held, last={"hold": time.time() - 600})
    hass.states.async_set(OFFSET, "2", {"min": -10, "max": 10})
    hass.states.async_set(DCM, "running", _attrs({"onecta": {"lwt_offset": OFFSET}}, _solar(False, "done")))
    await _run(hass)
    assert len(calls["number.set_value"]) == 1
    # 40 min after the start: put back
    await _ctrl(hass, held=held, last={"hold": time.time() - 2400}, allowed=False)
    await _run(hass)
    assert calls["number.set_value"][-1].data["value"] == 0.0
    rel = _reports(calls)[-1]
    assert rel["kind"] == "release" and "done" in rel["reason"]
    await _stop(hass)


@HASS
async def test_room_setpoint_up_by_the_plan_and_comfort_ceiling(hass: HomeAssistant, tmp_path: Path) -> None:
    hass.states.async_set(ROOM, "heat", {"temperature": 20.0, "current_temperature": 20.4})
    await _ctrl(hass)
    calls = await _setup(hass, tmp_path, BP, {"run_mode": "act", "method": "room"},
                         _attrs({"onecta": {"room_climate": ROOM}}, _solar(extra_k=0.4)))
    await _run(hass)
    assert [c.data["temperature"] for c in calls["climate.set_temperature"]] == [20.5]   # 0.4 K -> 0.5 °C step
    # at the comfort ceiling: back at once, even inside the minimum time
    await _ctrl(hass, held=[{"entity": ROOM, "automation": ME, "normal": 20.0}], last={"hold": time.time() - 60})
    hass.states.async_set(DCM, "running", _attrs({"onecta": {"room_climate": ROOM}}, _solar(), room_c=22.6))
    await _run(hass)
    assert calls["climate.set_temperature"][-1].data["temperature"] == 20.0
    assert "comfort ceiling" in _reports(calls)[-1]["reason"]
    await _stop(hass)


@HASS
async def test_auto_picks_the_hot_water_boost_and_the_guards(hass: HomeAssistant, tmp_path: Path) -> None:
    sw = "switch.bridge0_dhw_dhw_boost"
    hass.states.async_set(sw, "off")
    hass.states.async_set("sensor.p1_demand", "2.0", {"unit_of_measurement": "kW"})
    hass.states.async_set("sensor.p1_month_peak", "2500", {"unit_of_measurement": "W"})
    await _ctrl(hass, last={"release": time.time() - 1200})
    ctl = {"p1p2": {"dhw_boost": sw}, "onecta": {"lwt_offset": OFFSET}}
    calls = await _setup(hass, tmp_path, BP, {"run_mode": "act", "peak_sensor": "sensor.p1_demand",
                                              "month_peak_sensor": "sensor.p1_month_peak", "battery_first_soc": 80},
                         _attrs(ctl, _solar(soc=50.0)))
    await _run(hass)
    assert not calls["switch.turn_on"]                         # paused 20 min < 60 min
    await _ctrl(hass)
    await _run(hass)
    assert not calls["switch.turn_on"]                         # the battery is at 50 % < 80 %
    hass.states.async_set(DCM, "running", _attrs(ctl, _solar(soc=85.0)))
    hass.states.async_set("sensor.p1_demand", "2.6", {"unit_of_measurement": "kW"})
    await _run(hass)
    assert not calls["switch.turn_on"]                         # above the month's peak
    hass.states.async_set("sensor.p1_demand", "1.1", {"unit_of_measurement": "kW"})
    await _run(hass)
    assert [c.data["entity_id"] for c in calls["switch.turn_on"]] == [[sw]]
    # a defrost stops it at once
    await _ctrl(hass, held=[{"entity": sw, "automation": ME, "normal": "off"}], last={"hold": time.time() - 60})
    hass.states.async_set(DCM, "running", _attrs(ctl, _solar(False, "defrost")))
    await _run(hass)
    assert calls["switch.turn_off"] and "defrost" in _reports(calls)[-1]["reason"]
    await _stop(hass)


@HASS
async def test_grid_import_for_the_window_stops_the_boost(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    hass.states.async_set(OFFSET, "2", {"min": -10, "max": 10})
    hass.states.async_set("sensor.grid", "-1500", {"unit_of_measurement": "W"})
    await _ctrl(hass, held=[{"entity": OFFSET, "automation": ME, "normal": 0.0}], last={"hold": time.time() - 60})
    calls = await _setup(hass, tmp_path, BP, {"run_mode": "act", "grid_power_sensor": "sensor.grid",
                                              "stop_after_min": 5}, _attrs({"onecta": {"lwt_offset": OFFSET}}, _solar()))
    hass.states.async_set("sensor.grid", "900", {"unit_of_measurement": "W"})     # 0.9 kW > 0.5
    await hass.async_block_till_done()
    freezer.tick(dt.timedelta(minutes=6))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert calls["number.set_value"] and calls["number.set_value"][-1].data["value"] == 0.0
    assert "the grid delivers" in _reports(calls)[-1]["reason"]
    await _stop(hass)


@HASS
async def test_advise_until_the_gate_opens(hass: HomeAssistant, tmp_path: Path) -> None:
    hass.states.async_set(OFFSET, "0", {"min": -10, "max": 10})
    await _ctrl(hass, allowed=False)
    calls = await _setup(hass, tmp_path, BP, {"run_mode": "act"}, _attrs({"onecta": {"lwt_offset": OFFSET}}, _solar()))
    await _run(hass)
    assert not calls["number.set_value"]
    rep = _reports(calls)[-1]
    assert rep["kind"] == "advice" and rep["action"].startswith("Solar boost ") and rep["expected_kwh"] == 1.5
    assert rep["slot_ts"] < rep["check_ts"] and rep["comfort_k"] == 0.6 and 2.5 < rep["expires_h"] < 3.5
    await _ctrl(hass, allowed=False, advice=[{"automation": ME, "action": rep["action"], "status": "open"}])
    await _run(hass)
    assert len(_reports(calls)) == 1                           # once per window
    await _stop(hass)


@HASS
async def test_ask_boosts_after_apply(hass: HomeAssistant, tmp_path: Path) -> None:
    hass.states.async_set(OFFSET, "0", {"min": -10, "max": 10})
    attrs = _attrs({"onecta": {"lwt_offset": OFFSET}}, _solar())
    await _ctrl(hass)
    calls = await _setup(hass, tmp_path, BP, {"run_mode": "ask"}, attrs)
    await _run(hass)
    rep = _reports(calls)[-1]
    assert rep["kind"] == "advice" and rep["ask"] is True and not calls["number.set_value"]
    await _ctrl(hass, advice=[{"automation": ME, "action": rep["action"], "status": "approved"}])
    await _run(hass)
    assert [c.data["value"] for c in calls["number.set_value"]] == [2.0]
    await _stop(hass)


@HASS
async def test_no_plan_says_nothing(hass: HomeAssistant, tmp_path: Path) -> None:
    await _ctrl(hass)
    calls = await _setup(hass, tmp_path, BP, {}, _attrs({}, {"want": False, "reason": "no_spare", "boost": None}))
    await _run(hass)
    assert not calls["daikin_cycle_ml.report_action"]
    await _stop(hass)


@HASS
async def test_notify_only_when_nothing_can_boost(hass: HomeAssistant, tmp_path: Path) -> None:
    await _ctrl(hass)
    calls = await _setup(hass, tmp_path, BP, {"run_mode": "act"}, _attrs({}, _solar()))   # nothing found: notify
    await _run(hass)
    assert not calls["number.set_value"] and "spare solar" in calls["daikin_cycle_ml.notify"][-1].data["title"]
    await _stop(hass)


@HASS
async def test_act_requires_affirmative_readiness(hass: HomeAssistant, tmp_path: Path) -> None:
    hass.states.async_set(OFFSET, "0", {"min": -10, "max": 10})
    calls = await _setup(hass, tmp_path, BP, {"run_mode": "act"}, _attrs({"onecta": {"lwt_offset": OFFSET}}, _solar()))
    # The plan is valid even while the control sensor is missing or not ready.
    hass.states.async_remove(CTRL)
    await _run(hass)
    assert not calls["number.set_value"]
    assert _reports(calls)[-1]["kind"] == "advice"
    for state, attrs in (
        ("ok", {}),
        ("ok", {"act_gate": []}),
        ("ok", {"act_gate": {"automation.other": {"allowed": True}}}),
        ("ok", {"act_gate": {ME: True}}),
        ("ok", {"act_gate": {ME: {"allowed": "false"}}}),
        ("ok", {"act_gate": {ME: {"allowed": False}}}),
        ("unavailable", {"act_gate": {ME: {"allowed": True}}}),
    ):
        hass.states.async_set(CTRL, state, attrs)
        await _run(hass)
        assert not calls["number.set_value"]
    await _ctrl(hass, allowed=True)
    await _run(hass)
    assert [c.data["value"] for c in calls["number.set_value"]] == [2.0]
    await _stop(hass)
