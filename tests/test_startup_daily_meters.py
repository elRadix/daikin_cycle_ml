"""One partial startup snapshot must not reset a Recorder meter."""
from datetime import timedelta
from types import SimpleNamespace

import pytest
from homeassistant.core import State

from custom_components.daikin_cycle_ml import sensor
from tests.test_1505_unpaired_recorder_scope import DAY, ENTITY, _real_compiled_sum


@pytest.mark.parametrize(("key", "field", "native", "expected"), [
    ("compressor_starts_today", "Stats: Compressor starts today", 7, 7),
    ("runtime_compressor_today", "Stats: Compressor run today (min)", 600, 36000),
    ("runtime_buh_today", "Stats: Backup heater today (min)", 9, 540),
])
def test_partial_startup_meter(monkeypatch, key, field, native, expected):
    clock = DAY + timedelta(hours=18)
    monkeypatch.setattr(sensor, "_now", lambda: clock.timestamp())
    monkeypatch.setattr(sensor, "_starts_today", lambda *_: [(clock.timestamp()-600, "heating")])
    snap = SimpleNamespace(attrs={}, report_hold=None, state="running", cycle_start_ts=clock.timestamp()-600)
    coord = SimpleNamespace(data=snap, last_attrs={}, runtime_snapshot={"buh_total_s": 539},
                            hass=SimpleNamespace(config=SimpleNamespace(time_zone="UTC")))
    spec = next(row for row in sensor.SENSOR_DEFS if row["key"] == key)
    entity = sensor.DaikinCycleMLSensor.__new__(sensor.DaikinCycleMLSensor)
    entity.coordinator, entity._key, entity._value_fn = coord, key, spec["value_fn"]
    entity._attr_fn = lambda *_: {}
    states = []

    def record():
        value = entity.native_value
        states.append(State(ENTITY, "unknown" if value is None else str(value),
                            {"state_class": "total_increasing"},
                            last_updated=clock + timedelta(seconds=len(states)*30)))
        return value

    snap.attrs = {field: native}
    assert record() == expected
    snap.attrs = {"partial": True}
    snap.report_hold = "partial_source"
    assert record() is None
    assert entity.extra_state_attributes["reason_unknown"] == "partial_source"
    snap.report_hold = "missing_source"
    assert record() is None
    snap.attrs = {field: native}
    snap.report_hold = "partial_source"
    assert record() == expected
    snap.report_hold = None
    assert record() == expected
    assert _real_compiled_sum(monkeypatch, states) == 0
    if key == "compressor_starts_today":
        reset = State(ENTITY, "1", {"state_class": "total_increasing"}, last_updated=states[1].last_updated)
        assert _real_compiled_sum(monkeypatch, [states[0], reset, states[-1]]) == 7
    snap.attrs = {}
    assert entity.native_value is not None  # Complete v1 observations still compute.
    snap.report_hold = "partial_source"
    entity._key = "cycles_today"
    entity._value_fn = lambda *_: 2
    assert entity.native_value == 2
