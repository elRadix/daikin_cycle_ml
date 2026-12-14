"""#642 PR 2: the Smart hot water blueprint (boost-only) in Home Assistant,
one test per way to boost. Entity states come from real installs: the
ESPAltherma v2 hot-water target and the Onecta water heater (state
pastes), the P1/P2 DHW boost switch name from the bridge dump."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from pytest_homeassistant_custom_component.common import async_mock_service

from homeassistant.core import HomeAssistant
from tests.test_574_blueprints import DCM, HASS, _automation_attrs, _run, _setup, _stop

BP = "smart_hot_water.yaml"
ME = "automation.bp"
CTRL = "sensor.dcm_control"
FIX = Path(__file__).parent / "fixtures" / "states"
ESP = json.loads((FIX / "espaltherma_v2_hot_water_target.json").read_text())
ONECTA = json.loads((FIX / "onecta_water_heater.json").read_text())


def _plan(want: bool = True, reason: str | None = None) -> dict[str, Any]:
    now = time.time()
    return {"want": want, "reason": reason,
            "boost": {"start_ts": now - 60, "end_ts": now + 3540, "start": "13:00", "reheat": "05:00",
                      "reheat_ts": now + 16 * 3600, "minutes": 60, "saving_kwh": 0.6,
                      "text": "Boost the hot water at 13:00 (outdoor 8 °C, COP 3.0)."}}


def _attrs(controls: dict[str, Any], boost: dict[str, Any] | None) -> dict[str, Any]:
    a = _automation_attrs(automation={"dhw_boost": boost})
    a["controls"] = {"backends": [], "onecta": {}, "p1p2": {}, "espaltherma_v2": {}, **controls}
    a["entity_map"]["sensor"]["control"] = CTRL
    return a


async def _ctrl(hass: HomeAssistant, held: list[dict[str, Any]] | None = None, allowed: bool = True,
                advice: list[dict[str, Any]] | None = None) -> None:
    hass.states.async_set(CTRL, "ok", {"held": held or [], "advice": advice or [],
                                       "act_gate": {ME: {"allowed": allowed}}})


def _reports(calls: dict[str, list[Any]]) -> list[dict[str, Any]]:
    return [dict(c.data) for c in calls["daikin_cycle_ml.report_action"]]


@HASS
async def test_espaltherma_target_raised_kept_alive_and_put_back(hass: HomeAssistant, tmp_path: Path) -> None:
    hass.states.async_set(ESP["entity_id"], ESP["state"], ESP["attributes"])
    await _ctrl(hass)
    attrs = _attrs({"espaltherma_v2": {"dhw_target": ESP["entity_id"]}}, _plan())
    calls = await _setup(hass, tmp_path, BP, {"strategy": "extra", "run_mode": "act"}, attrs)
    await _run(hass)
    assert [c.data["value"] for c in calls["number.set_value"]] == [56.0]          # 51 + 5 K
    rep = _reports(calls)[-1]
    assert rep["kind"] == "start" and rep["restore"] == 51.0 and rep["new"] == 56.0
    assert rep["max_hold_h"] == 1.5 and rep["blueprint"] == "smart_hot_water"
    assert calls["daikin_cycle_ml.notify"]
    # held: re-sent every run, because ESPAltherma lets a held target go after N minutes
    await _ctrl(hass, held=[{"entity": ESP["entity_id"], "automation": ME, "normal": 51.0}])
    hass.states.async_set(ESP["entity_id"], "56", ESP["attributes"])
    await _run(hass)
    assert [c.data["value"] for c in calls["number.set_value"]][-1] == 56.0
    assert len(_reports(calls)) == 1
    # the tank is near its setpoint: restore even without an open gate
    await _ctrl(hass, held=[{"entity": ESP["entity_id"], "automation": ME, "normal": 51.0}], allowed=False)
    hass.states.async_set(DCM, "running",
                          _attrs({"espaltherma_v2": {"dhw_target": ESP["entity_id"]}}, _plan(False, "tank_hot")))
    await _run(hass)
    assert [c.data["value"] for c in calls["number.set_value"]][-1] == 51.0
    rel = _reports(calls)[-1]
    assert rel["kind"] == "release" and "tank_hot" in rel["reason"]
    await _stop(hass)


@HASS
async def test_target_capped_at_the_number_maximum(hass: HomeAssistant, tmp_path: Path) -> None:
    hass.states.async_set(ESP["entity_id"], "58", ESP["attributes"])
    await _ctrl(hass)
    calls = await _setup(hass, tmp_path, BP, {"strategy": "extra", "run_mode": "act", "boost_k": 5},
                         _attrs({"espaltherma_v2": {"dhw_target": ESP["entity_id"]}}, _plan()))
    await _run(hass)
    assert [c.data["value"] for c in calls["number.set_value"]] == [60.0]
    await _stop(hass)


@HASS
async def test_onecta_performance_mode(hass: HomeAssistant, tmp_path: Path) -> None:
    heater = ONECTA["entity_id"]
    hass.states.async_set(heater, ONECTA["state"], ONECTA["attributes"])
    await _ctrl(hass)
    calls = await _setup(hass, tmp_path, BP, {"strategy": "extra", "run_mode": "act"}, _attrs({"onecta": {"dhw": heater}}, _plan()))
    mode = async_mock_service(hass, "water_heater", "set_operation_mode")
    await _run(hass)
    assert [c.data["operation_mode"] for c in mode] == ["performance"]
    assert _reports(calls)[-1]["restore"] == "heat_pump"
    await _ctrl(hass, held=[{"entity": heater, "automation": ME, "normal": "heat_pump"}])
    hass.states.async_set(DCM, "running",
                          _attrs({"onecta": {"dhw": heater}}, _plan(False, "done")))
    await _run(hass)
    assert [c.data["operation_mode"] for c in mode][-1] == "heat_pump"
    await _stop(hass)


@HASS
async def test_p1p2_boost_switch_budget_and_peak(hass: HomeAssistant, tmp_path: Path) -> None:
    sw, budget = "switch.bridge0_dhw_dhw_boost", "number.bridge0_bridge_write_budget"
    hass.states.async_set(sw, "off")
    hass.states.async_set(budget, "5")
    hass.states.async_set("sensor.p1_demand", "4500", {"unit_of_measurement": "W"})
    await _ctrl(hass)
    attrs = _attrs({"p1p2": {"dhw_boost": sw, "write_budget": budget}}, _plan())
    calls = await _setup(hass, tmp_path, BP, {"strategy": "extra", "run_mode": "act", "peak_sensor": "sensor.p1_demand",
                                              "peak_limit_kw": 4.0}, attrs)
    await _run(hass)
    assert not calls["switch.turn_on"]                         # budget 5 < 10
    hass.states.async_set(budget, "50")
    await _run(hass)
    assert not calls["switch.turn_on"]                         # 4.5 kW >= 4 kW
    hass.states.async_set("sensor.p1_demand", "1.2", {"unit_of_measurement": "kW"})
    await _run(hass)
    assert [c.data["entity_id"] for c in calls["switch.turn_on"]] == [[sw]]
    # running and the demand goes over the limit: off
    await _ctrl(hass, held=[{"entity": sw, "automation": ME, "normal": "off"}])
    hass.states.async_set(sw, "on")
    hass.states.async_set("sensor.p1_demand", "5", {"unit_of_measurement": "kW"})
    await _run(hass)
    assert calls["switch.turn_off"] and "demand limit" in _reports(calls)[-1]["reason"]
    await _stop(hass)


@HASS
async def test_advise_until_the_gate_opens(hass: HomeAssistant, tmp_path: Path) -> None:
    hass.states.async_set(ESP["entity_id"], ESP["state"], ESP["attributes"])
    await _ctrl(hass, allowed=False)
    calls = await _setup(hass, tmp_path, BP, {"strategy": "extra", "run_mode": "act"},
                         _attrs({"espaltherma_v2": {"dhw_target": ESP["entity_id"]}}, _plan()))
    await _run(hass)
    assert not calls["number.set_value"]
    rep = _reports(calls)[-1]
    assert rep["kind"] == "advice" and rep["action"] == "Boost the hot water at 13:00 before the 05:00 reheat"
    assert rep["slot_ts"] and rep["check_ts"] and rep["expected_kwh"] == 0.6 and rep["best_time"] == "13:00"
    assert 16 < rep["expires_h"] < 18
    # the same advice is not sent twice
    await _ctrl(hass, allowed=False, advice=[{"automation": ME, "action": rep["action"], "status": "open"}])
    await _run(hass)
    assert len(_reports(calls)) == 1
    await _stop(hass)


@HASS
async def test_ask_boosts_after_apply(hass: HomeAssistant, tmp_path: Path) -> None:
    hass.states.async_set(ESP["entity_id"], ESP["state"], ESP["attributes"])
    action = "Boost the hot water at 13:00 before the 05:00 reheat"
    await _ctrl(hass, advice=[{"automation": ME, "action": action, "status": "approved"}])
    calls = await _setup(hass, tmp_path, BP, {"strategy": "extra", "run_mode": "ask"},
                         _attrs({"espaltherma_v2": {"dhw_target": ESP["entity_id"]}}, _plan()))
    await _run(hass)
    assert [c.data["value"] for c in calls["number.set_value"]] == [56.0]
    await _stop(hass)


@HASS
async def test_no_plan_reports_why_and_notify_only(hass: HomeAssistant, tmp_path: Path) -> None:
    await _ctrl(hass)
    calls = await _setup(hass, tmp_path, BP, {"strategy": "extra", }, _attrs({}, {"want": False, "reason": "few_runs", "boost": None}))
    await _run(hass)
    assert not calls["daikin_cycle_ml.report_action"]        # no advice and none open: nothing to say
    await _stop(hass)


@HASS
async def test_notify_only_sends_a_message_at_the_slot(hass: HomeAssistant, tmp_path: Path) -> None:
    await _ctrl(hass)
    calls = await _setup(hass, tmp_path, BP, {"strategy": "extra", "run_mode": "act", "method": "notify"}, _attrs({}, _plan()))
    await _run(hass)
    assert not calls["number.set_value"] and not calls["switch.turn_on"]
    assert "boost" in calls["daikin_cycle_ml.notify"][-1].data["message"]
    await _stop(hass)


@HASS
async def test_act_requires_affirmative_readiness(hass: HomeAssistant, tmp_path: Path) -> None:
    hass.states.async_set(ESP["entity_id"], ESP["state"], ESP["attributes"])
    calls = await _setup(hass, tmp_path, BP, {"run_mode": "act", "strategy": "extra"}, _attrs({"espaltherma_v2": {"dhw_target": ESP["entity_id"]}}, _plan()))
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
    assert [c.data["value"] for c in calls["number.set_value"]] == [56.0]
    await _stop(hass)
