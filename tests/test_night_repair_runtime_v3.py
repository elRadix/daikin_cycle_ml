"""Verify the late Repairs witness through actual DCM coordinator refresh."""
import asyncio
import pytest
from homeassistant.helpers import issue_registry as ir
from custom_components.daikin_cycle_ml import repairs, diagnostics
from custom_components.daikin_cycle_ml.const import DOMAIN, CONF_DHW_PRESENT, DHW_PRESENT_NEVER
import json
from pytest_homeassistant_custom_component.common import MockConfigEntry
from custom_components.daikin_cycle_ml.const import ATTR_DHW_TANK_TEMP
from custom_components.daikin_cycle_ml.engine.notification_engine import BINARY_ALERT_MAP
from tests.test_574_blueprint_support import FIX
from tests.test_588_card_setup import real_reload
from tests import test_574_blueprints as blueprint


def _attrs(temp):
    attrs=json.loads(FIX.read_text())["source"]["attributes"]
    attrs[ATTR_DHW_TANK_TEMP]=float(temp)
    return attrs

async def _install(hass, tag, temp, *, muted=False):
    source=f"sensor.night_unit_{tag}"
    hass.states.async_set(source,"Online",_attrs(temp))
    opts={"compressor_rps_threshold":3,"energy_tank":230 if tag=="a" else 300,
          "persistent_enabled":False,"notify_service":f"notify.night_fixture_{tag}",
          "quiet_hours_enabled":True,"quiet_hours_start":"22:00","quiet_hours_end":"07:00",
          **{f"alert_enabled_{kind}":False for kind in BINARY_ALERT_MAP}}
    opts["alert_enabled_source_stale"]=not muted
    entry=MockConfigEntry(domain=DOMAIN,title=f"fixture {tag}",data={"source_sensor":source,"model":"erga08evh7"},options=opts)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry,source



@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("transition", ["unchanged", "removed"])
async def test_real_refresh_dhw_repair_does_not_outlive_removed_entry(hass, tmp_path, monkeypatch, transition):
    hass.config.config_dir = str(tmp_path)
    a, sa = await _install(hass, "a", 45)
    b, sb = await _install(hass, "b", 62)
    hass.config_entries.async_update_entry(a, options={**a.options, CONF_DHW_PRESENT:DHW_PRESENT_NEVER})
    assert await hass.config_entries.async_reload(a.entry_id)
    await hass.async_block_till_done()
    ca, cb = a.runtime_data, b.runtime_data
    assert ca.dhw_present is False and ca._dhw_present_resolved
    registry = ir.async_get(hass)
    aid = f"{repairs.ISSUE_DHW_MISSING_SUSPECT}_{a.entry_id}"
    bid = f"{repairs.ISSUE_SOURCE_STALE}_{b.entry_id}"
    repairs._set_source_stale_repair(hass, b.entry_id, True)
    assert registry.async_get_issue(DOMAIN, bid) is not None
    entered, release = asyncio.Event(), asyncio.Event()
    async def delayed_count():
        entered.set()
        await release.wait()
        return 2
    # Only the delayed reply is controlled, all HA lifecycle and DHW settings are real.
    monkeypatch.setattr(ca.db, "async_get_dhw_cycle_count", delayed_count)
    hass.states.async_set(sa, "Online", _attrs(46))
    task = hass.async_create_task(ca.async_refresh(), "fixture active coordinator refresh")
    removal = None
    try:
        await asyncio.wait_for(entered.wait(), 10)
        if transition == "removed":
            removal = hass.async_create_task(hass.config_entries.async_remove(a.entry_id), "fixture actual remove")
            finished, _ = await asyncio.wait({removal}, timeout=6)
            if not finished:
                # A correctly awaited in-flight refresh can complete before
                # removal. Do not deadlock or cancel genuine HA lifecycle.
                release.set()
                await asyncio.wait_for(removal, 15)
            else:
                await removal
                assert hass.config_entries.async_get_entry(a.entry_id) is None
                assert registry.async_get_issue(DOMAIN, aid) is None
        release.set()
        await asyncio.gather(task, return_exceptions=True)
        if transition == "removed":
            assert hass.config_entries.async_get_entry(a.entry_id) is None
        assert hass.config_entries.async_get_entry(b.entry_id) is b
        assert b.runtime_data is cb
        assert registry.async_get_issue(DOMAIN,bid) is not None
        assert not any(row["issue_id"] == aid for row in diagnostics._repairs_snapshot(hass, b.entry_id)["active"])
        assert (registry.async_get_issue(DOMAIN,aid) is not None) == (transition=="unchanged")
    finally:
        release.set()
        await asyncio.gather(task, return_exceptions=True)
        if removal is not None:
            await asyncio.gather(removal, return_exceptions=True)
        for e in (a,b):
            if hass.config_entries.async_get_entry(e.entry_id) is not None:
                await hass.config_entries.async_remove(e.entry_id)
        await hass.async_block_till_done()
