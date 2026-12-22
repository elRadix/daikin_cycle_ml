"""Mounted Home Assistant refresh and durable #1488 regression."""
from datetime import datetime, UTC
import asyncio
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from custom_components.daikin_cycle_ml.const import (
    DOMAIN, ATTR_INV_FREQUENCY_RPS, ATTR_COP, ATTR_LEAVING_WATER_AFTER_BUH,
    ATTR_INLET_WATER_R4T, ATTR_FLOW_SENSOR,
)
from tests.test_v2_flap_recovery_e2e import _full_attrs

AT = datetime(2026, 12, 22, 12, tzinfo=UTC)
SOURCE = "sensor.wp_bridge"
METER = "sensor.wp_power"
POWER = {"unit_of_measurement": "W", "device_class": "power"}
DAY_KEY = "unpaired_energy_acc.2026-12-22"


async def test_real_refresh_retains_independent_meter_only_pair(hass, freezer, monkeypatch):
    freezer.move_to(AT)
    paired = {**_full_attrs(), ATTR_INV_FREQUENCY_RPS: 25}
    meter_only = {**paired, ATTR_LEAVING_WATER_AFTER_BUH: paired[ATTR_INLET_WATER_R4T]}
    # The optional speed is genuinely unavailable, not zero. No hydraulic
    # lift and no external COP imply no thermal sample, but the pump and
    # independent power meter still attest to ongoing heating.
    meter_only.pop(ATTR_INV_FREQUENCY_RPS)
    meter_only.pop(ATTR_COP)
    hass.states.async_set(SOURCE, "Online", paired, force_update=True)
    hass.states.async_set(METER, "1000", POWER, force_update=True)
    entry = MockConfigEntry(domain=DOMAIN,
        data={"model": "ETVX12S23EJ6V", "source_sensor": SOURCE, "source_type": "monolithic"},
        options={"power_sensor_entity": METER})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    try:
        await hass.async_block_till_done()
        c = entry.runtime_data
        async def sample(frame, *, advance=30, meter=True):
            freezer.tick(advance)
            if meter:
                hass.states.async_set(METER, "1000", POWER, force_update=True)
            if frame is None:
                hass.states.async_remove(SOURCE)
            else:
                hass.states.async_set(SOURCE, "Online", frame, force_update=True)
            await c.async_refresh()
            await hass.async_block_till_done()
            assert not c.data.errors

        await sample(paired)
        baseline = c._ensure_energy_acc()["heating"]["el"]
        before_heat = c._ensure_energy_acc()["heating"]["th"]
        assert c.data.state == "running" and baseline > 0
        assert c.unpaired_energy_snapshot == {}

        # Checkpoint failure must withhold the pending observation. The next
        # checkpoint retries the same whole snapshot rather than re-booking it.
        save = c.db.async_commit_unpaired_energy
        async def busy(*a, **kw):
            raise OSError("simulated busy writer")
        monkeypatch.setattr(c.db, "async_commit_unpaired_energy", busy)
        await sample(meter_only)
        assert c.data.state == "running" and c.data.mode == "heating"
        assert c.data.power_w == 1000 and c.data.cop is None
        assert c._ensure_energy_acc()["heating"]["el"] == baseline
        assert c._ensure_energy_acc()["heating"]["th"] == before_heat
        assert c.unpaired_energy_snapshot == {}
        assert await c.db.async_get_model_state(DAY_KEY) is None
        monkeypatch.setattr(c.db, "async_commit_unpaired_energy", save)
        await c._persist_unpaired()
        expected = 1/120
        assert c.unpaired_energy_snapshot["heating"]["el"] == pytest.approx(expected)
        assert c.unpaired_energy_snapshot["heating"]["duration_s"] == 30
        await c._persist_unpaired()
        assert c.unpaired_energy_snapshot["heating"]["el"] == pytest.approx(expected)

        await sample(paired)
        assert c._ensure_energy_acc()["heating"]["el"] == pytest.approx(baseline + expected)
        assert c._ensure_energy_acc()["heating"]["th"] > before_heat
        # Same clock and receipt do not create an interval.
        await sample(meter_only, advance=0, meter=False)
        await c._persist_unpaired()
        assert c.unpaired_energy_snapshot["heating"]["el"] == pytest.approx(expected)

        # A fully absent source still breaks acquisition; the next sample
        # cannot retroactively fill the gap.
        await sample(None)
        await sample(meter_only)
        await c._persist_unpaired()
        assert c.unpaired_energy_snapshot["heating"]["el"] == pytest.approx(expected)

        # Reload uses the committed correction, not old endpoints.
        assert await hass.config_entries.async_unload(entry.entry_id)
        freezer.tick(30)
        hass.states.async_set(METER, "1000", POWER, force_update=True)
        hass.states.async_set(SOURCE, "Online", meter_only, force_update=True)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        c = entry.runtime_data
        assert c.unpaired_energy_snapshot["heating"]["el"] == pytest.approx(expected)
        await c._persist_unpaired()
        assert c.unpaired_energy_snapshot["heating"]["el"] == pytest.approx(expected)
        # A real refresh exception clears an otherwise usable endpoint.
        await sample(paired)
        assert c._unpaired_ledger.previous is not None
        def fail(*args):
            raise RuntimeError("simulated source processing failure")
        monkeypatch.setattr(c, "_track_setpoint", fail)
        freezer.tick(30)
        hass.states.async_set(SOURCE, "Online", paired, force_update=True)
        hass.states.async_set(METER, "1000", POWER, force_update=True)
        await c.async_refresh()
        await hass.async_block_till_done()
        assert c.data.errors == 1
        assert c._unpaired_ledger.previous is None
    finally:
        if entry.runtime_data is not None:
            await hass.config_entries.async_unload(entry.entry_id)

async def test_missing_hydraulics_frozen_path_owns_meter_only_not_recovery(hass, freezer):
    freezer.move_to(AT)
    paired = {**_full_attrs(), ATTR_INV_FREQUENCY_RPS: 25}
    partial = dict(paired)
    partial.pop(ATTR_INV_FREQUENCY_RPS)
    partial.pop(ATTR_COP)
    partial.pop(ATTR_INLET_WATER_R4T)  # truly absent critical role
    hass.states.async_set(SOURCE, "Online", paired, force_update=True)
    hass.states.async_set(METER, "1000", POWER, force_update=True)
    entry = MockConfigEntry(domain=DOMAIN,
        data={"model": "ETVX12S23EJ6V", "source_sensor": SOURCE, "source_type": "monolithic"},
        options={"power_sensor_entity": METER})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    try:
        await hass.async_block_till_done()
        c = entry.runtime_data
        async def sample(frame, *, advance=30, meter=True):
            freezer.tick(advance)
            if meter:
                hass.states.async_set(METER, "1000", POWER, force_update=True)
            if frame is None:
                hass.states.async_remove(SOURCE)
            else:
                hass.states.async_set(SOURCE, "Online", frame, force_update=True)
            await c.async_refresh()
            await hass.async_block_till_done()
            assert not c.data.errors

        await sample(paired)
        baseline = c._ensure_energy_acc()["heating"]["el"]
        before_heat = c._ensure_energy_acc()["heating"]["th"]
        original_start = c.data.cycle_start_ts
        assert baseline > 0 and original_start > 0
        await sample(partial)
        assert ATTR_INLET_WATER_R4T in c.data.missing_attrs
        assert c.data.report_hold == "partial_source"
        assert c.data.cycle_start_ts == original_start
        assert c.data.power_w is None
        assert c._last_energy_tick_ts == AT.timestamp() + 60
        assert c._ensure_energy_acc()["heating"]["el"] == baseline
        assert c._ensure_energy_acc()["heating"]["th"] == before_heat
        await c._persist_unpaired()
        assert c.unpaired_energy_snapshot["heating"]["el"] == pytest.approx(1/120)
        await sample(partial)
        await c._persist_unpaired()
        assert c.unpaired_energy_snapshot["heating"]["el"] == pytest.approx(1/60)
        await sample(paired)
        assert c._ensure_energy_acc()["heating"]["el"] == pytest.approx(baseline + 1/120)
        assert c.unpaired_energy_snapshot["heating"]["duration_s"] == 60

        # No source state cannot be reclassified as a partial thermal frame.
        await sample(None)
        await sample(partial)
        await c._persist_unpaired()
        assert c.unpaired_energy_snapshot["heating"]["duration_s"] == 60
        # The next exact fresh partial pair can establish a new interval.
        await sample(partial)
        await c._persist_unpaired()
        assert c.unpaired_energy_snapshot["heating"]["duration_s"] == 90
        await sample(paired)
        # Recovery once again books only its own ending-sample half minute.
        assert c._ensure_energy_acc()["heating"]["el"] == pytest.approx(baseline + 1/60)
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
