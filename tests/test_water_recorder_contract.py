"""Regression through the shared Home Assistant recorder consumers."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from homeassistant.components.recorder import history
from homeassistant.helpers import recorder as rec

from custom_components.daikin_cycle_ml import dhw_usage
from custom_components.daikin_cycle_ml.dhw_room_tracker import DhwRoom
from custom_components.daikin_cycle_ml.dhw_sources import RunSources


class _Recorder:
    async def async_add_executor_job(self, fn, *args):
        return fn(*args)


def _history(hass, monkeypatch, entity, rows):
    hass.config.components.add("recorder")
    states = [SimpleNamespace(state=str(value), attributes={"unit_of_measurement": unit},
                              last_updated=datetime.fromtimestamp(ts, UTC))
              for ts, value, unit in rows]
    monkeypatch.setattr(rec, "get_instance", lambda _h: _Recorder())
    monkeypatch.setattr(history, "state_changes_during_period", lambda *_a: {entity: states})


async def test_real_recorder_energy_unit_attribution(hass, monkeypatch):
    eid = "sensor.hp"
    hass.states.async_set(eid, "11", {"unit_of_measurement": "kWh"})
    _history(hass, monkeypatch, eid, [(0, 10, "kWh"), (600, 11, "kWh")])
    source = RunSources(SimpleNamespace(hass=hass))
    steps, known = await source._meter(eid, 0, 600, 600)
    assert known and steps == [(0, 600, 1)]


async def test_real_recorder_room_fahrenheit_normalized_once(hass, monkeypatch):
    eid = "sensor.room"
    hass.states.async_set(eid, "68", {"unit_of_measurement": "°F"})
    _history(hass, monkeypatch, eid, [(0, 68, "°F"), (60, 69.8, "°F")])
    tracker = DhwRoom(hass, SimpleNamespace(), dhw_usage._recorder_points)
    await tracker._load(eid, 120)
    assert tracker.points == [(0, 20.0), (60, pytest.approx(21.0))]


async def test_real_recorder_energy_uses_historical_units_and_rejects_bad_rows(hass, monkeypatch):
    eid = "sensor.hp"
    hass.states.async_set(eid, "11", {"unit_of_measurement": "kWh"})
    _history(hass, monkeypatch, eid, [(0, 10000, "Wh"), (600, 11, "kWh"), (700, 42, "W"),
                                     (800, "unknown", "kWh"), (900, 12, 4), (1000, "nan", "kWh")])
    assert await dhw_usage._recorder_points(hass, eid, False, 0, 1000, energy_unit="kWh") == [
        (0, 10.0), (600, 11.0), (700, None), (800, None), (900, None), (1000, None)]
