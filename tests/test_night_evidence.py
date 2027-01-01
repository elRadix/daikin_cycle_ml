"""Deterministic counter, power and Recorder boundary cases."""
import math
from datetime import UTC, datetime
from types import SimpleNamespace as NS

from custom_components.daikin_cycle_ml.engine.night_evidence import analyse, reconcile
from custom_components.daikin_cycle_ml.night_report import report, trace


def test_disagreement_and_resets():
    rows = dict(unit=[(0, 40), (15, math.nan), (25, 40), (60, 41)],
                compressor_running=[(0, 0), (60, 1)],
                compressor_starts_today=[(0, 0), (60, 4)],
                buh_w=[(0, 0), (60, 3000), (300, 0)], buh_kwh=[(0, 0), (360, 0.1)])
    out = reconcile(rows, 0, 3600)
    assert out["confirmed_starts"] == 1 and out["native_excess"] == 3
    assert reconcile(dict(rows, defrost_active=[(0, 1)]), 0, 3600)["buh_steps_starting_in_defrost"] == 1
    assert out["buh_difference_kwh"] == 0.1 and out["unit_interrupted"]
    for bad in ([(0, 2), (60, 1)], [(0, 2), (1, math.nan), (90, 2)], [(0, 1), (1, math.nan)]):
        assert reconcile(dict(rows, unit=bad), 0, 3600)["confirmed_starts"] is None
    assert reconcile({}, 0, 3600)["buh_difference_kwh"] is None


def test_heater_starts_during_defrost():
    def count(power):
        rows = {"defrost_active": [(-20, 1), (50, 0), (70, 1)], "buh_w": power}
        return reconcile(rows, 0, 100)["buh_steps_starting_in_defrost"]

    assert count([(0, 0), (10, 3000), (20, 3000), (30, 6000), (40, 0)]) == 1
    assert count([(0, 0), (10, 3000), (20, 0), (70, 6000)]) == 2
    assert count([(-15, 0), (-10, 3000), (10, 0), (50, 3000), (70, 6000)]) == 0
    assert count([(0, 3000), (10, math.nan), (20, 3000), (30, 0)]) == 0


def test_equipment_events():
    axis = list(range(0, 300 * 96, 300))
    def constant(v):
        return [(0, v)]
    rows = dict(heating_active=constant(1), dhw_active=constant(0),
                defrost_active=[(t, int(i in [15, 35, 55, 94])) for i, t in enumerate(axis)],
                offset=[(0, 1), (70 * 300, 2)],
                lwt=[(t, 32 if i < 6 else 28) for i, t in enumerate(axis)],
                rps=[(t, 32 if i < 3 else 18) for i, t in enumerate(axis)])
    result = analyse(rows, 0, 96 * 300)
    assert not result["control_authority"]
    assert result["lead_minutes"]["median"] == 15
    assert result["offset_unchanged_during_drop"] == [True]
    assert result["recent_disturbances"] == ["defrost_active"]
    assert analyse({}, 0, 0)["modulation_times"] == []


def point(state, **attrs):
    return NS(state=state, attributes=attrs, last_updated=datetime(2026, 12, 1, tzinfo=UTC))


def test_units_and_missing_data():
    assert not trace("buh_w", [point("1", unit_of_measurement="kW")])
    assert not trace("unit", [point("nan")])
    assert not trace("unit", [point("x")])
    assert trace("defrost_active", [point("off")])[0][1] == 0
    lost = trace("unit", [point("unknown")])
    assert len(lost[0]) == 2 and reconcile({"unit": lost}, 0, 3600)["unit_delta"] is None


async def test_report(hass, monkeypatch):
    from homeassistant.components.recorder import history
    from homeassistant.helpers import entity_registry as er
    from homeassistant.helpers import label_registry as lr
    from homeassistant.helpers import recorder

    registry = er.async_get(hass)
    for name in ("dcm_abc_unit", "dcm_abc_buh_w", "dcm_abc_r0", "dcm_abc_f0", "other"):
        lr.async_get(hass).async_create(name)
    e = registry.async_get_or_create("sensor", "test", "one")
    assert (await report(hass, "abc"))["status"] == "unbound_or_no_recorder"
    registry.async_update_entity(e.entity_id, labels={"dcm_abc_unit", "dcm_abc_buh_w"})
    assert (await report(hass, "abc"))["status"] == "ambiguous_binding"
    registry.async_update_entity(e.entity_id, labels={"dcm_abc_unit", "other"})
    monkeypatch.setattr(hass.config, "components", hass.config.components | {"recorder"})
    monkeypatch.setattr(recorder, "get_instance", lambda _: hass)
    for domain, suffix in (("climate", "r0"), ("fan", "f0")):
        extra = registry.async_get_or_create(domain, "test", suffix)
        registry.async_update_entity(extra.entity_id, labels={"dcm_abc_" + suffix})
    queries = []

    def read(_hass, start, end, ids, **kwargs):
        queries.append(ids)
        return {}

    monkeypatch.setattr(history, "get_significant_states", read)
    assert (await report(hass, "abc"))["missing"] == ["unit"]

    assert queries == [[e.entity_id]]

    def fail(*args, **kwargs):
        raise RuntimeError("offline")

    monkeypatch.setattr(history, "get_significant_states", fail)
    assert (await report(hass, "abc"))["status"] == "history_unavailable"


def test_short_disturbances_between_grid_points():
    for key in ("defrost_active", "dhw_active"):
        rows = dict(heating_active=[(0, 1)], defrost_active=[(0, 0)], dhw_active=[(0, 0)],
                    lwt=[(0, 35), (900, 35), (1800, 31)], rps=[(0, 32), (900, 32), (1800, 20)])
        assert analyse(rows, 0, 1900)["modulation_warning"]
        rows[key] = [(0, 0), (1260, 1), (1300, 1), (1440, 0)]
        result = analyse(rows, 0, 1900)
        assert result["event_counts"][key] == 1
        assert result["recent_disturbances"] == [key]
        assert not result["modulation_warning"] and not result["modulation_times"]
        rows[key] = [(-1, 0), (0, 1), (5, 0), (10, 1), (15, 0), (1820, 1), (1850, 0), (1910, 1)]
        result = analyse(rows, 0, 1900)
        assert result["event_counts"][key] == 3 and not result["modulation_warning"]
        assert analyse(rows, 1, 1801)["event_counts"][key] == 1
        rows[key] = [(0, 0), (1260, math.nan), (1440, 0)]
        result = analyse(rows, 0, 1900)
        assert result["event_counts"][key] == 0 and not result["modulation_times"]
        rows[key] = [(0, 0), (300, 1), (400, 0)]
        assert analyse(rows, 0, 1900)["modulation_warning"]
        assert not analyse(rows, 0, 1900)["modulation_times"]


async def test_midnight_meter_edges_preserve_previous_state(hass, monkeypatch):
    from datetime import timedelta
    from homeassistant.components.recorder import history
    from homeassistant.core import State
    from homeassistant.helpers import entity_registry as er
    from homeassistant.helpers import label_registry as lr
    from homeassistant.helpers import recorder
    from homeassistant.util import dt as dt_util

    registry = er.async_get(hass)
    midnight = datetime(2027, 1, 1, tzinfo=UTC)
    now = midnight + timedelta(minutes=10)
    monkeypatch.setattr(dt_util, "now", lambda: now)
    data = {}

    def channel(key, values, domain="sensor", **attrs):
        label = lr.async_get(hass).async_create("dcm_abc_" + key)
        entry = registry.async_get_or_create(domain, "test", key)
        registry.async_update_entity(entry.entity_id, labels={label.label_id})
        states = [State(entry.entity_id, str(value), attrs,
                        last_updated=midnight + timedelta(seconds=seconds))
                  for seconds, value in values]
        data[entry.entity_id] = states
        return states

    power = channel("buh_w", [(-30, 0), (0, 3000), (300, 0)],
                    unit_of_measurement="W")
    channel("defrost_active", [(-30, "on")], domain="binary_sensor")
    channel("compressor_running", [(-30, "off"), (0, "on"), (300, "off")],
            domain="binary_sensor")
    channel("unit", [(-30, 40), (0, 41), (300, 41)])
    native = channel("compressor_starts_today", [(-30, 5), (0, 0), (300, 1)])
    monkeypatch.setattr(hass.config, "components", hass.config.components | {"recorder"})
    monkeypatch.setattr(recorder, "get_instance", lambda _: hass)
    monkeypatch.setattr(history, "get_significant_states", lambda *a, **k: data)
    actual = (await report(hass, "abc"))["meters"]
    assert actual["buh_steps_starting_in_defrost"] == 1
    assert actual["buh_reported_power_kwh"] == 0.25
    assert actual["confirmed_starts"] == 1 and actual["native_delta"] == 1
    assert actual["native_excess"] == 0
    # A heater already active before midnight is not a new midnight start.
    power[0] = State(power[0].entity_id, "3000", {"unit_of_measurement": "W"},
                     last_updated=midnight - timedelta(seconds=30))
    actual = (await report(hass, "abc"))["meters"]
    assert actual["buh_steps_starting_in_defrost"] == 0
    assert actual["buh_reported_power_kwh"] == 0.25
    # Without a recorded daily reset, an already nonzero value exactly at
    # midnight is no more reliable than an already nonzero value moments later.
    for seconds in (0, 1):
        native[1] = State(native[1].entity_id, "1",
                          last_updated=midnight + timedelta(seconds=seconds))
        actual = (await report(hass, "abc"))["meters"]
        assert actual["confirmed_starts"] == 1
        assert actual["native_delta"] is None and actual["native_excess"] is None
        assert actual["buh_reported_power_kwh"] == 0.25
