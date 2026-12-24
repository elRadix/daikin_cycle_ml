"""NC1 preferences never become automation inputs, a mode change or a write."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
import yaml
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import native_trim_settings as ns
from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.engine import p1p2
from custom_components.daikin_cycle_ml.native_trim_shadow import SHADOW_KEY
from homeassistant.components.automation import EVENT_AUTOMATION_RELOADED
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr
from tests import test_574_blueprints as blueprint
from tests.test_588_card_setup import real_reload  # noqa: F401
from tests.test_1086_nc1_trim_shadow import (
    AUTO,
    BUDGET,
    SETPOINT,
    TARGET,
    no_wall_clock,  # noqa: F401
    prepare,
    read_row,
    register,
)


def replace_row(path, key, value):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE model_state SET value_json=? WHERE key=?", (value, key))


async def form(hass, entry):
    flow = hass.config_entries.options
    menu = await flow.async_init(entry.entry_id)
    assert "trim_settings" in menu["menu_options"]
    return await flow.async_configure(menu["flow_id"], user_input={"next_step_id": "trim_settings"})


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_settings_real_flow_and_reload(hass, tmp_path):
    entry, _, row = await prepare(hass, tmp_path)
    flow = hass.config_entries.options
    db = Path(entry.runtime_data.db.path)
    events = []

    @callback
    def track(event):
        events.append(event.data)

    unsubscribe = hass.bus.async_listen(EVENT_CALL_SERVICE, track)
    try:
        assert (await form(hass, entry))["reason"] == "trim_unavailable"
        hass.bus.async_fire(EVENT_AUTOMATION_RELOADED)
        await hass.async_block_till_done(wait_background_tasks=True)
        original = await hass.async_add_executor_job(read_row, db)
        first = await form(hass, entry)
        assert {k: v for k, v in first["description_placeholders"].items() if k != "changes" and not k.startswith("preview_")} == {"version": "1.9.3", "revision": "0", "legacy_mode": "Advise (configured)"}
        assert first["description_placeholders"]["changes"] == "No changes"
        values = first["data_schema"]({})
        assert set(values) == ns.EDITABLE and values["min_offset"] == 0
        assert values["notify_steps"] is False and values["house_settings"] is True
        bad = await flow.async_configure(first["flow_id"], user_input={**values, "min_lwt": 43, "max_lwt": 32})
        assert bad["errors"] == {"base": "trim_limits"}
        changes = {**values, "target_temp": 19.5, "house_settings": False, "min_lwt": 26}
        before = dict(entry.options)
        result = await flow.async_configure(first["flow_id"], user_input=changes)
        assert result["type"] == "create_entry" and dict(entry.options) == before
        assert not events and hass.states.get(AUTO).state == "on"
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        second = await form(hass, entry)
        assert second["description_placeholders"]["revision"] == "1"
        assert "Use adaptive house settings · On → Off" in second["description_placeholders"]["changes"]
        assert second["data_schema"]({}) == changes
        current = await ns.async_settings(hass, entry)
        assert json.loads(current.saved)["data"]["effective"] == "off"
        assert json.loads(current.original)["record"]["original"] == row
        assert not await ns.async_save_settings(hass, entry, current, {**values, "run_mode": "act"})
        assert not current.valid({**values, "deadband": 0.31})
        assert not current.valid({**values, "target_temp": True})
        assert await ns.async_save_settings(hass, entry, current, values)
        # Another editor already saved. No stale overwrite, even if values revert.
        stale = await flow.async_configure(second["flow_id"], user_input=changes)
        assert stale["reason"] == "trim_changed"
        assert (await ns.async_settings(hass, entry)).revision == 2
        assert await hass.async_add_executor_job(read_row, db) == original
        assert not await hass.async_add_executor_job(ns._save, db, current, changes)
        assert not await hass.async_add_executor_job(ns._save, tmp_path / "missing", current, changes)
        for raw in ("{}", "no json", current.encode(values, 0), current.saved + " "):
            await hass.async_add_executor_job(replace_row, db, ns.KEY, raw)
            assert await ns.async_settings(hass, entry) is None
        await hass.async_add_executor_job(replace_row, db, ns.KEY, current.saved)
        await hass.async_add_executor_job(replace_row, db, SHADOW_KEY, "different")
        assert not await hass.async_add_executor_job(ns._save, db, current, changes)
        assert await ns.async_settings(hass, entry) is None
    finally:
        unsubscribe()
        await hass.config_entries.async_unload(entry.entry_id)


@blueprint.HASS
async def test_settings_require_stable_route(hass, tmp_path, monkeypatch):
    entry, _, _ = await prepare(hass, tmp_path)
    try:
        with monkeypatch.context() as change:
            change.setattr(ns, "_cycle_states", lambda _: {})
            assert await ns.async_settings(hass, entry) is None
        with monkeypatch.context() as change:
            async def conflict(*_):
                return ns.PreviewBlock.CONFLICT
            change.setattr(ns, "async_trim_inventory", conflict)
            assert await ns.async_settings(hass, entry) is None
        with monkeypatch.context() as change:
            routes = iter([{"test": "old"}, {"test": "new"}])
            change.setattr(ns, "_registry_route", lambda *_: next(routes))
            assert await ns.async_settings(hass, entry) is None
        # The real captured bridge had a readable offset sensor but its
        # climate entity was unavailable. Never substitute the sensor.
        fixture = json.loads(Path("tests/fixtures/p1p2/epra12eav3_bridge0.json").read_text())
        states = next(v for v in fixture.values() if isinstance(v, dict) and TARGET in v)
        assert states["sensor.bridge0_lwt_deviation_heating"]["state"] == "-1"
        hass.states.async_set(TARGET, states[TARGET]["state"])
        assert (await form(hass, entry))["reason"] == "trim_unavailable"
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_settings_real_flow_keeps_two_entry_edits_separate(hass, tmp_path):
    entry_a, _, row_a = await prepare(hass, tmp_path)
    mqtt_b = MockConfigEntry(domain="mqtt")
    mqtt_b.add_to_hass(hass)
    device_b = dr.async_get(hass).async_get_or_create(
        config_entry_id=mqtt_b.entry_id, identifiers={("mqtt", "second-example-bridge")})
    data = json.loads(Path("tests/fixtures/p1p2/epra12eav3_bridge0.json").read_text())["states"]
    prefix = "bridge1_"
    renamed = {entity_id.replace("bridge0_", prefix): item for entity_id, item in data.items()}
    for entity_id in (SETPOINT, TARGET, BUDGET):
        sibling_id = entity_id.replace("bridge0_", prefix)
        assert register(hass, mqtt_b, device_b, sibling_id).entity_id == sibling_id
    for entity_id, item in renamed.items():
        hass.states.async_set(entity_id, item["state"],
                              {"unit_of_measurement": item["unit"]} if item.get("unit") else {})
    target_b = TARGET.replace("bridge0_", prefix)
    hass.states.async_set(target_b, "heat", {"temperature": -2})
    mapping = p1p2.detect(renamed, prefix).mapping
    assert mapping["lw_setpoint"] == SETPOINT.replace("bridge0_", prefix)
    entry_b = MockConfigEntry(domain=DOMAIN, entry_id="testnc1sibling", data={
        "model": "epra12eav3", "source_type": "p1p2", "p1p2_prefix": prefix, "p1p2_map": mapping})
    entry_b.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry_b.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    inputs_a = row_a["use_blueprint"]["input"]
    row_b = {"id": "nc1_sibling", "alias": "NC1 Sibling", "use_blueprint": {
        "path": row_a["use_blueprint"]["path"], "input": {
            **inputs_a, "dcm_sensor": ns._cycle_states(hass)[entry_b.entry_id].entity_id,
            "offset_entity": target_b, "target_temp": 20.5,
        },
    }}
    config = tmp_path / "configuration.yaml"
    payload = yaml.safe_dump({"automation": [row_a, row_b]})
    await hass.async_add_executor_job(config.write_text, payload)
    await hass.services.async_call("automation", "reload", {}, blocking=True)
    await hass.async_block_till_done(wait_background_tasks=True)
    db_a = Path(entry_a.runtime_data.db.path)
    db_b = Path(entry_b.runtime_data.db.path)
    assert db_a != db_b
    events = []

    @callback
    def track(event):
        events.append(event.data)

    unsubscribe = hass.bus.async_listen(EVENT_CALL_SERVICE, track)
    try:
        original_a = await hass.async_add_executor_job(read_row, db_a)
        original_b = await hass.async_add_executor_job(read_row, db_b)
        assert original_a and original_b and original_a != original_b
        form_a, form_b = await form(hass, entry_a), await form(hass, entry_b)
        assert form_a["description_placeholders"]["revision"] == form_b["description_placeholders"]["revision"] == "0"
        values_a, values_b = form_a["data_schema"]({}), form_b["data_schema"]({})
        assert values_b["target_temp"] == 20.5
        changes_a, changes_b = {**values_a, "target_temp": 19.5}, {**values_b, "target_temp": 21.5}
        options_a, options_b = dict(entry_a.options), dict(entry_b.options)
        options_flow = hass.config_entries.options
        result_a = await options_flow.async_configure(form_a["flow_id"], user_input=changes_a)
        assert result_a["type"] == "create_entry"
        untouched_b = await form(hass, entry_b)
        assert untouched_b["description_placeholders"]["revision"] == "0"
        assert untouched_b["data_schema"]({}) == values_b
        # The editor opened for B before A's save remains valid.
        result_b = await options_flow.async_configure(form_b["flow_id"], user_input=changes_b)
        assert result_b["type"] == "create_entry"
        for entry, changes in ((entry_a, changes_a), (entry_b, changes_b)):
            current = await form(hass, entry)
            assert current["description_placeholders"]["revision"] == "1"
            assert current["data_schema"]({}) == changes
        assert (dict(entry_a.options), dict(entry_b.options)) == (options_a, options_b)
        assert await hass.async_add_executor_job(read_row, db_a) == original_a
        assert await hass.async_add_executor_job(read_row, db_b) == original_b
        assert hass.states.get(AUTO).state == hass.states.get("automation.nc1_sibling").state == "on"
        assert await hass.async_add_executor_job(config.read_text) == payload
        await hass.async_block_till_done(wait_background_tasks=True)
        assert not events
    finally:
        unsubscribe()
        for entry in (entry_a, entry_b):
            await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("language", ["en", "nl", "fr", "it"])
def test_settings_translation(language):
    base = Path("custom_components/daikin_cycle_ml")
    options = json.loads((base / "translations" / f"{language}.json").read_text())["options"]
    step = options["step"]["trim_settings"]
    assert step["data"].keys() == ns.EDITABLE
    assert all(f"{{{name}}}" in step["description"] for name in ("version", "revision", "legacy_mode"))
    assert step["description"].count("{preview_") == 6 and "{changes}" in step["description"]
    common = json.loads((base / "translations" / f"{language}.json").read_text())["common"]
    assert all(isinstance(value, str) for value in common.values())
    mode_labels = {key.removeprefix("trim_legacy_mode_"): value for key, value in common.items()
                   if key.startswith("trim_legacy_mode_")}
    assert mode_labels.keys() == {"undeclared", "act_default", "act", "advise", "ask"}
    assert len(set(mode_labels.values())) == 5 and all(mode_labels.values())
    assert options["abort"]["trim_changed"] and options["abort"]["trim_unavailable"]


def history_rows(path, *, remove=False):
    with closing(sqlite3.connect(path)) as db, db:
        rows = db.execute("SELECT value_json FROM model_state WHERE key GLOB ? ORDER BY key",
                          (ns.HISTORY + "*",)).fetchall()
        if remove:
            db.execute("DELETE FROM model_state WHERE key GLOB ?", (ns.HISTORY + "*",))
        return [r[0] for r in rows]


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_profile_only_tightens_within_selected_entry_and_revisions_are_durable(hass, tmp_path, monkeypatch):
    entry, _, _ = await prepare(hass, tmp_path)
    try:
        hass.bus.async_fire(EVENT_AUTOMATION_RELOADED)
        await hass.async_block_till_done(wait_background_tasks=True)
        db = Path(entry.runtime_data.db.path)
        base = await ns.async_settings(hass, entry)
        sensor = ns.er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{DOMAIN}_{entry.entry_id}_control")
        assert sensor
        hass.states.async_set(sensor, "ready", {"tuned": {
            "automation.other": {"max_offset_k": 0},
            AUTO: {"max_offset_k": 2, "min_offset_k": -1, "min_lwt_c": 27, "max_lwt_c": 55,
                   "cooldown_h": 5, "deadband_k": 0.41},
        }})
        preview = (await form(hass, entry))["description_placeholders"]
        assert {k: v for k, v in preview.items() if k.startswith("preview_")} == {
            "preview_min_offset": "0 → 0", "preview_max_offset": "3 → 2",
            "preview_min_lwt": "25 → 27", "preview_max_lwt": "50 → 50",
            "preview_deadband": "0.3 → —", "preview_cooldown_hours": "3 → 5",
        }
        hass.states.async_set(sensor, "ready", {"tuned": {}, "suggestions": {"min_lwt_c": 40, "max_lwt_c": 30}})
        assert ns.preview(hass, entry, base)["preview_min_lwt"] == "25 → —"
        hass.states.async_set(sensor, "unavailable")
        assert ns.preview(hass, entry, base)["preview_max_offset"] == "3 → —"
        manual = {**base.values, "house_settings": False}
        assert await ns.async_save_settings(hass, entry, base, manual)
        first = await ns.async_settings(hass, entry)
        assert ns.preview(hass, entry, first)["preview_max_offset"] == "3 → 3"
        # Simulate the upgrade from the previous single-row beta storage.
        assert await hass.async_add_executor_job(lambda: history_rows(db, remove=True)) == [first.saved]
        for broken in ("not json", first.encode(manual, 0), first.saved + " "):
            await hass.async_add_executor_job(replace_row, db, ns.KEY, broken)
            assert await ns.async_settings(hass, entry) is None
        await hass.async_add_executor_job(replace_row, db, ns.KEY, first.saved)
        assert await ns.async_settings(hass, entry) == first
        assert await ns.async_save_settings(hass, entry, first, base.values)
        second = await ns.async_settings(hass, entry)
        assert await hass.async_add_executor_job(history_rows, db) == [first.saved, second.saved]
        await hass.async_add_executor_job(replace_row, db, ns.KEY, first.saved)
        assert await ns.async_settings(hass, entry) is None
        assert not await hass.async_add_executor_job(ns._save, db, first, manual)
        await hass.async_add_executor_job(replace_row, db, ns.KEY, second.saved)
        assert await ns.async_settings(hass, entry) == second
        installed = ns.async_trim_inventory
        cycles = ns._cycle_states(hass)
        item = await installed(hass, cycles, cycles[entry.entry_id], None)
        real_load = ns._load

        def changed(*args):
            hass.loop.call_soon_threadsafe(hass.states.async_set, AUTO, "off")
            return real_load(*args)

        with monkeypatch.context() as m:
            m.setattr(ns, "_load", changed)
            assert await ns.async_settings(hass, entry) is None
        assert hass.states.get(AUTO).state == "off"
        with monkeypatch.context() as m:
            async def previous(*args):
                return item
            m.setattr(ns, "async_trim_inventory", previous)
            assert await ns.async_settings(hass, entry) is None
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
