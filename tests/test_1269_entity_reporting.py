"""Reporting through ESP gaps must not create evidence or control input."""
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml.const import (
    ATTR_INDOOR_AMBIENT_R1T,
    ATTR_INV_FREQUENCY_RPS,
    SOURCE_TYPE_AUTO,
)
from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator
from custom_components.daikin_cycle_ml.diagnostics import _entities_registry
from custom_components.daikin_cycle_ml.sensor import SENSOR_DEFS
from tests.test_574_blueprint_support import SRC, _setup
from tests.test_v2_flap_recovery_e2e import _full_attrs
from tests.test_v2_ha_lifecycle_e2e import (
    _make_entry,
    _patch_platforms,
    _set_v2_entities,
    _teardown,
)


async def test_registry_audit_on_setup_and_source_loss(hass):
    entry = await _setup(hass)
    try:
        for missing in (False, True):
            if missing:
                hass.states.async_remove(SRC)
                await entry.runtime_data.async_refresh()
                await hass.async_block_till_done()
            result = _entities_registry(hass, entry)
            counts = result["reporting_counts"]
            assert sum(counts.values()) == result["registered"] >= 85
            assert counts["unavailable"] == counts["missing"] == 0
            assert counts["reporting"] > 0
            for row in result["entries"]:
                if row["reporting_status"] == "unknown":
                    assert row["reason_unknown"], row["entity_id"]
            assert not entry.runtime_data.data.errors
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("linked", [True, False])
async def test_delayed_individual_with_fresh_meter_and_composite(hass, freezer, monkeypatch, linked):
    _patch_platforms(hass)
    entry = _make_entry(hass, "reporting", SOURCE_TYPE_AUTO)
    c = DaikinCycleMLCoordinator(hass, entry)
    c.power_sensor = "sensor.test_power"
    monkeypatch.setattr(c, "_same_telemetry_device", lambda ids: linked)
    c._maybe_collect_cop_sample = AsyncMock()
    frame = {**_full_attrs(), ATTR_INV_FREQUENCY_RPS: 25, ATTR_INDOOR_AMBIENT_R1T: 21}
    values = {spec["key"]: spec["value_fn"] for spec in SENSOR_DEFS}
    try:
        _set_v2_entities(hass, frame)
        c.data = await c._async_update_data()
        assert c.data.state == "running"
        assert c.data.quality_live is not None
        first = c.data
        c._maybe_collect_cop_sample.reset_mock()
        freezer.tick(450)
        hass.states.async_set(SRC, "Online", frame)
        hass.states.async_set(c.power_sensor, "0.68", {"unit_of_measurement": "kW"})
        c._heat_loss = {"published": True, "ua_w_k": 360, "gains_w": 1600}
        c.data = snap = await c._async_update_data()
        assert not snap.errors and snap.report_hold == "reports_out_of_window"
        assert snap.quality_live is None and snap.quality_as_of == first.last_sample_ts
        assert values["quality_today"](snap, c) == first.quality_live
        assert values["electrical_power_estimated"](snap, c) == 680
        heat = values["thermal_power_live"](snap, c)
        balance = values["building_heat_balance"](snap, c)
        if linked:
            assert heat > 0 and balance == pytest.approx(heat - 2.9, abs=0.01)
        else:
            assert heat is None and balance is None
        assert snap.cop is None and snap.electrical_power_w is None
        assert values["cop_degradation_status"](snap, c) is None
        freezer.tick(150)
        c.data = stale = await c._async_update_data()
        assert stale.display_meter_w is None and not stale.display_balance
        c._maybe_collect_cop_sample.assert_not_awaited()
        _set_v2_entities(hass, frame)
        c.data = await c._async_update_data()
        assert not c.data.errors and not c.data.report_hold
    finally:
        await _teardown(hass, entry)


async def test_audit_distinguishes_unavailable_missing_and_disabled(hass):
    from homeassistant.helpers import entity_registry as er

    entry = _make_entry(hass, "audit")
    registry = er.async_get(hass)
    try:
        for label in ("0", "unknown", "unavailable", "missing", "disabled"):
            ent = registry.async_get_or_create(
                "sensor", "daikin_cycle_ml", f"audit_{label}", config_entry=entry,
                disabled_by=er.RegistryEntryDisabler.USER if label == "disabled" else None,
            )
            if label not in ("missing", "disabled"):
                hass.states.async_set(ent.entity_id, label, {"reason_unknown": "collecting", "big": "x" * 5000})
        audit = _entities_registry(hass, entry)
        assert audit["reporting_counts"] == {
            "reporting": 1, "unknown": 1, "unavailable": 1, "missing": 1, "disabled": 1,
        }
        unknown = next(row for row in audit["entries"] if row["reporting_status"] == "unknown")
        assert unknown["attributes"]["_truncated"] and unknown["reason_unknown"] == "collecting"
    finally:
        await _teardown(hass, entry)
