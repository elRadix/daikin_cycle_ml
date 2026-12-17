"""Late SQLite receipts cannot corroborate superseded automation state."""

import asyncio
from threading import Event

from custom_components.daikin_cycle_ml import native_trim_shadow as shadow
from custom_components.daikin_cycle_ml.native_trim_discovery import (
    InstalledTrim,
    async_discover_trim,
)
from tests.test_1086_nc1_trim_shadow import AUTO, blueprint, prepare, read_row


@blueprint.HASS
async def test_exact_shadow_read_rejects_late_automation_state_change(hass, tmp_path, monkeypatch):
    entry, cycle, original = await prepare(hass, tmp_path)
    try:
        item = await async_discover_trim(hass, AUTO, cycle.entity_id, frozenset(), original["use_blueprint"]["input"])
        assert isinstance(item, InstalledTrim)
        assert await shadow.async_shadow_status(hass, entry, cycle, item, save=True) == "saved"
        path = entry.runtime_data.db.path
        before = await hass.async_add_executor_job(read_row, path)
        loop = asyncio.get_running_loop()
        finished_read = asyncio.Event()
        release = Event()
        compare = shadow._compare

        def delayed(*args):
            result = compare(*args)
            assert result == "saved"
            loop.call_soon_threadsafe(finished_read.set)
            assert release.wait(5)
            return result

        monkeypatch.setattr(shadow, "_compare", delayed)
        reading = asyncio.create_task(shadow.async_shadow_status(hass, entry, cycle, item, save=False))
        try:
            await asyncio.wait_for(finished_read.wait(), 5)
            state = hass.states.get(AUTO)
            assert state is not None
            hass.states.async_set(AUTO, "off", state.attributes)
        finally:
            release.set()
        assert await reading == "changed"
        assert await shadow.async_shadow_status(hass, entry, cycle, item, save=True) == "changed"
        assert await hass.async_add_executor_job(read_row, path) == before
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
