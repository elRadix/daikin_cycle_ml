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


@pytest.mark.parametrize("block", ["held", "reserved", "fleet_holding", "journal_failure", "reload_failed"])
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
            else:
                m.setattr(hass.config_entries,"async_reload",AsyncMock(return_value=False))
            result=await wizard(hass,"monolithic",B,OTHER_MODEL,reconfigure=eid)
            assert result["type"]=="abort"
            assert result["reason"]==("reconfigure_reload_failed" if block=="reload_failed" else "reconfigure_control_pending")
            assert (dict(entry.data),dict(entry.options),entry.title,entry.unique_id)==old
            assert entry.runtime_data is runtime and runtime.source_entity==A
        result=await wizard(hass,"monolithic",B,OTHER_MODEL,reconfigure=eid)
        assert result["reason"]=="reconfigure_successful"
        assert loaded(hass,eid).runtime_data.source_entity==B
    finally:
        if hass.config_entries.async_get_entry(eid) is not None:
            await hass.config_entries.async_remove(eid)
        await hass.async_block_till_done()
