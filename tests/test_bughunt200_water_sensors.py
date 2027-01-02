"""R181–200: temperature provenance, recorder repair and operation cutoff."""
from datetime import UTC, datetime
from types import SimpleNamespace

import aiosqlite

from custom_components.daikin_cycle_ml import defrost_capture as capture
from custom_components.daikin_cycle_ml import dhw_history_repair as repair
from custom_components.daikin_cycle_ml import dhw_probe_display as probes
from custom_components.daikin_cycle_ml import dhw_usage as usage
from custom_components.daikin_cycle_ml.const import (
    ATTR_DEFROST_OPERATION,
    ATTR_DHW_TANK_TEMP,
    ATTR_INV_FREQUENCY_RPS,
    ATTR_OPERATION_MODE,
)
from custom_components.daikin_cycle_ml.engine import dhw_tank as tank
from custom_components.daikin_cycle_ml.storage import dhw_samples as samples
from homeassistant.components.recorder import history
from homeassistant.helpers import recorder as rec
from tests.test_defrost_capture import _inputs, _registry, _state


class _Recorder:
    async def async_add_executor_job(self, fn, *args):
        return fn(*args)


async def test_recorder_reads_historical_temperature_units(hass, monkeypatch):
    eid = "sensor.r5t"
    hass.config.components.add("recorder")
    times = (60, 120, 180, 240)
    attrs = ({"unit_of_measurement": "°F"}, {"unit_of_measurement": "kWh"},
             {"unit_of_measurement": "°C", "restored": True}, {})
    values = ("122", "50", "50", "42")
    states = [SimpleNamespace(state=value, attributes=attr, last_updated=datetime.fromtimestamp(ts, UTC))
              for ts, attr, value in zip(times, attrs, values, strict=True)]

    def changes(*args):
        assert args[5] is False
        return {eid: states}

    monkeypatch.setattr(rec, "get_instance", lambda _h: _Recorder())
    monkeypatch.setattr(history, "state_changes_during_period", changes)
    assert await usage._recorder_points(hass, eid, False, 0, 300) == [
        (60, 50.0), (120, None), (180, None), (240, 42.0)]


async def test_live_tank_uses_celsius_and_rejects_restored_or_unrecognized_value(hass):
    eid = "sensor.r5t"
    hass.states.async_set(eid, "122", {"unit_of_measurement": "°F"})
    snap = SimpleNamespace(attrs={ATTR_DHW_TANK_TEMP: 50}, source_entity_ids=(eid,),
                           last_sample_ts=hass.states.get(eid).last_updated.timestamp())
    tracker = usage.DhwUsage(hass, SimpleNamespace(data=snap))
    assert tracker._tank_measurement() == (50, snap.last_sample_ts)
    for attrs in ({"unit_of_measurement": "kWh"}, {"unit_of_measurement": "°C", "restored": True}):
        hass.states.async_set(eid, "50", attrs)
        assert tracker._tank_measurement() == (50, None)


async def test_paired_probe_cannot_borrow_secondary_from_a_newer_report(hass, monkeypatch):
    eid = "sensor.tank"
    tracker = usage.DhwUsage(hass, SimpleNamespace())
    hass.states.async_set(eid, "online", {"Unit model": "ETVX12S23EJ6V", probes.SECOND_ATTRIBUTE: 49})
    monkeypatch.setattr(usage, "latest_source_report", lambda *_: 60.0)
    result = tracker._paired_probe_validation(60.0, 40.0, 0.0, eid, "tank", {})
    assert "pending" not in result
    result = tracker._paired_probe_validation(60.0, 40.0, 60.0, eid, "tank", {})
    assert result["pending"]["group"] == 1


def test_history_repair_a_report_cannot_certify_multiple_held_minutes(monkeypatch):
    monkeypatch.setattr(repair.dt_, "draws", lambda *_: [{"onset_ts": 120}])
    rows = [(120.0, 50.0, 0), (180.0, 50.0, 0), (240.0, 50.0, 0)]
    assert repair.mark_reported(rows, [(119.0, 50.0)], 230) == [
        (120.0, 50.0, tank.OBSERVED), (180.0, 50.0, 0), (240.0, 50.0, 0)]


def test_resample_never_rounds_requested_start_back_before_the_window():
    assert usage.resample([(0.0, 50.0)], [], 90.0, 210.0) == [(120.0, 50.0, 0), (180.0, 50.0, 0)]


async def test_restoring_recorder_observation_replaces_hourly_provenance():
    async with aiosqlite.connect(":memory:") as conn:
        await samples.migrate_v36(conn)
        await samples.insert(conn, [(60, 40, tank.HOURLY | tank.HEATING), (120, 41, tank.OBSERVED),
                                    (180, 42, tank.HOURLY | tank.OBSERVED)])
        await samples.restore_history(conn, [(60, 50, tank.OBSERVED), (120, 51, 0), (180, 52, 0)])
        assert await samples.fetch(conn, 0) == [
            (60, 50, tank.HEATING | tank.OBSERVED), (120, 41, tank.OBSERVED), (180, 52, 0)]


async def test_hourly_observed_flags_do_not_protect_frozen_reconstructed_history():
    async with aiosqlite.connect(":memory:") as conn:
        await samples.migrate_v36(conn)
        await samples.insert(conn, [(60*i, 50, tank.HOURLY | tank.OBSERVED) for i in range(13)]
                             + [(780, 49, tank.OBSERVED)])
        assert await samples.unobserved_span(conn) == (0, 720)
        assert await samples.drop_frozen(conn, 720) == 13
        assert await samples.fetch(conn, 0) == [(780, 49, tank.OBSERVED)]


PRIMARY = "sensor.espaltherma_dhw_tank_temp_r5t"
SECOND = "sensor.espaltherma_2nd_domestic_hot_water_temperature"
MODEL = "sensor.espaltherma_unit_model"


async def test_companion_and_layout_require_matching_registered_config_entry(hass, monkeypatch):
    def entry(eid, entry_id):
        return SimpleNamespace(entity_id=eid, device_id="shared", platform="mqtt",
                               config_entry_id=entry_id, disabled_by=None)

    rows = {PRIMARY: entry(PRIMARY, "a"), SECOND: entry(SECOND, "b"), MODEL: entry(MODEL, "b")}
    monkeypatch.setattr(probes.er, "async_get", lambda _h: SimpleNamespace(async_get=rows.get))
    monkeypatch.setattr(probes.er, "async_entries_for_device", lambda *_: list(rows.values()))
    hass.states.async_set(PRIMARY, "40")
    hass.states.async_set(SECOND, "51", {"unit_of_measurement": "°C"})
    hass.states.async_set(MODEL, "ETVX12S23EJ6V")
    assert probes.companion(hass, PRIMARY) is None
    assert not probes.documented_layout(hass, PRIMARY)
    rows[SECOND].config_entry_id = rows[MODEL].config_entry_id = "a"
    assert probes.companion(hass, PRIMARY)["temp_c"] == 51
    assert probes.documented_layout(hass, PRIMARY)


async def test_companion_without_device_rejects_registered_platform_mismatch(hass, monkeypatch):
    rows = {eid: SimpleNamespace(entity_id=eid, device_id=None, platform=platform,
                                  config_entry_id="a", disabled_by=None)
            for eid, platform in ((PRIMARY, "mqtt"), (SECOND, "template"), (MODEL, "template"))}
    monkeypatch.setattr(probes.er, "async_get", lambda _h: SimpleNamespace(async_get=rows.get))
    hass.states.async_set(PRIMARY, "40")
    hass.states.async_set(SECOND, "51", {"unit_of_measurement": "°C"})
    hass.states.async_set(MODEL, "ETVX12S23EJ6V")
    assert probes.companion(hass, PRIMARY) is None
    assert not probes.documented_layout(hass, PRIMARY)


async def test_restored_secondary_is_not_a_measured_companion(hass):
    hass.states.async_set(PRIMARY, "40")
    hass.states.async_set(SECOND, "51", {"unit_of_measurement": "°C", "restored": True})
    assert probes.companion(hass, PRIMARY) == {"temp_c": None, "reported_ts": None}
    hass.states.async_set(MODEL, "ETVX12S23EJ6V", {"restored": True})
    assert not probes.documented_layout(hass, PRIMARY)


def test_defrost_evidence_never_borrows_a_hydraulic_report_after_the_operation_cutoff(monkeypatch):
    coord, snap, raw, meter = _inputs()
    coord.individual_prefix = "sensor.espaltherma_"
    roles = {label: f"sensor.espaltherma_role_{i}" for i, label in enumerate(raw.attributes)}
    coord.hass.states = {eid: _state(500, eid, snap.attrs[label], {}) for label, eid in roles.items()}
    for role in (ATTR_INV_FREQUENCY_RPS, ATTR_DEFROST_OPERATION, ATTR_OPERATION_MODE):
        coord.hass.states[roles[role]].last_reported = datetime.fromtimestamp(480, UTC)
    _registry(monkeypatch, coord, coord.hass.states)
    obs = capture._observe(coord, snap, None, roles, meter, {})
    assert obs and obs.ts == 480 and obs.thermal_kw is None
    # A meter on its own clock is normally the newer one: 20 s counts, more than a minute apart does not.
    assert obs.electric_w == 800
    meter.last_reported = datetime.fromtimestamp(419, UTC)
    assert capture._observe(coord, snap, None, roles, meter, {}).electric_w is None
    meter.last_reported = datetime.fromtimestamp(480, UTC)
    assert capture._observe(coord, snap, None, roles, meter, {}).electric_w == 800


def test_restored_heat_pump_and_meter_are_not_defrost_evidence():
    coord, snap, raw, meter = _inputs()
    meter.attributes["restored"] = True
    obs = capture._observe(coord, snap, raw, {}, meter, {})
    assert obs and obs.electric_w is None
    raw.attributes["restored"] = True
    assert capture._observe(coord, snap, raw, {}, meter, {}) is None


async def test_restored_combined_history_is_not_a_tank_report(hass, monkeypatch):
    eid = "sensor.tank"
    hass.config.components.add("recorder")
    state = SimpleNamespace(state="online", attributes={ATTR_DHW_TANK_TEMP: 50, "restored": True},
                            last_updated=datetime.fromtimestamp(60, UTC))
    monkeypatch.setattr(rec, "get_instance", lambda _h: _Recorder())
    monkeypatch.setattr(history, "get_significant_states", lambda *a, **k: {eid: [state]})
    assert await usage._recorder_points(hass, eid, True, 0, 120) == [(60, None)]
