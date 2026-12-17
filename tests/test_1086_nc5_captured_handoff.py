"""NC5 rollback of an NC1 capture using an isolated HA fixture and fake owners."""
import json
from dataclasses import replace
from hashlib import sha256

import pytest

from custom_components.daikin_cycle_ml import native_trim_settings as ns
from custom_components.daikin_cycle_ml.engine.native_trim_preferences import TrimPreview, TrimSource
from custom_components.daikin_cycle_ml.native_trim_review import TrimEvidence, async_review_trim
from homeassistant.components.automation import EVENT_AUTOMATION_RELOADED
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.helpers import entity_registry as er
from tests.native_mock_trim_migration import Backup, FakeOwners, Rehearsal, _json
from tests.test_1086_nc1_mock_trim_migration import walk
from tests.test_1086_nc1_trim_preferences import BINDING, SELECTED
from tests.test_1086_nc1_trim_shadow import AUTO, TARGET, blueprint, prepare, read_row, real_reload  # noqa: F401


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("managed", [False, True])
@pytest.mark.parametrize("edit", [False, True])
async def test_captured_source_through_fenced_recovery(hass, tmp_path, managed, edit):
    entry, cycle, original = await prepare(hass, tmp_path)
    calls = []
    unsub = hass.bus.async_listen(EVENT_CALL_SERVICE, calls.append)
    try:
        hass.bus.async_fire(EVENT_AUTOMATION_RELOADED)
        await hass.async_block_till_done(wait_background_tasks=True)
        path = entry.runtime_data.db.path
        before = await hass.async_add_executor_job(read_row, path)
        current = await ns.async_settings(hass, entry)
        assert current.original == before[0][0]
        assert await ns.async_save_settings(hass, entry, current, {**current.values, "target_temp": 20})
        saved = await ns.async_settings(hass, entry)
        row = er.async_get(hass).async_get(TARGET)
        endpoint = replace(BINDING.endpoint, backend="p1p2", registry_id=row.id,
                           config_entry_id=row.config_entry_id, device_id=row.device_id, channel=row.unique_id)
        selection = replace(SELECTED, automation_id=AUTO, entry_id=entry.entry_id,
                            dcm_sensor=cycle.entity_id, target=TARGET, binding=replace(BINDING, endpoint=endpoint))
        evidence = TrimEvidence(sha256(saved.original.encode()).hexdigest(), saved.revision, "main", selection)
        checked = await async_review_trim(hass, entry, "main", (evidence,))
        assert isinstance(checked, TrimPreview) and checked.effective_mode.value == "off"
        assert next(p.value for p in checked.preferences if p.spec.name == "target_temp") == 20
        record = json.loads(saved.original)["record"]
        use = record["original"]["use_blueprint"]
        source = TrimSource(record["automation"], record["enabled"], use["path"], record["artifact"].encode(),
                            use["input"])
        # Backup must contain the installed source, never the edited preference.
        backup = Backup.capture(source, checked.selection, record["original"])
        owners = FakeOwners(_json(original), True, managed=managed, qualified=True)
        journal = tmp_path / "synthetic-handoff.sqlite"

        def restart():
            return Rehearsal(journal, backup, owners)

        assert restart().prepare() == restart().prepare() == ["shadow"]
        walk(restart, "disabled")
        if edit:
            owners.original = _json({**original, "description": "Manual edit"})
            walk(restart, "paused")
            assert restart().advance(rollback=True) == "paused"
            assert json.loads(owners.original)["description"] == "Manual edit"
            assert owners.fenced and owners.calls == ["disable"]
        else:
            if managed:
                walk(restart, "verify_removed")
                assert owners.original is None
                owners.persisted_absent = True
                walk(restart, "removed")
            else:
                walk(restart, "cleanup_pending")
                assert "delete" not in owners.calls
            assert owners.native == "advise" and not owners.enabled
            walk(restart, "restored", rollback=True)
            assert owners.native == "off" and owners.enabled and owners.fenced
            assert json.loads(owners.original) == original
        assert await hass.async_add_executor_job(read_row, path) == before
        assert await ns.async_settings(hass, entry) == saved
        assert hass.states.get(AUTO).state == "on" and not calls
    finally:
        unsub()
        await hass.config_entries.async_unload(entry.entry_id)
