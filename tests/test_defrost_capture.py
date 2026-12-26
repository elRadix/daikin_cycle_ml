"""Source binding regressions through the coordinator observation wrapper."""
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

from custom_components.daikin_cycle_ml import defrost_capture as c
from custom_components.daikin_cycle_ml.const import (
    ATTR_BUH_STEP1,
    ATTR_BUH_STEP2,
    ATTR_DEFROST_OPERATION,
    ATTR_FLOW_SENSOR,
    ATTR_INLET_WATER_R4T,
    ATTR_INV_FREQUENCY_RPS,
    ATTR_LEAVING_WATER_BEFORE_BUH,
    ATTR_OPERATION_MODE,
    ATTR_OUTDOOR_AIR_R1T,
)
from custom_components.daikin_cycle_ml.coordinator import DataSnapshot


def _state(t, eid, value, attrs):
    return SimpleNamespace(entity_id=eid, state=value, attributes=attrs,
                           last_reported=datetime.fromtimestamp(t, UTC))


def _inputs(t=500):
    attrs = {ATTR_INV_FREQUENCY_RPS: 20, ATTR_DEFROST_OPERATION: "OFF",
             ATTR_OPERATION_MODE: "Heating", ATTR_OUTDOOR_AIR_R1T: 5,
             ATTR_FLOW_SENSOR: 20, ATTR_INLET_WATER_R4T: 26,
             ATTR_LEAVING_WATER_BEFORE_BUH: 23, ATTR_BUH_STEP1: "OFF", ATTR_BUH_STEP2: "OFF"}
    raw = _state(t, "sensor.mono", "Online", attrs)
    meter = _state(t, "sensor.meter", "0.8", {"unit_of_measurement": "kW"})
    coord = SimpleNamespace(hass=SimpleNamespace(states={}), source_entity="sensor.mono",
                            source_type="monolithic", options={}, power_sensor="sensor.meter",
                            buh_power_sensor=None, db=None)
    return coord, DataSnapshot(attrs=attrs, last_sample_ts=t), raw, meter


def test_mono_negative_water_is_not_outdoor_coil() -> None:
    coord, snap, raw, meter = _inputs()
    obs = c._observe(coord, snap, raw, {}, meter, {})
    assert obs and obs.coil_c is None and obs.thermal_kw < 0 and obs.electric_w == 800
    raw.attributes["O/U Heat Exch. Temp.(R4T)"] = -2
    raw.attributes["Oil Return Operation"] = "ON"
    obs = c._observe(coord, snap, raw, {}, meter, {})
    assert obs and obs.coil_c == -2 and obs.oil is True
    raw.entity_id = "sensor.other"
    assert c._observe(coord, snap, raw, {}, meter, {}) is None


def test_stale_status_or_invalid_meter_abstains() -> None:
    coord, snap, raw, meter = _inputs()
    meter.attributes["unit_of_measurement"] = "kWh"
    obs = c._observe(coord, snap, raw, {}, meter, {})
    assert obs and obs.electric_w is None
    snap.last_sample_ts += 121
    assert c._observe(coord, snap, raw, {}, meter, {}) is None
    assert c._number(True) is None and c._number("nan") is None


async def test_storage_and_hold() -> None:
    coord, snap, raw, meter = _inputs()
    coord.db = SimpleNamespace(async_get_model_state=AsyncMock(return_value=None), async_set_model_state=AsyncMock())
    await c.observe(coord, snap, raw, {}, meter, {})
    assert coord._defrost_evidence["ts"] == 500
    coord.db.async_get_model_state.assert_awaited_once_with(c.KEY)
    coord.db.async_set_model_state.assert_not_awaited()
    for t, flag in ((530, "ON"), (560, "OFF")):
        snap.last_sample_ts = t
        snap.attrs[ATTR_DEFROST_OPERATION] = flag
        raw.last_reported = datetime.fromtimestamp(t, UTC)
        meter.last_reported = raw.last_reported
        await c.observe(coord, snap, raw, {}, meter, {})
    assert coord.db.async_set_model_state.await_count == 2
    c.hold(coord, 600, lost=True)
    assert coord._defrost_evidence["ts"] is None


def _registry(monkeypatch, coord, ids, wrong=()):
    monkeypatch.setattr(c, "HomeAssistant", SimpleNamespace)
    rows = {eid: SimpleNamespace(device_id="wrong" if eid in wrong else "pump", config_entry_id="mqtt") for eid in ids}
    monkeypatch.setattr(c.er, "async_get", lambda hass: SimpleNamespace(async_get=rows.get))
    return rows


def test_spread_sources_only_accept_same_device_roles(monkeypatch):
    coord, snap, raw, meter = _inputs()
    coord.individual_prefix = "sensor.espaltherma_"
    roles = {label: f"sensor.espaltherma_role_{i}" for i, label in enumerate(raw.attributes)}
    coord.hass.states = {eid: _state(500, eid, snap.attrs[label], {}) for label, eid in roles.items()}
    oil = "binary_sensor.espaltherma_oil_return_operation"
    coil = "sensor.espaltherma_ou_heat_exch_tempr4t"
    coord.hass.states[oil] = _state(500, oil, "on", {})
    coord.hass.states[coil] = _state(500, coil, "23", {"unit_of_measurement": "°F"})
    rows = _registry(monkeypatch, coord, coord.hass.states)
    obs = c._observe(coord, snap, None, roles, meter, {})
    assert obs and obs.oil is True and obs.coil_c == -5
    # An optional measurement newer than the actual operation cutoff must not
    # leak into training features even though all are read on the same tick.
    for role in (ATTR_INV_FREQUENCY_RPS, ATTR_DEFROST_OPERATION, ATTR_OPERATION_MODE):
        coord.hass.states[roles[role]].last_reported = datetime.fromtimestamp(480, UTC)
    coord.hass.states[oil].last_reported = datetime.fromtimestamp(480, UTC)
    obs = c._observe(coord, snap, None, roles, meter, {})
    assert obs and obs.ts == 480 and obs.coil_c is None and obs.outdoor_c is None
    for role in (ATTR_INV_FREQUENCY_RPS, ATTR_DEFROST_OPERATION, ATTR_OPERATION_MODE):
        coord.hass.states[roles[role]].last_reported = raw.last_reported
    coord.hass.states[oil].last_reported = raw.last_reported
    rows[coil].device_id = "other"
    obs = c._observe(coord, snap, None, roles, meter, {})
    assert obs and obs.coil_c is None
    coord.hass.states.pop(roles[ATTR_OPERATION_MODE])
    assert c._observe(coord, snap, None, roles, meter, {}).mode == "unknown"
    rows[roles[ATTR_INV_FREQUENCY_RPS]].device_id = "other"
    assert c._observe(coord, snap, None, roles, meter, {}) is None
    coord.individual_prefix = "sensor.badprefix"
    assert c._observe(coord, snap, None, roles, meter, {}) is None
    coord.individual_prefix = "sensor.espaltherma_"
    rows.pop(roles[ATTR_DEFROST_OPERATION])
    assert c._observe(coord, snap, None, roles, meter, {}) is None


def test_p1p2_exact_receipts_and_independent_param15(monkeypatch):
    from custom_components.daikin_cycle_ml.const import ATTR_COMPRESSOR_ON_P1P2, SOURCE_TYPE_P1P2

    coord, snap, raw, meter = _inputs()
    coord.source_type = SOURCE_TYPE_P1P2
    coord._hybrid_mqtt_started = 1.0
    mapping = {"defrost": "binary_sensor.bridge_mode_defrost_active", "compressor_hz": "sensor.bridge_mode_compressor_rpm",
               "op_heating": "binary_sensor.bridge_mode_climate_heating"}
    phase = "binary_sensor.bridge_15_param_defrost_active"
    coord._source_resolution = {"mapping": mapping}
    coord.hass.states = {eid: _state(300, eid, "ON", {}) for eid in mapping.values()}
    coord.hass.states[phase] = _state(490, phase, "on", {})
    rows = _registry(monkeypatch, coord, coord.hass.states)
    rows[phase].device_id = "phase-subdevice"
    monkeypatch.setattr(c, "verified_param15_entity", lambda *a: phase)
    monkeypatch.setattr(c, "exact_phase_reports", lambda *a, **k: {"defrost": 498, "compressor_hz": 499, "op_heating": 497})
    obs = c._observe(coord, snap, None, {}, meter, {})
    assert obs and obs.mode_ts == 498 and obs.phase_ts == 490 and obs.phase is True
    assert obs.mode == "heating" and obs.coil_c is None
    monkeypatch.setattr(c, "exact_phase_reports", lambda *a, **k: {"defrost": 498, "compressor_hz": 499})
    obs = c._observe(coord, snap, None, {}, meter, {})
    assert obs and obs.mode == "unknown"
    # Frequency-only controls are not invented: binary compressor has explicit report.
    del mapping["compressor_hz"]
    snap.attrs.pop(ATTR_INV_FREQUENCY_RPS)
    compressor = mapping["compressor_on"] = "binary_sensor.bridge_mode_compressor"
    coord.hass.states[compressor] = _state(500, compressor, "on", {})
    rows[compressor] = rows[mapping["defrost"]]
    snap.attrs[ATTR_COMPRESSOR_ON_P1P2] = "ON"
    assert c._observe(coord, snap, None, {}, meter, {}).compressor is True
    coord._hybrid_mqtt_started = None
    for eid in mapping.values():
        coord.hass.states[eid].last_reported = raw.last_reported
    obs = c._observe(coord, snap, None, {}, meter, {})
    assert obs and obs.mode_ts == 500
    monkeypatch.setattr(c, "verified_param15_entity", lambda *a: None)
    obs = c._observe(coord, snap, None, {}, meter, {})
    assert obs and obs.phase is None and obs.phase_ts is None
    mapping["defrost"] = "binary_sensor.unrelated"
    assert c._observe(coord, snap, None, {}, meter, {}) is None
    coord.source_type = "unknown"
    assert c._observe(coord, snap, None, {}, meter, {}) is None


def test_weather_units_meter_split_and_thermal_fallback():
    from custom_components.daikin_cycle_ml.const import (
        ATTR_LEAVING_WATER_AFTER_BUH,
        CONF_WEATHER_ENTITY,
    )

    coord, snap, raw, meter = _inputs()
    coord.options[CONF_WEATHER_ENTITY] = "weather.local"
    coord.hass.states["weather.local"] = _state(500, "weather.local", "cloudy", {"humidity": 90})
    coord.buh_power_sensor = "sensor.buh"
    coord.hass.states["sensor.buh"] = _state(500, "sensor.buh", "1000", {"unit_of_measurement": "W"})
    snap.attrs.pop(ATTR_LEAVING_WATER_BEFORE_BUH)
    snap.attrs[ATTR_LEAVING_WATER_AFTER_BUH] = 23
    obs = c._observe(coord, snap, raw, {}, meter, {})
    assert obs and obs.rh_pct == 90 and obs.buh_w == 1000 and obs.thermal_kw < 0
    coord.hass.states["weather.local"].attributes["humidity"] = 101
    snap.attrs[ATTR_BUH_STEP1] = "ON"
    obs = c._observe(coord, snap, raw, {}, None, {})
    assert obs and obs.rh_pct is None and obs.thermal_kw is None and obs.electric_w is None
    assert c._watts(None, 500) is None
    assert c._temp_state(_state(500, "sensor.bad", "29", {"unit_of_measurement": "K"})) is None
    assert c._temp_state(_state(500, "sensor.good", "29", {"unit_of_measurement": "°C"})) == 29
    assert c._temp_state(_state(500, "sensor.bad", "x", {"unit_of_measurement": "°C"})) is None


async def test_storage_errors_deferred_and_missing_sources():
    coord, snap, raw, meter = _inputs()
    c.hold(coord, 500, lost=True)
    await c.observe(coord, snap, None, {}, None, {})
    coord.db = SimpleNamespace(async_get_model_state=AsyncMock(side_effect=RuntimeError("busy")),
                              async_set_model_state=AsyncMock(side_effect=RuntimeError("busy")))
    # #1738: a failed read may not become an empty history that overwrites the stored one.
    await c.observe(coord, snap, raw, {}, meter, {})
    assert getattr(coord, "_defrost_capture", None) is None
    coord.db.async_set_model_state.assert_not_awaited()
    source = c._observe(coord, snap, raw, {}, meter, {}).source
    row = {"source": source, "start": 100, "end": 200}
    coord.db.async_get_model_state = AsyncMock(return_value={"source": source, "events": [row], "windows": [],
                                                             "partial_receipts": []})
    await c.observe(coord, snap, raw, {}, meter, {})
    assert coord._defrost_evidence["events"] == [row]
    coord._defrost_capture.dirty = True
    await c.observe(coord, snap, raw, {}, meter, {})
    assert coord._defrost_capture.dirty
    coord.db.async_set_model_state.side_effect = None
    await c.observe(coord, snap, raw, {}, meter, {})
    assert not coord._defrost_capture.dirty
    coord, snap, raw, meter = _inputs()
    await c.observe(coord, snap, raw, {}, meter, {})
    assert not coord._defrost_capture.dirty
