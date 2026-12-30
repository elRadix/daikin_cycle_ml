"""#512: the P1/P2 MQTT bridge as the source of a real config entry.

The two real dumps (tests/fixtures/p1p2) are loaded as Home Assistant
states, the entry is set up with source type ``p1p2`` (no ESPAltherma at
all), and the coordinator ticks: attributes, compressor detection, COP from
the bridge's own power against its COP_Realtime, hybrid boiler fields and
diagnostics.
"""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import async_remove_entry, async_setup_entry, async_unload_entry
from custom_components.daikin_cycle_ml.binary_sensor import _is_source_stale
from custom_components.daikin_cycle_ml.const import (
    CONF_P1P2_MAP,
    CONF_SOURCE_TYPE,
    DOMAIN,
    SOURCE_TYPE_P1P2,
)
from custom_components.daikin_cycle_ml.diagnostics import async_get_config_entry_diagnostics
from custom_components.daikin_cycle_ml.engine import p1p2
from homeassistant.config_entries import ConfigEntryState

FIX = Path(__file__).parent / "fixtures" / "p1p2"


def _load(hass, name: str) -> dict:
    dump = json.loads((FIX / f"{name}.json").read_text(encoding="utf-8"))["states"]
    for eid, s in dump.items():
        attrs = {"unit_of_measurement": s["unit"]} if s.get("unit") else {}
        hass.states.async_set(eid, s["state"], attrs)
    return dump


def _entry(hass, entry_id: str, model: str, data: dict | None = None):
    entry = MockConfigEntry(domain=DOMAIN, entry_id=entry_id, version=1, options={},
                            data={"model": model, CONF_SOURCE_TYPE: SOURCE_TYPE_P1P2, **(data or {})})
    entry.add_to_hass(hass)
    object.__setattr__(entry, "state", ConfigEntryState.SETUP_IN_PROGRESS)
    hass.config_entries.async_forward_entry_setups = AsyncMock(return_value=True)
    hass.config_entries.async_unload_platforms = AsyncMock(return_value=True)
    return entry


async def _teardown(hass, entry):
    # These cases call the integration's low-level setup directly, bypassing
    # ConfigEntry.async_setup/async_unload. Mirror HA's successful unload
    # finalization, including coordinator debouncer shutdown and STOP listener
    # removal. The real PHCC cleanup checks remain active.
    assert await async_unload_entry(hass, entry)
    await entry._async_process_on_unload(hass)
    await async_remove_entry(hass, entry)


@pytest.mark.asyncio
async def test_epra12_monobloc_from_the_bridge(hass) -> None:
    dump = _load(hass, "epra12eav3_bridge0")
    entry = _entry(hass, "p1p2_epra", "epra12eav3")
    try:
        assert await async_setup_entry(hass, entry) is True
        coord = entry.runtime_data
        for _ in range(3):
            snap = await coord._async_update_data()
        assert snap.errors_total == 0
        assert snap.missing_attrs == []
        assert snap.state == "running" and snap.mode == "heating"
        assert snap.electrical_power_source == "espaltherma_v2_stats"
        assert snap.electrical_power_w == pytest.approx(1242.0)
        own = float(dump["sensor.bridge0_cop_cop_realtime"]["state"])
        assert snap.cop == pytest.approx(own, rel=0.20)                 # #512: within 20 %
        assert snap.cop == pytest.approx(7.621 / 1.242, rel=0.01)
        res = coord._source_resolution
        assert res["mode"] == "p1p2" and res["saved_map"] is False and res["read"] >= 20
        assert res["cop_bridge"] == own and res["unmapped_required"] == []
        bridge_power = res["bridge_power"]
        assert bridge_power["heat_power"]["reported_w"] == pytest.approx(7621)
        assert bridge_power["heat_power"]["provenance"] == "bridge_calculated_flow_dt"
        assert bridge_power["hp_power"]["reported_w"] == pytest.approx(1242)
        assert bridge_power["hp_power"]["provenance"] == "unknown"
        assert not any(row["independently_verified"] for row in bridge_power.values())
        assert snap.is_hybrid is False and snap.boiler_active is False
    finally:
        await _teardown(hass, entry)


@pytest.mark.asyncio
async def test_evlq08_hybrid_from_the_bridge(hass) -> None:
    _load(hass, "evlq08cv3_hybrid_hc")
    entry = _entry(hass, "p1p2_evlq", "evlq08cv3")
    try:
        assert await async_setup_entry(hass, entry) is True
        coord = entry.runtime_data
        for _ in range(3):
            snap = await coord._async_update_data()
        assert snap.errors_total == 0 and snap.missing_attrs == []
        assert snap.is_hybrid is True
        assert snap.boiler_active is False                      # mode_gasboiler_active off, -97 W ignored
        assert snap.state == "running" and snap.mode == "heating"
        assert snap.cop == pytest.approx(2.027 / 0.46, rel=0.01)
        assert "dhw_tank" in coord._source_resolution["rejected"]
        # the boiler starts: its flag reaches the hybrid logic
        hass.states.async_set("binary_sensor.hc_mode_gasboiler_active", "on")
        snap = await coord._async_update_data()
        assert snap.boiler_active is True
    finally:
        await _teardown(hass, entry)


@pytest.mark.asyncio
async def test_saved_map_and_bridge_offline(hass) -> None:
    dump = _load(hass, "epra12eav3_bridge0")
    mapping = p1p2.detect(dump).mapping
    mapping["outdoor"] = "sensor.bridge0_sensors_temperature_outside"   # the user picked the external sensor
    entry = _entry(hass, "p1p2_saved", "epra12eav3", {CONF_P1P2_MAP: mapping})
    try:
        await async_setup_entry(hass, entry)
        coord = entry.runtime_data
        await coord.async_refresh()
        snap = coord.data
        assert snap.attrs["Outdoor air temp.(R1T)"] == -3.176
        assert coord._source_resolution["saved_map"] is True
        # MQTT availability: every bridge entity becomes unavailable
        for eid in dump:
            hass.states.async_set(eid, "unavailable")
        before = snap.last_success_ts
        assert before > 0
        await coord.async_refresh()
        snap = coord.data
        assert snap.attrs == {} and len(snap.missing_attrs) >= 10
        telemetry = coord._source_resolution["telemetry"]
        assert telemetry["status"] == "no_usable_readings"
        assert telemetry["role_status"] == dict.fromkeys(mapping, "unavailable")
        exported = await async_get_config_entry_diagnostics(hass, entry)
        assert exported["source"]["available"] is False
        assert exported["source"]["reason"] == "no_usable_readings"
        assert exported["source"]["read"] == 0
        assert exported["source"]["configured_mapped"] == len(mapping)
        assert exported["source_resolution"]["telemetry"] == telemetry
        assert snap.last_success_ts == before
        # An unrelated ESPAltherma entity cannot mask the bridge outage.
        hass.states.async_set(coord.source_entity, "heating", timestamp=before + 121)
        with patch("custom_components.daikin_cycle_ml.binary_sensor._now", return_value=before + 121):
            assert _is_source_stale(snap, coord)
    finally:
        await _teardown(hass, entry)


@pytest.mark.asyncio
async def test_detection_is_cached_without_saved_map(hass) -> None:
    _load(hass, "epra12eav3_bridge0")
    entry = _entry(hass, "p1p2_cache", "epra12eav3")
    try:
        await async_setup_entry(hass, entry)
        coord = entry.runtime_data
        first = coord._p1p2_mapping(1000.0)
        hass.states.async_set("sensor.zzz_sensors_flow", "99")       # appears later
        assert coord._p1p2_mapping(1100.0) is first                    # within 10 min: cached
        assert coord._p1p2_mapping(1000.0 + 601.0)["flow"] == "sensor.bridge0_sensors_flow"
    finally:
        await _teardown(hass, entry)


@pytest.mark.asyncio
async def test_r1t_only_bridge_diagnostics_does_not_borrow_foreign_r2t(hass) -> None:
    from custom_components.daikin_cycle_ml.const import (
        ATTR_LEAVING_WATER_AFTER_BUH,
        ATTR_LEAVING_WATER_BEFORE_BUH,
        CONF_P1P2_PREFIX,
    )
    from tests.test_533_p1p2_feedback import R1T_ONLY, _r1t_only_states

    states = _r1t_only_states()
    for entity_id, state in states.items():
        hass.states.async_set(entity_id, state)
    selected = p1p2.detect(states, "bridge0_")
    entry = _entry(hass, "p1p2_r1t_export", "epra12eav3", {
        CONF_P1P2_MAP: selected.mapping,
        CONF_P1P2_PREFIX: selected.prefix,
    })
    try:
        assert await async_setup_entry(hass, entry)
        coord = entry.runtime_data
        assert coord.db is not None and coord.db.is_open
        for raw, status, value in (
            ("34", "valid", 34), ("0", "valid", 0), ("131", "invalid", None),
            ("unavailable", "unavailable", None), ("34", "valid", 34),
        ):
            hass.states.async_set(R1T_ONLY, raw)
            await coord.async_refresh()
            exported = await async_get_config_entry_diagnostics(hass, entry)
            resolution = exported["source_resolution"]
            assert resolution["prefix"] == "bridge0_"
            assert resolution["mapping"]["leaving_r1t"] == R1T_ONLY
            assert "leaving_r2t" not in resolution["mapping"]
            roles = resolution["telemetry"]["role_status"]
            assert roles["leaving_r1t"] == status and "leaving_r2t" not in roles
            assert coord.data.attrs.get(ATTR_LEAVING_WATER_BEFORE_BUH) == value
            assert ATTR_LEAVING_WATER_AFTER_BUH not in coord.data.attrs
            assert (ATTR_LEAVING_WATER_AFTER_BUH in resolution["missing_required"]) == (value is None)
    finally:
        await _teardown(hass, entry)


@pytest.mark.asyncio
async def test_p1p2_healthy_reference_labels_the_cop_thermal_basis(hass) -> None:
    from time import time

    from custom_components.daikin_cycle_ml.const import CONF_P1P2_PREFIX

    dump = _load(hass, "epra12eav3_bridge0")
    selected = p1p2.detect(dump, "bridge0_")
    entry = _entry(hass, "p1p2_heat_basis", "epra12eav3", {
        CONF_P1P2_MAP: selected.mapping, CONF_P1P2_PREFIX: selected.prefix,
    })
    try:
        assert await async_setup_entry(hass, entry)
        coord = entry.runtime_data
        assert coord.db is not None and coord.db.is_open

        async def basis(expected: str) -> None:
            await coord.async_refresh()
            out = await async_get_config_entry_diagnostics(hass, entry)
            result = out["healthy_reference"]
            assert result["status"] == "withheld"
            assert result["snapshot_preflight"]["cop_basis"] == expected

        meter = "sensor.fixture_meter"
        hass.states.async_set(meter, "1300", {"unit_of_measurement": "W"})
        coord.power_sensor = meter
        await basis("bridge_calculated_heat_configured_meter")
        assert coord.data.cop == pytest.approx(5.8623, abs=1e-4)
        assert coord.data.cop_source == "espaltherma_heat_output"
        coord.power_sensor = None
        await basis("bridge_calculated_heat_electrical_unverified")

        coord.power_sensor = meter
        hass.states.async_set(
            selected.mapping["heat_power"], "7620", {"unit_of_measurement": "W"}, timestamp=time() - 700,
        )
        hass.states.async_set(selected.mapping["outdoor"], "-3.1", {"unit_of_measurement": "°C"})
        await basis("bridge_calculated_heat_configured_meter")
        assert 0 <= time() - coord.data.last_success_ts < 60  # aggregate, not proof of fresh thermal input

        foreign = "sensor.foreign_power_production_heatpump"
        hass.states.async_set(foreign, "7500", {"unit_of_measurement": "W"})
        coord.p1p2_map = {**coord.p1p2_map, "heat_power": foreign}
        await basis("bridge_thermal_path_unverified")

        coord.cop_sensor_entity = "sensor.fixture_explicit_cop"
        hass.states.async_set(coord.cop_sensor_entity, "3.6")
        await basis("external_cop_unverified")
        assert coord.data.cop == pytest.approx(3.6)
    finally:
        await _teardown(hass, entry)
