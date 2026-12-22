"""#533: P1/P2 feedback of an EDLA04E2V3 install (no backup heater).

Replay of the reported entry: the setup told to leave a field empty for a
part the unit does not have, so BUH step 1 / 2 were left empty; R2T is not
fitted (the bridge reads -127.996 °C) and R1T is the leaving water. The
integration still reported three missing values with an ESPAltherma repair,
the Device step offered only the ESPAltherma source types, and the source
showed as "?". The map, values and options come from the diagnostics.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import config_flow_p1p2 as p1
from custom_components.daikin_cycle_ml import diagnostics as diag
from custom_components.daikin_cycle_ml.const import (
    ATTR_LEAVING_WATER_AFTER_BUH,
    ATTR_LEAVING_WATER_BEFORE_BUH,
    CONF_P1P2_MAP,
    CONF_P1P2_PREFIX,
    CONF_SOURCE_TYPE,
    DOMAIN,
    SOURCE_TYPE_P1P2,
)
from custom_components.daikin_cycle_ml.engine import p1p2

# the saved map of the reported entry (no buh1 / buh2: left empty in the setup)
MAP = {
    "op_heating": "binary_sensor.bridge0_mode_climate_heating",
    "threeway_valve": "binary_sensor.bridge0_dhw_valve_dhw_tank",
    "defrost": "binary_sensor.bridge0_mode_defrost_active",
    "compressor_hz": "sensor.bridge0_mode_compressor_rpm",
    "leaving_r2t": "sensor.bridge0_sensors_temperature_r2t_leaving_water",
    "leaving_r1t": "sensor.bridge0_sensors_temperature_r1t_hp2gas_water",
    "inlet_r4t": "sensor.bridge0_sensors_temperature_r4t_return_water",
    "outdoor": "sensor.bridge0_sensors_temperature_outside_unit",
    "flow": "sensor.bridge0_sensors_flow",
    "pump": "binary_sensor.bridge0_mode_circulation_pump",
    "lw_setpoint": "sensor.bridge0_lwt_lwt_setpoint",
    "dhw_tank": "sensor.bridge0_dhw_temperature_r5t_dhw_tank",
    "room_temp": "sensor.bridge0_sensors_temperature_room",
    "buh_power": "sensor.bridge0_power_consumption_buh",
}
STATES = {
    "binary_sensor.bridge0_mode_climate_heating": "on",
    "binary_sensor.bridge0_dhw_valve_dhw_tank": "off",
    "binary_sensor.bridge0_mode_defrost_active": "off",
    "sensor.bridge0_mode_compressor_rpm": "8.0",
    "sensor.bridge0_sensors_temperature_r2t_leaving_water": "-127.996",
    "sensor.bridge0_sensors_temperature_r1t_hp2gas_water": "29.531",
    "sensor.bridge0_sensors_temperature_r4t_return_water": "26.438",
    "sensor.bridge0_sensors_temperature_outside_unit": "9.0",
    "sensor.bridge0_sensors_temperature_outside": "7.531",
    "sensor.bridge0_sensors_flow": "6.9",
    "binary_sensor.bridge0_mode_circulation_pump": "on",
    "sensor.bridge0_lwt_lwt_setpoint": "29.0",
    "sensor.bridge0_dhw_temperature_r5t_dhw_tank": "64.172",
    "sensor.bridge0_sensors_temperature_room": "18.797",
    "sensor.bridge0_power_consumption_buh": "0.0",
}
DATA = {CONF_SOURCE_TYPE: SOURCE_TYPE_P1P2, CONF_P1P2_MAP: MAP, CONF_P1P2_PREFIX: "bridge0_", "model": "edla04ev3"}


def test_no_missing_values_without_backup_heater():
    res = p1p2.resolve(MAP, STATES.get)
    # before: ["Leaving water temp. after BUH (R2T)", "BUH Step1", "BUH Step2"]
    assert res.missing_required == []
    assert res.unmapped == []
    assert res.rejected["leaving_r2t"] == "not fitted (the bridge reads -127.996 °C)"
    assert res.attrs[ATTR_LEAVING_WATER_BEFORE_BUH] == 29.531
    assert ATTR_LEAVING_WATER_AFTER_BUH not in res.attrs


def test_still_missing_when_mapped_or_without_r1t():
    # a backup heater mapped but not read is still missing
    res = p1p2.resolve({**MAP, "buh1": "binary_sensor.bridge0_mode_buh"}, STATES.get)
    assert res.missing_required == ["BUH Step1"]
    # no leaving water at all: R2T missing
    no_r1t = {k: v for k, v in MAP.items() if k != "leaving_r1t"}
    assert ATTR_LEAVING_WATER_AFTER_BUH in p1p2.resolve(no_r1t, STATES.get).missing_required
    # a real out-of-range value keeps its own reason
    res = p1p2.resolve(MAP, {**STATES, "sensor.bridge0_sensors_flow": "999"}.get)
    assert res.rejected["flow"] == "out of range or not a number: '999'"
    assert p1p2._below("x", -100) is False


async def test_validate_takes_r1t_when_r2t_is_left_empty(hass):
    for eid, st in STATES.items():
        hass.states.async_set(eid, st)
    form = {k: v for k, v in MAP.items() if k in p1.FORM_ROLES and k != "leaving_r2t"}
    mapping, errors = p1.validate(hass, form)
    assert errors == {} and "leaving_r2t" not in mapping
    form.pop("leaving_r1t")
    assert p1.validate(hass, form)[1] == {"leaving_r2t": "p1p2_role_required"}


async def test_labels_and_suggestions(hass):
    hass.states.async_set("sensor.bridge0_sensors_temperature_outside", "7.5")
    assert p1.source_label(DATA) == "P1/P2 bridge (bridge0_)"
    assert p1.source_label({**DATA, CONF_P1P2_PREFIX: ""}) == "P1/P2 bridge"
    assert p1.source_label({"source_sensor": "sensor.althermasensors"}) == "sensor.althermasensors"
    assert p1.source_label({}) == "?"
    assert p1.room_entity(DATA) == "sensor.bridge0_sensors_temperature_room"
    assert p1.room_entity({"source_sensor": "sensor.x"}) is None
    assert p1.outside_entity(hass, DATA) == "sensor.bridge0_sensors_temperature_outside"
    assert p1.outside_entity(hass, {"source_sensor": "sensor.x"}) is None
    # already the runs' outdoor sensor, or not there: nothing to offer
    same = {**DATA, CONF_P1P2_MAP: {**MAP, "outdoor": "sensor.bridge0_sensors_temperature_outside"}}
    assert p1.outside_entity(hass, same) is None
    assert p1.outside_entity(hass, {**DATA, CONF_P1P2_PREFIX: "other_"}) is None


@pytest.fixture
def _no_reload(hass):
    with patch.object(hass.config_entries, "async_reload", return_value=True), \
            patch.object(hass.config_entries, "async_schedule_reload", new=lambda *a, **k: None):
        yield


def _pin(monkeypatch, entry):
    # another suite patches OptionsFlow.config_entry: pin it to this entry
    from custom_components.daikin_cycle_ml.config_flow import DaikinCycleMLOptionsFlow
    monkeypatch.setattr(DaikinCycleMLOptionsFlow, "config_entry", property(lambda self: entry), raising=False)


async def test_configure_steps_of_a_p1p2_entry(hass, _no_reload, monkeypatch):
    hass.states.async_set("sensor.bridge0_sensors_temperature_outside", "7.5")
    entry = MockConfigEntry(domain=DOMAIN, data=dict(DATA), options={"compressor_rps_threshold": 3})
    entry.add_to_hass(hass)
    _pin(monkeypatch, entry)
    r = await hass.config_entries.options.async_init(entry.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], user_input={"next_step_id": "device"})
    assert r["step_id"] == "device"
    assert "source_type" not in {str(k) for k in r["data_schema"].schema}        # no ESPAltherma choice
    assert r["description_placeholders"]["source_sensor"] == "P1/P2 bridge (bridge0_)"
    sensors = next(k for k in r["data_schema"].schema if str(k) == "sensors")
    inner = r["data_schema"].schema[sensors].schema.schema
    room = next(k for k in inner if str(k) == "indoor_temp_sensor")
    assert room.description["suggested_value"] == "sensor.bridge0_sensors_temperature_room"
    r = await hass.config_entries.options.async_init(entry.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], user_input={"next_step_id": "home_profile"})
    out = next(k for k in r["data_schema"].schema if str(k) == "outdoor_sensor_entity")
    assert out.description["suggested_value"] == "sensor.bridge0_sensors_temperature_outside"
    # an ESPAltherma entry keeps its source choice
    esp = MockConfigEntry(domain=DOMAIN, data={"source_sensor": "sensor.althermasensors", "model": "epra08eav3"})
    esp.add_to_hass(hass)
    _pin(monkeypatch, esp)
    r = await hass.config_entries.options.async_init(esp.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], user_input={"next_step_id": "device"})
    assert "source_type" in {str(k) for k in r["data_schema"].schema}
    assert r["description_placeholders"]["source_sensor"] == "sensor.althermasensors"


@pytest.mark.parametrize(("saved", "read", "reason"), [
    (False, 12, None),
    (True, 0, "no_usable_readings"),
    (True, 1, None),
])
def test_diagnostics_source_of_a_bridge(saved, read, reason):
    coord = SimpleNamespace(
        source_type="p1p2", p1p2_map=MAP if saved else {}, p1p2_prefix="bridge0_",
        _source_resolution={"mode": "p1p2", "saved_map": saved, "prefix": "bridge0_",
                            "mapping": MAP, "roles": len(MAP), "read": read},
    )
    out = diag._source_full(None, coord)
    assert out == {"entity_id": None, "type": "p1p2", "prefix": "bridge0_",
                   "mapped": len(MAP), "configured_mapped": len(MAP) if saved else 0,
                   "read": read, "available": read > 0, "reason": reason}


@pytest.mark.parametrize("poll", [
    None,
    {"mode": "individual"},
    {"saved_map": False},
    {"mapping": {"flow": "sensor.other_sensors_flow"}},
    {"prefix": "other_"},
    {"prefix": 17},
    {"read": True},
    {"read": -1},
    {"read": 1000},
])
def test_diagnostics_bridge_needs_a_matching_completed_poll(poll):
    snapshot = {"mode": "p1p2", "saved_map": True, "prefix": "bridge0_",
                "mapping": MAP, "roles": len(MAP), "read": 1}
    coord = SimpleNamespace(source_type="p1p2", p1p2_map=MAP, p1p2_prefix="bridge0_",
                            _source_resolution=None if poll is None else {**snapshot, **poll})
    out = diag._source_full(None, coord)
    assert out == {"entity_id": None, "type": "p1p2", "prefix": None,
                   "mapped": 0, "configured_mapped": len(MAP), "read": None,
                   "available": False, "reason": "not_sampled"}


def test_diagnostics_bridge_with_no_resolved_map():
    coord = SimpleNamespace(
        source_type="p1p2", p1p2_map={}, p1p2_prefix="bridge0_",
        _source_resolution={"mode": "p1p2", "saved_map": False, "prefix": "bridge0_",
                            "mapping": {}, "roles": 0, "read": 0},
    )
    assert diag._source_full(None, coord) == {
        "entity_id": None, "type": "p1p2", "prefix": "bridge0_", "mapped": 0,
        "configured_mapped": 0, "read": 0, "available": False, "reason": "no_map",
    }


@pytest.mark.parametrize(("configured", "selected"), [
    (None, "bridge0_"),
    ("sensor.bridge0_", "bridge0_"),
    ("", ""),
])
def test_diagnostics_accepts_coordinator_selected_prefix(configured, selected):
    coord = SimpleNamespace(
        source_type="p1p2", p1p2_map={}, p1p2_prefix=configured,
        _source_resolution={"mode": "p1p2", "saved_map": False, "prefix": selected,
                            "mapping": {"flow": f"sensor.{selected}sensors_flow"}, "read": 1},
    )
    out = diag._source_full(None, coord)
    assert out["prefix"] == selected and out["available"] and out["read"] == 1


async def test_setup_wizard_offers_the_room_sensor_and_names_the_source(hass):
    """The whole setup on the real bridge dump: the indoor sensor step offers
    the bridge's room temperature, the last step names the bridge."""
    from homeassistant import config_entries
    from homeassistant.data_entry_flow import FlowResultType
    from tests.test_512_p1p2_config_flow import _load, _suggested
    _load(hass, "epra12eav3_bridge0")
    seen: dict[str, object] = {}
    with patch("custom_components.daikin_cycle_ml.async_setup_entry", return_value=True):
        r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"family": "edla", CONF_SOURCE_TYPE: SOURCE_TYPE_P1P2})
        data = {k: _suggested(r, k) for k in p1.FORM_ROLES if _suggested(r, k)}
        r = await hass.config_entries.flow.async_configure(r["flow_id"], data)
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"model": "edla04ev3"})
        for _ in range(12):
            if r["type"] != FlowResultType.FORM:
                break
            keys = {str(k) for k in r["data_schema"].schema}
            if "indoor_temp_sensor" in keys:
                seen["room"] = _suggested(r, "indoor_temp_sensor")
            if r["step_id"] == "finalize":
                seen["source"] = r["description_placeholders"]["source"]
            r = await hass.config_entries.flow.async_configure(r["flow_id"], {})
    assert r["type"] == FlowResultType.CREATE_ENTRY
    assert seen == {"room": "sensor.bridge0_sensors_temperature_room", "source": "P1/P2 bridge (bridge0_)"}


R1T_ONLY = "sensor.bridge0_sensors_temperature_r1t_leaving_water"


def _r1t_only_states():
    return {
        MAP["op_heating"]: "on",
        MAP["defrost"]: "off",
        MAP["compressor_hz"]: "30",
        R1T_ONLY: "34",
        MAP["inlet_r4t"]: "30",
        MAP["outdoor"]: "7",
        MAP["flow"]: "12",
        MAP["pump"]: "on",
        "binary_sensor.bridge0_mode_buh": "off",
        "binary_sensor.bridge0_mode_buh_2": "off",
        MAP["lw_setpoint"]: "34",
        "sensor.other_sensors_temperature_r2t_leaving_water": "45",
    }


def test_r1t_only_bridge_discovers_leaving_water_without_borrowing_r2t():
    from custom_components.daikin_cycle_ml.engine.thermal import compute_thermal_power_live, dt_from_attrs

    states = _r1t_only_states()
    found = p1p2.detect(states)
    assert found.prefix == "bridge0_"
    assert found.mapping["leaving_r1t"] == R1T_ONLY
    assert "leaving_r2t" not in found.mapping and not found.missing_required

    both_aliases = {**states, MAP["leaving_r1t"]: "32"}
    assert p1p2.detect(both_aliases, "bridge0_").mapping["leaving_r1t"] == MAP["leaving_r1t"]
    valid = p1p2.resolve(found.mapping, states.get)
    assert valid.attrs[ATTR_LEAVING_WATER_BEFORE_BUH] == 34
    assert ATTR_LEAVING_WATER_AFTER_BUH not in valid.attrs
    assert valid.missing_required == valid.unmapped == []
    dt = dt_from_attrs(valid.attrs)
    assert dt == 4
    heat_kw, source = compute_thermal_power_live(power_w=None, cop=None, flow_lmin=12, dt_k=dt, rps=None)
    assert heat_kw == pytest.approx(3.349, abs=0.001) and source == "flow_dt"

    zero = p1p2.resolve(found.mapping, {**states, R1T_ONLY: "0"}.get)
    assert zero.attrs[ATTR_LEAVING_WATER_BEFORE_BUH] == 0
    for invalid in ("unknown", "unavailable", "131", "-127.996"):
        missing = p1p2.resolve(found.mapping, {**states, R1T_ONLY: invalid}.get)
        assert ATTR_LEAVING_WATER_BEFORE_BUH not in missing.attrs
        assert ATTR_LEAVING_WATER_AFTER_BUH in missing.missing_required
        assert missing.unmapped == []


async def test_r1t_only_map_form_preserves_saved_manual_temperature(hass):
    from custom_components.daikin_cycle_ml.config_flow import DaikinCycleMLConfigFlow
    from tests.test_512_p1p2_config_flow import _suggested

    for entity_id, state in _r1t_only_states().items():
        hass.states.async_set(entity_id, state)
    manual = "sensor.bridge0_calibrated_lwt"
    hass.states.async_set(manual, "36")
    flow = DaikinCycleMLConfigFlow()
    flow.hass = hass
    flow.flow_id = "fixture"
    flow.handler = DOMAIN
    form = await flow.async_step_p1p2_map()
    assert _suggested(form, "leaving_r1t") == R1T_ONLY
    assert not _suggested(form, "leaving_r2t")
    data = {k: v for k, v in p1.detect(hass).mapping.items() if k in p1.FORM_ROLES}
    with patch.object(flow, "async_step_model", return_value={"step_id": "model_p1p2"}):
        assert (await flow.async_step_p1p2_map(data))["step_id"] == "model_p1p2"
    assert flow._data[CONF_P1P2_MAP]["leaving_r1t"] == R1T_ONLY
    assert flow._data[CONF_P1P2_PREFIX] == "bridge0_"
    flow._data[CONF_P1P2_MAP]["leaving_r1t"] = manual
    assert _suggested(await flow.async_step_p1p2_map(), "leaving_r1t") == manual
    assert p1.validate(hass, {**data, "outdoor": R1T_ONLY})[1]
