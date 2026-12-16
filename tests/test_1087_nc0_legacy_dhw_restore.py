"""Replay an installed Smart Hot Water 1.1.4 copy against the legacy controller."""

import shutil
import time
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml import control
from custom_components.daikin_cycle_ml.engine import control_hold
from tests.test_1012_card_settings_persistence import _install, real_reload  # noqa: F401
from tests.test_574_blueprints import HASS, _automation_attrs, _run, _stop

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
    ("visible_target", "should_restore"),
    [("54", True), ("55", False), ("49", False)],
    ids=["still-held", "different-external-value", "original-visible-without-held-readback"],
)
async def test_archived_dhw_releases_only_matching_owned_target_after_reload(
    hass: HomeAssistant, freezer: Any, visible_target: str, should_restore: bool,
) -> None:
    freezer.move_to("2026-12-14 12:01:30+00:00")
    assert sha256(_ARCHIVE.read_bytes()).hexdigest() == _SHA
    dest = Path(hass.config.config_dir) / "blueprints" / "automation" / "daikin_cycle_ml"
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(_ARCHIVE, dest / "smart_hot_water.yaml")

    entry = await _install(hass, "nc0_historical_dhw")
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
        hass.states.async_set(
            _TANK, visible_target, {"min": 35, "max": 60, "step": 1, "unit_of_measurement": "°C"},
        )
        now = time.time()
        control_hold.register(
            before.state, now=now, automation=_OWNER, blueprint=_BLUEPRINT,
            kind="hold", entity=_TANK, old=49, new=54, restore=49, max_hold_h=2,
        )
        before.state["held"][_TANK].update(dhw_method="target", dhw_dispatched=True)
        original = dict(before.state["held"][_TANK])
        writes = async_mock_service(hass, "number", "set_value")

        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        current = control.tracker_of(entry.runtime_data)
        assert current is not None and current is not before
        assert current.state["held"][_TANK] == original
        assert not writes

        attrs = _automation_attrs(automation={"dhw_boost": {"want": False}})
        attrs["configured_entry_id"] = entry.entry_id
        attrs["controls"]["espaltherma_v2"] = {"dhw_target": _TANK}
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

        assert not attempts
        await _run(hass)
        await hass.async_block_till_done()
        assert attempts
        for request in attempts:
            assert (
                request["entry_id"], request["automation"], request["entity"],
                request["method"], request["operation"], request["version"],
            ) == (entry.entry_id, _OWNER, _TANK, "target", "release", "1.1.4")
        if should_restore:
            [restore] = writes
            assert dict(restore.data) == {"entity_id": _TANK, "value": 49.0}
            assert _TANK not in current.state["held"]
            last = current.state["controllers"][_OWNER]["actions"][-1]
            assert last["kind"] == "release"
            assert current.state["controllers"][_OWNER]["version"] == "1.1.4"
        else:
            assert not writes
            assert current.state["held"][_TANK] == original
        assert hass.states.get(_TANK).state == visible_target
    finally:
        try:
            if started:
                await _stop(hass)
        finally:
            unsubscribe()
            assert await hass.config_entries.async_unload(entry.entry_id)
            await hass.async_block_till_done()
