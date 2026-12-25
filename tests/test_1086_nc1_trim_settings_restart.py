"""Reopen inert Comfort Trim preferences in a fresh HA context."""

import json
import sqlite3
from contextlib import asynccontextmanager, closing
from functools import partial
from pathlib import Path

import pytest
import yaml
from pytest_homeassistant_custom_component.common import async_test_home_assistant

from custom_components.daikin_cycle_ml import native_trim_settings as ns
from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.engine.native_trim_preferences import TRIM_PATH
from homeassistant import bootstrap, loader
from homeassistant.components.automation import EVENT_AUTOMATION_RELOADED
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from tests import test_574_blueprints as blueprint
from tests.test_512_p1p2_e2e import _load
from tests.test_1086_nc1_trim_settings import form
from tests.test_1086_nc1_trim_shadow import AUTO, SETPOINT, TARGET, no_timer, prepare, read_row
from tests.test_1087_nc0_legacy_trim_parity import _ARCHIVED_ROOT


@pytest.fixture
def hass_storage():
    """Use HA's actual registry Store, not PHCC's memory-backed default."""


@asynccontextmanager
async def offline_context(config_dir):
    async with async_test_home_assistant(config_dir=str(config_dir), load_registries=False) as instance:
        instance.data.pop(loader.DATA_CUSTOM_COMPONENTS)
        instance.config.components.add("frontend")
        instance.data.setdefault("frontend_extra_module_url", set())
        await instance.config_entries.async_initialize()
        await ar.async_load(instance)
        # Newer HA separates device registry setup from loading. The fixture
        # bypasses the plugin's in-memory registry setup in either layout.
        if hasattr(dr, "async_setup"):
            dr.async_setup(instance)
        await dr.async_load(instance)
        await er.async_load(instance)
        instance.data[bootstrap.DATA_REGISTRIES_LOADED] = None
        try:
            yield instance
        finally:
            for entry in instance.config_entries.async_entries(DOMAIN):
                if entry.state is ConfigEntryState.LOADED:
                    await instance.config_entries.async_unload(entry.entry_id)
            await instance.async_stop(force=True)


def identities(hass, cycle_id):
    return tuple((row.id, row.unique_id, row.config_entry_id, row.device_id) for entity_id in (
        cycle_id, AUTO, TARGET, SETPOINT,
    ) if (row := er.async_get(hass).async_get(entity_id)) is not None)


def preference_row(db):
    with closing(sqlite3.connect(db)) as conn:
        return conn.execute("SELECT value_json,updated_ts FROM model_state WHERE key=?", (ns.KEY,)).fetchone()


def install_without_explicit_mode(tmp_path, row, archived):
    if archived:
        artifact = (_ARCHIVED_ROOT / "automation" / TRIM_PATH).read_bytes()
        (tmp_path / "blueprints" / "automation" / TRIM_PATH).write_bytes(artifact)
    row["use_blueprint"]["input"].pop("run_mode")
    (tmp_path / "configuration.yaml").write_text(yaml.safe_dump({"automation": [row]}))


@blueprint.HASS
@pytest.mark.parametrize(("installed", "language", "legacy_mode"), [
    ("current_explicit", "en", "Advise (configured)"),
    ("current_explicit", "it", "Consiglia (configurata)"),
    ("archived", "fr", "Non déclaré dans cette version du blueprint"),
    ("current_default", "nl", "Uitvoeren (standaard voor deze versie)"),
])
async def test_real_configure_reopens_in_fresh_ha_with_original_registry(tmp_path, installed, language, legacy_mode):
    archived = installed == "archived"
    version = "1.5.3" if archived else "1.9.3"
    (tmp_path / "custom_components").symlink_to(Path("custom_components").resolve(), target_is_directory=True)
    (tmp_path / ".storage").mkdir()
    async with offline_context(tmp_path) as first:
        # Seed the saved preferences before the v2 reload, using the actual
        # installed version from the first load (including its defaults).
        from custom_components.daikin_cycle_ml import planner_automation as pa
        setup = None if installed == "current_explicit" else partial(install_without_explicit_mode, archived=archived)
        # Test saved preferences with settled telemetry on both boots.
        # A concurrent state replacement must still refuse an in-flight read.
        entry, cycle, row = await prepare(first, tmp_path, source_setup=setup, disable_polling=True)
        first.config.language = language
        await pa._trim_status(first, pa._cycle_states(first), cycle, AUTO, capture=entry)
        # MockConfigEntry setup is synthetic on first boot only; this genuine HA
        # entry update schedules persistence of the real config-entry registry.
        first.config_entries.async_update_entry(entry, title="Comfort Trim restart fixture")
        await first.async_block_till_done(wait_background_tasks=True)
        edit = await form(first, entry)
        displayed = edit["data_schema"]({})
        assert set(displayed) == ns.EDITABLE
        assert displayed["min_offset"] == 0 and displayed["notify_steps"] is False
        assert displayed["deadband"] == 0.3
        assert {k: v for k, v in edit["description_placeholders"].items() if k != "changes" and not k.startswith("preview_")} == {"version": version, "revision": "0", "legacy_mode": legacy_mode}
        changes = {**displayed, "target_temp": 19.5}
        result = await first.config_entries.options.async_configure(edit["flow_id"], user_input=changes)
        assert result["type"] == "create_entry"
        settings = await ns.async_settings(first, entry)
        assert settings is not None and settings.revision == 1
        db = Path(entry.runtime_data.db.path)
        saved_original = await first.async_add_executor_job(read_row, db)
        ((raw_original, _),) = saved_original
        original = json.loads(raw_original)["record"]
        assert original["requested"] == {"archived": None, "current_explicit": "advise", "current_default": "act"}[installed]
        assert original["settings"]["deadband"] == {"value": 0.3, "unit": "K", "explicit": False}
        assert original["settings"]["notify_steps"] == {"value": False, "unit": None, "explicit": True}
        saved_preference = await first.async_add_executor_job(preference_row, db)
        stable = identities(first, cycle.entity_id)
        assert len(stable) == 4
        config_path = tmp_path / "configuration.yaml"
        blueprint_path = tmp_path / "blueprints" / "automation" / TRIM_PATH
        artifact = await first.async_add_executor_job(blueprint_path.read_bytes)
        config = await first.async_add_executor_job(config_path.read_bytes)
        entry_id, cycle_id = entry.entry_id, cycle.entity_id
        assert await first.config_entries.async_unload(entry_id)

    for name in ("core.config_entries", "core.entity_registry", "core.device_registry"):
        assert (tmp_path / ".storage" / name).is_file()
    async with offline_context(tmp_path) as second:
        assert second is not first
        second.config.language = language
        restored = second.config_entries.async_get_entry(entry_id)
        assert restored is not None and restored is not entry and restored.pref_disable_polling
        # Only the external telemetry is supplied again. HA restores entries
        # and entity/device IDs from Store, and reloads the same saved YAML.
        assert identities(second, cycle_id) == stable
        _load(second, "epra12eav3_bridge0")
        second.states.async_set(TARGET, "heat", {"temperature": -1})
        events = []

        @callback
        def track(event):
            events.append(event.data)

        unsubscribe = second.bus.async_listen(EVENT_CALL_SERVICE, track)
        try:
            assert await second.config_entries.async_setup(entry_id)
            assert await second.async_add_executor_job(config_path.read_bytes) == config
            assert await second.async_add_executor_job(blueprint_path.read_bytes) == artifact
            with no_timer():
                assert await async_setup_component(second, "automation", yaml.safe_load(config))
            await second.async_block_till_done(wait_background_tasks=True)
            reopened = await form(second, restored)
            assert reopened["type"] == "form" and reopened["step_id"] == "trim_settings", reopened
            assert {k: v for k, v in reopened["description_placeholders"].items() if k != "changes" and not k.startswith("preview_")} == {"version": version, "revision": "1", "legacy_mode": legacy_mode}
            assert "21 °C → 19.5 °C" in reopened["description_placeholders"]["changes"]
            assert reopened["data_schema"]({}) == changes
            assert Path(restored.runtime_data.db.path) == db
            assert await second.async_add_executor_job(read_row, db) == saved_original
            current = await ns.async_settings(second, restored)
            assert current is not None and current.saved == settings.saved
            assert await second.async_add_executor_job(preference_row, db) == saved_preference
            assert json.loads(current.saved)["data"]["effective"] == "off"
            assert identities(second, cycle_id) == stable
            assert second.states.get(AUTO).state == "on"
            assert not events
            second.bus.async_fire(EVENT_AUTOMATION_RELOADED)
            await second.async_block_till_done(wait_background_tasks=True)
            after = er.async_get(second).async_get(AUTO)
            if installed == "current_explicit":
                assert not after.disabled_by
            else:
                assert after.disabled_by == er.RegistryEntryDisabler.INTEGRATION
                assert not second.states.get(AUTO)
            assert await second.async_add_executor_job(preference_row, db) == saved_preference
            assert await second.async_add_executor_job(config_path.read_bytes) == config
            assert not events
        finally:
            unsubscribe()
            assert await second.config_entries.async_unload(entry_id)
