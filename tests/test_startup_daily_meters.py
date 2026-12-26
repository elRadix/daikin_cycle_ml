"""One partial startup snapshot must not reset a Recorder meter."""
from datetime import timedelta
from types import SimpleNamespace

import pytest
from homeassistant.core import State

from custom_components.daikin_cycle_ml import sensor
from custom_components.daikin_cycle_ml.coordinator import DataSnapshot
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
    snap = DataSnapshot(attrs={}, report_hold=None, state="running", cycle_start_ts=clock.timestamp()-600)
    coord = SimpleNamespace(data=snap, last_attrs={}, runtime_snapshot={"buh_total_s": 539},
                            hass=SimpleNamespace(config=SimpleNamespace(time_zone="UTC")))
    spec = next(row for row in sensor.SENSOR_DEFS if row["key"] == key)
    def new_meter():
        # This is the entity class registered by async_setup_entry for daily meters.
        meter = sensor.DaikinCycleMLDailyMeterSensor.__new__(sensor.DaikinCycleMLDailyMeterSensor)
        meter.coordinator, meter._key, meter._value_fn = coord, key, spec["value_fn"]
        meter._attr_fn = spec["attr_fn"]
        return meter

    entity = new_meter()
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
    assert entity.extra_state_attributes["reason_unknown"] == "native_daily_meter_missing"
    assert entity.extra_state_attributes["source"] == "native_missing"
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
    assert entity.native_value is None  # Counterless complete frame still cannot replace the selected source.
    assert new_meter().native_value is not None  # A separate v1-only installation still computes.
    # A true new HA day releases the old authority even on the same entity.
    clock += timedelta(days=1)
    snap.cycle_start_ts = clock.timestamp() - 600
    snap.last_sample_ts = snap.last_success_ts = clock.timestamp()
    assert entity.native_value is not None
    assert entity.extra_state_attributes["source"] == "computed"
    snap.report_hold = "partial_source"
    other = sensor.DaikinCycleMLSensor.__new__(sensor.DaikinCycleMLSensor)
    other.coordinator, other._key, other._value_fn = coord, "cycles_today", lambda *_: 2
    assert other.native_value == 2
