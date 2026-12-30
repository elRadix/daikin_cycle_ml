"""Actual HA entry-removal recovery from a partial SQLite file cleanup."""
import sqlite3
from pathlib import Path
import pytest
from custom_components.daikin_cycle_ml.const import DOMAIN
from tests.test_ha_quality_full_lifecycle import (
    _disable_options_reload, A, B, source, wizard, loaded, registry,
)

def sidecar(path,suffix):
    return path.with_name(path.name+suffix)

def real_sidecars(tmp_path):
    p=tmp_path/"fixture-closed.db"
    db=sqlite3.connect(p)
    try:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA wal_autocheckpoint=0")
        db.execute("CREATE TABLE sample(value TEXT)")
        db.execute("INSERT INTO sample VALUES ('synthetic history')")
        db.commit()
        return {s:sidecar(p,s).read_bytes() for s in ("-wal","-shm")}
    finally:
        db.close()

@pytest.mark.parametrize("partial", [False, True])
async def test_real_remove_completes_entry_owned_sqlite_cleanup(hass,tmp_path,partial):
    source(hass,A,7.5);source(hass,B,13.25)
    first=await wizard(hass,"monolithic",A)
    second=await wizard(hass,"monolithic",B)
    a=loaded(hass,first["result"].entry_id)
    b=loaded(hass,second["result"].entry_id)
    path=Path(a.runtime_data.db.path); sibling=Path(b.runtime_data.db.path)
    saved=registry(hass,b.entry_id)
    await b.runtime_data.db.async_set_model_state("night_sidecar_isolation",{"value":93})
    try:
        assert await hass.config_entries.async_unload(a.entry_id)
        await hass.async_block_till_done()
        assert path.exists()
        # Emulate interruption after the main file has already been removed.
        # Sidecars contain only real SQLite bytes from an isolated synthetic DB.
        data=real_sidecars(tmp_path)
        if partial:path.unlink()
        for suffix,payload in data.items():sidecar(path,suffix).write_bytes(payload)
        backup=tmp_path/"ha-config"/".daikin_backups"/"synthetic-historical-backup.db"
        backup.parent.mkdir(exist_ok=True)
        backup.write_bytes(b"synthetic retained backup")
        assert await hass.config_entries.async_remove(a.entry_id) is not None
        await hass.async_block_till_done()
        assert hass.config_entries.async_get_entry(a.entry_id) is None
        assert registry(hass,b.entry_id)==saved and sibling.exists()
        assert await b.runtime_data.db.async_get_model_state("night_sidecar_isolation")=={"value":93}
        assert backup.read_bytes()==b"synthetic retained backup"
        assert not path.exists()
        assert not any(sidecar(path,s).exists() for s in data), "removed entry retained SQLite sidecars"
    finally:
        for entry in list(hass.config_entries.async_entries(DOMAIN)):
            await hass.config_entries.async_remove(entry.entry_id)
        await hass.async_block_till_done()
