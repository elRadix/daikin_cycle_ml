"""#645 PR3: every official blueprint has an Advise mode.

In Advise mode a blueprint changes nothing: it reports what it would do
(report_action kind advice, with the best time and the effect to expect)
once per change, and a "no advice" when the reason for it has gone.
The blueprints run as real automations (see test_574_blueprints)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from custom_components.daikin_cycle_ml.control import SCHEMA_REPORT
from custom_components.daikin_cycle_ml.engine import advice as advice_engine
from homeassistant.core import HomeAssistant
from tests.test_574_blueprints import (
    CURVE,
    DCM,
    GUARD,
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
)

CONTROL = "sensor.dcm_control"
# These tests drive Trim manually; do not register its /10 timer on a matching second.
TRIM_MANUAL_START = "2026-12-10 09:01:15"


def _attrs(**over: Any) -> dict[str, Any]:
    attrs = _automation_attrs(**over)
    attrs["entity_map"]["sensor"]["control"] = CONTROL
    return attrs


def _open(hass: HomeAssistant, me: str, action: str, status: str = "open") -> None:
    hass.states.async_set(CONTROL, "blueprint", {"controllers": {}, "advice": [
        {"automation": "automation.other", "action": "x", "status": "open"},
        {"automation": me, "action": action, "status": status}]})


def _advice(calls: dict[str, list[Any]]) -> list[dict[str, Any]]:
    out = [c.data for c in calls["daikin_cycle_ml.report_action"] if c.data.get("kind") == "advice"]
    for data in out:          # what the integration's service accepts, and stores as one advice
        advice_engine.record({}, now=0.0, automation=data["automation"], blueprint=data["blueprint"], role="x",
                   data=SCHEMA_REPORT(dict(data)))
    return out


@HASS
async def test_trim_advises_without_writing(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    freezer.move_to(TRIM_MANUAL_START)
    hass.states.async_set("number.hp_leaving_water_offset", "0")
    freezer.tick(7200)
    calls = await _setup(hass, tmp_path, TRIM, {"run_mode": "advise", "cooldown_hours": 2}, _attrs())
    await _run(hass)
    assert not calls["number.set_value"] and not calls["daikin_cycle_ml.notify"]
    [adv] = _advice(calls)
    assert adv["action"] == "Water offset 0 → 1 K" and adv["best_time"] == "now"
    assert adv["blueprint"] == "damped_lwt_comfort_trim" and adv["version"] == "1.9.3"   # #653; #676 merge: 1.9.1
    assert adv["entity"] == "number.hp_leaving_water_offset" and adv["comfort_k"] == 1
    assert adv["comfort"] == "warmer room within about 2.0 h" and adv["expires_h"] == 2
    assert adv["confidence"] == "high" and "Room 20.0 °C" in adv["why"]
    # the same advice is open: not repeated
    _open(hass, "automation.bp", "Water offset 0 → 1 K")
    await _run(hass)
    assert len(_advice(calls)) == 1
    # the room reached its target: the open advice is replaced by "no advice"
    attrs = _attrs(automation={"room_c": 21.0})
    hass.states.async_set(DCM, "running", attrs)
    await _run(hass)
    last = _advice(calls)[-1]
    assert last["action"] == "" and last["no_advice_reason"] == "room within target ± 0.3 K"
    assert last["comfort"] == "" and last["comfort_k"] is None
    # nothing to say and nothing open: silent
    _open(hass, "automation.bp", "", status="none")
    await _run(hass)
    assert len(_advice(calls)) == 2 and not calls["number.set_value"]
    await _stop(hass)


@HASS
async def test_trim_advise_says_why_there_is_no_step(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    freezer.move_to(TRIM_MANUAL_START)
    hass.states.async_set("number.hp_leaving_water_offset", "0")
    freezer.tick(7200)
    _open(hass, "automation.bp", "Water offset 0 → 1 K")
    attrs = _attrs(automation={"safe_to_adjust": False, "blocked": []})
    calls = await _setup(hass, tmp_path, TRIM, {"run_mode": "advise"}, attrs)
    await _run(hass)
    [adv] = _advice(calls)
    assert adv["action"] == "" and adv["no_advice_reason"].startswith("no safe moment")
    attrs = _attrs(automation={"blocked": ["automation.bp"]})
    hass.states.async_set(DCM, "running", attrs)
    await _run(hass)
    assert _advice(calls)[-1]["no_advice_reason"] == "another blueprint has control"
    await _stop(hass)


@HASS
async def test_room_advises_stop_without_switching(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    hass.states.async_set("climate.hp_room", "heat")
    freezer.tick(2 * 3600)
    attrs = _attrs(controls=ROOM_CTL, automation={"room_c": 21.6, "outdoor_c": 10.0})
    calls = await _setup(hass, tmp_path, ROOM, {"run_mode": "advise"}, attrs)
    await _run(hass)
    assert not calls["climate.set_hvac_mode"] and not calls["daikin_cycle_ml.notify"]
    [adv] = _advice(calls)
    assert adv["action"] == "Stop the heating (climate.hp_room)" and adv["version"] == "1.5.5"
    assert adv["comfort_k"] < 0 and adv["comfort"].startswith("no heat") and adv["confidence"] == "medium"
    assert adv["entity"] == "climate.hp_room" and "room 21.6" in adv["why"]
    # a person switched it off; a frosty night: start
    hass.states.async_set("climate.hp_room", "off")
    attrs["automation"].update(room_c=19.0, outdoor_c=0.0)
    hass.states.async_set(DCM, "idle", attrs)
    await _run(hass)
    adv = _advice(calls)[-1]
    assert adv["action"] == "Start the heating (climate.hp_room)" and adv["comfort_k"] > 0
    assert adv["confidence"] == "high" and not calls["climate.set_hvac_mode"]
    _open(hass, "automation.bp", adv["action"])
    hass.states.async_set("climate.hp_room", "heat")
    attrs["automation"].update(room_c=21.0, outdoor_c=5.0)
    hass.states.async_set(DCM, "running", attrs)
    await _run(hass)
    assert _advice(calls)[-1]["action"] == ""
    assert _advice(calls)[-1]["no_advice_reason"].startswith("room within setpoint")


@HASS
async def test_guard_advises_hold_and_release(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    hass.states.async_set("select.hc_quiet_quiet_mode", "Always off")
    hass.states.async_set("number.hc_bridge_write_budget", "90")
    attrs = _attrs(controls=_ctl(backends=["p1p2"], p1p2={
        "quiet_mode": "select.hc_quiet_quiet_mode", "write_budget": "number.hc_bridge_write_budget"}),
        automation={"room_c": 21.8, "outdoor_c": 11.0})
    calls = await _setup(hass, tmp_path, GUARD, {"run_mode": "advise"}, attrs)
    freezer.tick(3600)
    await _run(hass)
    assert not calls["select.select_option"]
    adv = _advice(calls)[-1]          # the time pattern may run it too: the same advice
    assert adv["action"] == "Hold the heat pump back (quiet_mode)" and adv["version"] == "1.7.4"
    assert adv["comfort_k"] < 0 and adv["confidence"] == "high"
    hass.states.async_set("select.hc_quiet_quiet_mode", "Always on")
    attrs["automation"]["outdoor_c"] = 6.5
    hass.states.async_set(DCM, "running", attrs)
    await _run(hass)
    # #676 (merged into beta): only a hold this automation confirmed creating is released;
    # in Advise it never held, so a quiet mode set elsewhere gets no release advice
    assert not any(a["action"].startswith("Release") for a in _advice(calls))
    _open(hass, "automation.bp", "Hold the heat pump back (quiet_mode)")
    attrs["automation"]["blocked"] = ["automation.bp"]
    hass.states.async_set("select.hc_quiet_quiet_mode", "Always off")
    hass.states.async_set(DCM, "running", attrs)
    await _run(hass)
    assert _advice(calls)[-1]["action"] == "" and not calls["select.select_option"]
    assert _advice(calls)[-1]["no_advice_reason"] == "another blueprint has control"


@HASS
async def test_learning_guard_advises_the_pause(hass: HomeAssistant, tmp_path: Path) -> None:
    hass.states.async_set("automation.trim", "on")
    attrs = _attrs(automation={"curve_learning": True, "curve_advice": "no_data"})
    calls = await _setup(hass, tmp_path, "learning_phase_guard.yaml", {
        "automations": ["automation.trim"], "run_mode": "advise"}, attrs)
    await _run(hass)
    [adv] = _advice(calls)
    assert adv["action"] == "Pause automation.trim while the heating-curve advice learns"
    assert adv["version"] == "1.3.3" and "comfort_k" not in adv and adv["expires_h"] == 24
    assert hass.states.get("automation.trim").state == "on"
    _open(hass, "automation.bp", adv["action"])
    attrs["automation"].update(curve_learning=False, curve_advice="keep")
    hass.states.async_set(DCM, "running", attrs)
    await _run(hass)
    assert _advice(calls)[-1]["no_advice_reason"] == "the heating-curve advice is ready"
    attrs["automation"].update(curve_learning=True, curve_advice="no_data")
    hass.states.async_set("automation.trim", "off")
    hass.states.async_set(DCM, "running", attrs)
    _open(hass, "automation.bp", "x")
    await _run(hass)
    assert _advice(calls)[-1]["no_advice_reason"] == "nothing to pause"


async def test_sync_proposes_the_changed_points_first(hass: HomeAssistant, tmp_path: Path) -> None:
    for i, v in enumerate((-10, 15, 35, 25)):
        hass.states.async_set(f"number.hc_fs_1_0{i}", str(v))
    hass.states.async_set("number.hc_bridge_write_budget", "80")
    attrs = _attrs(controls=_ctl(p1p2={**CURVE, "write_budget": "number.hc_bridge_write_budget"}))
    calls = await _setup(hass, tmp_path, SYNC, {"low_amb_lwt": 33, "high_amb_lwt": 24.5, "run_mode": "advise"},
                         attrs, domain="script")
    await _script(hass)
    assert not calls["number.set_value"]
    [adv] = _advice(calls)
    assert adv["action"] == "Write 1-02 35 → 33, 1-03 25 → 24.5" and adv["best_time"] == "now"
    assert adv["version"] == "1.3.2" and adv["entity"] == "number.hc_fs_1_00"
    assert "water 33 °C at -10 °C outdoor" in adv["why"]
    msg = calls["daikin_cycle_ml.notify"][0].data
    assert msg["title"] == "Daikin Cycle ML - proposed heating curve"
    assert "Cold point: -10 °C outdoors → 33 °C water" in msg["message"] and "Nothing was written." in msg["message"]


async def test_sync_proposal_says_when_it_cannot_write(hass: HomeAssistant, tmp_path: Path) -> None:
    for i, v in enumerate((-10, 15, 35, 25)):
        hass.states.async_set(f"number.hc_fs_1_0{i}", str(v))
    hass.states.async_set("number.hc_bridge_write_budget", "30")
    attrs = _attrs(controls=_ctl(p1p2={**CURVE, "write_budget": "number.hc_bridge_write_budget"}))
    calls = await _setup(hass, tmp_path, SYNC, {"run_mode": "advise"}, attrs, domain="script")
    await _script(hass)
    [adv] = _advice(calls)
    assert adv["action"] == "" and adv["no_advice_reason"] == "the curve on the unit already matches"
    assert adv["best_time"].startswith("not now: the bridge write budget is 30")
    msg = calls["daikin_cycle_ml.notify"][0].data["message"]
    assert "The curve on the unit already matches." in msg and "cannot be now" in msg
    assert not calls["number.set_value"]
