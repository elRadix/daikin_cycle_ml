"""Replay staggered EPRA reports with only allowlisted telemetry."""
import pytest

from custom_components.daikin_cycle_ml import const as k
from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator
from custom_components.daikin_cycle_ml.sensor import _attrs_thermal_power_live, _value_thermal_power_live
from tests.test_v2_flap_recovery_e2e import _full_attrs
from tests.test_v2_ha_lifecycle_e2e import _make_entry, _patch_platforms, _set_v2_entities, _teardown


@pytest.mark.parametrize("source", [k.SOURCE_TYPE_AUTO, k.SOURCE_TYPE_INDIVIDUAL])
async def test_staggered_display(hass, freezer, source):
    _patch_platforms(hass)
    entry = _make_entry(hass, "display", source)
    c = DaikinCycleMLCoordinator(hass, entry)
    c.power_sensor = "sensor.replay_meter"
    try:
        # Rounded ages from a split stream with a separate electrical meter.
        _set_v2_entities(hass, {**_full_attrs(), k.ATTR_INV_FREQUENCY_RPS: 19,
                                k.ATTR_LW_SETPOINT: 30.9, k.V2_STATS_KEY: 0.53})
        freezer.tick(59)
        _set_v2_entities(hass, {k.ATTR_FLOW_SENSOR: 17.4, k.ATTR_OUTDOOR_AIR_R1T: 8.1})
        freezer.tick(61)
        _set_v2_entities(hass, {k.ATTR_LEAVING_WATER_BEFORE_BUH: 29.6,
                                k.ATTR_LEAVING_WATER_AFTER_BUH: 29.6,
                                k.ATTR_INLET_WATER_R4T: 27, k.V2_STATS_HEAT_KEY: 3.15})
        freezer.tick(7)
        hass.states.async_set(c.power_sensor, "529.08", {"unit_of_measurement": "W"})
        # Complete but unlinked composite must never override the selected device.
        composite = {**_full_attrs(), k.ATTR_INV_FREQUENCY_RPS: 16,
                     k.ATTR_LEAVING_WATER_BEFORE_BUH: 28.5, k.ATTR_LEAVING_WATER_AFTER_BUH: 28.5,
                     k.ATTR_INLET_WATER_R4T: 26, k.ATTR_FLOW_SENSOR: 17,
                     k.ATTR_LW_SETPOINT: 30.9, k.V2_STATS_KEY: 0.48, k.V2_STATS_HEAT_KEY: 2.96}
        hass.states.async_set("sensor.althermasensors", "Online", composite)
        snap = c.data = await c._async_update_data()
        assert not snap.errors and snap.report_hold == "reports_out_of_window"
        attrs = _attrs_thermal_power_live(snap, c)
        assert {k: v[0] for k, v in attrs["display_readings"].items()} == {
            "input_power_w": 529.08, "input_flow_lmin": 17.4, "lwt_c": 29.6,
            "return_c": 27, "outdoor_c": 8.1,
        }
        assert attrs["hydraulics_source_unavailable"] and attrs["heat_arrival_sample"] is None
        assert _value_thermal_power_live(snap, c) is None and snap.cop is None
        freezer.tick(30)
        _set_v2_entities(hass, {k.ATTR_INV_FREQUENCY_RPS: 16})
        snap = c.data = await c._async_update_data()
        assert snap.display_readings["input_rps"][0] == 16 and snap.cop is None
        freezer.tick(121)
        snap = c.data = await c._async_update_data()
        assert not snap.errors and snap.report_hold and not snap.display_readings
        assert not any(row["el"] for row in c.energy_snapshot.values())
        _set_v2_entities(hass, composite)
        hass.states.async_set(c.power_sensor, "480", {"unit_of_measurement": "W"})
        snap = await c._async_update_data()
        assert not snap.errors and not snap.report_hold
        assert _attrs_thermal_power_live(snap, c)["input_rps"] == 16
    finally:
        await _teardown(hass, entry)


@pytest.mark.parametrize("bridge", [False, True])
async def test_live_frame(hass, bridge):
    from tests.test_512_p1p2_e2e import _load

    _patch_platforms(hass)
    entry = _make_entry(hass, "frame", k.SOURCE_TYPE_P1P2 if bridge else k.SOURCE_TYPE_MONOLITHIC)
    c = DaikinCycleMLCoordinator(hass, entry)
    try:
        if bridge:
            _load(hass, "epra12eav3_bridge0")
        else:
            frame = {**_full_attrs(), k.ATTR_INV_FREQUENCY_RPS: 16,
                     k.ATTR_LEAVING_WATER_BEFORE_BUH: 28.5, k.ATTR_LEAVING_WATER_AFTER_BUH: 28.5,
                     k.ATTR_INLET_WATER_R4T: 26, k.ATTR_FLOW_SENSOR: 17,
                     k.ATTR_LW_SETPOINT: 30.9, k.V2_STATS_KEY: 0.48, k.V2_STATS_HEAT_KEY: 2.96}
            frame.pop(k.ATTR_OUTDOOR_AIR_R1T)
            frame["R1T-Outdoor air temp."] = 8.1
            hass.states.async_set("sensor.althermasensors", "Online", frame)
        snap = await c._async_update_data()
        assert not snap.errors and not snap.report_hold
        attrs = _attrs_thermal_power_live(snap, c)
        assert attrs["input_rps"] > 0 and attrs["input_flow_lmin"] > 0
        assert attrs["lwt_c"] > attrs["return_c"]
        assert attrs["input_power_w"] == pytest.approx(1242 if bridge else 480)
        if not bridge:
            assert attrs["input_rps"] == 16 and attrs["outdoor_c"] == 8.1
    finally:
        await _teardown(hass, entry)


def test_card_display():
    import shutil
    import subprocess
    from pathlib import Path

    if shutil.which("node"):
        subprocess.run(["node", str(Path(__file__).with_name("live_display.cjs"))], check=True)
