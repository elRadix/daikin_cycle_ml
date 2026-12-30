"""Remove a never-loaded restored entry with partial SQLite remnants."""
import pytest
from pathlib import Path
from pytest_homeassistant_custom_component.common import MockConfigEntry
from custom_components.daikin_cycle_ml.const import DOMAIN, DB_FILENAME_TEMPLATE
from tests.test_ha_quality_full_lifecycle import (
    _disable_options_reload, A, B, source, wizard, loaded, registry,
)
from tests.test_night_sidecar_removal_recovery import real_sidecars,sidecar

@pytest.mark.parametrize("remnant",["wal","shm","none"])
async def test_real_remove_unloaded_entry_cleans_own_remnants(hass,tmp_path,remnant):
    source(hass,B,13.25)
    sibling_result=await wizard(hass,"monolithic",B)
    b=loaded(hass,sibling_result["result"].entry_id)
    reg=registry(hass,b.entry_id)
    db=Path(b.runtime_data.db.path)
    a=MockConfigEntry(domain=DOMAIN,title="Synthetic restored config",data={"source_sensor":A,"model":"epra12eav3"})
    a.add_to_hass(hass)
    path=Path(hass.config.config_dir)/".storage"/DB_FILENAME_TEMPLATE.format(entry_id=a.entry_id)
    assert not path.exists()
    if remnant!="none":
        suffix="-"+remnant
        sidecar(path,suffix).write_bytes(real_sidecars(tmp_path)[suffix])
    try:
        assert await hass.config_entries.async_remove(a.entry_id) is not None
        await hass.async_block_till_done()
        assert hass.config_entries.async_get_entry(a.entry_id) is None
        assert registry(hass,b.entry_id)==reg and db.exists()
        assert not path.exists()
        assert not any(sidecar(path,s).exists() for s in ("-wal","-shm")), "removed entry retained an owned remnant"
    finally:
        await hass.config_entries.async_remove(b.entry_id)
        await hass.async_block_till_done()
