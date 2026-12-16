"""An installed pre-dispatch DHW release is distinct from new advice."""

from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest

from custom_components.daikin_cycle_ml.const import DOMAIN
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import Event, HomeAssistant, callback
from tests import test_574_blueprints as blueprint

_ARCHIVE = Path(__file__).parent / "fixtures" / "legacy_blueprints" / "smart_hot_water_1_1_2"
_SHA = "b972d2ee4b0a97f0b2379a9a2af0caf45a828cc29e62ee677c386100fc6a7c89"
_NAME = "smart_hot_water.yaml"
_TANK = "number.nc0_archived_dhw_target"
_PEAK = "sensor.nc0_archived_peak"
_CONTROL = "sensor.dcm_control"
_OWNER = "automation.bp"


@blueprint.HASS
@pytest.mark.parametrize(
    ("owned_hold", "peak_limit"), [(True, 0), (False, 0), (False, 1)],
    ids=["existing-hold", "advise-zero-limit", "advise-positive-limit"],
)
async def test_beta2_direct_dhw_release_is_not_new_control(
    hass: HomeAssistant, tmp_path: Path, freezer: Any,
    monkeypatch: pytest.MonkeyPatch, owned_hold: bool, peak_limit: int,
) -> None:
    artifact = _ARCHIVE / "automation" / "daikin_cycle_ml" / _NAME
    assert sha256(artifact.read_bytes()).hexdigest() == _SHA
    monkeypatch.setattr(blueprint, "BP_ROOT", _ARCHIVE)
    freezer.move_to("2026-12-14 12:01:30+00:00")
    hass.states.async_set(_TANK, "54" if owned_hold else "49", {"min": 35, "max": 60})
    hass.states.async_set(_PEAK, "4", {"unit_of_measurement": "kW"})
    plan: dict[str, Any] = {"want": False, "reason": "tank_hot"} if owned_hold else {
        "want": True, "target_c": 54,
        "boost": {"start": "13:00", "reheat": "05:00", "text": "Planned boost"},
    }
    attrs = blueprint._automation_attrs(automation={"dhw_boost": plan})
    attrs["entity_map"]["sensor"]["control"] = _CONTROL
    hold = {
        "entity": _TANK, "automation": _OWNER, "blueprint": "smart_hot_water",
        "kind": "hold", "normal": 49, "value": 54,
    }
    hass.states.async_set(_CONTROL, "ok", {
        "held": [hold] if owned_hold else [], "act_gate": {_OWNER: {"allowed": False}},
    })
    dispatcher_calls: list[Event] = []

    @callback
    def capture(event: Event) -> None:
        if event.data["domain"] == DOMAIN and event.data["service"] == "write_dhw_control":
            dispatcher_calls.append(event)

    unsubscribe = hass.bus.async_listen(EVENT_CALL_SERVICE, capture)
    try:
        calls = await blueprint._setup(hass, tmp_path, _NAME, {
            "strategy": "extra", "method": "notify", "temp_entity": _TANK,
            "peak_sensor": _PEAK, "peak_limit_kw": peak_limit, "notify_changes": False,
        }, attrs)
        try:
            assert not calls["number.set_value"]
            await blueprint._run(hass)
            [report] = calls["daikin_cycle_ml.report_action"]
            assert report.data["version"] == "1.1.2"
            if owned_hold:
                [request] = calls["number.set_value"]
                assert dict(request.data) == {"entity_id": [_TANK], "value": 49.0}
                assert report.data["kind"] == "release" and report.data["entity"] == _TANK
                assert hass.states.get(_TANK).state == "54"  # mocked call, no readback
            else:
                assert not calls["number.set_value"]
                assert report.data["kind"] == "advice" and report.data["ask"] is False
                assert report.data["action"] == "Boost the hot water at 13:00 before the 05:00 reheat"
                assert ("Demand" in report.data["why"]) is (peak_limit > 0)
            assert not dispatcher_calls
            assert not calls["water_heater.set_temperature"] and not calls["switch.turn_on"]
            assert not calls["daikin_cycle_ml.notify"]
            assert hass.states.get(_OWNER).state == "on"
        finally:
            await blueprint._stop(hass)
    finally:
        unsubscribe()
