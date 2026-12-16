"""Replay an installed Smart Hot Water 1.1.4 copy against the legacy controller."""

import shutil
import time
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml import control
from custom_components.daikin_cycle_ml.engine import control_hold
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.setup import async_setup_component
from tests.test_574_blueprints import HASS, _automation_attrs, _run, _stop
from tests.test_1012_card_settings_persistence import _install, real_reload  # noqa: F401

_ARCHIVE = Path(__file__).parent / "fixtures" / "legacy_blueprints" / "smart_hot_water_1_1_4.yaml"
_SHA = "c532d68ed8cd30f88d57e97895fc5d529a3070a6f152e974b4be0f10751ae37d"
_TANK = "number.nc0_dhw_target"
_DCM = "sensor.nc0_dhw_cycle"
_CONTROL = "sensor.nc0_dhw_control"
_OWNER = "automation.bp"
_BLUEPRINT = "smart_hot_water"


@HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize(
    ("method", "visible_target", "should_restore"),
    [
        ("target", "54", True), ("target", "55", False), ("target", "49", False),
        ("performance", "performance", True), ("performance", "quiet", False),
        ("performance", "eco", False),
    ],
    ids=[
        "still-held", "different-external-value", "original-visible-without-held-readback",
        "performance-held", "performance-external", "performance-original-visible",
    ],
)
async def test_archived_dhw_releases_only_matching_owned_target_after_reload(
    hass: HomeAssistant, freezer: Any, method: str, visible_target: str, should_restore: bool,
) -> None:
    freezer.move_to("2026-12-14 12:01:30+00:00")
    assert sha256(_ARCHIVE.read_bytes()).hexdigest() == _SHA
    dest = Path(hass.config.config_dir) / "blueprints" / "automation" / "daikin_cycle_ml"
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(_ARCHIVE, dest / "smart_hot_water.yaml")

    performance = method == "performance"
    entity = "water_heater.nc0_dhw_mode" if performance else _TANK
    old, active = ("eco", "performance") if performance else (49, 54)
    entry = await _install(hass, "nc0_historical_dhw")
    sibling = None
    attempts: list[dict[str, Any]] = []

    @callback
    def capture_release(event: Event) -> None:
        if event.data["domain"] == "daikin_cycle_ml" and event.data["service"] == "write_dhw_control":
            attempts.append(dict(event.data["service_data"]))

    unsubscribe = hass.bus.async_listen(EVENT_CALL_SERVICE, capture_release)
    started = False
    try:
        before = control.tracker_of(entry.runtime_data)
        assert before is not None
        entity_attrs = (
            {"operation_list": ["eco", "performance", "quiet"], "temperature": 51}
            if performance else {"min": 35, "max": 60, "step": 1, "unit_of_measurement": "°C"}
        )
        hass.states.async_set(entity, visible_target, entity_attrs)
        now = time.time()
        control_hold.register(
            before.state, now=now, automation=_OWNER, blueprint=_BLUEPRINT,
            kind="hold", entity=entity, old=old, new=active, restore=old, max_hold_h=2,
        )
        before.state["held"][entity].update(dhw_method=method, dhw_dispatched=True)
        original = dict(before.state["held"][entity])
        number_calls = async_mock_service(hass, "number", "set_value")
        mode_calls = async_mock_service(hass, "water_heater", "set_operation_mode")
        temperature_calls = async_mock_service(hass, "water_heater", "set_temperature")
        writes = mode_calls if performance else number_calls

        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        current = control.tracker_of(entry.runtime_data)
        assert current is not None and current is not before
        assert current.state["held"][entity] == original
        assert not number_calls and not mode_calls and not temperature_calls

        attrs = _automation_attrs(automation={"dhw_boost": {"want": False}})
        attrs["configured_entry_id"] = entry.entry_id
        if performance:
            attrs["controls"]["onecta"] = {"dhw": entity}
        else:
            attrs["controls"]["espaltherma_v2"] = {"dhw_target": entity}
        attrs["entity_map"]["sensor"]["control"] = _CONTROL
        hass.states.async_set(_DCM, "idle", attrs)
        hass.states.async_set(_CONTROL, "ok", {
            **control_hold.view(current.state, now),
            "act_gate": {_OWNER: {"allowed": False}},
        })
        started = await async_setup_component(hass, "automation", {"automation": {
            "id": "bp", "alias": "bp",
            "use_blueprint": {
                "path": "daikin_cycle_ml/smart_hot_water.yaml",
                "input": {"dcm_sensor": _DCM, "strategy": "extra", "run_mode": "advise"},
            },
        }})
        assert started
        await hass.async_block_till_done()
        assert control.discover_instances(hass)[_OWNER]["source_entry_id"] == entry.entry_id

        if performance:
            sibling = await _install(hass, "nc0_historical_dhw_sibling")
            sibling_tracker = control.tracker_of(sibling.runtime_data)
            assert sibling_tracker is not None
            sibling_runtime = sibling.runtime_data
            sibling_entity = "water_heater.nc0_dhw_sibling"
            hass.states.async_set(sibling_entity, "performance", entity_attrs)
            control_hold.register(
                sibling_tracker.state, now=now, automation=_OWNER, blueprint=_BLUEPRINT,
                kind="hold", entity=sibling_entity, old=old, new=active, restore=old, max_hold_h=2,
            )
            sibling_tracker.state["held"][sibling_entity].update(dhw_method=method, dhw_dispatched=True)
            sibling_hold = dict(sibling_tracker.state["held"][sibling_entity])
            for entry_id, target, request_method in (
                (entry.entry_id, entity, "temperature"),
                (sibling.entry_id, sibling_entity, method),
            ):
                declined = await hass.services.async_call(
                    "daikin_cycle_ml", "write_dhw_control", {
                        "entry_id": entry_id, "automation": _OWNER, "blueprint": _BLUEPRINT,
                        "entity": target, "method": request_method, "operation": "release",
                    }, blocking=True, return_response=True,
                )
                assert declined == {"applied": False}
            await hass.async_block_till_done()
            assert len(attempts) == 2
            assert not number_calls and not mode_calls and not temperature_calls
            assert current.state["held"][entity] == original
            assert sibling_tracker.state["held"][sibling_entity] == sibling_hold
            attempts.clear()

        assert not attempts
        await _run(hass)
        await hass.async_block_till_done()
        assert attempts
        for request in attempts:
            assert (
                request["entry_id"], request["automation"], request["entity"],
                request["method"], request["operation"], request["version"],
            ) == (entry.entry_id, _OWNER, entity, method, "release", "1.1.4")
        if should_restore:
            [restore] = writes
            expected = {"operation_mode": "eco"} if performance else {"value": 49.0}
            assert dict(restore.data) == {"entity_id": entity, **expected}
            assert entity not in current.state["held"]
            last = current.state["controllers"][_OWNER]["actions"][-1]
            assert last["kind"] == "release"
            assert current.state["controllers"][_OWNER]["version"] == "1.1.4"
        else:
            assert not writes
            assert current.state["held"][entity] == original
        if performance:
            if should_restore:
                # Replay the archive while its fixture control view still shows the hold.
                # The real handler no longer owns it, so it must not repeat the restore.
                first_attempts = len(attempts)
                await _run(hass)
                await hass.async_block_till_done()
                assert len(attempts) > first_attempts and len(mode_calls) == 1
            assert not temperature_calls and not number_calls
            assert sibling.runtime_data is sibling_runtime
            assert sibling_tracker.state["held"][sibling_entity] == sibling_hold
            assert hass.states.get(sibling_entity).state == "performance"
        else:
            assert not temperature_calls and not mode_calls
        assert hass.states.get(entity).state == visible_target
    finally:
        try:
            if started:
                await _stop(hass)
        finally:
            unsubscribe()
            if sibling is not None:
                assert await hass.config_entries.async_unload(sibling.entry_id)
            assert await hass.config_entries.async_unload(entry.entry_id)
            await hass.async_block_till_done()
