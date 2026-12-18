"""#574: control tracking on a real integration setup: report_action, the
control sensor, manual / external changes, blueprint arbitration and
set_blueprint_active."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.daikin_cycle_ml import blueprint_support as bs
from custom_components.daikin_cycle_ml import control
from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.engine import blueprint_trial as trial
from custom_components.daikin_cycle_ml.engine import control_tracker as ct
from homeassistant.core import Context, HomeAssistant, State
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from tests.test_574_blueprint_support import _setup


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    bs._cache.clear()


def _eid(hass: HomeAssistant, entry: MockConfigEntry, key: str) -> str:
    reg = er.async_get(hass)
    return next(e.entity_id for e in er.async_entries_for_config_entry(reg, entry.entry_id)
                if e.translation_key == key)


async def _refresh(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()


def _fake_component(hass: HomeAssistant, domain: str, rows: dict[str, str],
                    inputs: dict[str, dict[str, Any]] | None = None) -> None:
    hass.data[domain] = SimpleNamespace(entities=[
        SimpleNamespace(entity_id=eid, referenced_blueprint=path,
                        raw_config={"use_blueprint": {"input": (inputs or {}).get(eid, {})}})
        for eid, path in rows.items()])


async def test_report_action_and_the_control_sensor(hass: HomeAssistant) -> None:
    entry = await _setup(hass, {"compressor_rps_threshold": 3, "heating_system": "radiators"})
    sensor = _eid(hass, entry, "control")
    st = hass.states.get(sensor)
    assert st.state == "manual" and st.attributes["suggestions"]["cooldown_h"] == 1.5
    _fake_component(hass, "automation", {"automation.trim": "elRadix/damped_lwt_comfort_trim.yaml"})
    hass.states.async_set("automation.trim", "on")
    res = await hass.services.async_call(DOMAIN, "report_action", {
        "automation": "automation.trim", "blueprint": "damped_lwt_comfort_trim", "version": "1.1.0",
        "kind": "step", "entity": "number.hp_offset", "old": "0", "new": 1, "cooldown_h": 2,
        "target": 21, "at_limit": False}, blocking=True, return_response=True)
    assert res["recorded"] is True and res["verdict"] == "stabilizing"
    await _refresh(hass, entry)
    st = hass.states.get(sensor)
    assert st.state == "blueprint" and st.attributes["active"] == ["automation.trim"]
    ctrl = st.attributes["controllers"]["automation.trim"]
    assert ctrl["last"]["step"] > 0 and ctrl["cooldown_h"] == 2 and ctrl["version"] == "1.1.0"
    tracker = control.tracker_of(entry.runtime_data)
    assert "number.hp_offset" in tracker._watched
    # the cards and the blueprints find it in the entity map
    cs = hass.states.get(_eid(hass, entry, "cycle_state"))
    assert cs.attributes["entity_map"]["sensor"]["control"] == sensor
    assert cs.attributes["automation"]["blocked"] == []


async def test_manual_and_external_changes(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    entry = await _setup(hass)
    tracker = control.tracker_of(entry.runtime_data)
    _fake_component(hass, "automation", {"automation.trim": "elRadix/damped_lwt_comfort_trim.yaml"})
    hass.states.async_set("automation.trim", "on")
    hass.states.async_set("number.hp_offset", "1")
    hass.states.async_set("climate.hp_room", "heat", {"temperature": 21})
    tracker.report({"automation": "automation.trim", "blueprint": "damped_lwt_comfort_trim",
                    "entity": "number.hp_offset", "old": 0, "new": 1})
    tracker.report({"automation": "automation.room", "blueprint": "room_temp_climate_start_stop",
                    "kind": "start", "entity": "climate.hp_room"})
    tracker.state["controllers"]["automation.room"]["actions"][-1]["ts"] -= 3600   # its write: long ago
    async_mock_service(hass, "number", "set_value")
    # a person in Home Assistant
    await hass.services.async_call("number", "set_value", {"entity_id": "number.hp_offset", "value": 3},
                                   blocking=True, context=Context(user_id="u1"))
    # a person, but not on a control entity
    await hass.services.async_call("number", "set_value", {"entity_id": "number.other", "value": 3},
                                   blocking=True, context=Context(user_id="u1"))
    # no person: an automation call is not recorded by the call listener
    await hass.services.async_call("number", "set_value", {"entity_id": "number.hp_offset", "value": 2},
                                   blocking=True)
    hass.states.async_set("number.hp_offset", "3", context=Context(user_id="u1"))   # its echo: skipped
    hass.states.async_set("number.hp_offset", "3")                                  # same value: skipped
    hass.states.async_set("climate.hp_room", "heat", {"temperature": 21, "current_temperature": 20})
    hass.states.async_set("climate.hp_room", "off", {"temperature": 21})           # from outside HA
    hass.states.async_set("climate.hp_room", "unavailable")
    await hass.async_block_till_done()
    by = [(c["entity"], c["by"]) for c in tracker.state["changes"]]
    assert by == [("number.hp_offset", "user"), ("climate.hp_room", "pending")]
    assert tracker.state["changes"][0]["new"] == 3
    states, ctx = control.control_alerts(entry.runtime_data)
    assert states["blueprint_manual_change"] and ctx["blueprint_manual_change"]["automation"] == "automation.trim"
    coord = entry.runtime_data
    assert coord._alert_binary_states(coord.data)["blueprint_manual_change"] is True
    assert coord._build_alert_context(coord.data)["blueprint_manual_change"]["new"] == 3
    later = control.time.time() + ct.MATCH_S + 5
    monkeypatch.setattr(control.time, "time", lambda: later)
    out = control.control_summary(coord)
    assert out["state"] == "mixed" and out["external_changes_24h"] == 1


async def test_room_samples_store_and_reload(hass: HomeAssistant) -> None:
    entry = await _setup(hass, {"compressor_rps_threshold": 3, "ref_indoor_c": 20.5})
    tracker = control.tracker_of(entry.runtime_data)
    tracker.report({"automation": "automation.guard", "blueprint": "learning_phase_guard"})   # no target
    tracker.report({"automation": "automation.trim", "blueprint": "damped_lwt_comfort_trim", "target": 21})
    hass.states.async_set("sensor.avg", "20.7")
    entry.runtime_data.indoor_temp_entity = "sensor.avg"
    await tracker._on_interval()
    # #642 PR 2: the outdoor temperature is the 4th value (scores the hot-water advice)
    assert tracker.state["rooms"][-1][1:3] == [20.7, 21.0] and len(tracker.state["rooms"][-1]) == 4
    del tracker.state["controllers"]["automation.trim"]["target"]
    tracker.sample_room()                     # within 30 min: not stored again
    assert len(tracker.state["rooms"]) == 1
    entry.runtime_data.data = None
    tracker.sample_room()                     # no snapshot yet: nothing
    assert len(tracker.state["rooms"]) == 1
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    again = control.tracker_of(entry.runtime_data)
    assert again is not tracker and "automation.trim" in again.state["controllers"]


async def test_unreadable_store_starts_empty(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    def _bad(data: Any) -> Any:
        raise ValueError("broken")
    monkeypatch.setattr(control.ct, "normalize", _bad)
    entry = await _setup(hass)
    tracker = control.tracker_of(entry.runtime_data)
    # A store reset must not resurrect any control history. Setup may still
    # record the first fresh prospective preview observation from the live fixture.
    state = dict(tracker.state)
    preview = state.pop(trial.STATE_KEY)
    assert state == ct.new_state()
    assert "room_temp_climate_start_stop" in preview
    for candidate in preview.values():
        assert candidate["start"] == candidate["seen"] >= tracker._started
        assert list(candidate["days"].values()) == [[int(candidate["seen"] // trial.SLOT_S)]]


async def test_discovery_arbitration_and_set_active(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    _fake_component(hass, "automation", {
        "automation.trim": "elRadix/damped_lwt_comfort_trim.yaml",
        # #663: start / stop runs with the trim; a second copy of the trim conflicts
        "automation.room": "daikin_cycle_ml/damped_lwt_comfort_trim.yaml",
        "automation.ss": "daikin_cycle_ml/room_temp_climate_start_stop.yaml",
        "automation.mine": "someone/my_own.yaml"},
        {"automation.trim": {"offset_entity": "number.hp_offset"},
         "automation.room": {"offset_entity": "number.hp_offset"}})
    _fake_component(hass, "script", {"script.sync": "elRadix/p1p2_curve_sync.yaml"})
    hass.states.async_set("automation.trim", "on")
    hass.states.async_set("automation.room", "on")
    hass.states.async_set("script.sync", "off")
    inst = control.discover_instances(hass)
    assert set(inst) == {"automation.trim", "automation.room", "automation.ss", "script.sync"}
    assert inst["automation.ss"]["enabled"] is False
    assert inst["script.sync"]["enabled"] is True and inst["automation.trim"]["since"] > 0
    tracker = control.tracker_of(entry.runtime_data)
    assert tracker.blocked() == ["automation.room"]           # trim was on first
    await _refresh(hass, entry)
    st = hass.states.get(_eid(hass, entry, "control"))
    assert st.attributes["blueprints"]["automation.room"]["verdict"] == "blocked"
    cs = hass.states.get(_eid(hass, entry, "cycle_state"))
    assert cs.attributes["automation"]["blocked"] == ["automation.room"]

    on = async_mock_service(hass, "automation", "turn_on")
    off = async_mock_service(hass, "automation", "turn_off")
    res = await hass.services.async_call(DOMAIN, "set_blueprint_active", {
        "automation": "automation.room", "active": True}, blocking=True, return_response=True)
    assert res == {"changed": ["automation.room"], "turned_off": ["automation.trim"], "blocked_by": []}
    assert off[0].data["entity_id"] == ["automation.trim"] and on[0].data["entity_id"] == "automation.room"
    res = await hass.services.async_call(DOMAIN, "set_blueprint_active", {
        "automation": "automation.room", "active": True, "turn_off_conflicting": False},
        blocking=True, return_response=True)
    assert res["turned_off"] == [] and res["blocked_by"] == ["automation.trim"]
    res = await hass.services.async_call(DOMAIN, "set_blueprint_active", {
        "automation": "automation.trim", "active": False}, blocking=True, return_response=True)
    assert res["blocked_by"] == [] and off[-1].data["entity_id"] == "automation.trim"
    res = await hass.services.async_call(DOMAIN, "set_blueprint_active", {
        "automation": "script.sync", "active": True}, blocking=True, return_response=True)
    assert res["note"] == "scripts run on demand"
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "set_blueprint_active", {
            "automation": "automation.mine", "active": True}, blocking=True, return_response=True)


async def test_services_without_a_tracker(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    entry.runtime_data.control = None
    res = await hass.services.async_call(DOMAIN, "report_action", {
        "automation": "automation.a", "blueprint": "x"}, blocking=True, return_response=True)
    assert res == {"recorded": False}
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "set_blueprint_active", {
            "automation": "automation.a", "active": True}, blocking=True, return_response=True)
    assert control.control_summary(entry.runtime_data) == {}
    assert control.control_alerts(SimpleNamespace())[0] == {
        "blueprint_manual_change": False, "blueprint_hunting": False}
    assert bs.automation_attrs(entry.runtime_data.data, entry.runtime_data)["automation"]["blocked"] == []


def test_helpers() -> None:
    assert control.value_of(None) is None
    assert control.value_of(State("number.a", "unknown")) is None
    assert control.value_of(State("climate.a", "heat", {"temperature": 2})) == "heat/2"
    assert control.value_of(State("select.a", "Always on")) == "Always on"
    assert control._call_entities({"entity_id": "a.b, c.d"}) == ["a.b", "c.d"]
    assert control._call_entities({"entity_id": ["a.b"]}) == ["a.b"]
    assert control._call_entities(None) == []


async def test_watch_refresh_and_filter(hass: HomeAssistant) -> None:
    mqtt = MockConfigEntry(domain="mqtt")
    mqtt.add_to_hass(hass)
    device_id = dr.async_get(hass).async_get_or_create(
        config_entry_id=mqtt.entry_id, identifiers={("mqtt", "test_bridge")},
    ).id
    reg = er.async_get(hass)
    source = reg.async_get_or_create("sensor", "mqtt", "hc_lwt", suggested_object_id="hc_lwt_lwt_setpoint",
                                     config_entry=mqtt, device_id=device_id).entity_id
    hass.states.async_set(source, "35")
    entry = await _setup(hass, {"source_type": "p1p2", "p1p2_prefix": "hc_", "p1p2_map": {"lw_setpoint": source}})
    tracker = control.tracker_of(entry.runtime_data)
    assert tracker._state_unsub is None and tracker._watched == frozenset()
    tracker.refresh_watch()                                       # nothing to watch: no-op
    for domain, obj in (("select", "hc_quiet_quiet_mode"), ("number", "hc_bridge_write_budget"),
                        ("climate", "hc_lwt_deviation_heating")):
        reg.async_get_or_create(domain, "mqtt", obj, suggested_object_id=obj,
                                config_entry=mqtt, device_id=device_id)
    bs._cache.clear()
    tracker.refresh_watch()
    assert tracker._watched == {"select.hc_quiet_quiet_mode", "climate.hc_lwt_deviation_heating"}
    unsub = tracker._state_unsub
    tracker.refresh_watch()
    assert tracker._state_unsub is unsub                          # unchanged: kept
    tracker.coordinator = SimpleNamespace()
    assert tracker.watched_entities() == frozenset()
    tracker.refresh_watch()                                       # nothing left: unsubscribed
    assert tracker._state_unsub is None and tracker._watched == frozenset()
    assert tracker._call_filter({"domain": "number"}) and not tracker._call_filter({"domain": "light"})


async def test_proven_hold_transition_is_exposed_and_release_clears_it(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    tracker = control.tracker_of(entry.runtime_data)
    entity = "climate.hp_room"
    _fake_component(hass, "automation", {"automation.guard": "official/mild_weather_turnover_guard.yaml"},
                    {"automation.guard": {"method": "climate", "control_entity": entity}})
    hass.states.async_set("automation.guard", "on")
    hass.states.async_set(entity, "off", context=Context(parent_id="guard-hold"))
    await hass.services.async_call(DOMAIN, "report_action", {
        "automation": "automation.guard", "blueprint": "mild_weather_turnover_guard",
        "kind": "hold", "entity": entity, "new": "off",
    }, blocking=True, context=Context(id="guard-hold"))
    marker = tracker.summary()["controllers"]["automation.guard"]["hold"]
    assert marker == {"entity": entity, "changed_ts": hass.states.get(entity).last_changed.timestamp()}
    # A lingering matching state cannot (re-)establish ownership after release.
    tracker.report({"automation": "automation.guard", "blueprint": "mild_weather_turnover_guard",
                    "kind": "release", "entity": entity, "new": "heat"})
    assert "hold" not in tracker.summary()["controllers"]["automation.guard"]


async def test_only_matching_attributed_readback_confirms_hold(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    tracker = control.tracker_of(entry.runtime_data)
    entity = "number.hp_limit"
    _fake_component(hass, "automation", {"automation.guard": "official/mild_weather_turnover_guard.yaml"},
                    {"automation.guard": {"method": "power_limit", "control_entity": entity}})
    hass.states.async_set("automation.guard", "on")
    ctx = Context()
    report = {"automation": "automation.guard", "blueprint": "mild_weather_turnover_guard",
              "kind": "hold", "entity": entity, "new": 2}
    for empty in ({}, {"entity": None}, {"new": None}):
        tracker.report({**report, **empty}, ctx if empty else None)
        assert "hold" not in tracker.summary()["controllers"]["automation.guard"]
    # Reporting the command alone, before the state appears, is not confirmation.
    tracker.report(report, ctx)
    assert "hold" not in tracker.summary()["controllers"]["automation.guard"]
    hass.states.async_set(entity, "3", context=ctx)
    hass.states.async_set(entity, "4", context=ctx)
    hass.states.async_set(entity, "2", context=Context())
    hass.states.async_set(entity, "3", context=ctx)
    hass.states.async_set(entity, "2", context=Context(parent_id=ctx.id, user_id="manual"))
    await hass.async_block_till_done()
    assert "hold" not in tracker.summary()["controllers"]["automation.guard"]
    hass.states.async_set(entity, "3.0", context=ctx)
    hass.states.async_set(entity, "2.0", context=ctx)
    await hass.async_block_till_done()
    marker = tracker.summary()["controllers"]["automation.guard"]["hold"]
    assert marker["changed_ts"] == hass.states.get(entity).last_changed.timestamp()
    hass.states.async_set(entity, "0", context=ctx)
    await hass.async_block_till_done()
    # The confirmed transition remains in history, but is no longer live.
    assert "hold" not in tracker.summary()["controllers"]["automation.guard"]
    assert tracker.state["controllers"]["automation.guard"]["hold"]["changed_ts"] == marker["changed_ts"]
