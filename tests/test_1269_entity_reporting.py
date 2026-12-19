"""Reporting through ESP gaps must not create evidence or control input."""
import time
from unittest.mock import AsyncMock

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.const import (
    ATTR_COP,
    ATTR_INDOOR_AMBIENT_R1T,
    ATTR_INV_FREQUENCY_RPS,
    DOMAIN,
    SOURCE_TYPE_AUTO,
)
from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator
from custom_components.daikin_cycle_ml.diagnostics import _entities_registry
from custom_components.daikin_cycle_ml.sensor import SENSOR_DEFS
from tests.test_574_blueprint_support import SRC, _setup
from tests.test_990_local_hybrid_cop import _samples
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
    # The carried score is per local day: keep the 450 s and 150 s ticks away
    # from midnight (a run at 23:53 local crossed it).
    freezer.move_to("2026-12-14T20:00:00+00:00")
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
        assert not snap.errors
        assert values["electrical_power_estimated"](snap, c) == 680
        heat = values["thermal_power_live"](snap, c)
        balance = values["building_heat_balance"](snap, c)
        if linked:
            assert snap.report_hold is None
            assert snap.source_entity_ids == (SRC,)
            assert snap.last_success_ts > first.last_sample_ts
            assert heat > 0 and balance is None
            assert c._maybe_collect_cop_sample.await_count == 1
        else:
            assert snap.report_hold == "reports_out_of_window"
            assert snap.quality_live is None and snap.quality_as_of == first.last_sample_ts
            assert values["quality_today"](snap, c) == first.quality_live
            assert heat is None and balance is None
            assert snap.cop is None and snap.electrical_power_w is None
            assert values["cop_degradation_status"](snap, c) is None
        c._maybe_collect_cop_sample.reset_mock()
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


async def test_empty_startup_then_populated_history_with_delayed_reports(hass, freezer):
    await hass.config.async_set_time_zone("Europe/Brussels")
    freezer.move_to("2026-12-18 09:01:00+00:00")
    _set_v2_entities(hass, {**_full_attrs(), ATTR_INV_FREQUENCY_RPS: 25})
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"model": "epra12eav3", "source_type": SOURCE_TYPE_AUTO, "source_sensor": SRC},
        options={"power_sensor_entity": "sensor.test_meter"},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    try:
        await hass.async_block_till_done()
        c = entry.runtime_data
        assert c.data.spf_state["spf_season"] is None
        initial_spf = await c.db.async_get_model_state("spf_state")
        now = time.time()
        await _samples(c.db, [(now - 300 * i, 5.32, "heating", 0, 0) for i in range(1, 98)])
        await c.db.async_rollup_cop_hourly(window_hours=12)
        freezer.tick(450)
        _set_v2_entities(hass, {ATTR_COP: 7.25})
        hass.states.async_set("sensor.test_meter", "645", {"unit_of_measurement": "W"})
        await c.async_refresh()
        await hass.async_block_till_done()
        report = _entities_registry(hass, entry)
        states = {row["unique_id"].split(entry.entry_id + "_")[-1]: row["state"] for row in report["entries"]}
        assert report["reporting_counts"]["unavailable"] == 0
        assert c.data.cop_combined_today["samples_today"] == 97
        assert await c.db.async_get_model_state("spf_state") == initial_spf
        assert c.data.retained_individual and c.data.cop is None
        for key in ("cop_today", "cop_combined_today", "spf_season", "spf_ytd", "scop_running_365d", "cop_mean_day"):
            assert float(states[key]) == 5.32
        assert float(states["electrical_power_estimated"]) == 645
        assert states["thermal_power_live"] == "unknown"
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


async def test_audit_counts_beyond_detail_limit(hass):
    from homeassistant.helpers import entity_registry as er

    entry = _make_entry(hass, "large_registry")
    try:
        for i in range(257):
            er.async_get(hass).async_get_or_create("sensor", "daikin_cycle_ml", f"gap_{i}", config_entry=entry)
        audit = _entities_registry(hass, entry)
        assert audit["listed"] == 256 and audit["truncated"]
        assert audit["reporting_counts"]["missing"] == 257
    finally:
        await _teardown(hass, entry)


async def test_unusable_display_inputs_and_no_previous_score(hass, monkeypatch, freezer):
    from custom_components.daikin_cycle_ml import coordinator as co
    from custom_components.daikin_cycle_ml.const import (ATTR_FLOW_SENSOR, ATTR_OUTDOOR_AIR_R1T, CONF_OUTDOOR_SENSOR)
    from custom_components.daikin_cycle_ml.coordinator import DataSnapshot
    from custom_components.daikin_cycle_ml.sensor import _unknown_reason

    _patch_platforms(hass)
    entry = _make_entry(hass, "display", SOURCE_TYPE_AUTO)
    c = DaikinCycleMLCoordinator(hass, entry)
    c.power_sensor = "sensor.test_invalid_meter"
    monkeypatch.setattr(c, "_same_telemetry_device", lambda ids: True)
    frame = {**_full_attrs(), ATTR_INV_FREQUENCY_RPS: 25}
    try:
        _set_v2_entities(hass, frame)
        c.data = await c._async_update_data()
        assert c.data.state == "running"
        c.data.quality_live = None
        freezer.tick(450)
        hass.states.async_set(c.power_sensor, "unknown")
        snap = await c._async_update_data()
        assert not snap.errors and snap.display_meter_w is None
        assert snap.display_quality is None and snap.quality_as_of is None
        assert _unknown_reason("hp_specs", DataSnapshot(), {}) == "model_not_configured"

        hass.states.async_set(SRC, "Online", frame)
        choice = c._resolve_auto_source()
        for overrides in ({ATTR_INV_FREQUENCY_RPS: 0}, {ATTR_FLOW_SENSOR: 0}):
            choice.mono_attrs = {**frame, **overrides}
            c._display_during_hold(snap, choice)
            assert not snap.display_balance
        choice.mono_attrs = {**frame, ATTR_INDOOR_AMBIENT_R1T: float("nan"), ATTR_OUTDOOR_AIR_R1T: float("inf")}
        c._display_during_hold(snap, choice)
        assert snap.display_balance["balance_kw"] is None
        assert _unknown_reason("building_heat_balance", snap, {}) == "missing_room_temperature_or_loss_fit"

        # Also defend against malformed values from the resolved sensor helpers,
        # not just invalid attributes filtered by the raw-frame parser.
        c.options[CONF_OUTDOOR_SENSOR] = "sensor.test_invalid_outdoor"
        hass.states.async_set("sensor.test_invalid_outdoor", "8")
        monkeypatch.setattr(co, "_pick_room", lambda *_: (float("nan"), "sensor"))
        monkeypatch.setattr(c, "_building_outdoor", lambda _: float("inf"))
        checked = []
        monkeypatch.setattr(co._thermal_battery, "house_loss_kw",
                            lambda _, indoor, outdoor: checked.append((indoor, outdoor)))
        choice.mono_attrs = frame
        c._display_during_hold(snap, choice)
        assert checked == [(None, None)]
        assert snap.display_balance["balance_kw"] is None
        monkeypatch.setattr(co, "_pick_room", lambda *_: (21.0, "sensor"))
        monkeypatch.setattr(c, "_building_outdoor", lambda _: 8.0)
        c._display_during_hold(snap, choice)
        assert checked == [(None, None), (21.0, 8.0)]
    finally:
        await _teardown(hass, entry)
