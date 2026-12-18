"""#683: keep history separate from current, entry-scoped control ownership."""
from __future__ import annotations

import time

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml import control
from custom_components.daikin_cycle_ml.engine import control_tracker as ct
from homeassistant.core import Context, HomeAssistant
from tests.test_574_blueprint_support import _setup
from tests.test_574_control import _clear_cache, _fake_component  # noqa: F401

TRIM = "damped_lwt_comfort_trim"
ROOM = "room_temp_climate_start_stop"
A = "automation.trim_a"
B = "automation.trim_b"
STOP = "automation.room_stop"
OFFSET = "number.hp1_offset"
ALIAS = "climate.hp1_offset"
HEAT = "climate.hp1_heat"


def _sensor(hass, sensor, entry, controls):
    hass.states.async_set(sensor, "running", {"configured_entry_id": entry, "entity_map": {},
                                               "automation": {}, "controls": controls})


def _add(hass, rows):
    _fake_component(hass, "automation", {a: f"official/{bp}.yaml" for a, bp, _ in rows})
    for ent, (_, _, inputs) in zip(hass.data["automation"].entities, rows, strict=True):
        ent.raw_config = {"use_blueprint": {"input": inputs}}
        hass.states.async_set(ent.entity_id, "on")


@pytest.mark.parametrize(("which", "expected"), [("independent", []), ("same", [A]), ("alias", [A]), ("unknown", [])])
async def test_activation_scopes_conflicts_to_shared_actuators(hass: HomeAssistant, which: str,
                                                              expected: list[str]) -> None:
    entry = await _setup(hass)
    tracker = control.tracker_of(entry.runtime_data)
    _sensor(hass, "sensor.hp1", entry.entry_id, {"backends": ["p1p2"], "p1p2": {
        "lwt_offset": OFFSET, "lwt_offset_climate": ALIAS}})
    _sensor(hass, "sensor.hp2", "entry2", {"backends": ["onecta"], "onecta": {"lwt_offset": "number.hp2_offset"}})
    other = {"independent": {"dcm_sensor": "sensor.hp2"}, "same": {"dcm_sensor": "sensor.hp2", "offset_entity": OFFSET},
             "alias": {"dcm_sensor": "sensor.hp1", "offset_entity": ALIAS},
             "unknown": {"dcm_sensor": "sensor.missing"}}[which]
    _add(hass, [(A, TRIM, {"dcm_sensor": "sensor.hp1", "offset_entity": OFFSET}), (B, TRIM, other)])
    on = async_mock_service(hass, "automation", "turn_on")
    off = async_mock_service(hass, "automation", "turn_off")
    result = await tracker.async_set_active(B, True, True)
    assert result["turned_off"] == expected
    assert (off[0].data["entity_id"] if off else []) == expected
    assert on[0].data["entity_id"] == B
    assert tracker.summary()["blueprints"][B]["activation_conflicts"] == expected


async def test_manual_resume_and_new_session_end_deferral(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    tracker = control.tracker_of(entry.runtime_data)
    _sensor(hass, "sensor.hp1", entry.entry_id, {"backends": ["onecta"], "onecta": {
        "lwt_offset": OFFSET, "room_climate": HEAT}})
    _add(hass, [(A, TRIM, {"dcm_sensor": "sensor.hp1"}), (STOP, ROOM, {"dcm_sensor": "sensor.hp1"})])
    ctx = Context()
    hass.states.async_set(HEAT, "off", context=ctx)
    tracker.report({"automation": STOP, "blueprint": ROOM, "kind": "stop", "entity": HEAT, "new": "off"}, ctx)
    assert tracker.blocked() == [A]
    hass.states.async_set(HEAT, "unavailable")
    assert tracker.blocked() == []
    hass.states.async_set(HEAT, "heat", context=Context(user_id="person"))
    assert tracker.blocked() == []
    hass.states.async_set(STOP, "off")
    hass.states.async_set(STOP, "on")
    hass.states.async_set(HEAT, "off", context=Context(parent_id="foreign-stop"))
    assert tracker.blocked() == []


@pytest.mark.parametrize(("kind", "value", "expected"), [("refused", 3, "external"), ("step", 1, "external"),
                                                           ("step", 3, None)])
def test_external_change_requires_successful_matching_write(kind, value, expected) -> None:
    state = ct.new_state()
    ct.record_action(state, now=10, automation=A, blueprint=TRIM, kind=kind, entity=OFFSET, new=value)
    ct.record_change(state, now=11, entity=OFFSET, old=0, new=3, by="pending")
    ct.resolve_changes(state, 11 + ct.MATCH_S)
    assert [c["by"] for c in state["changes"]] == ([] if expected is None else [expected])


@pytest.mark.parametrize(("status", "owns"), [("disabled", False), ("blocked", False), ("refused", False),
                                              ("successful", True)])
async def test_write_history_does_not_make_a_current_owner(hass: HomeAssistant, status: str, owns: bool) -> None:
    entry = await _setup(hass)
    tracker = control.tracker_of(entry.runtime_data)
    _sensor(hass, "sensor.hp1", entry.entry_id, {"backends": ["onecta"], "onecta": {"lwt_offset": OFFSET}})
    instances = [(A, TRIM, {"dcm_sensor": "sensor.hp1"})]
    if status == "blocked":
        instances.insert(0, (B, TRIM, {"dcm_sensor": "sensor.hp1"}))
    _add(hass, instances)
    tracker.report({"automation": A, "blueprint": TRIM, "kind": "refused" if status == "refused" else "step",
                    "entity": OFFSET, "old": 0, "new": 1})
    if status == "disabled":
        hass.states.async_set(A, "off")
    ct.record_change(tracker.state, now=time.time(), entity=OFFSET, old=1, new=2, by="user", user_id="person")
    summary = tracker.summary()
    assert summary["controlled_entities"] == ({OFFSET: A} if owns else {})
    assert tracker.alerts()[0]["blueprint_manual_change"] is owns
    assert A in summary["controllers"] and summary["log"]


def test_correlated_report_with_wrong_target_does_not_hide_unexplained_change() -> None:
    state = ct.new_state()
    for context_id, value in (("other", 3), ("associated", 1)):
        ct.record_action(state, now=10, automation=A, blueprint=TRIM, kind="step",
                         entity=OFFSET, new=value, context_id=context_id)
    ct.record_change(state, now=11, entity=OFFSET, old=0, new=3,
                     by="pending", context_id="state-event", parent_id="associated")
    out = ct.summary(state, 11 + ct.MATCH_S)
    assert out["changes"][0]["by"] == "external"
    assert "context_id" not in out["controllers"][A]["recent"][0]
    assert "parent_id" not in out["changes"][0]


@pytest.mark.parametrize(("blueprint", "inputs", "target"), [
    (TRIM, {"backend": "espaltherma_v2", "esp_target_entity": "number.target"}, "number.target"),
    (TRIM, {"backend": "espaltherma_v2"}, None),
    (ROOM, {"control_mode": "switch"}, "switch.hp"),
    (ROOM, {"control_mode": "switch", "switch_entity": "switch.override"}, "switch.override"),
    ("mild_weather_turnover_guard", {}, "select.quiet"),
    ("mild_weather_turnover_guard", {"method": "notify"}, None),
    ("mild_weather_turnover_guard", {"method": "switch"}, "switch.hp"),
    ("mild_weather_turnover_guard", {"method": "power_limit"}, "number.limit"),
    ("mild_weather_turnover_guard", {"method": "quiet_mode", "control_entity": "select.override"}, "select.override"),
    ("mild_weather_turnover_guard", {"method": "climate"}, "climate.room"),
    ("p1p2_curve_sync", {}, None),
])
def test_control_target_follows_the_blueprint_input(blueprint, inputs, target) -> None:
    controls = {"p1p2": {"quiet_mode": "select.quiet", "heat_pump_switch": "switch.hp",
                         "room_climate": "climate.room"}, "espaltherma_v2": {"power_limit": "number.limit"}}
    assert control._target(blueprint, inputs, controls) == target


@pytest.mark.parametrize(("expected", "old", "new", "kind", "matches"), [
    (None, "heat/21", "off/21", "stop", False),
    ("off", "heat/21", "off/21", "stop", True),
    ("on", "off/21", "heat/21", "start", True),
    (21, "cool/20", "heat/21", "step", False),
    (21, "heat/20", "heat/21", "step", True),
    ("turn_on", "off", "on", "start", True),
    ("turn_off", "on", "off", "stop", True),
])
def test_legacy_and_current_target_types_match_only_the_changed_setting(expected, old, new, kind, matches) -> None:
    assert ct._matches_target({"entity": "climate.room", "old": old, "new": new},
                              {"kind": kind, "new": expected}) is matches


async def test_new_conflict_after_preview_is_not_implicitly_turned_off(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    tracker = control.tracker_of(entry.runtime_data)
    activating = "automation.activate"
    _sensor(hass, "sensor.hp1", entry.entry_id, {"backends": ["onecta"], "onecta": {"lwt_offset": OFFSET}})
    _add(hass, [(x, TRIM, {"dcm_sensor": "sensor.hp1"}) for x in (A, B, activating)])
    on = async_mock_service(hass, "automation", "turn_on")
    off = async_mock_service(hass, "automation", "turn_off")
    result = await hass.services.async_call("daikin_cycle_ml", "set_blueprint_active", {
        "automation": activating, "active": True, "turn_off_conflicting": True, "confirmed_conflicts": [A],
    }, blocking=True, return_response=True)
    assert result["turned_off"] == [A] and result["blocked_by"] == [B]
    assert off[0].data["entity_id"] == [A] and on[0].data["entity_id"] == activating


def test_unknown_source_and_unrelated_roles_do_not_prove_a_shared_actuator(hass: HomeAssistant) -> None:
    _sensor(hass, "sensor.loose", "", {"p1p2": {"lwt_offset": OFFSET, "lwt_offset_climate": ALIAS}})
    _sensor(hass, "sensor.hp1", "entry1", {"onecta": {"write_budget": "number.unrelated", "lwt_absolute": ""}})
    _add(hass, [(A, TRIM, {"dcm_sensor": "sensor.loose", "offset_entity": OFFSET}),
                (B, TRIM, {"dcm_sensor": "sensor.hp1", "offset_entity": ALIAS})])
    instances = control.discover_instances(hass)
    assert instances[A]["targets"] == {OFFSET} and instances[B]["targets"] == {ALIAS}
    assert instances[A]["entry_id"] is None and instances[B]["entry_id"] is None
    assert ct.to_turn_off(instances, B) == []


def test_beta_blueprints_resolve_their_target() -> None:
    """M7.5 (merge of #683 into beta): the hot water, solar boost and
    cheap-hours blueprints get the target their YAML would write, so
    arbitration and the deferral to a solar boost keep working."""
    from custom_components.daikin_cycle_ml.control import _target
    ctl = {"p1p2": {"dhw_boost": "switch.p1_boost", "lwt_offset": "number.p1_off"},
           "espaltherma_v2": {"dhw_target": "number.esp_dhw", "dhw_boost": "switch.esp_boost"},
           "onecta": {"lwt_offset": "number.on_off", "room_climate": "climate.room"}}
    no_p1 = {**ctl, "p1p2": {}}
    assert _target("smart_hot_water", {"control_entity": "switch.mine"}, ctl) == "switch.mine"
    assert _target("smart_hot_water", {}, ctl) == "switch.p1_boost"
    assert _target("smart_hot_water", {}, no_p1) == "number.esp_dhw"
    assert _target("smart_hot_water", {}, {"espaltherma_v2": {"dhw_boost": "switch.esp_boost"}}) == "switch.esp_boost"
    assert _target("smart_hot_water", {}, {}) is None
    assert _target("solar_boost", {}, {"onecta": ctl["onecta"]}) == "number.on_off"
    assert _target("solar_boost", {}, {"onecta": {"room_climate": "climate.room"}}) == "climate.room"
    assert _target("solar_boost", {"method": "room"}, ctl) == "climate.room"
    assert _target("cheap_hours_preheat", {}, ctl) == "number.p1_off"
    assert _target("cheap_hours_preheat", {"method": "notify"}, ctl) is None


def test_shared_offset_mapping_does_not_link_two_units(hass: HomeAssistant) -> None:
    """A stale duplicate mapping is not proof two bridges alias each other."""
    other = "climate.hp2_offset"
    shared = "automation.shared_offset"
    _sensor(hass, "sensor.hp1", "entry1", {"p1p2": {
        "lwt_offset": OFFSET, "lwt_offset_climate": ALIAS}})
    _sensor(hass, "sensor.hp2", "entry2", {"p1p2": {
        "lwt_offset": OFFSET, "lwt_offset_climate": other}})
    _add(hass, [(A, TRIM, {"dcm_sensor": "sensor.hp1", "offset_entity": ALIAS}),
                (B, TRIM, {"dcm_sensor": "sensor.hp2", "offset_entity": other}),
                (shared, TRIM, {"dcm_sensor": "sensor.hp1", "offset_entity": OFFSET})])
    instances = control.discover_instances(hass)
    assert instances[A]["targets"] == {ALIAS}
    assert instances[B]["targets"] == {other}
    assert instances[shared]["targets"] == {OFFSET}
    assert not ct.to_turn_off(instances, B)


def test_solar_and_extra_compete_for_onecta_dhw(hass: HomeAssistant) -> None:
    from custom_components.daikin_cycle_ml.native_profiles import competing

    heater = "water_heater.dhw"
    _sensor(hass, "sensor.hp", "unit", {"onecta": {"dhw": heater, "lwt_offset": OFFSET}})
    hass.states.async_set(heater, "heat_pump", {"operation_list": ["heat_pump", "performance"]})
    _add(hass, [(A, "smart_hot_water", {"dcm_sensor": "sensor.hp", "strategy": "extra"}),
                (B, "solar_boost", {"dcm_sensor": "sensor.hp"})])
    found = control.discover_instances(hass)
    assert found[A]["target_unique_entry"] == "unit"
    assert found[A]["targets"] == found[B]["targets"] == {heater}
    assert competing(A, found)
    hass.states.async_set(heater, "heat_pump", {"operation_list": ["heat_pump"]})
    assert control.discover_instances(hass)[B]["target"] == OFFSET
