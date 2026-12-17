"""Real inert shadow capture feeding a separately fenced offline rehearsal."""

import json
from dataclasses import replace
from hashlib import sha256

import pytest

from custom_components.daikin_cycle_ml import native_trim_shadow as shadow
from custom_components.daikin_cycle_ml.native_trim_discovery import (
    InstalledTrim,
    async_discover_trim,
)
from homeassistant.components.automation import EVENT_AUTOMATION_RELOADED
from homeassistant.const import EVENT_CALL_SERVICE
from tests.native_mock_trim_migration import Backup, FakeOwners, Rehearsal, _json
from tests.test_1086_nc1_trim_preferences import SELECTED
from tests.test_1086_nc1_trim_shadow import AUTO, TARGET, blueprint, prepare, read_row, real_reload  # noqa: F401


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_captured_original_is_reconstructed_without_transferring_authority(hass, tmp_path):
    entry, cycle, original = await prepare(hass, tmp_path)
    service_events = []
    unsubscribe = hass.bus.async_listen(EVENT_CALL_SERVICE, service_events.append)
    try:
        path = entry.runtime_data.db.path
        inputs = original["use_blueprint"]["input"]
        assert not await hass.async_add_executor_job(read_row, path)
        hass.bus.async_fire(EVENT_AUTOMATION_RELOADED)
        await hass.async_block_till_done(wait_background_tasks=True)
        ((raw, timestamp),) = await hass.async_add_executor_job(read_row, path)
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert await hass.async_add_executor_job(read_row, path) == [(raw, timestamp)]
        cycle = hass.states.get(cycle.entity_id)
        item = await async_discover_trim(hass, AUTO, cycle.entity_id, frozenset(), inputs)
        assert isinstance(item, InstalledTrim)
        assert await shadow.async_shadow_status(hass, entry, cycle, item, save=False) == "saved"
        changed = replace(item, original={**item.original, "description": "different original"})
        assert await shadow.async_shadow_status(hass, entry, cycle, changed, save=False) == "changed"

        encoded = json.loads(raw)
        record = encoded["record"]
        assert sha256(shadow._encode(record).encode()).hexdigest() == encoded["sha256"]
        assert record["route"] == shadow._registry_route(hass, entry, cycle, item)
        assert record["original"] == original and record["source_sha256"] == item.inventory.source_sha256
        assert record["artifact"].encode() == item.source.blueprint
        assert (record["effective"], record["owner"], record["phase"]) == ("off", "legacy", "shadow")

        # Feed the exact persisted original into the existing rehearsal. Its
        # fixture-only selection is not derived from the recorded registry route.
        saved_inputs = record["original"]["use_blueprint"]["input"]
        source = replace(item.source, blueprint=record["artifact"].encode(), inputs=saved_inputs, enabled=record["enabled"])
        selected = replace(SELECTED, automation_id=AUTO, dcm_sensor=cycle.entity_id, target=TARGET)
        backup = Backup.capture(source, selected, record["original"])
        assert json.loads(backup.body)["original"] == original
        assert json.loads(backup.body)["artifact"] == record["artifact"]
        owners = FakeOwners(_json(original), True)
        fake_path = tmp_path / "offline-rehearsal.sqlite"
        assert Rehearsal(fake_path, backup, owners).prepare() == ["shadow"]
        assert Rehearsal(fake_path, backup, owners).advance() == "deferred"
        for _ in range(2):
            reopened = Rehearsal(fake_path, backup, owners)
            assert reopened.history() == ["shadow", "deferred"]
            assert reopened.advance() == "deferred"
        assert owners.fenced and owners.enabled and owners.native == "off" and not owners.calls
        assert hass.states.get(AUTO).state == "on"
        assert await hass.async_add_executor_job(read_row, path) == [(raw, timestamp)]
        assert not service_events
    finally:
        unsubscribe()
        await hass.config_entries.async_unload(entry.entry_id)
