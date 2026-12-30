"""Real HA reconfigure success must immediately apply the new source/model."""
import pytest
from custom_components.daikin_cycle_ml.const import ATTR_OUTDOOR_AIR_R1T
from tests.test_ha_quality_full_lifecycle import (
    A,B,MODEL,OTHER_MODEL,PRICE_A,prepare,source,wizard,loaded,energy_option,
    _disable_options_reload,  # autouse: keep actual HA reload, no unit mock
)

@pytest.mark.parametrize('kind',['monolithic','individual','p1p2','auto'])
async def test_successful_reconfigure_updates_live_runtime_without_manual_reload(hass,kind,monkeypatch):
    prepare(hass,kind);source(hass,B,13.25)
    hass.states.async_set(PRICE_A,'0.20',{'unit_of_measurement':'EUR/kWh'})
    created=await wizard(hass,kind)
    assert created['type']=='create_entry'
    eid=created['result'].entry_id;entry=loaded(hass,eid)
    await energy_option(hass,eid,PRICE_A);entry=loaded(hass,eid)
    old_runtime=entry.runtime_data
    assert old_runtime.data.datasheet_model==MODEL
    from unittest.mock import AsyncMock
    # Observe the real reload without suppressing it. OptionsFlowWithReload
    # does not register a redundant config-entry update listener.
    assert not entry.update_listeners
    reload = AsyncMock(wraps=hass.config_entries.async_reload)
    with monkeypatch.context() as m:
        m.setattr(hass.config_entries, "async_reload", reload)
        result=await wizard(hass,'monolithic',B,OTHER_MODEL,reconfigure=eid)
        reload.assert_awaited_once_with(eid)
    assert result['type']=='abort' and result['reason']=='reconfigure_successful'
    entry=loaded(hass,eid)
    assert entry.data['source_sensor']==B and entry.data['model']==OTHER_MODEL
    assert entry.options['energy_import_price']==PRICE_A and entry.options['battery_target_soc']==65
    new_runtime=entry.runtime_data
    observed=(new_runtime.source_entity,new_runtime.source_type,new_runtime.data.datasheet_model,new_runtime.data.source_entity_ids)
    expected=(B,'monolithic',OTHER_MODEL,(B,))
    assert observed==expected and new_runtime is not old_runtime, (
        'successful real HA reconfigure left live coordinator/model/source stale',kind,observed,expected,new_runtime is old_runtime)
    assert float(new_runtime.data.attrs[ATTR_OUTDOOR_AIR_R1T])==13.25
    await hass.config_entries.async_remove(eid);await hass.async_block_till_done()


@pytest.mark.parametrize("block", ["held", "reserved", "fleet_holding", "journal_failure", "reload_failed", "reload_exception"])
async def test_reconfigure_never_abandons_control_or_reports_failed_reload_as_success(hass, monkeypatch, block):
    """The same real wizard is refused without mutation before unsafe reload."""
    from unittest.mock import AsyncMock
    from custom_components.daikin_cycle_ml.const import DOMAIN
    prepare(hass,"monolithic")
    source(hass,B,13.25)
    created=await wizard(hass,"monolithic")
    eid=created["result"].entry_id
    entry=loaded(hass,eid)
    runtime=entry.runtime_data
    native=runtime.control.native
    old=(dict(entry.data),dict(entry.options),entry.title,entry.unique_id)
    try:
        # Exercise only simulated block/read errors. No native device call.
        with monkeypatch.context() as m:
            if block=="held":
                m.setattr(runtime.control,"state",{**runtime.control.state,"held":{"test":{}}})
            elif block=="reserved":
                m.setattr(native,"reserved",True)
            elif block=="fleet_holding":
                from custom_components.daikin_cycle_ml import native_fleet
                m.setattr(native_fleet, "holding", lambda _: {"room": True})
            elif block=="journal_failure":
                m.setattr(type(native.journal),"read",AsyncMock(side_effect=OSError("test")))
            elif block=="reload_failed":
                m.setattr(hass.config_entries,"async_reload",AsyncMock(return_value=False))
            else:
                m.setattr(hass.config_entries,"async_reload",AsyncMock(side_effect=RuntimeError("reload failed")))
            result=await wizard(hass,"monolithic",B,OTHER_MODEL,reconfigure=eid)
            assert result["type"]=="abort"
            assert result["reason"]==("reconfigure_reload_failed" if block in ("reload_failed", "reload_exception") else "reconfigure_control_pending")
            assert (dict(entry.data),dict(entry.options),entry.title,entry.unique_id)==old
            assert entry.runtime_data is runtime and runtime.source_entity==A
        result=await wizard(hass,"monolithic",B,OTHER_MODEL,reconfigure=eid)
        assert result["reason"]=="reconfigure_successful"
        assert loaded(hass,eid).runtime_data.source_entity==B
    finally:
        if hass.config_entries.async_get_entry(eid) is not None:
            await hass.config_entries.async_remove(eid)
        await hass.async_block_till_done()


async def test_legacy_reconfigure_listener_reloads_once(hass, monkeypatch):
    """The compatibility listener, not a second explicit reload, owns the reload."""
    from unittest.mock import AsyncMock
    from custom_components import daikin_cycle_ml as component
    from custom_components.daikin_cycle_ml import config_flow

    monkeypatch.setattr(component, "NEEDS_MANUAL_RELOAD", True)
    monkeypatch.setattr(config_flow, "NEEDS_MANUAL_RELOAD", True)
    prepare(hass, "monolithic")
    source(hass, B, 13.25)
    created = await wizard(hass, "monolithic")
    eid = created["result"].entry_id
    entry = loaded(hass, eid)
    old = entry.runtime_data
    assert len(entry.update_listeners) == 1
    reload = AsyncMock(wraps=hass.config_entries.async_reload)
    try:
        with monkeypatch.context() as m:
            m.setattr(hass.config_entries, "async_reload", reload)
            result = await wizard(hass, "monolithic", B, OTHER_MODEL, reconfigure=eid)
            reload.assert_awaited_once_with(eid)
        assert result["reason"] == "reconfigure_successful"
        new = loaded(hass, eid)
        assert new.runtime_data is not old
        assert new.runtime_data.source_entity == B
        assert new.data["model"] == OTHER_MODEL
        assert len(new.update_listeners) == 1
    finally:
        await hass.config_entries.async_remove(eid)
        await hass.async_block_till_done()


async def test_source_claimed_during_native_ownership_read_is_refused(hass, monkeypatch):
    """A different config flow can commit the requested source while the ownership check yields."""
    from asyncio import current_task
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    from custom_components.daikin_cycle_ml.const import DOMAIN
    from custom_components.daikin_cycle_ml.config_flow import DaikinCycleMLConfigFlow

    prepare(hass, "monolithic")
    source(hass, B, 13.25)
    created = await wizard(hass, "monolithic")
    entry = loaded(hass, created["result"].entry_id)
    runtime = entry.runtime_data
    journal = runtime.control.native.journal
    original_read = type(journal).read
    task = current_task()
    sibling = MockConfigEntry(domain=DOMAIN, data={"source_sensor": B, "model": MODEL})
    claimed = False

    async def read_then_claim(self):
        nonlocal claimed
        result = await original_read(self)
        if self is journal and current_task() is task and not claimed:
            sibling.add_to_hass(hass)
            claimed = True
        return result

    before = (dict(entry.data), dict(entry.options), entry.title, entry.unique_id)
    flow = DaikinCycleMLConfigFlow()
    flow.hass = hass
    flow.context = {"source": "reconfigure", "entry_id": entry.entry_id}
    try:
        with monkeypatch.context() as m:
            m.setattr(type(journal), "read", read_then_claim)
            result = await flow._update_and_abort(
                entry, title="New title", data_updates={"source_sensor": B, "model": OTHER_MODEL}
            )
        assert claimed
        assert result["type"] == "abort" and result["reason"] == "already_configured"
        assert (dict(entry.data), dict(entry.options), entry.title, entry.unique_id) == before
        assert entry.runtime_data is runtime and runtime.source_entity == A
        assert hass.config_entries.async_get_entry(sibling.entry_id).data["source_sensor"] == B
    finally:
        if claimed:
            await hass.config_entries.async_remove(sibling.entry_id)
        await hass.config_entries.async_remove(entry.entry_id)
        await hass.async_block_till_done()
