"""#574: the official blueprints load in Home Assistant and act as documented.

Every blueprint is validated with Home Assistant's own blueprint schema, then
run as a real automation against states shaped like the integration's
cycle_state attributes (entity_map / controls / automation).
"""
from __future__ import annotations

import asyncio
import shutil
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml.engine.blueprint_tuning import BLUEPRINT_REF
from homeassistant.components.blueprint import models, schemas
from homeassistant.components.homeassistant.triggers import time_pattern
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util.yaml import loader as yaml_loader

ROOT = Path(__file__).resolve().parent.parent
BP_ROOT = ROOT / "blueprints"
BP_DIR = BP_ROOT / "automation" / "daikin_cycle_ml"
FILES = sorted(str(p.relative_to(BP_ROOT)) for p in BP_ROOT.glob("*/daikin_cycle_ml/*.yaml"))
DCM = "sensor.daikin_cycle_ml_cycle_state"


def _load(rel: str) -> dict[str, Any]:
    return yaml_loader.load_yaml(str(BP_ROOT / rel))


def test_every_blueprint_is_listed_and_valid() -> None:
    assert FILES == [
        "automation/daikin_cycle_ml/cheap_hours_preheat.yaml",       # #643 PR 4
        "automation/daikin_cycle_ml/damped_lwt_comfort_trim.yaml",
        "automation/daikin_cycle_ml/learning_phase_guard.yaml",
        "automation/daikin_cycle_ml/mild_weather_turnover_guard.yaml",
        "automation/daikin_cycle_ml/room_temp_climate_start_stop.yaml",
        "automation/daikin_cycle_ml/smart_hot_water.yaml",
        "automation/daikin_cycle_ml/solar_boost.yaml",
        "script/daikin_cycle_ml/p1p2_curve_sync.yaml",
    ]
    for rel in FILES:
        data = _load(rel)
        domain = rel.split("/")[0]
        bp = models.Blueprint(data, expected_domain=domain, path=rel, schema=schemas.BLUEPRINT_SCHEMA)
        meta = data["blueprint"]
        assert meta["domain"] == domain
        # M7.5: source_url follows engine/blueprint_tuning.py BLUEPRINT_REF ("beta" on the beta branch)
        assert meta["source_url"] == f"https://github.com/elRadix/daikin_cycle_ml/blob/{BLUEPRINT_REF}/blueprints/{rel}"
        assert meta["homeassistant"]["min_version"] == "2026.9.0" and meta["author"] == "elRadix"
        assert "docs/BLUEPRINTS.md" in meta["description"]
        # every input sits in a named section and is optional (has a default)
        for sec in meta["input"].values():
            assert "input" in sec and sec["name"] and sec["icon"].startswith("mdi:")
            for key, inp in sec["input"].items():
                assert inp.get("name") and "default" in inp, (rel, key)
        assert bp.inputs
        text = (BP_ROOT / rel).read_text()
        assert "platform:" not in text and "service:" not in text  # 2024.10+ syntax only
        assert "daikin_cycle_ml.notify" in text
        assert ("triggers:" in text and "actions:" in text) if domain == "automation" else "sequence:" in text
        assert len(text.splitlines()) < 500


def _automation_attrs(**over: Any) -> dict[str, Any]:
    auto = {"outdoor_c": 5.0, "room_c": 20.0, "room_setpoint_c": None, "lw_setpoint_c": 32.0,
            "turnover_c": 8.0, "above_turnover": False, "running": True, "mode": "heating",
            "heating": True, "defrost": False, "run_min": 40.0, "safe_to_adjust": True,
            "curve_advice": "keep", "curve_learning": False, "notify_configured": True}
    auto.update(over.pop("automation", {}))
    attrs = {
        "configured_entry_id": "E1",
        "entity_map": {"sensor": {"cycle_state": DCM, "heating_curve_advice": "sensor.dcm_curve"},
                       "binary_sensor": {}},
        "controls": {"backends": ["onecta"], "onecta": {"lwt_offset": "number.hp_leaving_water_offset"},
                     "p1p2": {}, "espaltherma_v2": {}, "offset_range_k": 10.0},
        "automation": auto,
    }
    attrs.update(over)
    return attrs


_offline_config: Any = None


async def _setup(hass: HomeAssistant, tmp_path: Path, name: str, inputs: dict[str, Any],
                 attrs: dict[str, Any], domain: str = "automation") -> dict[str, list[Any]]:
    hass.config.config_dir = str(tmp_path)
    dest = tmp_path / "blueprints" / domain / "daikin_cycle_ml"
    dest.mkdir(parents=True, exist_ok=True)
    if _offline_config is None:
        shutil.copy(BP_ROOT / domain / "daikin_cycle_ml" / name, dest / name)
    reg = er.async_get(hass)
    reg.async_get_or_create("sensor", "daikin_cycle_ml", "dcm_E1_cycle_state",
                            suggested_object_id="daikin_cycle_ml_cycle_state")
    hass.states.async_set(DCM, "running", attrs)
    calls = {k: async_mock_service(hass, *k.split(".")) for k in (
        "number.set_value", "climate.set_temperature", "climate.set_hvac_mode",
        "switch.turn_on", "switch.turn_off", "select.select_option",
        "daikin_cycle_ml.notify", "daikin_cycle_ml.report_action", "persistent_notification.create",
        "input_datetime.set_datetime", "water_heater.set_temperature", "daikin_onecta.set_schedule_data")}
    if name in {"smart_hot_water.yaml", "solar_boost.yaml"}:
        # Single-blueprint tests mock the coordinated dispatcher just as
        # they mock the device service. Shared ownership uses the real
        # dispatcher in test_893_shared_dhw.
        from custom_components.daikin_cycle_ml import dhw_actuator
        from homeassistant.core import SupportsResponse

        async def mock_dhw_dispatch(call: Any) -> dict[str, bool]:
            data = dict(call.data)
            entity, operation = data["entity"], data["operation"]
            control_state = hass.states.get("sensor.dcm_control")
            held = next((h for h in (control_state.attributes.get("held") or []) if h["entity"] == entity), {}) \
                if control_state is not None else {}
            value = (data.get("new") if operation == "start" else
                     held.get("normal") if operation == "release" else held.get("value", data.get("new")))
            if operation == "refresh" and value is None:
                value = hass.states.get(entity).state
            command = dhw_actuator.command(entity, data["method"], value)
            if command is not None:
                service_domain, service, params = command
                if service_domain == "switch":
                    params["entity_id"] = [entity]  # same target shape as these YAML fixtures
                await hass.services.async_call(service_domain, service, params, blocking=True)
            if operation != "refresh":
                await hass.services.async_call("daikin_cycle_ml", "report_action", {
                    **data, "kind": "release" if operation == "release" else data["kind"], "new": value,
                    "restore": data.get("old")}, blocking=True)
            return {"applied": True}

        hass.services.async_register("daikin_cycle_ml", "write_dhw_control", mock_dhw_dispatch,
                                     supports_response=SupportsResponse.ONLY)
    use = {"use_blueprint": {"path": f"daikin_cycle_ml/{name}", "input": inputs}}
    if _offline_config is not None:
        use = await hass.async_add_executor_job(_offline_config, tmp_path, domain, name, inputs)
        assert "use_blueprint" not in use and not (dest / name).exists()
    if domain == "script":
        assert await async_setup_component(hass, "script", {"script": {"bp": use}})
    else:
        # The blueprint's own timer follows the real clock: a test that runs across a quarter of an hour ran twice.
        with patch(f"{time_pattern.__name__}.async_track_time_change", return_value=lambda: None):
            assert await async_setup_component(hass, "automation", {"automation": {"id": "bp", "alias": "bp", **use}})
            await hass.async_block_till_done()
    await hass.async_block_till_done()
    assert hass.states.get(f"{domain}.bp") is not None
    return calls


async def _run(hass: HomeAssistant, skip_condition: bool = True) -> None:
    """Run the automation once (as its time trigger would) and let it act.

    A run that ends in a cooldown delay keeps running: it is not awaited,
    and turning the automation off at the end of the test stops it."""
    await hass.services.async_call("automation", "trigger", {
        "entity_id": "automation.bp", "skip_condition": skip_condition}, blocking=False)
    for _ in range(40):
        await asyncio.sleep(0)


async def _stop(hass: HomeAssistant) -> None:
    await hass.services.async_call("automation", "turn_off", {"entity_id": "automation.bp"}, blocking=True)
    await hass.async_block_till_done()


HASS = pytest.mark.parametrize("expected_lingering_timers", [True])


# ---------- damped_lwt_comfort_trim ----------

TRIM = "damped_lwt_comfort_trim.yaml"


@HASS
async def test_trim_onecta_steps_up_one_k_and_notifies(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    hass.states.async_set("number.hp_leaving_water_offset", "0")
    calls = await _setup(hass, tmp_path, TRIM, {"cooldown_hours": 0.5}, _automation_attrs())
    await _run(hass)                       # offset changed just now: cooldown holds
    assert not calls["number.set_value"]
    freezer.tick(3600)
    await _run(hass)
    assert [c.data["value"] for c in calls["number.set_value"]] == [1]
    note = calls["daikin_cycle_ml.notify"][0].data
    assert note["entry_id"] == "E1" and "0 → 1 K" in note["message"]
    assert note["automation"] == "automation.bp" and note["category"] == "lwt_trim"
    assert note["message"].startswith("Water Temperature Comfort Trim")
    await _stop(hass)


def _ctl(**over: Any) -> dict[str, Any]:
    ctl = {"backends": [], "onecta": {}, "p1p2": {}, "espaltherma_v2": {}, "offset_range_k": 10.0}
    ctl.update(over)
    return ctl


def _vals(calls: list[Any], key: str) -> list[Any]:
    return [c.data[key] for c in calls]


@HASS
async def test_trim_refuses_an_absolute_temperature_entity(hass: HomeAssistant, tmp_path: Path) -> None:
    # P1/P2 hybrid dump: climate.hc_lwt_abs_heating holds 43 °C (fixed-LWT mode), not an offset
    hass.states.async_set("climate.hc_lwt_abs_heating", "heat", {"temperature": 43})
    attrs = _automation_attrs(controls=_ctl(backends=["p1p2"], p1p2={"lwt_offset": "climate.hc_lwt_abs_heating"}))
    calls = await _setup(hass, tmp_path, TRIM, {}, attrs)
    await _run(hass)
    assert not calls["climate.set_temperature"]
    assert "not an offset" in calls["daikin_cycle_ml.notify"][0].data["message"]


@HASS
async def test_trim_p1p2_budget_gate_and_step_down(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    hass.states.async_set("climate.hc_lwt_deviation_heating", "heat", {"temperature": 0})
    hass.states.async_set("number.hc_bridge_write_budget", "15")
    attrs = _automation_attrs(
        controls=_ctl(backends=["p1p2"], p1p2={"lwt_offset": "climate.hc_lwt_deviation_heating",
                                               "write_budget": "number.hc_bridge_write_budget"}),
        automation={"room_c": 22.0})               # 1 K too warm: one step down
    calls = await _setup(hass, tmp_path, TRIM, {}, attrs)
    await _run(hass)
    assert not calls["climate.set_temperature"]
    assert "write budget 15.0" in calls["daikin_cycle_ml.notify"][0].data["message"]
    hass.states.async_set("number.hc_bridge_write_budget", "80")
    await _run(hass)
    assert _vals(calls["climate.set_temperature"], "temperature") == [-1]
    await _stop(hass)


@HASS
async def test_trim_up_only_in_steady_heating_down_also_idle(hass: HomeAssistant, tmp_path: Path) -> None:
    hass.states.async_set("number.hp_leaving_water_offset", "0")
    attrs = _automation_attrs(automation={"safe_to_adjust": False, "running": False, "mode": "idle"})
    calls = await _setup(hass, tmp_path, TRIM, {"last_step_helper": "", "cooldown_hours": 0.5}, attrs)
    # recent change -> make the cooldown irrelevant by reading an old helper-free number
    hass.states.async_set(DCM, "idle", attrs)
    await _run(hass)
    assert not calls["number.set_value"]           # too cold but idle: no step up
    attrs["automation"]["defrost"] = True
    attrs["automation"]["room_c"] = 23.0
    hass.states.async_set(DCM, "running", attrs)
    await _run(hass)
    assert not calls["number.set_value"]           # never during a defrost


@HASS
async def test_trim_respects_min_water_floor(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    hass.states.async_set("number.hp_leaving_water_offset", "0")
    attrs = _automation_attrs(automation={"room_c": 23.0, "lw_setpoint_c": 25.5})
    calls = await _setup(hass, tmp_path, TRIM, {"min_lwt": 25}, attrs)
    freezer.tick(4 * 3600)
    await _run(hass)
    assert not calls["number.set_value"]           # 25.5 - 1 < 25


@HASS
async def test_trim_espaltherma_needs_working_memory(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    # curve -10 -> 35 °C, 15 -> 25 °C; outdoor 5 °C -> base 29 °C; target now 29 (offset 0)
    hass.states.async_set("number.esp_lwt_target", "29")
    inputs = {"backend": "espaltherma_v2", "esp_target_entity": "number.esp_lwt_target"}
    calls = await _setup(hass, tmp_path, TRIM, inputs, _automation_attrs())
    freezer.tick(4 * 3600)
    await _run(hass)
    assert not calls["number.set_value"]
    await _stop(hass)


@HASS
async def test_trim_espaltherma_writes_absolute_target(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    hass.states.async_set("number.esp_lwt_target", "29")
    inputs = {"backend": "espaltherma_v2", "esp_target_entity": "number.esp_lwt_target", "esp_working_memory": True}
    calls = await _setup(hass, tmp_path, TRIM, inputs, _automation_attrs())
    freezer.tick(4 * 3600)
    await _run(hass)
    # base 29 + 1 (room 1 K cold); the time trigger may run too: same value (watchdog refresh)
    assert set(_vals(calls["number.set_value"], "value")) == {30}
    assert "Water target 30" in calls["daikin_cycle_ml.notify"][0].data["message"]


@HASS
async def test_trim_without_the_integration_says_so(hass: HomeAssistant, tmp_path: Path) -> None:
    calls = await _setup(hass, tmp_path, TRIM, {}, {})
    hass.states.async_remove(DCM)
    await _run(hass)
    assert "No Daikin Cycle ML sensor" in calls["persistent_notification.create"][0].data["message"]


# ---------- room_temp_climate_start_stop ----------

ROOM = "room_temp_climate_start_stop.yaml"
ROOM_CTL = _ctl(backends=["onecta"], onecta={"room_climate": "climate.hp_room"})


@HASS
async def test_room_stops_above_turnover_and_starts_when_cool(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    hass.states.async_set("climate.hp_room", "heat")
    attrs = _automation_attrs(controls=ROOM_CTL, automation={"room_c": 21.6, "outdoor_c": 10.0})
    calls = await _setup(hass, tmp_path, ROOM, {}, attrs)
    await _run(hass)
    assert not calls["climate.set_hvac_mode"]      # on for less than the minimum on time
    freezer.tick(2 * 3600)
    await _run(hass)
    assert set(_vals(calls["climate.set_hvac_mode"], "hvac_mode")) == {"off"}
    stopped = calls["daikin_cycle_ml.notify"][0].data
    assert stopped["title"] == "Daikin Cycle ML · Heating paused"
    assert stopped["message"].splitlines() == [
        "Blueprint: Room Temperature Start/Stop",
        "Automation: bp",
        "Why: The room is warmer than the target.",
        "Indoor: 21.6 °C · Target: 21.0 °C",
        "Outdoor: 10.0 °C",
        "Energy and cost savings: not yet available.",
    ]
    assert "climate.hp_room" not in stopped["message"]
    assert stopped["notice_readings"]["cause"] == "warm_room"
    assert isinstance(stopped["notice_readings"]["room"], (int, float))
    assert calls["daikin_cycle_ml.report_action"][-1].data["kind"] == "stop"
    hass.states.async_set("climate.hp_room", "off")   # set by the automation (no user)
    attrs["automation"]["room_c"] = 20.5
    hass.states.async_set(DCM, "idle", attrs)
    freezer.tick(3600)
    await _run(hass)
    assert _vals(calls["climate.set_hvac_mode"], "hvac_mode")[-1] == "heat"
    started = calls["daikin_cycle_ml.notify"][-1].data
    assert started["title"] == "Daikin Cycle ML · Heating resumed"
    assert "Why: The room cooled below the target." in started["message"]
    assert "Energy and cost savings" not in started["message"]
    assert "climate.hp_room" not in started["message"]
    await _stop(hass)


@HASS
async def test_room_never_stops_below_turnover_or_in_frost(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    hass.states.async_set("climate.hp_room", "heat")
    attrs = _automation_attrs(controls=ROOM_CTL, automation={"room_c": 23.0, "outdoor_c": 5.0, "turnover_c": 8.0})
    calls = await _setup(hass, tmp_path, ROOM, {}, attrs)
    freezer.tick(2 * 3600)
    await _run(hass)
    assert not calls["climate.set_hvac_mode"]
    attrs["automation"].update(outdoor_c=1.0, turnover_c=None)
    hass.states.async_set(DCM, "running", attrs)
    await _run(hass)
    assert not calls["climate.set_hvac_mode"]      # 1 °C <= frost guard 2 °C


@HASS
async def test_room_keeps_heating_off_that_a_person_switched_off(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    from homeassistant.core import Context
    hass.states.async_set("climate.hp_room", "off", context=Context(user_id="person"))
    attrs = _automation_attrs(controls=ROOM_CTL, automation={"room_c": 19.0, "outdoor_c": 5.0})
    calls = await _setup(hass, tmp_path, ROOM, {}, attrs)
    freezer.tick(2 * 3600)
    await _run(hass)
    assert not calls["climate.set_hvac_mode"]
    attrs["automation"]["outdoor_c"] = 0.0          # frost guard overrides
    hass.states.async_set(DCM, "running", attrs)
    await _run(hass)
    assert _vals(calls["climate.set_hvac_mode"], "hvac_mode") == ["heat"]
    assert "Why: Frost protection started heating." in calls["daikin_cycle_ml.notify"][-1].data["message"]


@HASS
@pytest.mark.parametrize("notify", [True, False])
async def test_turnover_start_message_omits_missing_indoor_reading(
    hass: HomeAssistant, tmp_path: Path, freezer: Any, notify: bool,
) -> None:
    freezer.move_to("2026-12-10 09:01:15")
    hass.states.async_set("climate.hp_room", "off")
    attrs = _automation_attrs(controls=ROOM_CTL, automation={"room_c": None, "outdoor_c": 6.0, "turnover_c": 8.0})
    freezer.tick(2 * 3600)  # Age the climate state before registering the automatic timer.
    calls = await _setup(hass, tmp_path, ROOM, {"notify_changes": notify}, attrs)
    await _run(hass)
    assert _vals(calls["climate.set_hvac_mode"], "hvac_mode") == ["heat"]
    if notify:
        [note] = calls["daikin_cycle_ml.notify"]
        assert "Why: Outdoor temperature dropped below the heating turnover point." in note.data["message"]
        assert "Indoor:" not in note.data["message"]
        assert "Outdoor: 6.0 °C" in note.data["message"]
    else:
        assert not calls["daikin_cycle_ml.notify"]
    await _stop(hass)


# ---------- mild_weather_turnover_guard ----------

GUARD = "mild_weather_turnover_guard.yaml"


@HASS
async def test_guard_auto_uses_p1p2_quiet_mode_and_releases(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    hass.states.async_set("select.hc_quiet_quiet_mode", "Always off")
    hass.states.async_set("number.hc_bridge_write_budget", "90")
    attrs = _automation_attrs(controls=_ctl(backends=["p1p2"], p1p2={
        "quiet_mode": "select.hc_quiet_quiet_mode", "write_budget": "number.hc_bridge_write_budget"}),
        automation={"room_c": 21.8, "outdoor_c": 11.0})
    calls = await _setup(hass, tmp_path, GUARD, {}, attrs)
    freezer.tick(3600)
    await _run(hass)
    assert set(_vals(calls["select.select_option"], "option")) == {"Always on"}
    hass.states.async_set("select.hc_quiet_quiet_mode", "Always on")
    # The integration observed the guard's own state transition and published its marker.
    entity = "select.hc_quiet_quiet_mode"
    stamp = hass.states.get(entity).last_changed.timestamp()
    attrs["entity_map"]["sensor"]["control"] = "sensor.dcm_control"
    hass.states.async_set("sensor.dcm_control", "ok", {"controllers": {
        "automation.bp": {"hold": {"entity": entity, "changed_ts": stamp}}}})
    attrs["automation"]["outdoor_c"] = 6.5            # below turnover 8 - 1
    hass.states.async_set(DCM, "running", attrs)
    await _run(hass)
    assert _vals(calls["select.select_option"], "option")[-1] == "Always off"


@HASS
async def test_guard_auto_without_controls_only_notifies(hass: HomeAssistant, tmp_path: Path) -> None:
    attrs = _automation_attrs(controls=_ctl(), automation={"room_c": 22.0, "outdoor_c": 12.0})
    calls = await _setup(hass, tmp_path, GUARD, {}, attrs)
    await _run(hass)
    assert "room too warm" in calls["daikin_cycle_ml.notify"][0].data["title"]
    assert not calls["select.select_option"] and not calls["number.set_value"]
    await _stop(hass)


@HASS
async def test_guard_power_limit_is_opt_in(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    hass.states.async_set("number.esp_power_limit", "10")
    attrs = _automation_attrs(controls=_ctl(espaltherma_v2={"power_limit": "number.esp_power_limit"}),
                              automation={"room_c": 22.0, "outdoor_c": 12.0})
    calls = await _setup(hass, tmp_path, GUARD, {"method": "power_limit"}, attrs)
    freezer.tick(3600)
    await _run(hass)
    assert not calls["number.set_value"]            # working memory not confirmed


# ---------- learning_phase_guard ----------

@HASS
async def test_learning_guard_pauses_and_resumes_only_its_own(hass: HomeAssistant, tmp_path: Path) -> None:
    hass.states.async_set("automation.trim", "on")
    hass.states.async_set("input_boolean.dcm_paused", "off")
    attrs = _automation_attrs(automation={"curve_learning": True, "curve_advice": "no_data"})
    sensor = attrs["entity_map"]["sensor"]["control"] = "sensor.dcm_control"
    calls = await _setup(hass, tmp_path, "learning_phase_guard.yaml", {
        "automations": ["automation.trim"], "paused_helper": "input_boolean.dcm_paused"}, attrs)
    off = async_mock_service(hass, "automation", "turn_off")
    on = async_mock_service(hass, "automation", "turn_on")
    ib_on = async_mock_service(hass, "input_boolean", "turn_on")
    ib_off = async_mock_service(hass, "input_boolean", "turn_off")
    await _run(hass)
    assert off[0].data["entity_id"] == ["automation.trim"] and ib_on
    hass.states.async_set("automation.trim", "off")
    hass.states.async_set("input_boolean.dcm_paused", "on")
    paused = calls["daikin_cycle_ml.report_action"][0].data["paused"]
    hass.states.async_set(sensor, "ok", {"controllers": {"automation.bp": {"paused": paused}}})
    attrs["automation"].update(curve_learning=False, curve_advice="keep")
    hass.states.async_set(DCM, "running", attrs)
    await _run(hass)
    assert on[0].data["entity_id"] == ["automation.trim"] and ib_off
    assert "resumed" in calls["daikin_cycle_ml.notify"][-1].data["title"]


@HASS
async def test_learning_guard_ignores_unknown_after_restart(hass: HomeAssistant, tmp_path: Path) -> None:
    hass.states.async_set("automation.trim", "on")
    attrs = _automation_attrs(automation={"curve_learning": False, "curve_advice": "unknown"})
    await _setup(hass, tmp_path, "learning_phase_guard.yaml", {"automations": ["automation.trim"]}, attrs)
    off = async_mock_service(hass, "automation", "turn_off")
    await _run(hass)
    assert not off


# ---------- p1p2_curve_sync (script) ----------

SYNC = "p1p2_curve_sync.yaml"
CURVE = {f"curve_1_0{i}": f"number.hc_fs_1_0{i}" for i in range(4)}


async def _script(hass: HomeAssistant) -> None:
    await hass.services.async_call("script", "bp", {}, blocking=False)
    for _ in range(40):
        await asyncio.sleep(0)


async def test_sync_without_helper_writes_and_reports(hass: HomeAssistant, tmp_path: Path) -> None:
    # 1.1.0: no helper needed, Daikin Cycle ML keeps the last sync (report_action kind sync)
    for i, v in enumerate((-10, 15, 35, 25)):
        hass.states.async_set(f"number.hc_fs_1_0{i}", str(v))
    hass.states.async_set("number.hc_bridge_write_budget", "80")
    attrs = _automation_attrs(controls=_ctl(p1p2={**CURVE, "write_budget": "number.hc_bridge_write_budget"}))
    calls = await _setup(hass, tmp_path, SYNC, {"low_amb_lwt": 33}, attrs, domain="script")
    await _script(hass)
    assert [c.data["value"] for c in calls["number.set_value"]] == [33]
    rep = calls["daikin_cycle_ml.report_action"][0].data
    assert rep["automation"] == "script.bp" and rep["kind"] == "sync" and rep["blueprint"] == "p1p2_curve_sync"
    assert not calls["input_datetime.set_datetime"]


async def test_sync_writes_only_changed_points_and_resets_offset(hass: HomeAssistant, tmp_path: Path) -> None:
    for i, v in enumerate((-10, 15, 35, 25)):
        hass.states.async_set(f"number.hc_fs_1_0{i}", str(v))
    hass.states.async_set("number.hc_bridge_write_budget", "80")
    hass.states.async_set("climate.hc_lwt_deviation_heating", "heat", {"temperature": 2})
    hass.states.async_set("input_datetime.dcm_sync", "2026-01-01 00:00:00", {"timestamp": 1767225600})
    attrs = _automation_attrs(controls=_ctl(p1p2={**CURVE, "write_budget": "number.hc_bridge_write_budget",
                                                  "lwt_offset": "climate.hc_lwt_deviation_heating"}))
    calls = await _setup(hass, tmp_path, SYNC, {"last_sync_helper": "input_datetime.dcm_sync",
                                                 "low_amb_lwt": 33, "high_amb_lwt": 24}, attrs, domain="script")
    await _script(hass)
    assert [(c.data["entity_id"][0], c.data["value"]) for c in calls["number.set_value"]] == [
        ("number.hc_fs_1_02", 33), ("number.hc_fs_1_03", 24)]
    assert _vals(calls["climate.set_temperature"], "temperature") == [0]
    assert calls["input_datetime.set_datetime"]
    note = calls["daikin_cycle_ml.notify"][0].data
    assert "heating curve sent" in note["title"]
    assert note["automation"] == "script.bp" and "Sent to the bridge" in note["message"]


async def test_sync_refuses_within_seven_days_and_low_budget(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    from homeassistant.util import dt as dt_util
    for i, v in enumerate((-10, 15, 35, 25)):
        hass.states.async_set(f"number.hc_fs_1_0{i}", str(v))
    hass.states.async_set("number.hc_bridge_write_budget", "40")
    hass.states.async_set("input_datetime.dcm_sync", "x", {"timestamp": dt_util.utcnow().timestamp() - 86400})
    attrs = _automation_attrs(controls=_ctl(p1p2={**CURVE, "write_budget": "number.hc_bridge_write_budget"}))
    calls = await _setup(hass, tmp_path, SYNC, {"last_sync_helper": "input_datetime.dcm_sync"}, attrs, domain="script")
    await _script(hass)
    assert "write budget is 40.0" in calls["daikin_cycle_ml.notify"][0].data["message"]
    hass.states.async_set("number.hc_bridge_write_budget", "80")
    await _script(hass)
    assert "wait 7 days" in calls["daikin_cycle_ml.notify"][1].data["message"]
    assert not calls["number.set_value"]


def test_v2_onboarding_uses_native_control_and_preserves_legacy_risks() -> None:
    for doc in (ROOT / "README.md", ROOT / "docs" / "README.md", ROOT / "docs" / "BETA.md",
                ROOT / "dashboard" / "cards" / "daikin-planner-card" / "README.md"):
        text = doc.read_text(encoding="utf-8")
        assert "CONTROL.md" in text and "BLUEPRINTS.md" not in text, doc
    for doc in (ROOT / "README.md", *(ROOT / "docs").rglob("*.md"), *(ROOT / "dashboard").rglob("README.md")):
        assert "blueprint_import" not in doc.read_text(encoding="utf-8"), doc
    guide = (ROOT / "docs" / "BLUEPRINTS.md").read_text()
    assert "## Risks" in guide and "lwt_abs_heating" in guide and "working memory" in guide


@HASS
@pytest.mark.parametrize(("evidence", "cap", "enable", "expected"), [
    ("verified", 2, 0, True), ("verified", 0.5, 0, False),
    ("foreign", 2, 0, False), ("expired", 2, 0, False),
    ("blocked", 2, 0, False), ("verified", 2, 2, False),
])
async def test_guard_power_limit_requires_live_bound_firmware_and_no_existing_cap(
    hass: HomeAssistant, tmp_path: Path, freezer: Any, evidence: str, cap: float, enable: int, expected: bool,
) -> None:
    entity = "number.esp_power_limit"
    hass.states.async_set(entity, "10", {"unit_of_measurement": "kW", "enable": enable})
    attrs = _automation_attrs(controls=_ctl(espaltherma_v2={"power_limit": entity}),
                              automation={"room_c": 22.0, "outdoor_c": 12.0})
    attrs["entity_map"]["sensor"]["control"] = "sensor.dcm_control"
    calls = await _setup(hass, tmp_path, GUARD, {"method": "power_limit", "esp_working_memory": True,
                                                "power_cutoff": cap}, attrs)
    freezer.tick(3600)
    stamp = hass.states.get(entity).last_updated.timestamp() + 3600
    hass.states.async_set("sensor.dcm_control", "manual", {"espaltherma_power_limit": {
        "entity": "number.other_cap" if evidence == "foreign" else entity,
        "unit": "kW", "min": 1, "max": 20, "blocked": evidence == "blocked",
        "valid_until": stamp + (0 if evidence == "expired" else 60),
    }})
    await _run(hass)
    assert bool(calls["number.set_value"]) is expected
    await _stop(hass)


@HASS
async def test_learning_guard_localizes_unverified_resume_warning(hass: HomeAssistant, tmp_path: Path) -> None:
    from custom_components.daikin_cycle_ml.blueprint_notice_text import persistent_warnings

    helper = "input_boolean.dcm_paused"
    hass.states.async_set(helper, "on")
    hass.states.async_set("automation.trim", "off")
    attrs = _automation_attrs(automation={
        "curve_learning": False, "curve_advice": "keep", "persistent_notices": persistent_warnings("fr"),
    })
    calls = await _setup(hass, tmp_path, "learning_phase_guard.yaml", {
        "automations": ["automation.trim"], "paused_helper": helper}, attrs)
    on = async_mock_service(hass, "automation", "turn_on")
    cleared = async_mock_service(hass, "input_boolean", "turn_off")
    await _run(hass)
    [card] = calls["persistent_notification.create"]
    assert card.data["notification_id"] == "dcm_learning_unverified_automation.bp"
    assert "Reprise automatique non vérifiée" in card.data["title"]
    assert "Aucune n’a été activée" in card.data["message"]
    assert not calls["daikin_cycle_ml.notify"] and not on and cleared


@HASS
async def test_trim_native_persistent_unit_warnings_keep_their_route(hass: HomeAssistant, tmp_path: Path) -> None:
    from custom_components.daikin_cycle_ml.blueprint_notice_text import persistent_warnings

    for kind, expected in (("fixed_setpoint", "Temperatuuraanpassing niet mogelijk"),
                           ("room_thermostat", "Ruimtethermostaat bepaalt")):
        attrs = _automation_attrs(
            controls=_ctl(unit_control={"trim": kind}),
            automation={"persistent_notices": persistent_warnings("nl")},
        )
        calls = await _setup(hass, tmp_path, TRIM, {}, attrs)
        await _run(hass)
        [card] = calls["persistent_notification.create"]
        assert card.data["notification_id"] == "dcm_blueprint_trim_unit_automation_bp"
        assert expected in card.data["title"]
        assert not calls["daikin_cycle_ml.notify"]
        await _stop(hass)
