"""Both legacy and wizard setups clean their entry-scoped EMHASS stores."""

from unittest.mock import AsyncMock

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import async_remove_entry, control
from custom_components.daikin_cycle_ml.emhass_history import history_store
from custom_components.daikin_cycle_ml.emhass_setup import LINK, store


@pytest.mark.parametrize("wizard", [False, True])
async def test_emhass_entry_removal(hass, monkeypatch, wizard):
    entry = MockConfigEntry(domain="daikin_cycle_ml", options={LINK: "A"} if wizard else {})
    monkeypatch.setattr(control, "async_release_removed_entry", AsyncMock())
    await history_store(hass, entry.entry_id).async_save({"revision": "A", "rows": {"0": [0.47, True]}})
    await history_store(hass, "other").async_save({"revision": "B", "rows": {}})
    if wizard:
        await store(hass, entry.entry_id).async_save({"revision": "A"})
    await async_remove_entry(hass, entry)
    assert await history_store(hass, entry.entry_id).async_load() is None
    assert await store(hass, entry.entry_id).async_load() is None
    assert await history_store(hass, "other").async_load() == {"revision": "B", "rows": {}}
    await async_remove_entry(hass, entry)


async def test_emhass_store_error_does_not_skip_history(hass, monkeypatch, caplog):
    from custom_components.daikin_cycle_ml import emhass_setup

    entry = MockConfigEntry(domain="daikin_cycle_ml")
    monkeypatch.setattr(control, "async_release_removed_entry", AsyncMock())
    await history_store(hass, entry.entry_id).async_save({"revision": "A", "rows": {}})
    failed_store = store(hass, entry.entry_id)
    monkeypatch.setattr(failed_store, "async_remove", AsyncMock(side_effect=OSError("test")))
    monkeypatch.setattr(emhass_setup, "store", lambda hass, entry_id: failed_store)
    await async_remove_entry(hass, entry)
    assert await history_store(hass, entry.entry_id).async_load() is None
    assert "failed to remove EMHASS storage" in caplog.text
