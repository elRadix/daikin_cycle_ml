"""HA quality rule: each rejected form recovers in the same real config flow.

Actual Home Assistant flow manager with only integration hardware/setup mocked.
No network, heat pump, user data or production entry.
"""
from __future__ import annotations

from unittest.mock import patch
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.const import DOMAIN, MODEL_CUSTOM, MODEL_EPRA12EAV3, REQUIRED_ATTRIBUTES

SRC='sensor.quality_lab_first_heatpump'
OTHER='sensor.quality_lab_second_heatpump'
MODEL=MODEL_EPRA12EAV3
STEPS={
    'attributes':{},
    'cycle':{'compressor_rps_threshold':3,'fallback_power_threshold_w':200},
    'pendulum':{'short_run_threshold_min':20,'short_off_threshold_min':5,'pendulum_cycles_per_day':35,'dhw_pendulum_cycles_per_hour':3},
    'quality':{'good_run_threshold_min':45,'good_dt_threshold_k':5.,'good_off_threshold_min':20,'target_cycles_per_day':8},
    'notifications':{'persistent_enabled':True,'quiet_hours_enabled':False},
    'finalize':{},
}

def valid(hass,entity):hass.states.async_set(entity,'ok',dict.fromkeys(REQUIRED_ATTRIBUTES,0))

async def start(hass,model=MODEL):
    flow=hass.config_entries.flow
    result=await flow.async_init(DOMAIN,context={'source':'user'})
    assert result['type']=='form' and result['step_id']=='user'
    result=await flow.async_configure(result['flow_id'],{'family':'epra' if model==MODEL else MODEL_CUSTOM,'source_type':'monolithic'})
    assert result['type']=='form' and result['step_id']=='model'
    return result

async def choose(hass,result,source,model=MODEL):
    return await hass.config_entries.flow.async_configure(result['flow_id'],{'source_sensor':source,'model':model,'attribute_mode':'auto'})

async def finish(hass,result):
    flow=hass.config_entries.flow
    for _ in range(10):
        if result['type']!='form':return result
        step=result['step_id'];assert not result.get('errors'),(step,result.get('errors'))
        assert step in STEPS,step
        result=await flow.async_configure(result['flow_id'],STEPS[step])
    raise AssertionError('wizard did not terminate')

@pytest.mark.parametrize('bad_state,error',[(None,'entity_not_found'),('partial','missing_attributes')])
async def test_user_source_error_retries_same_flow_to_entry(hass,bad_state,error):
    if bad_state is not None:hass.states.async_set(SRC,'ok',{'irrelevant':1})
    flow=await start(hass);fid=flow['flow_id']
    bad=await choose(hass,flow,SRC)
    assert bad['type']=='form' and bad['errors']['source_sensor']==error and bad['flow_id']==fid
    assert not hass.config_entries.async_entries(DOMAIN)
    valid(hass,SRC)
    with patch('custom_components.daikin_cycle_ml.async_setup_entry',return_value=True):
        final=await finish(hass,await choose(hass,bad,SRC));await hass.async_block_till_done()
    assert final['type']=='create_entry' and final['data']['source_sensor']==SRC and final['data']['model']==MODEL
    assert final['options']['pendulum_cycles_per_day']==35
    entries=hass.config_entries.async_entries(DOMAIN)
    assert len(entries)==1 and entries[0].entry_id==final['result'].entry_id

async def test_custom_map_invalid_json_recovery_finishes_same_wizard(hass):
    hass.states.async_set(SRC,'ok',{**dict.fromkeys(REQUIRED_ATTRIBUTES,0),'my_rps':0});flow=hass.config_entries.flow
    result=await choose(hass,await start(hass,MODEL_CUSTOM),SRC,MODEL_CUSTOM)
    assert result['step_id']=='model_custom_info';fid=result['flow_id']
    result=await flow.async_configure(fid,{})
    assert result['step_id']=='attribute_mapping'
    result=await flow.async_configure(fid,{'mapping_mode':'json'})
    assert result['step_id']=='attribute_mapping_advanced'
    bad=await flow.async_configure(fid,{'custom_attribute_map':'not-json {'})
    assert bad['type']=='form' and bad['flow_id']==fid and bad['errors']['custom_attribute_map']=='invalid_json'
    assert not hass.config_entries.async_entries(DOMAIN)
    result=await flow.async_configure(fid,{'custom_attribute_map':'{"INV frequency (rps)": "my_rps"}'})
    with patch('custom_components.daikin_cycle_ml.async_setup_entry',return_value=True):
        final=await finish(hass,result);await hass.async_block_till_done()
    assert final['type']=='create_entry' and final['data']['model']==MODEL_CUSTOM
    assert final['data']['source_sensor']==SRC and len(hass.config_entries.async_entries(DOMAIN))==1
    assert final['data']['custom_attribute_map']=={'INV frequency (rps)':'my_rps'}

@pytest.mark.parametrize('bad,error',[(None,'entity_not_found'),('offline','source_offline'),('empty','source_empty'),('partial','missing_attributes')])
async def test_reconfigure_error_preserves_entry_and_recovers_in_same_flow(hass,bad,error):
    valid(hass,SRC)
    entry=MockConfigEntry(domain=DOMAIN,data={'source_sensor':SRC,'model':MODEL},options={'short_run_threshold_min':17})
    entry.add_to_hass(hass);before_data=dict(entry.data);before_options=dict(entry.options)
    if bad=='offline':hass.states.async_set(OTHER,'unavailable',dict.fromkeys(REQUIRED_ATTRIBUTES,0))
    elif bad=='empty':hass.states.async_set(OTHER,'ok',{})
    elif bad=='partial':hass.states.async_set(OTHER,'ok',{'irrelevant':1})
    flow=hass.config_entries.flow
    result=await flow.async_init(DOMAIN,context={'source':'reconfigure','entry_id':entry.entry_id})
    result=await flow.async_configure(result['flow_id'],{'next_step_id':'reconfigure_basic'});fid=result['flow_id']
    bad_result=await flow.async_configure(fid,{'source_sensor':OTHER,'model':MODEL})
    assert bad_result['type']=='form' and bad_result['step_id']=='reconfigure_basic' and bad_result['flow_id']==fid
    assert bad_result['errors']['source_sensor']==error
    assert dict(entry.data)==before_data and dict(entry.options)==before_options
    valid(hass,OTHER)
    with patch('custom_components.daikin_cycle_ml.async_setup_entry',return_value=True):
        recovered=await flow.async_configure(fid,{'source_sensor':OTHER,'model':MODEL});await hass.async_block_till_done()
    assert recovered['type']=='abort' and recovered['reason']=='reconfigure_successful'
    actual=hass.config_entries.async_get_entry(entry.entry_id)
    assert actual.data['source_sensor']==OTHER and dict(actual.options)==before_options
    assert len(hass.config_entries.async_entries(DOMAIN))==1
