"""#646 §1: the fail-safe release on a real integration setup.

Every value a blueprint holds away from its normal setting is put back
when the blueprint is turned off or removed, Home Assistant stops, the
source goes stale, the maximum hold time passes, the integration is
removed, or on ``daikin_cycle_ml.release_control``.
"""
from __future__ import annotations

import time
from types import SimpleNamespace
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.daikin_cycle_ml import blueprint_support as bs
from custom_components.daikin_cycle_ml import control
from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.engine import control_tracker as ct
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.storage import Store
from tests.test_574_blueprint_support import _setup
from tests.test_574_control import _eid, _fake_component, _refresh

TRIM = "damped_lwt_comfort_trim"


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    bs._cache.clear()


def _clock(monkeypatch: pytest.MonkeyPatch, now: float) -> None:
    monkeypatch.setattr(control, "time", SimpleNamespace(time=lambda: now))


async def _hold(hass: HomeAssistant, **extra: Any) -> None:
    await hass.services.async_call(DOMAIN, "report_action", {
        "automation": "automation.trim", "blueprint": TRIM, "kind": "step",
        "entity": "number.hp_offset", "old": 0, "new": 2, **extra}, blocking=True)


async def test_held_value_on_the_sensor_and_released_by_the_service(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    await _hold(hass, max_hold_h=6)
    await hass.services.async_call(DOMAIN, "report_action", {
        "automation": "automation.ss", "blueprint": "room_temp_climate_start_stop", "kind": "stop",
        "entity": "climate.hp_room", "old": "heat", "new": "off", "restore": "heat/21"}, blocking=True)
    await _refresh(hass, entry)
    st = hass.states.get(_eid(hass, entry, "control"))
    held = {h["entity"]: h for h in st.attributes["held"]}
    assert held["number.hp_offset"]["normal"] == 0 and held["number.hp_offset"]["value"] == 2
    assert held["number.hp_offset"]["max_until"] is not None
    assert held["climate.hp_room"]["normal"] == "heat/21"

    calls = async_mock_service(hass, "number", "set_value")
    res = await hass.services.async_call(DOMAIN, "release_control", {"automation": "automation.trim"},
                                         blocking=True, return_response=True)
    assert res == {"released": ["number.hp_offset"], "failed": [], "held": ["climate.hp_room"]}
    assert calls[0].data == {"entity_id": "number.hp_offset", "value": 0.0}
    tracker = control.tracker_of(entry.runtime_data)
    last = tracker.state["controllers"]["automation.trim"]["actions"][-1]
    assert last["kind"] == "release" and last["reason"] == "fail-safe: service" and last["new"] == 0
    # its own write back is a reported one, not a change from outside
    hass.states.async_set("number.hp_offset", "2")
    hass.states.async_set("number.hp_offset", "0")
    await _refresh(hass, entry)
    st = hass.states.get(_eid(hass, entry, "control"))
    assert st.attributes["released"][0]["entity"] == "number.hp_offset"
    assert st.attributes["external_changes_24h"] == 0

    climate = async_mock_service(hass, "climate", "set_temperature")
    res = await hass.services.async_call(DOMAIN, "release_control", {}, blocking=True, return_response=True)
    assert res["released"] == ["climate.hp_room"] and res["held"] == []
    assert climate[0].data == {"entity_id": "climate.hp_room", "temperature": 21.0, "hvac_mode": "heat"}


async def test_failed_and_impossible_restores(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    await _hold(hass)                     # number.set_value is not there: the call fails
    await hass.services.async_call(DOMAIN, "report_action", {
        "automation": "automation.trim", "blueprint": TRIM, "kind": "hold",
        "entity": "light.lamp", "old": "on", "new": "off"}, blocking=True)
    res = await hass.services.async_call(DOMAIN, "release_control", {}, blocking=True, return_response=True)
    assert res["released"] == []
    errors = {f["entity"]: f["error"] for f in res["failed"]}
    assert errors["light.lamp"] == "no way to restore this entity"
    assert "number.hp_offset" in errors and res["held"] == ["number.hp_offset"]   # tried again later
    tracker = control.tracker_of(entry.runtime_data)
    assert await tracker.async_release([], "service") == []
    assert await control.async_restore(hass, tracker.state, ["number.gone"], "service") == []


async def test_disabled_and_removed_automation(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    entry = await _setup(hass)
    tracker = control.tracker_of(entry.runtime_data)
    calls = async_mock_service(hass, "number", "set_value")
    _fake_component(hass, "automation", {"automation.trim": f"elRadix/{TRIM}.yaml"})
    hass.states.async_set("automation.trim", "on")
    await _hold(hass)
    await tracker._on_hold_check()
    assert tracker.state["held"] and not calls                       # on: kept
    hass.states.async_set("automation.trim", "off")
    await tracker._on_hold_check()
    assert tracker.state["held"] == {} and calls[-1].data["value"] == 0.0
    assert tracker.state["released"][-1]["reason"] == "disabled"

    # removed: an automation reload removes it for a moment, so a grace first
    await _hold(hass)
    _fake_component(hass, "automation", {})
    now = time.time()
    _clock(monkeypatch, now)
    await tracker._on_hold_check()
    assert tracker.state["held"]                                     # missing, in grace
    _fake_component(hass, "automation", {"automation.trim": f"elRadix/{TRIM}.yaml"})
    hass.states.async_set("automation.trim", "on")
    await tracker._on_hold_check()
    assert tracker._missing == {}                                    # back: forgotten
    _fake_component(hass, "automation", {})
    await tracker._on_hold_check()
    _clock(monkeypatch, now + control.REMOVE_GRACE_S + 1)
    await tracker._on_hold_check()
    assert tracker.state["held"] == {} and tracker.state["released"][-1]["reason"] == "removed"
    # nothing held: the check does nothing and forgets missing owners
    tracker._missing["automation.x"] = 1.0
    assert tracker._due(now) == [] and tracker._missing == {}


async def test_script_owner_and_not_running(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    entry = await _setup(hass)
    tracker = control.tracker_of(entry.runtime_data)
    _fake_component(hass, "script", {"script.sync": "elRadix/p1p2_curve_sync.yaml"})
    hass.states.async_set("script.sync", "off")
    await hass.services.async_call(DOMAIN, "report_action", {
        "automation": "script.sync", "blueprint": "p1p2_curve_sync", "kind": "hold",
        "entity": "number.hp_offset", "old": 0, "new": 1}, blocking=True)
    assert tracker._due(time.time()) == []          # a script is not "off" between runs
    monkeypatch.setattr(type(hass), "is_running", property(lambda self: False))
    tracker._missing.clear()
    assert tracker._due(time.time()) == [] and tracker._missing == {}   # starting: not judged


async def test_source_stale_releases_after_two_checks(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    entry = await _setup(hass)
    tracker = control.tracker_of(entry.runtime_data)
    calls = async_mock_service(hass, "number", "set_value")
    assert tracker._source_stale() in (True, False)                # the real check runs
    _fake_component(hass, "automation", {"automation.trim": f"elRadix/{TRIM}.yaml"})
    hass.states.async_set("automation.trim", "on")
    await _hold(hass)
    monkeypatch.setattr(tracker, "_source_stale", lambda: True)
    await tracker._on_hold_check()
    assert tracker.state["held"] and tracker._stale_checks == 1
    await tracker._on_hold_check()
    assert tracker.state["held"] == {} and calls and tracker._stale_checks == 0
    assert tracker.state["released"][-1]["reason"] == "source_stale"
    await tracker._on_hold_check()                                 # nothing held
    assert tracker._stale_checks == 0
    entry.runtime_data.data = None
    monkeypatch.undo()
    assert tracker._source_stale() is False


async def test_max_hold_time(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    entry = await _setup(hass)
    tracker = control.tracker_of(entry.runtime_data)
    async_mock_service(hass, "number", "set_value")
    _fake_component(hass, "automation", {"automation.trim": f"elRadix/{TRIM}.yaml"})
    hass.states.async_set("automation.trim", "on")
    await _hold(hass, max_hold_h=1)
    _clock(monkeypatch, time.time() + 3601)
    await tracker._on_hold_check()
    assert tracker.state["held"] == {} and tracker.state["released"][-1]["reason"] == "max_time"


async def test_shutdown_releases_everything(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    tracker = control.tracker_of(entry.runtime_data)
    calls = async_mock_service(hass, "number", "set_value")
    await _hold(hass)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done()
    assert calls and tracker.state["held"] == {} and tracker._stop_unsub is None
    assert tracker.state["released"][-1]["reason"] == "shutdown"
    await tracker.async_unload()                                   # the fired listener is not removed again


async def test_a_person_takes_a_held_value_over(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    tracker = control.tracker_of(entry.runtime_data)
    await _hold(hass)
    tracker.refresh_watch()
    async_mock_service(hass, "number", "set_value")
    await hass.services.async_call("number", "set_value", {"entity_id": "number.hp_offset", "value": 1},
                                   blocking=True, context=Context(user_id="u1"))
    assert tracker.state["held"] == {}


async def test_removing_the_integration_releases(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    calls = async_mock_service(hass, "number", "set_value")
    await _hold(hass)
    await control.tracker_of(entry.runtime_data).async_unload()   # stored with the held value
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert calls and calls[-1].data == {"entity_id": "number.hp_offset", "value": 0.0}
    # #1639: all is put back, so its log goes along
    store = Store(hass, control.STORE_VERSION, f"{DOMAIN}.control_{entry.entry_id}")
    assert await store.async_load() is None


async def test_removal_keeps_the_log_of_what_it_could_not_put_back(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    async_mock_service(hass, "number", "set_value", raise_exception=HomeAssistantError("offline"))
    await _hold(hass)
    await control.tracker_of(entry.runtime_data).async_unload()
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    left = await Store(hass, control.STORE_VERSION, f"{DOMAIN}.control_{entry.entry_id}").async_load()
    assert left is not None and left["released"][-1]["reason"] == "uninstall"


async def test_release_without_a_store(hass: HomeAssistant) -> None:
    # nothing held: nothing to save
    assert await control.async_release_removed_entry(hass, "no_such_entry") == []


async def test_unreadable_store_on_removal(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    def _bad(data: Any) -> Any:
        raise ValueError("broken")
    monkeypatch.setattr(control.ct, "normalize", _bad)
    assert await control.async_release_removed_entry(hass, "x") == []


async def test_release_service_without_a_tracker(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    entry.runtime_data.control = None
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "release_control", {}, blocking=True, return_response=True)
    assert ct.new_state()["held"] == {}


async def test_diagnostics_section(hass: HomeAssistant) -> None:
    from custom_components.daikin_cycle_ml.diagnostics import (
        _control_hold_snapshot,
        async_get_config_entry_diagnostics,
    )
    entry = await _setup(hass)
    await _hold(hass)
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["control_hold"]["held"][0]["entity"] == "number.hp_offset"
    entry.runtime_data.control = None
    assert _control_hold_snapshot(entry.runtime_data) is None
