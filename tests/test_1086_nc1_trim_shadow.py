"""Automatic inert backup through real HA startup, reload and Planner comparison."""

import json
import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import native_trim_shadow as shadow
from custom_components.daikin_cycle_ml import planner_automation as pa
from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.engine import p1p2
from custom_components.daikin_cycle_ml.engine.native_trim_preferences import TRIM_PATH
from custom_components.daikin_cycle_ml.native_trim_discovery import async_discover_trim
from homeassistant.components.automation import EVENT_AUTOMATION_RELOADED
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from tests import test_574_blueprints as blueprint
from tests.test_512_p1p2_e2e import _load
from tests.test_588_card_setup import real_reload  # noqa: F401
from tests.test_1006_planner_automation import call

TARGET = "climate.bridge0_lwt_deviation_heating"
SETPOINT = "sensor.bridge0_lwt_lwt_setpoint"
BUDGET = "number.bridge0_bridge_write_budget"
AUTO = "automation.nc1"


def register(hass, mqtt, device, entity_id):
    domain, obj = entity_id.split(".")
    return er.async_get(hass).async_get_or_create(
        domain, "mqtt", obj, config_entry=mqtt, device_id=device.id, suggested_object_id=obj,
    )


@pytest.fixture(autouse=True)
def no_wall_clock(monkeypatch):
    """The blueprint also runs every ten minutes by the clock. A test that
    crossed such a moment saw that run as an unexpected action."""
    from homeassistant.components.homeassistant.triggers import time_pattern

    monkeypatch.setattr(time_pattern, "async_track_time_change", lambda *_, **__: lambda: None)


def no_timer():
    """The blueprint also runs every ten minutes. A test at that very second would see a real run."""
    return patch("homeassistant.components.homeassistant.triggers.time_pattern.async_track_time_change",
                 return_value=lambda: None)


async def prepare(hass, tmp_path, *, standalone=False, source_setup=None, disable_polling=False, **overrides):
    hass.config.config_dir = str(tmp_path)
    mqtt = MockConfigEntry(domain="mqtt")
    mqtt.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=mqtt.entry_id, identifiers={("mqtt", "example-bridge")})
    for entity_id in (SETPOINT, TARGET, BUDGET):
        assert register(hass, mqtt, device, entity_id).entity_id == entity_id
    data = _load(hass, "epra12eav3_bridge0")
    # The fixture has an unavailable offset. Synthetic live state here is
    # only a test of identity matching, never field qualification.
    hass.states.async_set(TARGET, "heat", {"temperature": -1})
    mapping = p1p2.detect(data, "bridge0_").mapping
    assert mapping["lw_setpoint"] == SETPOINT
    entry = MockConfigEntry(domain=DOMAIN, entry_id="testnc1", pref_disable_polling=disable_polling, data={
        "model": "epra12eav3", "source_type": "p1p2", "p1p2_prefix": "bridge0_", "p1p2_map": mapping})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    cycle = pa._cycle_states(hass)[entry.entry_id]
    if standalone:
        return entry, cycle, None
    inputs = {"dcm_sensor": cycle.entity_id, "offset_entity": TARGET,
              "min_offset": 0, "notify_steps": False, "run_mode": "advise"}
    inputs.update(overrides)
    row = {"id": "nc1", "alias": "NC1", "description": "Original",
           "use_blueprint": {"path": TRIM_PATH, "input": inputs}}
    artifact = (blueprint.BP_ROOT / "automation" / TRIM_PATH).read_bytes()

    def install():
        dest = tmp_path / "blueprints" / "automation" / TRIM_PATH
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(artifact)
        (tmp_path / "configuration.yaml").write_text(yaml.safe_dump({"automation": [row]}))

    await hass.async_add_executor_job(install)
    if source_setup:
        await hass.async_add_executor_job(source_setup, tmp_path, row)
    with no_timer():
        assert await async_setup_component(hass, "automation", {"automation": [row]})
        await hass.async_block_till_done(wait_background_tasks=True)
    return entry, cycle, row


def read_row(path):
    with closing(sqlite3.connect(path)) as db:
        return db.execute("SELECT value_json,updated_ts FROM model_state WHERE key=?", (shadow.SHADOW_KEY,)).fetchall()


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("release", ["v1.41.1", "v2.0.0-beta.8"])
async def test_real_entry_reload_and_automation_reload(hass, tmp_path, release):
    # Published files at 8ed7e7e and 5aa53fe. Never silently substitute a new release.
    stable = release == "v1.41.1"
    expected = ("dd63d443f824578d2096381af48ca7c7254594b7d268eaa9d82e1bec9581523c" if stable else
                "6874f903fed2a0e5723b66a702faa83f5a7763d46f0ae16ff68c6cb3e11ff8a3")
    old_root = Path(__file__).parent / "fixtures" / "legacy_blueprints" / "comfort_trim_1_5_3"
    artifact = ((old_root if stable else blueprint.BP_ROOT) / "automation" / TRIM_PATH).read_bytes()
    assert sha256(artifact).hexdigest() == expected

    def install_release(root, automation):
        if stable:
            # 1.5.3 has no per-automation run_mode. Do not invent permission.
            automation["use_blueprint"]["input"].pop("run_mode")
            (root / "configuration.yaml").write_text(yaml.safe_dump({"automation": [automation]}))
        (root / "blueprints" / "automation" / TRIM_PATH).write_bytes(artifact)

    entry, cycle, row = await prepare(hass, tmp_path, source_setup=install_release)
    db = entry.runtime_data.db.path
    registry = er.async_get(hass)
    identity = registry.async_get(AUTO).id

    async def status():
        conn = await call(hass, entry.entry_id, cycle.entity_id, automation=AUTO)
        assert not conn.send_error.called, conn.send_error.call_args
        return conn.send_result.call_args.args[1]["trim_preview"]

    events = []

    @callback
    def track(event):
        events.append(event.data)

    unsubscribe = hass.bus.async_listen(EVENT_CALL_SERVICE, track)
    try:
        assert (await status())["snapshot"] == "missing"
        assert not await hass.async_add_executor_job(read_row, db)
        hass.bus.async_fire(EVENT_AUTOMATION_RELOADED)
        await hass.async_block_till_done(wait_background_tasks=True)
        if stable:
            assert registry.async_get(AUTO).disabled_by == er.RegistryEntryDisabler.INTEGRATION
            assert hass.states.get(AUTO) is None
        else:
            assert (await status())["snapshot"] == "saved"
        before = await hass.async_add_executor_job(read_row, db)
        ((raw, stamp),) = before
        stored = json.loads(raw)
        body = stored["record"]
        assert sha256(shadow._encode(body).encode()).hexdigest() == stored["sha256"]
        assert body["original"] == row and body["effective"] == "off" and body["enabled"]
        assert body["requested"] == (None if stable else "advise") and body["phase"] == "shadow"
        assert body["settings"]["notify_steps"]["value"] is False
        assert body["settings"]["min_offset"]["value"] == 0
        assert body["settings"]["deadband"] == {"value": 0.3, "unit": "K", "explicit": False}
        assert body["route"]["channels"]["budget"]["entity"] == BUDGET
        assert body["artifact"].encode() == artifact
        assert body["source_sha256"] == expected
        assert not events
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        if stable:
            assert registry.async_get(AUTO).disabled_by == er.RegistryEntryDisabler.INTEGRATION
            assert hass.states.get(AUTO) is None
        else:
            assert (await status())["snapshot"] == "saved"
        assert await hass.async_add_executor_job(read_row, db) == before
        assert registry.async_get(AUTO).id == identity
        assert (tmp_path / "blueprints" / "automation" / TRIM_PATH).read_bytes() == artifact
        if not stable:
            assert hass.states.get(AUTO).state == "on"
    finally:
        unsubscribe()
        if hass.states.get(AUTO):
            await hass.services.async_call("automation", "turn_off", {"entity_id": AUTO}, blocking=True)
        await hass.config_entries.async_unload(entry.entry_id)


@blueprint.HASS
async def test_exact_route_disallows_unverified_channels_and_stale_identity(hass, tmp_path, monkeypatch):
    from dataclasses import replace
    from types import SimpleNamespace

    entry, cycle, row = await prepare(hass, tmp_path)
    try:
        inputs = row["use_blueprint"]["input"]
        item = await async_discover_trim(hass, AUTO, cycle.entity_id, frozenset(), inputs)
        route = shadow._registry_route

        def changed(**kw):
            return replace(item, source=replace(item.source, inputs={**inputs, **kw}))

        assert route(hass, entry, cycle, item)
        for override in ({"backend": "onecta"}, {"dcm_sensor": "sensor.other"}, {"offset_entity": "climate.wrong"},
                         {"last_step_helper": "input_datetime.external"}, {"room_sensor": "sensor.external"},
                         {"write_budget_entity": "number.wrong"}):
            assert route(hass, entry, cycle, changed(**override)) is None
        assert route(hass, entry, cycle, replace(item, unique_id="replacement")) is None

        def alternative(mapping):
            return SimpleNamespace(entry_id=entry.entry_id, data={**entry.data, "p1p2_map": mapping})

        assert route(hass, alternative({}), cycle, item) is None
        room = "sensor.bridge0_room"
        registry = er.async_get(hass)
        target = registry.async_get(TARGET)
        device_registry = dr.async_get(hass)
        device = device_registry.async_get(target.device_id)
        mqtt = hass.config_entries.async_get_entry(target.config_entry_id)
        other = device_registry.async_get_or_create(config_entry_id=mqtt.entry_id, identifiers={("mqtt", "other")})
        register(hass, mqtt, device, room)
        with_room = alternative({"lw_setpoint": SETPOINT, "room_temp": room})
        source = changed(room_sensor=room)
        assert route(hass, with_room, cycle, source) is None
        hass.states.async_set(room, "21")
        assert route(hass, with_room, cycle, source)["channels"]["room"]["entity"] == room
        registry.async_update_entity(room, device_id=other.id)
        assert route(hass, with_room, cycle, source) is None
        with monkeypatch.context() as temp:
            temp.setattr(device_registry, "async_get", lambda _: None)
            assert route(hass, entry, cycle, item) is None
        with monkeypatch.context() as temp:
            temp.setattr(shadow, "_per_entry_db_path", lambda *_: tmp_path / "missing.db")
            assert await shadow.async_shadow_status(hass, entry, cycle, item, save=True) == "unavailable"
            assert not (tmp_path / "missing.db").exists()
        with monkeypatch.context() as temp:
            responses = iter([route(hass, entry, cycle, item), None])
            temp.setattr(shadow, "_registry_route", lambda *_: next(responses))
            assert await shadow.async_shadow_status(hass, entry, cycle, item, save=False) == "changed"
        cycles = pa._cycle_states(hass)
        assert (await pa._trim_status(hass, cycles, cycle, "automation.wrong"))["reason"] == "conflicting_instances"
        assert (await pa._trim_status(hass, cycles, cycle, AUTO, capture=mqtt))["reason"] == "unverified_identity"
        sibling = MockConfigEntry(domain=DOMAIN, data={"p1p2_map": {"room_temp": room}})
        sibling.add_to_hass(hass)
        assert route(hass, entry, cycle, item)
        registry.async_update_entity(room, device_id=device.id)
        assert await shadow.async_shadow_status(hass, entry, cycle, item, save=True) == "unverified"
        assert not await hass.async_add_executor_job(read_row, entry.runtime_data.db.path)
    finally:
        await hass.services.async_call("automation", "turn_off", {"entity_id": AUTO}, blocking=True)
        await hass.config_entries.async_unload(entry.entry_id)


@blueprint.HASS
async def test_disabled_first_observation_and_later_edits(hass, tmp_path, monkeypatch, caplog):
    entry, cycle, row = await prepare(hass, tmp_path)
    db = entry.runtime_data.db.path
    try:
        await hass.services.async_call("automation", "turn_off", {"entity_id": AUTO}, blocking=True)
        hass.bus.async_fire(EVENT_AUTOMATION_RELOADED)
        hass.bus.async_fire(EVENT_AUTOMATION_RELOADED)
        await hass.async_block_till_done(wait_background_tasks=True)
        before = await hass.async_add_executor_job(read_row, db)
        assert json.loads(before[0][0])["record"]["enabled"] is False
        assert hass.states.get(AUTO).state == "off"
        await hass.services.async_call("automation", "turn_on", {"entity_id": AUTO}, blocking=True)
        hass.bus.async_fire(EVENT_AUTOMATION_RELOADED)
        await hass.async_block_till_done(wait_background_tasks=True)
        conn = await call(hass, entry.entry_id, cycle.entity_id, automation=AUTO)
        assert conn.send_result.call_args.args[1]["trim_preview"]["snapshot"] == "changed"
        assert await hass.async_add_executor_job(read_row, db) == before

        async def broken(*args, **kwargs):
            raise RuntimeError("private contents")

        monkeypatch.setattr(pa, "_trim_status", broken)
        hass.bus.async_fire(EVENT_AUTOMATION_RELOADED)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert "capture deferred" in caplog.text and "private contents" not in caplog.text
        assert hass.states.get(AUTO).state == "on"
    finally:
        await hass.services.async_call("automation", "turn_off", {"entity_id": AUTO}, blocking=True)
        await hass.config_entries.async_unload(entry.entry_id)


def test_one_slot_survives_reopen_concurrent_captures_and_corruption(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    db = tmp_path / "test #1.db"
    with closing(sqlite3.connect(db)) as conn:
        conn.execute("CREATE TABLE model_state (key TEXT PRIMARY KEY, value_json TEXT, updated_ts REAL)")
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda value: shadow._compare(db, value, True), ["first", "second"]))
    assert sorted(results) == ["changed", "saved"]
    assert len(read_row(db)) == 1
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("UPDATE model_state SET value_json = 'damaged'")
    assert shadow._compare(db, "first", True) == "changed"
    assert read_row(db)[0][0] == "damaged"


@blueprint.HASS
async def test_edits_and_unavailable_cycle_leave_capture_pending(hass, tmp_path, monkeypatch):
    from homeassistant.core import State

    entry, cycle, row = await prepare(hass, tmp_path)
    try:
        inputs = row["use_blueprint"]["input"]
        item = await async_discover_trim(hass, AUTO, cycle.entity_id, frozenset(), inputs)
        no_budget = State(cycle.entity_id, cycle.state, {**cycle.attributes, "controls": {
            "p1p2": {"lwt_offset": TARGET}, "backends": ["p1p2"]}})
        assert "budget" not in shadow._registry_route(hass, entry, no_budget, item)["channels"]
        saved = {"automation": [{**row, "alias": "Manual change"}]}
        await hass.async_add_executor_job((tmp_path / "configuration.yaml").write_text, yaml.safe_dump(saved))
        conn = await call(hass, entry.entry_id, cycle.entity_id, automation=AUTO)
        assert conn.send_result.call_args.args[1]["trim_preview"]["reason"] == "unrecognized_source"
        pa.async_watch_trim(hass, MockConfigEntry(domain=DOMAIN))
        monkeypatch.setattr(pa, "_cycle_states", lambda _: {})
        hass.bus.async_fire(EVENT_AUTOMATION_RELOADED)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert not await hass.async_add_executor_job(read_row, entry.runtime_data.db.path)
    finally:
        await hass.services.async_call("automation", "turn_off", {"entity_id": AUTO}, blocking=True)
        await hass.config_entries.async_unload(entry.entry_id)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_entry_reload_with_installed_automation_saves_first_copy_and_redacts(hass, tmp_path):
    from custom_components.daikin_cycle_ml.diagnostics import async_get_config_entry_diagnostics

    entry, cycle, row = await prepare(hass, tmp_path)
    try:
        assert not await hass.async_add_executor_job(read_row, entry.runtime_data.db.path)
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        ((raw, _),) = await hass.async_add_executor_job(read_row, entry.runtime_data.db.path)
        assert json.loads(raw)["record"]["original"] == row
        diagnostics = json.dumps(await async_get_config_entry_diagnostics(hass, entry), default=str)
        assert shadow.SHADOW_KEY not in diagnostics and json.loads(raw)["sha256"] not in diagnostics
    finally:
        await hass.services.async_call("automation", "turn_off", {"entity_id": AUTO}, blocking=True)
        await hass.config_entries.async_unload(entry.entry_id)


async def test_retirement_does_not_capture_a_sibling_as_trim(monkeypatch):
    from unittest.mock import AsyncMock

    from custom_components.daikin_cycle_ml import native_retirement
    from custom_components.daikin_cycle_ml.native_profiles import ROOM

    snapshot = AsyncMock()
    monkeypatch.setattr(pa, "_trim_status", snapshot)
    await native_retirement._capture(None, {}, None, "automation.room", ROOM)
    snapshot.assert_not_awaited()


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("replacements", [1, 2])
async def test_trim_capture_retries_after_valid_cycle_replaced_during_inventory(hass, tmp_path, monkeypatch, replacements):
    """Reject obsolete inventory, then recover with bounded fresh work."""
    import asyncio
    from types import SimpleNamespace

    entry, cycle, row = await prepare(hass, tmp_path)
    original_status = pa._trim_status
    original_inventory = pa.async_trim_inventory
    now = [1000.0]
    forced = 0
    calls = 0
    monkeypatch.setattr(pa, "time", SimpleNamespace(monotonic=lambda: now[0]))

    async def captured_status(hass_arg, cycles, current, automation, *, capture=None):
        nonlocal forced, calls
        if capture is not entry:
            return await original_status(hass_arg, cycles, current, automation, capture=capture)
        calls += 1
        owner = asyncio.current_task()

        async def change_once(*args, **kwargs):
            nonlocal forced
            result = await original_inventory(*args, **kwargs)
            if asyncio.current_task() is owner and forced < replacements and not isinstance(result, pa.PreviewBlock):
                present = hass.states.get(current.entity_id)
                assert present is current
                forced += 1
                hass.states.async_set(current.entity_id, current.state,
                                      dict(current.attributes, diagnostic_new_sample=forced))
            return result

        with monkeypatch.context() as m:
            m.setattr(pa, "async_trim_inventory", change_once)
            return await original_status(hass_arg, cycles, current, automation, capture=capture)

    def report(marker):
        present = hass.states.get(cycle.entity_id)
        assert present.state not in ("unknown", "unavailable")
        hass.states.async_set(cycle.entity_id, present.state, dict(present.attributes, diagnostic_new_sample=marker))

    try:
        assert not await hass.async_add_executor_job(read_row, entry.runtime_data.db.path)
        with monkeypatch.context() as m:
            m.setattr(pa, "_trim_status", captured_status)
            hass.bus.async_fire(EVENT_AUTOMATION_RELOADED)
            await hass.async_block_till_done(wait_background_tasks=True)
            assert forced == replacements
            assert calls == 2  # one initial inventory and at most one immediate retry
            if replacements == 2:
                assert not await hass.async_add_executor_job(read_row, entry.runtime_data.db.path)
                report(3)
                await hass.async_block_till_done(wait_background_tasks=True)
                assert calls == 2  # no polling or repeated inventory in the cooldown
                now[0] += 30.0
                report(4)
                await hass.async_block_till_done(wait_background_tasks=True)
                assert calls == 3  # existing real report wakes a fresh capture
            ((raw, stamp),) = await hass.async_add_executor_job(read_row, entry.runtime_data.db.path)
            assert json.loads(raw)["record"]["original"] == row
            report(5)
            await hass.async_block_till_done(wait_background_tasks=True)
            assert calls == 2 + (replacements == 2)  # state listener detached after success
            assert await hass.async_add_executor_job(read_row, entry.runtime_data.db.path) == [(raw, stamp)]
    finally:
        await hass.services.async_call("automation", "turn_off", {"entity_id": AUTO}, blocking=True)
        await hass.config_entries.async_unload(entry.entry_id)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_trim_reload_capture_waits_until_ha_entry_loaded(hass, tmp_path, monkeypatch):
    from homeassistant.config_entries import ConfigEntryState

    entry, _, row = await prepare(hass, tmp_path)
    original = pa._trim_status
    states = []

    async def record_state(*args, **kwargs):
        if kwargs.get("capture") is entry:
            states.append(entry.state)
        return await original(*args, **kwargs)

    try:
        monkeypatch.setattr(pa, "_trim_status", record_state)
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert states and all(state is ConfigEntryState.LOADED for state in states)
        ((raw, _),) = await hass.async_add_executor_job(read_row, entry.runtime_data.db.path)
        assert json.loads(raw)["record"]["original"] == row
    finally:
        await hass.services.async_call("automation", "turn_off", {"entity_id": AUTO}, blocking=True)
        await hass.config_entries.async_unload(entry.entry_id)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_trim_inventory_source_replaced_by_wrong_entry_stays_closed(hass, tmp_path, monkeypatch):
    import asyncio

    entry, cycle, row = await prepare(hass, tmp_path)
    original_status = pa._trim_status
    original_inventory = pa.async_trim_inventory
    calls = []
    original_attrs = dict(cycle.attributes)

    async def captured_status(hass_arg, cycles, current, automation, *, capture=None):
        if capture is not entry:
            return await original_status(hass_arg, cycles, current, automation, capture=capture)
        calls.append(current)
        owner = asyncio.current_task()

        async def change_source(*args, **kwargs):
            result = await original_inventory(*args, **kwargs)
            if asyncio.current_task() is owner and not isinstance(result, pa.PreviewBlock):
                hass.states.async_set(current.entity_id, current.state,
                                      dict(current.attributes, configured_entry_id="another_entry"))
            return result

        with monkeypatch.context() as m:
            m.setattr(pa, "async_trim_inventory", change_source)
            return await original_status(hass_arg, cycles, current, automation, capture=capture)

    try:
        with monkeypatch.context() as m:
            m.setattr(pa, "_trim_status", captured_status)
            hass.bus.async_fire(EVENT_AUTOMATION_RELOADED)
            await hass.async_block_till_done(wait_background_tasks=True)
            assert len(calls) == 1  # no retry for an invalid/different entry
            assert not await hass.async_add_executor_job(read_row, entry.runtime_data.db.path)
            hass.states.async_set(cycle.entity_id, cycle.state, original_attrs)
            await hass.async_block_till_done(wait_background_tasks=True)
            assert len(calls) == 1
            assert not await hass.async_add_executor_job(read_row, entry.runtime_data.db.path)
        # A genuine source recovery is still an existing valid wake-up, even
        # after a wrong-entry snapshot has been rejected.
        hass.states.async_set(cycle.entity_id, "unavailable", original_attrs)
        hass.states.async_set(cycle.entity_id, cycle.state, original_attrs)
        await hass.async_block_till_done(wait_background_tasks=True)
        ((raw, _),) = await hass.async_add_executor_job(read_row, entry.runtime_data.db.path)
        assert json.loads(raw)["record"]["original"] == row
    finally:
        await hass.services.async_call("automation", "turn_off", {"entity_id": AUTO}, blocking=True)
        await hass.config_entries.async_unload(entry.entry_id)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_trim_inventory_unload_does_not_save_replaced_cycle(hass, tmp_path, monkeypatch):
    import asyncio

    entry, cycle, _ = await prepare(hass, tmp_path)
    path = entry.runtime_data.db.path
    original_status = pa._trim_status
    original_inventory = pa.async_trim_inventory
    entered, release = asyncio.Event(), asyncio.Event()
    cancelled = asyncio.Event()

    async def blocked_status(hass_arg, cycles, current, automation, *, capture=None):
        if capture is not entry:
            return await original_status(hass_arg, cycles, current, automation, capture=capture)
        owner = asyncio.current_task()

        async def hold_inventory(*args, **kwargs):
            result = await original_inventory(*args, **kwargs)
            if asyncio.current_task() is owner and not isinstance(result, pa.PreviewBlock):
                entered.set()
                try:
                    await release.wait()
                except asyncio.CancelledError:
                    cancelled.set()
                    raise
            return result

        with monkeypatch.context() as m:
            m.setattr(pa, "async_trim_inventory", hold_inventory)
            return await original_status(hass_arg, cycles, current, automation, capture=capture)

    unloading = None
    try:
        monkeypatch.setattr(pa, "_trim_status", blocked_status)
        hass.bus.async_fire(EVENT_AUTOMATION_RELOADED)
        await asyncio.wait_for(entered.wait(), 2)
        unloading = asyncio.create_task(hass.config_entries.async_unload(entry.entry_id))
        await asyncio.wait_for(asyncio.shield(unloading), 5)
        assert cancelled.is_set()
        assert not await hass.async_add_executor_job(read_row, path)
        hass.bus.async_fire(EVENT_AUTOMATION_RELOADED)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert not await hass.async_add_executor_job(read_row, path)
    finally:
        release.set()
        if unloading is not None:
            await unloading
        else:
            await hass.config_entries.async_unload(entry.entry_id)
        await hass.services.async_call("automation", "turn_off", {"entity_id": AUTO}, blocking=True)
