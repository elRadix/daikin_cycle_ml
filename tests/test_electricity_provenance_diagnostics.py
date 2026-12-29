"""Exercise the actual diagnostics export without changing energy accounting."""
import json
from dataclasses import replace
from time import time

import pytest

from custom_components.daikin_cycle_ml.const import ATTR_BUH_STEP1, SOURCE_TYPE_MONOLITHIC
from custom_components.daikin_cycle_ml.coordinator import DataSnapshot
from custom_components.daikin_cycle_ml.diagnostics import async_get_config_entry_diagnostics
from tests.test_diagnostics import _coord, _entry

MAIN = "sensor.main_meter"
BACKUP = "sensor.backup_meter"
SOURCE = "sensor.pump_source"


def _snapshot(hass, **changes):
    hass.states.async_set(SOURCE, "ok")
    now = time()
    return replace(DataSnapshot(last_sample_ts=now, last_success_ts=now, source_entity_ids=(SOURCE,),
                                electrical_power_source="inverter_estimated_v1", electrical_power_w=1800), **changes)


def _entry_for(snap, primary=None, backup=None):
    coord = _coord(snap=snap)
    coord.power_sensor = primary
    coord.buh_power_sensor = backup
    coord.source_entity = SOURCE
    coord.source_type = SOURCE_TYPE_MONOLITHIC
    return _entry(coord=coord)


def _meter(hass, eid, value, unit="W", device_class="power"):
    hass.states.async_set(eid, value, {"unit_of_measurement": unit, "device_class": device_class})


@pytest.mark.parametrize(("source", "method"), [
    ("inverter_estimated_v1", "inverter_current_estimate"),
    ("espaltherma_v2_stats", "backend_reported_estimate"),
])
async def test_no_meters_reports_backend_method_and_separate_step_estimate(hass, source, method):
    snap = _snapshot(hass, electrical_power_source=source, attrs={ATTR_BUH_STEP1: "ON"})
    out = await async_get_config_entry_diagnostics(hass, _entry_for(snap))
    provenance = out["electricity_provenance"]
    assert provenance["selected_electrical_power"] == {"method": method, "status": "estimated", "watts": 1800}
    assert provenance["primary_meter"] == provenance["backup_heater_meter"] == {
        "status": "not_configured", "watts": None}
    assert provenance["backup_heater_basis"] == "step_rating_estimate"
    assert provenance["day_meter_coverage"] == "not_established_by_current_power"
    assert "matched_interval_not_established" in provenance["comparison_limitations"]
    assert out["entry"]["options"]["notify_service"] == "**REDACTED**"
    assert "power_meter" in out["coordinator"]


async def test_distinct_meter_receipts_zero_and_kilowatt_conversion(hass):
    _meter(hass, MAIN, "1.8", "kW")
    _meter(hass, BACKUP, "0")
    snap = _snapshot(hass, electrical_power_source="power_meter")
    p = (await async_get_config_entry_diagnostics(hass, _entry_for(snap, MAIN, BACKUP)))["electricity_provenance"]
    assert p["selected_electrical_power"] == {"method": "configured_power_meter", "status": "meter_path", "watts": 1800}
    assert p["primary_meter"] == {"status": "reported_power", "watts": 1800}
    assert p["backup_heater_meter"] == {"status": "reported_power", "watts": 0}
    assert p["backup_heater_basis"] == "configured_power_meter"
    assert "physical_meter_boundary_unverified" in p["comparison_limitations"]
    assert p["day_meter_coverage"] == "not_established_by_current_power"


@pytest.mark.parametrize(("value", "unit", "device_class", "status"), [
    ("unknown", "W", "power", "unavailable"),
    ("15", "kWh", "energy", "invalid_power_reading"),
    ("nan", "W", "power", "invalid_power_reading"),
    ("-200", "W", "power", "invalid_power_reading"),
    ("bad", "W", "power", "invalid_power_reading"),
])
async def test_bad_configured_meter_keeps_estimate_distinct(hass, value, unit, device_class, status):
    _meter(hass, MAIN, value, unit, device_class)
    snap = _snapshot(hass, electrical_power_source="power_meter")
    p = (await async_get_config_entry_diagnostics(hass, _entry_for(snap, MAIN)))["electricity_provenance"]
    assert p["primary_meter"] == {"status": status, "watts": None}
    assert p["selected_electrical_power"]["status"] == "meter_receipt_unverified"
    assert p["selected_electrical_power"]["watts"] is None
    assert p["backup_heater_basis"] == "unknown"


async def test_stale_meter_and_snapshot_not_current(hass, freezer):
    _meter(hass, MAIN, "1000")
    _meter(hass, BACKUP, "0")
    snap = _snapshot(hass, electrical_power_source="power_meter")
    freezer.tick(121)
    p = (await async_get_config_entry_diagnostics(hass, _entry_for(snap, MAIN, BACKUP)))["electricity_provenance"]
    assert p["primary_meter"] == p["backup_heater_meter"] == {"status": "stale_or_future_receipt", "watts": None}
    assert p["selected_electrical_power"]["status"] == "held_or_stale_snapshot"
    assert p["selected_electrical_power"]["watts"] is None
    assert p["backup_heater_basis"] == "unknown"


async def test_same_meter_not_independent_and_entry_scope(hass):
    _meter(hass, MAIN, "1000")
    _meter(hass, BACKUP, "2222")
    snap = _snapshot(hass, electrical_power_source="power_meter")
    a = (await async_get_config_entry_diagnostics(hass, _entry_for(snap, MAIN, MAIN)))["electricity_provenance"]
    b = (await async_get_config_entry_diagnostics(hass, _entry_for(snap, BACKUP)))["electricity_provenance"]
    assert a["backup_heater_meter"] == {"status": "same_entity_as_primary", "watts": None}
    assert a["backup_heater_basis"] == "unknown"
    assert a["primary_meter"]["watts"] == 1000 and b["primary_meter"]["watts"] == 2222
    assert "2222" not in json.dumps(a)
    assert MAIN not in json.dumps(a) and BACKUP not in json.dumps(a)


@pytest.mark.parametrize("changes", [
    {"report_hold": "repeated_report"}, {"retained_individual": True},
    {"hydraulics_source_unavailable": True}, {"source_entity_ids": None},
])
async def test_held_or_source_unbound_snapshot_not_promoted(hass, changes):
    snap = _snapshot(hass, **changes)
    p = (await async_get_config_entry_diagnostics(hass, _entry_for(snap)))["electricity_provenance"]
    assert p["selected_electrical_power"]["status"] == "held_or_stale_snapshot"
    assert p["selected_electrical_power"]["watts"] is None


@pytest.mark.parametrize("changes", [{"electrical_power_source": "none"},
                                     {"electrical_power_w": None}, {"electrical_power_w": float("inf")},
                                     {"electrical_power_w": 10**500}])
async def test_unknown_or_invalid_selected_value_is_unavailable(hass, changes):
    p = (await async_get_config_entry_diagnostics(hass, _entry_for(_snapshot(hass, **changes))))["electricity_provenance"]
    assert p["selected_electrical_power"]["status"] == "unavailable"
    assert p["selected_electrical_power"]["watts"] is None


async def test_backend_receipts_do_not_override_selected_method(hass):
    _meter(hass, MAIN, "0")
    snap = _snapshot(hass, electrical_power_source="espaltherma_v2_stats")
    p = (await async_get_config_entry_diagnostics(hass, _entry_for(snap, MAIN)))["electricity_provenance"]
    assert p["primary_meter"] == {"status": "reported_power", "watts": 0}
    assert p["selected_electrical_power"]["status"] == "estimated"
    assert p["selected_electrical_power"]["watts"] == 1800


async def test_split_source_with_partial_receipts_withholds_selected_power(hass):
    snap = _snapshot(hass, source_entity_ids=(SOURCE, "sensor.missing_second_source"))
    p = (await async_get_config_entry_diagnostics(hass, _entry_for(snap)))["electricity_provenance"]
    assert p["selected_electrical_power"]["status"] == "held_or_stale_snapshot"
    assert p["day_meter_coverage"] == "not_established_by_current_power"


async def test_missing_role_and_unrecognized_backend_are_not_measured(hass):
    snap = _snapshot(hass, electrical_power_source="private-unrecognized-backend")
    p = (await async_get_config_entry_diagnostics(hass, _entry_for(snap, MAIN, BACKUP)))["electricity_provenance"]
    assert p["primary_meter"] == p["backup_heater_meter"] == {"status": "unavailable", "watts": None}
    assert p["selected_electrical_power"] == {"method": "unknown", "status": "unavailable", "watts": None}
    assert "private-unrecognized-backend" not in json.dumps(p)
