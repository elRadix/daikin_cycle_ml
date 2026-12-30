"""#678: source identity, report freshness, numeric telemetry and model scope."""
from __future__ import annotations

import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.binary_sensor import _is_source_stale
from custom_components.daikin_cycle_ml.const import (
    ATTR_FLOW_SENSOR,
    ATTR_WATER_PUMP_OPERATION,
    DEFAULT_INDIVIDUAL_PREFIX,
    SOURCE_TYPE_AUTO,
    SOURCE_TYPE_INDIVIDUAL,
    SOURCE_TYPE_MONOLITHIC,
    SOURCE_TYPE_P1P2,
    V2_STATS_HEAT_KEY,
)
from custom_components.daikin_cycle_ml.diagnostics import async_get_config_entry_diagnostics
from custom_components.daikin_cycle_ml.engine.attribute_reader import missing_required, read
from custom_components.daikin_cycle_ml.engine.espaltherma_v2.resolver import resolve_attrs
from custom_components.daikin_cycle_ml.engine.espaltherma_v2.slug import make_json_key
from tests.test_522_erra_model import _default, _user_form
from tests.test_diagnostics import _coord, _entry
from tests.test_v2_flap_recovery_e2e import _bare, _full_attrs

PREFIX = "sensor.unit_b_"
FLOW = PREFIX + make_json_key(ATTR_FLOW_SENSOR)
MONOLITHIC = "sensor.althermasensors"
DEFROSTS = "Stats: Defrosts today"


def _device_entities(hass, device, specs):
    entry = MockConfigEntry(domain="mqtt")
    entry.add_to_hass(hass)
    device_id = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("mqtt", device)},
    ).id
    reg = er.async_get(hass)
    for eid in specs:
        sensor = reg.async_get_or_create(
            "sensor", "mqtt", eid, suggested_object_id=eid.split(".", 1)[1],
            device_id=device_id, config_entry=entry,
        )
        assert sensor.entity_id == eid


@pytest.mark.parametrize("association", ["same", "different", "unknown", "ind-unregistered"])
async def test_auto_source_only_merges_verified_same_unit(hass, association):
    c = _bare()
    c.hass = hass
    c.individual_prefix = PREFIX
    if association == "same":
        _device_entities(hass, "same", (MONOLITHIC, FLOW))
    elif association == "different":
        _device_entities(hass, "unit_a", (MONOLITHIC,))
        _device_entities(hass, "unit_b", (FLOW,))
    elif association == "ind-unregistered":
        _device_entities(hass, "unit_a", (MONOLITHIC,))
    hass.states.async_set(MONOLITHIC, "on", {ATTR_FLOW_SENSOR: "4.2", DEFROSTS: "9"})
    hass.states.async_set(FLOW, "11.3")
    result = c._resolve_auto_source()
    assert result.chosen == SOURCE_TYPE_INDIVIDUAL
    assert result.ind_attrs[ATTR_FLOW_SENSOR] == 11.3
    if association == "same":
        assert result.ind_attrs[DEFROSTS] == 9
    else:
        assert DEFROSTS not in result.ind_attrs


@pytest.mark.parametrize("path", ["auto", "individual", "mono"])
async def test_source_stale_checks_active_reports_not_unused_entity_or_tick(hass, monkeypatch, path):
    c = _bare({"auto": SOURCE_TYPE_AUTO, "individual": SOURCE_TYPE_INDIVIDUAL,
               "mono": SOURCE_TYPE_MONOLITHIC}[path])
    c.hass = hass
    c.individual_prefix = PREFIX
    c._async_check_repairs = AsyncMock()
    now = float(round(time.time()))
    old = now - 400
    monkeypatch.setattr("custom_components.daikin_cycle_ml.binary_sensor._now", lambda: now)
    if path == "mono":
        hass.states.async_set(FLOW, "11.3", timestamp=old)
        hass.states.async_set(MONOLITHIC, "on", _full_attrs(), timestamp=now)
        snap = await c._async_update_data()
        assert c._source_resolution["mode"] == SOURCE_TYPE_MONOLITHIC
        assert not _is_source_stale(snap, c)
        return
    if path == "auto":
        hass.states.async_set(MONOLITHIC, "on", {ATTR_FLOW_SENSOR: "4.2"}, timestamp=old)
    hass.states.async_set(FLOW, "11.3", timestamp=old)
    snap = await c._async_update_data()
    assert _is_source_stale(snap, c)
    assert snap.last_success_ts == old

    # HA's last_updated doesn't advance for an unchanged healthy sample.
    hass.states.async_set(FLOW, "11.3", timestamp=now)
    assert hass.states.get(FLOW).last_updated.timestamp() == old
    assert hass.states.get(FLOW).last_reported.timestamp() == now
    assert not _is_source_stale(snap, c)
    next_snap = await c._async_update_data()
    assert next_snap.last_success_ts == now


@pytest.mark.parametrize("raw", ["noise", "1e500", "nan", True, float("inf")])
async def test_required_numeric_sensor_is_finite_after_custom_mapping(hass, raw):
    attrs = read(SimpleNamespace(attributes={ATTR_FLOW_SENSOR: raw}))
    assert ATTR_FLOW_SENSOR in missing_required(attrs)
    hass.states.async_set(FLOW, str(raw))
    result = resolve_attrs(hass, prefix=PREFIX)
    assert ATTR_FLOW_SENSOR in result.missing_required
    assert ATTR_FLOW_SENSOR not in result.attrs


@pytest.mark.parametrize(("raw", "expected"), [("0", 0.0), ("1", 1.0)])
def test_custom_raw_alias_uses_destination_type_and_keeps_flags(raw, expected):
    attrs = read(SimpleNamespace(attributes={"custom flow": raw, ATTR_WATER_PUMP_OPERATION: "on"}),
                 custom_map={ATTR_FLOW_SENSOR: "custom flow"})
    assert type(attrs[ATTR_FLOW_SENSOR]) is float and attrs[ATTR_FLOW_SENSOR] == expected
    assert attrs[ATTR_WATER_PUMP_OPERATION] is True


@pytest.mark.parametrize("reverse", [False, True])
async def test_model_diagnostics_use_each_entries_own_source(hass, reverse):
    models = [(DEFAULT_INDIVIDUAL_PREFIX, "ERGA06EAV3", "erga06eav3"),
              (PREFIX, "EPRA12EAV3", "epra12eav3")]
    for prefix, code, _ in reversed(models) if reverse else models:
        hass.states.async_set(prefix + "unit_model", code)
    for prefix, code, model in models:
        coord = _coord()
        coord.individual_prefix = prefix
        coord.source_type = SOURCE_TYPE_AUTO
        coord._source_resolution = {"chosen": SOURCE_TYPE_INDIVIDUAL}
        info = await async_get_config_entry_diagnostics(hass, _entry(coord, data={"model": model}))
        assert info["model_check"]["unit_model"] == code
        assert info["model_check"]["matches"]

    form = await _user_form(hass)
    assert _default(form, "family") is None


@pytest.mark.parametrize(("mode", "chosen", "expected"), [
    (SOURCE_TYPE_MONOLITHIC, None, "EPRA12EAV3"),
    (SOURCE_TYPE_INDIVIDUAL, None, "ERGA06EAV3"),
    (SOURCE_TYPE_AUTO, SOURCE_TYPE_MONOLITHIC, "EPRA12EAV3"),
    (SOURCE_TYPE_AUTO, None, None),
    (SOURCE_TYPE_P1P2, None, None),
])
async def test_diagnostics_scopes_to_active_source_mode(hass, mode, chosen, expected):
    hass.states.async_set(MONOLITHIC, "on", {"Unit model": "EPRA12EAV3"})
    hass.states.async_set(PREFIX + "unit_model", "ERGA06EAV3")
    coord = _coord()
    coord.source_entity = MONOLITHIC
    coord.individual_prefix = PREFIX
    coord.source_type = mode
    coord._source_resolution = {"chosen": chosen}
    info = await async_get_config_entry_diagnostics(hass, _entry(coord))
    assert info["model_check"]["unit_model"] == expected


async def test_source_stale_repair_uses_newer_reports_than_snapshot(hass):
    from homeassistant.helpers import issue_registry as ir

    from custom_components.daikin_cycle_ml.const import DOMAIN
    from custom_components.daikin_cycle_ml.coordinator import DataSnapshot
    from custom_components.daikin_cycle_ml.repairs import _check_stale

    MockConfigEntry(domain=DOMAIN, entry_id="e").add_to_hass(hass)
    now = float(round(time.time()))
    old = now - 400
    snap = DataSnapshot(source_entity_ids=(FLOW,), last_success_ts=old)
    hass.states.async_set(FLOW, "11.3", timestamp=old)
    _check_stale(hass, "e", snap)
    assert ir.async_get(hass).async_get_issue(DOMAIN, "source_stale_e") is not None
    hass.states.async_set(FLOW, "11.3", timestamp=now)
    _check_stale(hass, "e", snap)
    assert ir.async_get(hass).async_get_issue(DOMAIN, "source_stale_e") is None



async def test_unit_conversion_cannot_turn_valid_number_into_infinite_reading(hass):
    heat = PREFIX + make_json_key(V2_STATS_HEAT_KEY)
    hass.states.async_set(heat, "1e308", {"unit_of_measurement": "MW"})
    assert V2_STATS_HEAT_KEY not in resolve_attrs(hass, prefix=PREFIX).attrs


async def test_wizard_discovery_does_not_assume_default_monolithic_source(hass):
    hass.states.async_set(MONOLITHIC, "on", {"Unit model": "ERGA06EAV3"})
    hass.states.async_set("sensor.other_unit", "on", {"Unit model": "EPRA12EAV3"})
    form = await _user_form(hass)
    assert _default(form, "family") is None


def test_custom_map_ignores_alias_without_source_reading():
    state = SimpleNamespace(attributes={ATTR_FLOW_SENSOR: "1"})
    assert read(state, custom_map={ATTR_FLOW_SENSOR: "missing raw label"})[ATTR_FLOW_SENSOR] == 1.0


@pytest.mark.parametrize("scenario", [
    "paired", "stale", "different", "incomplete", "foreign_entry", "wrong_uid",
    "invalid_namespace", "wrong_board",
])
async def test_auto_prefers_complete_v2_frame_on_two_discovery_devices(hass, freezer, scenario):
    """The ESP reports a coherent new frame even when split values do not change."""
    from custom_components.daikin_cycle_ml import const as k
    from tests.test_v2_ha_lifecycle_e2e import _set_v2_entities

    coord = _bare()
    coord.hass = hass
    coord.individual_prefix = DEFAULT_INDIVIDUAL_PREFIX
    attrs = {
        **_full_attrs(),
        k.ATTR_INV_FREQUENCY_RPS: 24,
        k.ATTR_LEAVING_WATER_AFTER_BUH: 31.0,
        k.ATTR_INLET_WATER_R4T: 26.0,
        k.ATTR_FLOW_SENSOR: 16.8,
    }
    _set_v2_entities(hass, attrs)

    mqtt = MockConfigEntry(domain="mqtt")
    mqtt.add_to_hass(hass)
    devices = dr.async_get(hass)
    board_id = "not-espaltherma" if scenario == "wrong_board" else "ESPAltherma"
    raw = devices.async_get_or_create(config_entry_id=mqtt.entry_id, identifiers={("mqtt", board_id)})
    disc = "unrelated-mqtt-discovery" if scenario == "different" else "espaltherma-mqtt-discovery"
    split = devices.async_get_or_create(config_entry_id=mqtt.entry_id, identifiers={("mqtt", disc)})
    registry = er.async_get(hass)
    namespace = "bad-id" if scenario == "invalid_namespace" else "espaltherma"
    aggregate = registry.async_get_or_create("sensor", "mqtt", namespace,
                                           suggested_object_id="althermasensors",
                                           device_id=raw.id, config_entry=mqtt)
    assert aggregate.entity_id == MONOLITHIC
    if scenario == "foreign_entry":
        other_mqtt = MockConfigEntry(domain="mqtt")
        other_mqtt.add_to_hass(hass)
    else:
        other_mqtt = mqtt
    actual = resolve_attrs(hass, prefix=DEFAULT_INDIVIDUAL_PREFIX)
    for i, eid in enumerate(sorted(set(actual.entity_ids.values()))):
        hass.states.async_remove(eid)
        uid = eid.split(".", 1)[1]
        if i == 0 and scenario == "wrong_uid":
            uid = f"foreign_{uid}"
        reading = registry.async_get_or_create(
            "sensor", "mqtt", uid, suggested_object_id=eid.split(".", 1)[1],
            device_id=split.id, config_entry=other_mqtt,
        )
        assert reading.entity_id == eid
    _set_v2_entities(hass, attrs)

    if scenario == "stale":
        hass.states.async_set(MONOLITHIC, "Online", attrs)
    freezer.tick(145)
    if scenario != "stale":
        frame = dict(attrs)
        if scenario == "incomplete":
            frame.pop(k.ATTR_FLOW_SENSOR)
        hass.states.async_set(MONOLITHIC, "Online", frame)
    choice = coord._resolve_auto_source()
    assert choice.chosen == (SOURCE_TYPE_MONOLITHIC if scenario == "paired" else SOURCE_TYPE_INDIVIDUAL)
    assert coord._source_resolution["supplemented_from_mono"] == 0
    if scenario == "paired":
        assert choice.mono_attrs[k.ATTR_FLOW_SENSOR] == 16.8
        assert choice.mono_attrs[k.ATTR_INV_FREQUENCY_RPS] == 24
        assert choice.reason == "complete current ESPAltherma v2 MQTT frame"

        from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator
        from custom_components.daikin_cycle_ml.sensor import _value_thermal_power_live
        from tests.test_v2_ha_lifecycle_e2e import _make_entry, _patch_platforms, _teardown

        _patch_platforms(hass)
        entry = _make_entry(hass, "discovery_pair", SOURCE_TYPE_AUTO)
        live = DaikinCycleMLCoordinator(hass, entry)
        live.power_sensor = "sensor.test_heat_pump_meter"
        hass.states.async_set(live.power_sensor, "600", {"unit_of_measurement": "W"})
        hass.states.async_set(MONOLITHIC, "Online", {**frame, k.V2_STATS_HEAT_KEY: 3.6})
        try:
            snap = live.data = await live._async_update_data()
            assert snap.source_entity_ids == (MONOLITHIC,)
            assert snap.cop == pytest.approx(6)
            assert _value_thermal_power_live(snap, live) == pytest.approx(3.6)
        finally:
            await _teardown(hass, entry)
