"""Actual HA flow manager, integration platforms, registry and per-entry SQLite.
No device service or production data; synthetic source readings only.
"""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch
import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import device_registry as dr
from homeassistant.exceptions import ConfigEntryNotReady
from custom_components.daikin_cycle_ml.const import DOMAIN, REQUIRED_ATTRIBUTES, ATTR_OUTDOOR_AIR_R1T, DEFAULT_INDIVIDUAL_PREFIX
from custom_components.daikin_cycle_ml.engine.espaltherma_v2.slug import make_json_key
from custom_components.daikin_cycle_ml import config_flow_p1p2 as p1
from tests.test_512_p1p2_config_flow import _load, _suggested

A='sensor.lifecycle_lab_source_a'
B='sensor.lifecycle_lab_source_b'
SIB='sensor.lifecycle_lab_sibling'
PRICE_A='sensor.lifecycle_lab_price_a'
PRICE_B='sensor.lifecycle_lab_price_b'
MODEL='epra12eav3'
OTHER_MODEL='epra08eav3'
MARK='enterprise_lifecycle_probe_v1'
STEPS={
    'attributes':{},
    'cycle':{'compressor_rps_threshold':3,'fallback_power_threshold_w':200},
    'pendulum':{'short_run_threshold_min':20,'short_off_threshold_min':5,'pendulum_cycles_per_day':35,'dhw_pendulum_cycles_per_hour':3},
    'quality':{'good_run_threshold_min':45,'good_dt_threshold_k':5.,'good_off_threshold_min':20,'target_cycles_per_day':8},
    'notifications':{'persistent_enabled':True,'quiet_hours_enabled':False},
    'finalize':{},
}


@pytest.fixture(autouse=True)
def _disable_options_reload(hass,tmp_path):
    # Override repo's unit-only autouse mock. This test must exercise actual
    # ConfigEntries.async_reload and async_schedule_reload, not AsyncMocks.
    hass.config.config_dir=str(tmp_path/'ha-config')
    Path(hass.config.config_dir).mkdir()
    yield


def attrs(temp):return {**dict.fromkeys(REQUIRED_ATTRIBUTES,0),ATTR_OUTDOOR_AIR_R1T:temp}

def source(hass,entity,temp):hass.states.async_set(entity,'ok',attrs(temp))

def prepare(hass,kind):
    if kind=='p1p2':_load(hass,'epra12eav3_bridge0')
    elif kind=='individual':
        for label,value in attrs(7.5).items():hass.states.async_set(DEFAULT_INDIVIDUAL_PREFIX+make_json_key(label),str(value))
    else:source(hass,A,7.5)


async def wizard(hass,kind,entity=A,model=MODEL,reconfigure=None):
    flow=hass.config_entries.flow
    if reconfigure:
        result=await flow.async_init(DOMAIN,context={'source':'reconfigure','entry_id':reconfigure})
        result=await flow.async_configure(result['flow_id'],{'next_step_id':'reconfigure_full'})
    else:result=await flow.async_init(DOMAIN,context={'source':'user'})
    assert result['step_id']=='user'
    result=await flow.async_configure(result['flow_id'],{'family':'epra','source_type':kind})
    if kind=='p1p2':
        assert result['step_id']=='p1p2_map'
        data={k:_suggested(result,k) for k in p1.FORM_ROLES if _suggested(result,k)}
        result=await flow.async_configure(result['flow_id'],data)
        assert result['step_id']=='model_p1p2'
        result=await flow.async_configure(result['flow_id'],{'model':model})
    elif kind=='individual':
        assert result['step_id']=='individual_prefix'
        result=await flow.async_configure(result['flow_id'],{'individual_prefix':DEFAULT_INDIVIDUAL_PREFIX})
        assert result['step_id']=='individual_review'
        result=await flow.async_configure(result['flow_id'],{})
        assert result['step_id']=='model'
        result=await flow.async_configure(result['flow_id'],{'source_sensor':entity,'model':model,'attribute_mode':'auto'})
    else:
        assert result['step_id']=='model'
        result=await flow.async_configure(result['flow_id'],{'source_sensor':entity,'model':model,'attribute_mode':'auto'})
    for _ in range(12):
        if result['type']!='form':break
        assert not result.get('errors'),(kind,result.get('step_id'),result.get('errors'))
        step=result['step_id'];assert step in STEPS,(kind,step)
        result=await flow.async_configure(result['flow_id'],STEPS[step])
    await hass.async_block_till_done()
    return result


def registry(hass,eid):
    reg=er.async_get(hass)
    rows=er.async_entries_for_config_entry(reg,eid)
    return {r.unique_id:(r.entity_id,r.device_id) for r in rows}


def devices(hass,eid):
    return {d.id for d in dr.async_entries_for_config_entry(dr.async_get(hass),eid)}


def loaded(hass,eid):
    e=hass.config_entries.async_get_entry(eid)
    assert e is not None and e.state is ConfigEntryState.LOADED, (eid,getattr(e,'state',None))
    assert e.runtime_data.db is not None and e.runtime_data.db.is_open
    return e


async def energy_option(hass,eid,price):
    opts=hass.config_entries.options
    form=await opts.async_init(eid)
    form=await opts.async_configure(form['flow_id'],{'next_step_id':'energy'})
    result=await opts.async_configure(form['flow_id'],{'energy_import_price':price,'price_factor':1.,'price_adder':0.,'plan_preheat_k':1.,'plan_coast_k':.5,'solar_share':'proportional','battery_target_soc':65})
    assert result['type']=='create_entry',result.get('errors')
    await hass.async_block_till_done()


@pytest.mark.parametrize('kind',['monolithic','individual','p1p2','auto'])
async def test_real_wizard_options_reconfigure_reload_remove_readd(hass,kind):
    prepare(hass,kind);source(hass,B,13.25);source(hass,SIB,4.0)
    hass.states.async_set(PRICE_A,'0.20',{'unit_of_measurement':'EUR/kWh'})
    hass.states.async_set(PRICE_B,'0.37',{'unit_of_measurement':'EUR/kWh'})
    result=await wizard(hass,kind)
    assert result['type']=='create_entry'
    eid=result['result'].entry_id;entry=loaded(hass,eid)
    original=registry(hass,eid);original_devices=devices(hass,eid)
    assert original and len(original_devices)==1
    assert len({v[0] for v in original.values()})==len(original)
    assert entry.runtime_data.source_type==kind
    await entry.runtime_data.db.async_set_model_state(MARK,{'entry':eid,'value':42})
    path=Path(entry.runtime_data.db.path);assert path.exists()
    original_options=dict(entry.options)
    # Install another real distinct system only once per matrix to verify data
    # and registry isolation, without duplicating known same-source defect.
    sibling_id=None
    if kind=='monolithic':
        sib_result=await wizard(hass,'monolithic',SIB)
        sibling_id=sib_result['result'].entry_id;sib=loaded(hass,sibling_id)
        sib_registry=registry(hass,sibling_id);sib_devices=devices(hass,sibling_id);sib_path=Path(sib.runtime_data.db.path)
        assert sibling_id!=eid and path!=sib_path and not (set(original)&set(sib_registry))
        assert not (original_devices&sib_devices)
        assert await sib.runtime_data.db.async_get_model_state(MARK) is None
        await sib.runtime_data.db.async_set_model_state(MARK,{'sibling':True})
    await energy_option(hass,eid,PRICE_A);entry=loaded(hass,eid)
    assert entry.options['energy_import_price']==PRICE_A and entry.options['battery_target_soc']==65
    assert entry.options['pendulum_cycles_per_day']==original_options['pendulum_cycles_per_day']
    assert await entry.runtime_data.db.async_get_model_state(MARK)=={'entry':eid,'value':42}
    # Cancel an actual reconfigure wizard: no entry/source/model/options mutation.
    flow=hass.config_entries.flow
    before=dict(entry.data);opts_before=dict(entry.options)
    cancel=await flow.async_init(DOMAIN,context={'source':'reconfigure','entry_id':eid})
    cancel=await flow.async_configure(cancel['flow_id'],{'next_step_id':'reconfigure_full'})
    cancel=await flow.async_configure(cancel['flow_id'],{'family':'epra','source_type':'monolithic'})
    cancel=await flow.async_configure(cancel['flow_id'],{'source_sensor':B,'model':OTHER_MODEL,'attribute_mode':'auto'})
    assert cancel['type']=='form';flow.async_abort(cancel['flow_id']);await hass.async_block_till_done()
    assert dict(loaded(hass,eid).data)==before and dict(loaded(hass,eid).options)==opts_before
    # Full reconfiguration changes source family and model, while retaining
    # unrelated energy/provider choices and durable history for the same entry.
    changed=await wizard(hass,'monolithic',B,OTHER_MODEL,reconfigure=eid)
    assert changed['type']=='abort' and changed['reason']=='reconfigure_successful'
    entry=loaded(hass,eid)
    assert entry.data['source_sensor']==B and entry.data['model']==OTHER_MODEL
    assert entry.data.get('source_type','monolithic')=='monolithic'
    assert entry.options['energy_import_price']==PRICE_A and entry.options['battery_target_soc']==65
    # Positive control: explicit real reload binds persisted settings. The
    # separate live-witness test checks reconfigure alone, without this action.
    assert await hass.config_entries.async_reload(eid);await hass.async_block_till_done();entry=loaded(hass,eid)
    assert entry.runtime_data.data.datasheet_model==OTHER_MODEL
    assert entry.runtime_data.source_entity==B and entry.runtime_data.source_type=='monolithic'
    assert entry.runtime_data.data.source_entity_ids==(B,)
    assert float(entry.runtime_data.data.attrs[ATTR_OUTDOOR_AIR_R1T])==13.25
    assert Path(entry.runtime_data.db.path)==path and await entry.runtime_data.db.async_get_model_state(MARK)=={'entry':eid,'value':42}
    await energy_option(hass,eid,PRICE_B);entry=loaded(hass,eid)
    assert entry.options['energy_import_price']==PRICE_B
    # An additional explicit reload must not duplicate entities or lose history.
    reg_before=registry(hass,eid);dev_before=devices(hass,eid)
    assert await hass.config_entries.async_reload(eid);await hass.async_block_till_done();entry=loaded(hass,eid)
    assert registry(hass,eid)==reg_before and devices(hass,eid)==dev_before
    assert entry.options['energy_import_price']==PRICE_B and entry.runtime_data.data.source_entity_ids==(B,)
    assert await entry.runtime_data.db.async_get_model_state(MARK)=={'entry':eid,'value':42}
    # The common registry unique IDs retain their entity and device binding
    # across a model change; optional newly supported entities may legitimately differ.
    common=set(original)&set(reg_before);assert common
    assert all(original[u]==reg_before[u] for u in common)
    assert original_devices==dev_before
    removed=await hass.config_entries.async_remove(eid);await hass.async_block_till_done()
    assert removed is not None and hass.config_entries.async_get_entry(eid) is None
    assert not registry(hass,eid) and not devices(hass,eid) and not path.exists()
    if sibling_id:
        sibling=loaded(hass,sibling_id)
        assert registry(hass,sibling_id)==sib_registry and devices(hass,sibling_id)==sib_devices
        assert sib_path.exists() and await sibling.runtime_data.db.async_get_model_state(MARK)=={'sibling':True}
        assert sibling.data['source_sensor']==SIB
    # Re-add the SAME selected physical source only AFTER prior entry removal.
    new=await wizard(hass,'monolithic',B,OTHER_MODEL)
    assert new['type']=='create_entry' and new['result'].entry_id!=eid
    replacement=loaded(hass,new['result'].entry_id)
    assert replacement.data['source_sensor']==B and replacement.options.get('energy_import_price')!=PRICE_B
    assert await replacement.runtime_data.db.async_get_model_state(MARK) is None
    assert Path(replacement.runtime_data.db.path)!=path
    assert registry(hass,replacement.entry_id) and not (set(registry(hass,replacement.entry_id))&set(reg_before))
    await hass.config_entries.async_remove(replacement.entry_id)
    if sibling_id:await hass.config_entries.async_remove(sibling_id)
    await hass.async_block_till_done()


async def test_real_entry_setup_failure_retry_no_duplicate_registry_or_data(hass):
    source(hass,A,7.5)
    # Fail after actual coordinator and per-entry SQLite were created; HA must
    # retain config entry, clean pending runtime, then load same ID on retry.
    with patch('custom_components.daikin_cycle_ml.coordinator.DaikinCycleMLCoordinator.async_config_entry_first_refresh',side_effect=ConfigEntryNotReady('synthetic unavailable')):
        result=await wizard(hass,'monolithic',A)
    assert result['type']=='create_entry'
    eid=result['result'].entry_id;entry=hass.config_entries.async_get_entry(eid)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert not registry(hass,eid)
    assert await hass.config_entries.async_reload(eid);await hass.async_block_till_done()
    entry=loaded(hass,eid);entries=hass.config_entries.async_entries(DOMAIN)
    assert len(entries)==1 and entries[0].entry_id==eid
    assert registry(hass,eid) and len(devices(hass,eid))==1
    assert entry.runtime_data.data.source_entity_ids==(A,)
    await hass.config_entries.async_remove(eid);await hass.async_block_till_done()
    assert not registry(hass,eid) and not devices(hass,eid)
