"""#643 PR 4: the Cheap hours pre-heat blueprint in Home Assistant, one
test per way to shift and per guard. The live flag comes from
``engine.price_shift.decide`` on a house plan; control entities are the
ones the detection finds (Onecta leaving water offset and room thermostat)."""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest

from custom_components.daikin_cycle_ml.engine import price_shift as ps
from homeassistant.core import HomeAssistant
from tests.test_574_blueprints import DCM, HASS, _automation_attrs, _run, _setup, _stop

BP = "cheap_hours_preheat.yaml"
ME = "automation.bp"
CTRL = "sensor.dcm_control"
OFFSET = "number.hp_leaving_water_offset"
ROOM = "climate.hp_room_temperature"


@pytest.fixture(autouse=True)
def _freeze_between_periodic_triggers(freezer: Any) -> None:
    """These tests trigger explicitly; a scheduled run would repeat mock writes."""
    freezer.move_to("2026-12-14T12:01:30+00:00")


def _shift(kind: str = "preheat", *, now_in: bool = True, solar: bool = False, defrost: bool = False,
           price_kind: str = "dynamic") -> dict[str, Any]:
    now = time.time()
    start = now - 60 if now_in else now + 3600
    plan = {"house": {"ok": True}, "saving_cost": 0.42, "price_kind": price_kind,
            "actions": [{"kind": kind, "start": start, "end": start + 3 * 3600}]}
    return ps.decide(plan, now=now, defrost=defrost, solar_want=solar)


def _attrs(controls: dict[str, Any], shift: dict[str, Any] | None, room_c: float = 20.5) -> dict[str, Any]:
    a = _automation_attrs(automation={"price_shift": shift, "room_c": room_c})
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
async def test_preheat_offset_up_then_back_after_the_window(hass: HomeAssistant, tmp_path: Path) -> None:
    hass.states.async_set(OFFSET, "0", {"min": -10, "max": 10})
    await _ctrl(hass)
    ctl = {"onecta": {"lwt_offset": OFFSET}}
    calls = await _setup(hass, tmp_path, BP, {"run_mode": "act", "notify_changes": True}, _attrs(ctl, _shift()))
    await _run(hass)
    assert [c.data["value"] for c in calls["number.set_value"]] == [2.0]
    rep = _reports(calls)[-1]
    assert rep["kind"] == "hold" and rep["blueprint"] == "cheap_hours_preheat" and rep["restore"] == 0.0
    assert 3.4 < rep["max_hold_h"] <= 3.5 and "Pre-heat" in rep["reason"] and calls["daikin_cycle_ml.notify"]
    held = [{"entity": OFFSET, "automation": ME, "normal": 0.0, "value": 2.0}]
    hass.states.async_set(OFFSET, "2", {"min": -10, "max": 10})
    done = {"want": None, "reason": "done", "window": None}
    await _ctrl(hass, held=held, last={"hold": time.time() - 600})
    hass.states.async_set(DCM, "running", _attrs(ctl, done))
    await _run(hass)
    assert len(calls["number.set_value"]) == 1                   # the minimum shift time keeps it
    await _ctrl(hass, held=held, last={"hold": time.time() - 2400}, allowed=False)
    await _run(hass)
    assert calls["number.set_value"][-1].data["value"] == 0.0
    assert _reports(calls)[-1]["kind"] == "release" and "preheat ended: done" in _reports(calls)[-1]["reason"]
    await _stop(hass)


@HASS
async def test_coast_room_down_and_the_comfort_floor(hass: HomeAssistant, tmp_path: Path) -> None:
    hass.states.async_set(ROOM, "heat", {"temperature": 20.5})
    await _ctrl(hass)
    ctl = {"onecta": {"room_climate": ROOM}}
    calls = await _setup(hass, tmp_path, BP, {"run_mode": "act"}, _attrs(ctl, _shift("coast")))
    await _run(hass)
    assert [c.data["temperature"] for c in calls["climate.set_temperature"]] == [20.0]
    # at the comfort floor: back at once, inside the minimum time
    await _ctrl(hass, held=[{"entity": ROOM, "automation": ME, "normal": 20.5, "value": 20.0}], last={"hold": time.time() - 60})
    hass.states.async_set(DCM, "running", _attrs(ctl, _shift("coast"), room_c=19.4))
    await _run(hass)
    assert calls["climate.set_temperature"][-1].data["temperature"] == 20.5
    assert "comfort floor" in _reports(calls)[-1]["reason"]
    await _stop(hass)


@HASS
async def test_guards_ceiling_demand_pause_and_solar(hass: HomeAssistant, tmp_path: Path) -> None:
    hass.states.async_set(OFFSET, "0", {"min": -10, "max": 10})
    hass.states.async_set("sensor.p1_demand", "3000", {"unit_of_measurement": "W"})
    await _ctrl(hass, last={"release": time.time() - 600})
    ctl = {"onecta": {"lwt_offset": OFFSET}}
    calls = await _setup(hass, tmp_path, BP, {"run_mode": "act", "peak_sensor": "sensor.p1_demand", "peak_limit_kw": 2.5},
                         _attrs(ctl, _shift(), room_c=22.6))
    await _run(hass)
    assert not calls["number.set_value"]                         # paused 10 min < 30 min
    await _ctrl(hass)
    await _run(hass)
    assert not calls["number.set_value"]                         # at the comfort ceiling
    hass.states.async_set(DCM, "running", _attrs(ctl, _shift()))
    await _run(hass)
    assert not calls["number.set_value"]                         # above the demand limit
    hass.states.async_set("sensor.p1_demand", "1.0", {"unit_of_measurement": "kW"})
    await _run(hass)
    assert [c.data["value"] for c in calls["number.set_value"]] == [2.0]
    # the solar boost opens: solar wins, back at once
    held = [{"entity": OFFSET, "automation": ME, "normal": 0.0, "value": 2.0}]
    await _ctrl(hass, held=held, last={"hold": time.time() - 60})
    hass.states.async_set(DCM, "running", _attrs(ctl, _shift(solar=True)))
    await _run(hass)
    assert calls["number.set_value"][-1].data["value"] == 0.0 and "solar boost" in _reports(calls)[-1]["reason"]
    # a running pre-heat stops at the demand limit too
    hass.states.async_set("sensor.p1_demand", "3.0", {"unit_of_measurement": "kW"})
    await _ctrl(hass, held=held, last={"hold": time.time() - 60})
    hass.states.async_set(DCM, "running", _attrs(ctl, _shift()))
    await _run(hass)
    assert "demand limit" in _reports(calls)[-1]["reason"]
    await _stop(hass)


@HASS
async def test_advise_until_the_gate_opens_then_ask(hass: HomeAssistant, tmp_path: Path) -> None:
    hass.states.async_set(OFFSET, "0", {"min": -10, "max": 10})
    await _ctrl(hass, allowed=False)
    ctl = {"onecta": {"lwt_offset": OFFSET}}
    calls = await _setup(hass, tmp_path, BP, {"run_mode": "ask"}, _attrs(ctl, _shift("coast", now_in=False)))
    await _run(hass)
    assert not calls["number.set_value"]
    rep = _reports(calls)[-1]
    assert rep["kind"] == "advice" and rep["action"].startswith("Coast ") and rep["expected_cost"] == 0.42
    assert rep["comfort_k"] == -0.5 and rep["slot_ts"] < rep["check_ts"] and "never below 19.5" in rep["comfort"]
    await _ctrl(hass, allowed=False, advice=[{"automation": ME, "action": rep["action"], "status": "open"}])
    # the 2-minute time trigger can run it once more on the real clock: count from here
    sent = len(_reports(calls))
    await _run(hass)
    assert len(_reports(calls)) == sent                          # once per window
    # the gate opens, the user taps Apply on a pre-heat that is due
    hass.states.async_set(DCM, "running", _attrs(ctl, _shift()))
    await _ctrl(hass)
    await _run(hass)
    pre = _reports(calls)[-1]
    assert pre["action"].startswith("Pre-heat ") and pre["comfort_k"] == 1.0 and pre["ask"] is True
    await _ctrl(hass, advice=[{"automation": ME, "action": pre["action"], "status": "approved"}])
    await _run(hass)
    assert [c.data["value"] for c in calls["number.set_value"]] == [2.0]
    await _stop(hass)


@HASS
async def test_notify_only_and_no_plan(hass: HomeAssistant, tmp_path: Path) -> None:
    await _ctrl(hass)
    calls = await _setup(hass, tmp_path, BP, {"run_mode": "act", "notify_changes": True}, _attrs({}, _shift()))
    await _run(hass)
    assert not calls["number.set_value"] and "cheap hours" in calls["daikin_cycle_ml.notify"][-1].data["title"]
    await _stop(hass)
    calls = await _setup(hass, tmp_path, BP, {}, _attrs({}, {"want": None, "reason": "no_plan", "window": None}))
    await _run(hass)
    assert not calls["daikin_cycle_ml.report_action"]
    await _stop(hass)


@HASS
async def test_act_requires_affirmative_readiness(hass: HomeAssistant, tmp_path: Path) -> None:
    hass.states.async_set(OFFSET, "0", {"min": -10, "max": 10})
    calls = await _setup(hass, tmp_path, BP, {"run_mode": "act"}, _attrs({"onecta": {"lwt_offset": OFFSET}}, _shift()))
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


@HASS
async def test_fixed_tariff_remains_advise_even_with_prior_gate(hass: HomeAssistant, tmp_path: Path) -> None:
    hass.states.async_set(OFFSET, "0", {"min": -10, "max": 10})
    await _ctrl(hass, allowed=True)
    ctl = {"onecta": {"lwt_offset": OFFSET}}
    calls = await _setup(hass, tmp_path, BP, {"run_mode": "ask"}, _attrs(ctl, _shift(price_kind="fixed")))
    await _run(hass)
    assert not calls["number.set_value"]
    reports = _reports(calls)
    assert reports[-1]["kind"] == "advice" and reports[-1]["expected_cost"] == 0.42
    assert reports[-1]["ask"] is False
    await _ctrl(hass, allowed=True, advice=[{"automation": ME, "action": reports[-1]["action"], "status": "approved"}])
    await _run(hass)
    assert not calls["number.set_value"]
    await _stop(hass)
