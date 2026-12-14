"""Automatic telemetry must not combine different P1/P2 bridges."""
from __future__ import annotations

import pytest

from custom_components.daikin_cycle_ml.const import CONF_P1P2_MAP, CONF_P1P2_PREFIX, DOMAIN
from custom_components.daikin_cycle_ml import async_setup_entry
from custom_components.daikin_cycle_ml.engine import p1p2
from tests.test_512_p1p2_e2e import _entry, _teardown

FIXTURE = {
    "binary_sensor.a_mode_climate_heating": "on",
    "binary_sensor.a_mode_defrost_active": "off",
    "sensor.a_sensors_temperature_outside": "4",
    "sensor.b_sensors_temperature_outside_unit": "9",
    "sensor.b_sensors_flow": "16",
}


async def test_setup_only_suggests_roles_from_the_selected_bridge(hass):
    for eid, value in FIXTURE.items():
        hass.states.async_set(eid, value)
    flow = hass.config_entries.flow
    info = await flow.async_init(DOMAIN, context={"source": "user"})
    result = await flow.async_configure(info["flow_id"], {"source_type": "p1p2"})
    assert result["step_id"] == "p1p2_map"
    markers = {key.schema: key for key in result["data_schema"].schema}
    assert markers["outdoor"].description == {"suggested_value": "sensor.a_sensors_temperature_outside"}
    assert not markers["flow"].description
    assert "sensor.b_" not in result["description_placeholders"]["preview"]
    result = await flow.async_configure(info["flow_id"], {
        "op_heating": "binary_sensor.a_mode_climate_heating",
        "defrost": "binary_sensor.a_mode_defrost_active",
        "outdoor": "sensor.a_sensors_temperature_outside",
    })
    assert result["errors"]["flow"] == "p1p2_role_required"
    flow.async_abort(info["flow_id"])


@pytest.mark.parametrize("configured", [None, "retired_", ""])
async def test_runtime_keeps_selected_bridge_and_exposes_gaps(hass, configured):
    for eid, value in FIXTURE.items():
        hass.states.async_set(eid, value)
    hass.states.async_set("sensor.sensors_temperature_outside", "1")
    hass.states.async_set("sensor.a_fieldsettings_9_09_delta_t", "5")
    hass.states.async_set("sensor.b_fieldsettings_9_09_delta_t", "8")
    hass.states.async_set("sensor.a_nested_fieldsettings_9_09_delta_t", "11")
    hass.states.async_set("sensor.fieldsettings_9_09_delta_t", "6")
    settings = {} if configured is None else {CONF_P1P2_PREFIX: configured}
    entry = _entry(hass, "p1p2_isolate", "epra12eav3", settings)
    try:
        assert await async_setup_entry(hass, entry)
        coord = entry.runtime_data
        res = coord._read_p1p2(1000)
        assert "flow" in res.unmapped
        expected = 4 if configured is None else 1 if configured == "" else None
        assert res.values.get("outdoor") == expected
        if configured is None:
            assert coord.installer_settings["target_dt"] == 5
            for eid in list(FIXTURE):
                if ".a_" in eid:
                    hass.states.async_remove(eid)
            assert not coord._read_p1p2(1700).values
        elif configured == "":
            assert coord.installer_settings["target_dt"] == 6
        else:
            assert coord.installer_settings == {}
    finally:
        await _teardown(hass, entry)


async def test_explicit_saved_cross_prefix_map_is_not_rewritten(hass):
    for eid, value in FIXTURE.items():
        hass.states.async_set(eid, value)
    mapping = {"outdoor": "sensor.a_sensors_temperature_outside", "flow": "sensor.b_sensors_flow"}
    entry = _entry(hass, "p1p2_custom_map", "epra12eav3", {CONF_P1P2_MAP: mapping, CONF_P1P2_PREFIX: "a_"})
    try:
        assert await async_setup_entry(hass, entry)
        coord = entry.runtime_data
        assert coord._read_p1p2(1000).values == {"outdoor": 4.0, "flow": 16.0}
        assert dict(entry.data[CONF_P1P2_MAP]) == mapping
    finally:
        await _teardown(hass, entry)


def test_select_before_alias_ranking_and_handle_prefixless_or_qualified():
    extra = ["sensor.a_sensors_temperature_outside_unit", "sensor.sensors_flow"]
    ids = list(FIXTURE) + extra
    auto = p1p2.detect(ids)
    assert auto.prefix == "a_"
    assert auto.mapping["outdoor"] == "sensor.a_sensors_temperature_outside_unit"
    assert "flow" in auto.missing_required and "flow" not in auto.mapping
    assert p1p2.detect(ids, "").mapping == {"flow": "sensor.sensors_flow"}
    assert p1p2.detect(ids, "sensor.b_").mapping["flow"] == "sensor.b_sensors_flow"
    missing = p1p2.detect(ids, "retired_")
    assert missing.prefix == "retired_" and missing.mapping == {}
    assert "op_heating" in missing.missing_required and "flow" in missing.missing_required

def test_alias_duplicates_do_not_outvote_bridge_with_more_distinct_roles():
    crowded = [
        "sensor.a_sensors_temperature_outside", "sensor.a_sensors_temperature_outside_unit",
        "binary_sensor.a_mode_climate_heating", "binary_sensor.a_mode_defrost_active",
        "sensor.a_sensors_flow", "binary_sensor.a_mode_compressor",
    ]
    better = [
        "sensor.b_sensors_temperature_outside", "binary_sensor.b_mode_climate_heating",
        "binary_sensor.b_mode_defrost_active", "sensor.b_sensors_flow",
        "binary_sensor.b_mode_compressor", "sensor.b_sensors_temperature_r4t_return_water",
    ]
    first = p1p2.detect(crowded + better)
    second = p1p2.detect(reversed(crowded + better))
    assert first.prefix == second.prefix == "b_"
    assert first.mapping == second.mapping
