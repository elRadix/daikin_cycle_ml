"""Restart readings and public control telemetry (#1690, #1691)."""
from types import SimpleNamespace

import pytest

from custom_components.daikin_cycle_ml import sensor
from custom_components.daikin_cycle_ml.blueprint_support import live_flags
from custom_components.daikin_cycle_ml.engine.native_heat_plan import Frame, room_release
from tests.test_1679_restart_room import ATTRS, RULES, release


@pytest.mark.parametrize("held, recovered", [(40.8, 21.79), (56, 22.19)])
def test_startup_order_and_restored_placeholders(hass, held, recovered):
    room, target = "sensor.test_ground", "climate.test_target"
    c = SimpleNamespace(hass=hass, indoor_temp_entity=None,
                        options={"indoor_temp_sensor": room, "room_setpoint_entity": target})
    snapshot = SimpleNamespace(attrs=ATTRS, state="idle", mode="dhw")
    hass.states.async_set(target, "heat", {"temperature": 21.5})
    assert live_flags(snapshot, c)["room_c"] is None
    c.indoor_temp_entity = room
    for value, attrs in [("20", {"restored": True}), ("unavailable", {}), ("unknown", {})]:
        hass.states.async_set(room, value, attrs)
        auto = live_flags(snapshot, c)
        assert auto["room_c"] is None and release(auto) == "sensor"
        cold = Frame("entry", "main", 1, 1, 1, auto["room_c"], 1.0, False, 0,
                     False, False, False, True, 21.5, minute=1230)
        assert room_release(cold, RULES, held * 60) == "frost"
    hass.states.async_set(room, str(recovered))
    assert release(live_flags(snapshot, c)) == ""
    hass.states.async_set(target, "heat", {"temperature": 25, "restored": True})
    assert release(live_flags(snapshot, c)) == "sensor"
    hass.states.async_set(target, "heat", {"temperature": 21.5})
    hass.states.async_set(room, "20")
    assert release(live_flags(snapshot, c)) == "demand"


@pytest.mark.parametrize("legacy, phase, mode, expected", [
    ("external", "holding", "act", "external"),
    ("blueprint", "sending", "act", "blueprint"),
    ("mixed", "holding", "act", "mixed"),
    ("manual", "holding", "act", "native"),
    ("manual", "waiting_readback", "act", "native_wait"),
    ("manual", "idle", "act", "native_ready"),
    ("manual", "idle", "advise", "manual"),
])
def test_control_state_does_not_change_permissions(monkeypatch, legacy, phase, mode, expected):
    native = {"functions": {"room": phase}, "function_modes": {"room": mode}}
    summary = {"state": legacy, "native_control": native, "act_gate": {"example": {"allowed": False}}}
    monkeypatch.setattr(sensor, "control_summary", lambda _: summary)
    assert sensor._value_control(None, None) == expected
    attrs = sensor._attrs_control(None, None)
    assert attrs["legacy_state"] == summary["state"] == legacy
    assert attrs["readiness_scope"] == "blueprints"
    assert not attrs["act_gate"]["example"]["allowed"]


def test_control_attributes_take_one_fresh_summary_per_read(monkeypatch):
    from unittest.mock import Mock

    summary = Mock(side_effect=[
        {"state": "manual", "native_control": {"functions": {"room": "holding"}}},
        {"state": "external"},
        {},
    ])
    monkeypatch.setattr(sensor, "control_summary", summary)
    entity = object.__new__(sensor.DaikinCycleMLLargeSensor)
    entity._key = "control"
    entity._attr_fn = sensor._attrs_control
    entity._value_fn = sensor._value_control
    entity.coordinator = SimpleNamespace()
    monkeypatch.setattr(entity, "snapshot", lambda: SimpleNamespace(report_hold=None))
    first = entity.extra_state_attributes
    assert summary.call_count == 1
    assert first["legacy_state"] == "manual" and "reason_unknown" not in first
    assert entity.extra_state_attributes["legacy_state"] == "external"
    assert entity.extra_state_attributes["reason_unknown"]
    assert summary.call_count == 3
