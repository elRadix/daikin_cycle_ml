"""Cross-check an independently supplied mock association against the captured HA route."""
import json
from dataclasses import replace
from hashlib import sha256

import pytest

from custom_components.daikin_cycle_ml import native_trim_settings as ns
from custom_components.daikin_cycle_ml.engine.native_trim_preferences import (
    LimitSource, PreviewBlock, TrimBound, TrimPreview,
)
from custom_components.daikin_cycle_ml.native_trim_review import TrimEvidence, async_review_trim
from homeassistant.components.automation import EVENT_AUTOMATION_RELOADED
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.helpers import entity_registry as er
from tests.test_1086_nc1_trim_preferences import BINDING, SELECTED
from tests.test_1086_nc1_trim_shadow import AUTO, TARGET, blueprint, prepare, real_reload  # noqa: F401


@pytest.fixture(autouse=True)
def no_clock_trigger(monkeypatch):
    """The automation runs every ten minutes: on that second its state changes in the middle of a review."""
    from homeassistant.components.homeassistant.triggers import time_pattern
    monkeypatch.setattr(time_pattern, "async_track_time_change", lambda *_a, **_k: lambda: None)



@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_persisted_route_and_edits_require_independent_association(hass, tmp_path):
    entry, cycle, _ = await prepare(hass, tmp_path)
    calls = []
    unsub = hass.bus.async_listen(EVENT_CALL_SERVICE, calls.append)
    try:
        hass.bus.async_fire(EVENT_AUTOMATION_RELOADED)
        await hass.async_block_till_done(wait_background_tasks=True)
        row = er.async_get(hass).async_get(TARGET)
        endpoint = replace(BINDING.endpoint, backend="p1p2", registry_id=row.id,
                           config_entry_id=row.config_entry_id, device_id=row.device_id, channel=row.unique_id)
        binding = replace(BINDING, endpoint=endpoint)
        selection = replace(SELECTED, entry_id=entry.entry_id, automation_id=AUTO,
                            dcm_sensor=cycle.entity_id, target=TARGET, binding=binding)
        current = await ns.async_settings(hass, entry)
        evidence = TrimEvidence(sha256(current.original.encode()).hexdigest(), 0, "main", selection)

        async def review(*items, bounds=()):
            return await async_review_trim(hass, entry, "main", items, bounds=bounds)

        assert await review() == await review(evidence, evidence) == PreviewBlock.CONFLICT
        for change in ({"zone": "other"}, {"revision": False}, {"original_digest": "0"*64},
                       {"selection": replace(selection, entry_id="other")},
                       {"selection": replace(selection, zone_id="other")}):
            assert await review(replace(evidence, **change)) == PreviewBlock.IDENTITY
        for key in ("channel", "registry_id", "device_id", "config_entry_id", "backend"):
            wrong = replace(binding, endpoint=replace(endpoint, **{key: "onecta"}))
            assert await review(replace(evidence, selection=replace(selection, binding=wrong))) == PreviewBlock.BINDING
        assert await review(replace(evidence, selection=replace(selection, verified_references=None))) == PreviewBlock.DEPENDENCIES
        base = await review(evidence)
        assert isinstance(base, TrimPreview) and base.effective_mode.value == "off"
        assert not next(p for p in base.preferences if p.spec.name == "max_offset").explicit
        assert await ns.async_save_settings(hass, entry, current, {**current.values, "max_offset": 2})
        assert await review(evidence) == PreviewBlock.IDENTITY
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        updated = replace(evidence, revision=1)
        limit = TrimBound(entry.entry_id, "main", binding, "max_offset", 1, "K", LimitSource.HARDWARE)
        result = await review(updated, bounds=(limit,))
        assert isinstance(result, TrimPreview) and result.effective_mode.value == "off"
        assert next(p.value for p in result.preferences if p.spec.name == "max_offset") == 2
        assert next(p.value for p in result.limits if p.name == "max_offset") == 1
        assert await review(updated, bounds=(replace(limit, zone_id="other"),)) == PreviewBlock.LIMITS
        assert json.loads((await ns.async_settings(hass, entry)).original) == json.loads(current.original)
        er.async_get(hass).async_update_entity(TARGET, new_unique_id="other")
        assert await review(updated) == PreviewBlock.IDENTITY
        assert not calls and hass.states.get(AUTO).state == "on"
    finally:
        unsub()
        await hass.config_entries.async_unload(entry.entry_id)


async def test_backup_notices_are_scoped_and_never_announce_migration(hass):
    from custom_components.daikin_cycle_ml.native_trim_notice import async_snapshot_notice
    from homeassistant.components.persistent_notification import _async_get_or_create_notifications

    notices = _async_get_or_create_notifications(hass)
    for reason in ("", "unverified", "missing"):
        await async_snapshot_notice(hass, "one", reason)
    assert not notices
    await async_snapshot_notice(hass, "one", "changed")
    await async_snapshot_notice(hass, "one", "changed")
    await async_snapshot_notice(hass, "two", "unavailable")
    assert len(notices) == 2
    assert all("remains off" in n["message"] for n in notices.values())
    await async_snapshot_notice(hass, "one", "saved")
    assert len(notices) == 1 and "storage" in next(iter(notices.values()))["message"]
    await async_snapshot_notice(hass, "two", "saved")
    assert not notices


def test_every_versioned_input_has_one_disposition():
    from custom_components.daikin_cycle_ml.engine.native_trim_preferences import _SCHEMAS

    for version, specs in _SCHEMAS.items():
        dispositions = (
            ns.EDITABLE,
            {"dcm_sensor", "backend", "offset_entity", "room_sensor", "write_budget_entity"},
            {"target_entity", "last_step_helper", "esp_target_entity"},
            {"curve_low_amb", "curve_high_amb", "curve_low_lwt", "curve_high_lwt", "esp_working_memory"},
            {"run_mode"} if version == "1.9.3" else set(),
        )
        assert set().union(*dispositions) == {s.name for s in specs}
        assert sum(map(len, dispositions)) == len(specs)
