"""HA unique-config-entry rule: exact same telemetry/model may not be added twice."""
from unittest.mock import patch
from custom_components.daikin_cycle_ml.const import DOMAIN
from tests.test_ha_quality_flow_recovery import SRC,OTHER,MODEL,STEPS,start,choose,finish,valid

async def test_exact_duplicate_source_and_model_rejected_but_second_pump_allowed(hass):
    valid(hass,SRC);valid(hass,OTHER)
    with patch('custom_components.daikin_cycle_ml.async_setup_entry',return_value=True):
        first=await finish(hass,await choose(hass,await start(hass),SRC));await hass.async_block_till_done()
        assert first['type']=='create_entry'
        second=await finish(hass,await choose(hass,await start(hass),OTHER));await hass.async_block_till_done()
        assert second['type']=='create_entry'  # distinct installation is valid
        original={e.entry_id:dict(e.data) for e in hass.config_entries.async_entries(DOMAIN)}
        assert len(original)==2
        attempt=await choose(hass,await start(hass),SRC)
        # Accept any clear early rejection form/abort or final abort, without
        # depending on one specific implementation's translated error label.
        for _ in range(10):
            if attempt['type']!='form' or attempt.get('errors'):break
            step=attempt['step_id'];assert step in STEPS,step
            attempt=await hass.config_entries.flow.async_configure(attempt['flow_id'],STEPS[step])
        await hass.async_block_till_done()
    actual={e.entry_id:dict(e.data) for e in hass.config_entries.async_entries(DOMAIN)}
    assert (attempt['type']=='abort' or (attempt['type']=='form' and bool(attempt.get('errors')))) and actual==original, (
        'same configured telemetry/model created a third entry',attempt['type'],
        len(actual),len(original),[e.data.get('source_sensor') for e in hass.config_entries.async_entries(DOMAIN)])
