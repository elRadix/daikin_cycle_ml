"""Verify installed integration paths. Only outside evidence and HA services are doubles."""
import json
from dataclasses import replace

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml.native_execution import (
    Feedback, Request, ReturnPermit, Selection, admitted,
)
from custom_components.daikin_cycle_ml.native_journal import Journal, Record, encode, load
from custom_components.daikin_cycle_ml.native_migration import Transfer
from custom_components.daikin_cycle_ml.engine.native_trim_preferences import preview_trim
from homeassistant.components.automation import EVENT_AUTOMATION_RELOADED
from homeassistant.helpers import entity_registry as er
from tests.native_trim_replay import consent, installation
from tests.test_1086_nc1_trim_shadow import prepare, real_reload, blueprint as bp  # noqa: F401


@bp.HASS
@pytest.mark.usefixtures("real_reload")
async def test_runtime_lifecycle(hass, tmp_path):
    entry, cycle, config = await prepare(hass, tmp_path)
    tracker = entry.runtime_data.control
    runtime = tracker.native
    try:
        hass.bus.async_fire(EVENT_AUTOMATION_RELOADED)
        await hass.async_block_till_done(wait_background_tasks=True)
        status = tracker.summary()["native_control"]
        assert status["phase"] == "shadow" and status["mode"] == "off", status
        assert status["features"] == ["damped_lwt_comfort_trim"]
        assert "bridge0" not in str(status)
        original = await runtime.journal.read()
        assert json.loads(original.original)["config"] == config
        assert hass.states.is_state("automation.nc1", "on")
        await tracker._on_hold_check()
        tracker.native = None
        await tracker._on_hold_check()
        assert "native_control" not in tracker.summary()
        tracker.native = runtime
        await hass.async_block_till_done(wait_background_tasks=True)
        assert await runtime.journal.read() == original
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert runtime.stopped and not runtime.current()
        assert await entry.runtime_data.control.native.journal.read() == original
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


class Site:
    """Only field evidence is simulated. Commands go through HA's service registry."""
    allowed = True
    undo = False
    feedback = permission = None

    def __init__(self, selection, sample, plan, mode):
        self.target = selection
        req, route = consent(plan, sample, mode)
        context = route.current
        self.clock = context.now
        self.ask = Request(req.proposal, req.grant)
        self.live = Selection(self.ask, context.facts, context.replay, sample, True)

    def delivery(self, frame, now):
        return None

    def now(self):
        return self.clock

    def selection(self):
        return self.target

    def select(self):
        return self.live

    def authorized(self, row):
        return self.allowed

    def request(self):
        return self.ask

    def rollback(self):
        return self.undo

    def reading(self):
        return self.feedback

    def release(self):
        return self.permission

    def observe(self, value, sequence):
        self.clock = replace(self.clock, seconds=self.clock.seconds + 1)
        self.feedback = Feedback(self.target.binding, self.ask.proposal.proposal_id, sequence, self.clock, value, True)


async def site_fixture(hass, folder, backend, mode):
    import sqlite3
    from contextlib import closing
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    from homeassistant.helpers import device_registry as dr
    from tests.native_backend_replay import channel

    installed, selected, sample = installation(mode) if backend == "onecta" else channel(backend, mode)
    target = selected.target
    domain, obj = target.split(".")
    entry = MockConfigEntry(domain="mqtt" if backend != "onecta" else "daikin_onecta")
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id,
                                                     identifiers={(entry.domain, "unit")})
    reg = er.async_get(hass).async_get_or_create(domain, entry.domain, obj, config_entry=entry,
                                                 device_id=device.id, suggested_object_id=obj)
    endpoint = replace(selected.binding.endpoint, registry_id=reg.id, config_entry_id=entry.entry_id, device_id=device.id)
    binding = replace(selected.binding, endpoint=endpoint)
    selection = replace(selected, binding=binding)
    sample = replace(sample, binding=binding)
    plan = preview_trim((installed,), selection)
    site = Site(selection, sample, plan, mode)
    hass.states.async_set(target, "heat" if domain == "climate" else str(sample.offset.magnitude),
                          {"temperature": sample.offset.magnitude})
    calls = await bp._setup(hass, folder, bp.TRIM, installed.inputs, bp._automation_attrs())
    journal = Journal(hass, folder/"runtime.db", selected.entry_id)

    def create():
        with closing(sqlite3.connect(journal.path)) as db:
            db.execute("CREATE TABLE model_state(key TEXT PRIMARY KEY,value_json TEXT,updated_ts REAL)")

    await hass.async_add_executor_job(create)
    config = {"alias": "bp", "id": "bp", "use_blueprint": {"path": installed.path, "input": installed.inputs}}
    raw = encode(dict(entity="automation.bp", enabled=True, config=config, artifact=installed.blueprint.decode()))
    row = await journal.advance(Record(selected.entry_id, raw), "shadow")
    return site, plan, journal, row, calls["climate.set_temperature" if domain == "climate" else "number.set_value"]


@bp.HASS
@pytest.mark.parametrize("backend", ["p1p2", "espaltherma_v2", "onecta"])
@pytest.mark.parametrize("mode", ["ask", "act"])
async def test_production_session(hass, tmp_path, freezer, mode, backend):
    freezer.move_to("2026-12-14T12:01:30+00:00")
    site, plan, log, row, writes = await site_fixture(hass, tmp_path, backend, mode)

    async def step(expected):
        nonlocal row
        current = await log.read()
        row = await Transfer(hass, log, lambda: True, site).advance(current)
        assert row.phase == expected, row

    try:
        assert admitted(plan, site.ask, site.live, site.clock)
        assert not admitted(plan, site.ask, None, site.clock)
        assert not admitted(plan, site.ask, site.live, replace(site.clock, seconds=99999))
        site.allowed = False
        await step("shadow")
        site.allowed = True
        site.live = replace(site.live, return_reserved=False)
        await step("shadow")
        site.live = replace(site.live, return_reserved=True)
        await step("disabling")
        assert hass.states.is_state("automation.bp", "off")
        await step("disabled")
        await step("active")
        ask, site.ask = site.ask, None
        await step("active")
        site.ask = ask
        site.live = replace(site.live, return_reserved=False)
        await step("active")
        site.live = replace(site.live, return_reserved=True)
        from unittest.mock import patch
        with patch("custom_components.daikin_cycle_ml.native_execution.permits",return_value=False):
            await step("active")
            assert not writes
        await step("sending")
        await step("sending")
        assert len(writes) == 1
        wanted, prior = site.ask.proposal.requested, site.ask.proposal.prior.value
        site.observe(wanted, 2)
        site.feedback = replace(site.feedback, independent=False)
        await step("sending")
        site.observe(wanted, 3)
        await step("held")
        await step("held")
        site.permission = ReturnPermit(site.target.binding, site.feedback.proposal_id, 3, site.clock, 5, True)
        await step("returning")
        await step("returning")
        site.observe(prior, 4)
        await step("active")
        assert [c.data["temperature" if backend == "p1p2" else "value"] for c in writes] == [
            wanted.magnitude, prior.magnitude]
        await step("active")
        assert len(writes) == 2
        site.undo = True
        await step("fenced")
        await step("enabling")
        await step("restored")
        await step("restored")
        await hass.services.async_call("automation", "turn_off", {"entity_id": "automation.bp"}, blocking=True)
        await step("restored")
        await hass.services.async_call("automation", "turn_on", {"entity_id": "automation.bp"}, blocking=True)
        assert hass.states.is_state("automation.bp", "on")
    finally:
        await bp._stop(hass)


@bp.HASS
@pytest.mark.usefixtures("real_reload")
async def test_live_evaluation_and_fenced_storage(hass, tmp_path, monkeypatch):
    from custom_components.daikin_cycle_ml import native_journal

    entry, cycle, config = await prepare(hass, tmp_path)
    tracker = entry.runtime_data.control
    runtime = tracker.native
    runtime.schedule()
    await hass.async_block_till_done(wait_background_tasks=True)
    row = await runtime.journal.read()
    assert row and row.phase == "shadow"
    runtime.schedule()
    runtime.schedule()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert runtime.status["phase"] == "shadow"
    with pytest.raises(ValueError, match="Foreign"):
        await runtime.journal.advance(replace(row, entry="another"), "restored")
    await runtime.journal.advance(row, "restored")
    with pytest.raises(ValueError, match="Stale"):
        await runtime.journal.advance(row, "disabled")
    with pytest.raises(ValueError, match="Invalid"):
        await hass.async_add_executor_job(load, runtime.journal.path, "another")
    with monkeypatch.context() as patch:
        patch.setattr(native_journal, "load", lambda *_: None)
        with pytest.raises(ValueError, match="Unconfirmed"):
            await runtime.journal.advance(replace(row, phase="restored", revision=2), "shadow")
    with monkeypatch.context() as patch:
        patch.setattr(native_journal, "load", lambda *_: 42)
        runtime.schedule()
        await hass.async_block_till_done(wait_background_tasks=True)
        assert runtime.status["phase"] == "recovery_required"
        runtime.schedule()
        await hass.async_block_till_done(wait_background_tasks=True)
        assert runtime.status["phase"] == "recovery_required"
    with monkeypatch.context() as patch:
        patch.setattr(runtime, "current", lambda: False)
        assert (await runtime.scan())["phase"] == "recovery_required"
    hass.states.async_remove(cycle.entity_id)
    assert (await runtime.scan())["phase"] == "recovery_required"
    await hass.config_entries.async_unload(entry.entry_id)
    runtime.schedule()
    assert not runtime.current()


@bp.HASS
@pytest.mark.parametrize("cut", ["disable", "dispatch", "release", "edited", "editor", "deleting", "recreating", "reactivated"])
async def test_transfer_boundaries(hass, tmp_path, freezer, cut):
    freezer.move_to("2026-12-14T12:01:30+00:00")
    site, plan, log, row, writes = await site_fixture(hass, tmp_path, "onecta", "ask")
    entity = hass.data["automation"].get_entity("automation.bp")

    class Store:
        missing = False

        def removable(self, record):
            return True

        def absent(self, record):
            return self.missing

        async def remove_disabled(self, record):
            self.missing = True

        async def recreate_disabled(self, record):
            self.missing = False

    store = Store()
    transfer = Transfer(hass, log, lambda: True, site, store if cut in ("editor", "deleting", "recreating") else None)
    original = log.advance

    async def race(before, phase, **kwargs):
        saved = await original(before, phase, **kwargs)
        if phase == cut or (phase, cut) in (("disabling", "disable"), ("sending", "dispatch"), ("returning", "release")):
            site.allowed = False
        return saved

    from unittest.mock import patch
    with patch.object(Journal, "advance", lambda self, *args, **kwargs: race(*args, **kwargs)):
        try:
            if cut == "edited":
                hass.states.async_set("automation.bp", "on", {"id": "different", "current": 0})
                assert await transfer.advance(row) == row
                return
            row = await transfer.advance(row)
            if cut == "disable":
                assert row.phase == "disabling" and hass.states.is_state("automation.bp", "on")
                return
            row = await transfer.advance(await transfer.advance(row))
            assert row.phase == "active"
            if cut in ("editor", "deleting", "recreating"):
                with patch.object(hass.data["automation"], "get_entity", lambda _: None if store.missing else entity):
                    for phase in ("deleting", "active", "fenced", "recreating", "fenced", "enabling", "restored"):
                        row = await transfer.advance(row)
                        assert row.phase == phase
                        if phase == cut:
                            assert store.missing == (phase == "recreating")
                            return
                        if row.removed:
                            site.undo = True
                    assert not store.missing and hass.states.is_state("automation.bp", "on")
                return
            if cut == "reactivated":
                await hass.services.async_call("automation", "turn_on", {"entity_id": "automation.bp"}, blocking=True)
                assert await transfer.advance(row) == row
                return
            row = await transfer.advance(row)
            if cut == "dispatch":
                assert row.phase == "active" and not writes
                return
            site.observe(site.ask.proposal.requested, 2)
            row = await transfer.advance(row)
            site.permission = ReturnPermit(site.target.binding, site.feedback.proposal_id, 2, site.clock, 5, True)
            assert (await transfer.advance(row)).phase == "held" and len(writes) == 1
        finally:
            await bp._stop(hass)


async def test_advisory_sources(hass):
    from types import SimpleNamespace
    from custom_components.daikin_cycle_ml.native_planning import horizon, opportunities
    from custom_components.daikin_cycle_ml.native_runtime import _advice
    from tests.test_1086_nc4_plan import FRAME, HEAT, SOLAR, WATER

    target = "number.hp_offset"
    controls = {"onecta": {"lwt_offset": target}}
    price = {"want": "preheat", "window": {"start": 0, "end": 3600}}
    auto = {"price_shift": price}
    hass.states.async_set("sensor.hp", "on", {"controls": controls, "automation": auto})
    state = hass.states.get("sensor.hp")

    def get():
        return opportunities(hass, {}, state, (HEAT, WATER), battery_clear=True, solar_clear=True, price_clear=True)

    assert not get()
    er.async_get(hass).async_get_or_create("number", "daikin_onecta", "hp_offset", suggested_object_id="hp_offset")
    hass.states.async_set(target, "0")
    assert not get()
    hass.states.async_set(target, "0", {"min": -5, "max": 5})
    slots = get()
    assert _advice(FRAME, (HEAT,), 0, frozenset(), slots, None)[HEAT.feature] == 2
    assert HEAT.feature not in _advice(FRAME, (HEAT,), 0, frozenset({HEAT.instance}), slots, None)
    assert HEAT.feature not in _advice(FRAME, (HEAT,), 0, frozenset(), {HEAT.instance: replace(slots[HEAT.instance], verified=False)}, None)
    price["want"] = None
    assert not get()
    controls["onecta"] = {"room_climate": "climate.hp"}
    er.async_get(hass).async_get_or_create("climate", "daikin_onecta", "hp", suggested_object_id="hp")
    hass.states.async_set("climate.hp", "heat", {"temperature_unit": "°F"})
    assert not get()
    controls["p1p2"] = {"dhw_boost": "switch.hp"}
    er.async_get(hass).async_get_or_create("switch", "mqtt", "hp", suggested_object_id="hp")
    hass.states.async_set("switch.hp", "off")
    assert not get()
    water = dict(tank_sample_ts=0, reserve_kwh=3, scheduled_reheat={"start_ts": 3600})
    c = SimpleNamespace(dhw_usage={"comfort_plan": water}, _weather={"ok_ts": 0},
                        day_plan={"now": 0, "price": [{"ts": 0, "v": .3}]},
                        energy_setup={"lines": {"export_price": {"number": .1}}})
    items = (HEAT, SOLAR, WATER)
    assert horizon(hass, c, FRAME, items, 0, None) is None
    c.dhw_usage.update(litres=200, standing_loss_k_per_h=.1)
    assert horizon(hass, c, FRAME, items, 0, None) is None
    from custom_components.daikin_cycle_ml.engine.dhw_profile import WEEKDAYS
    c.dhw_usage["profile"] = {"quiet_weekdays": dict.fromkeys(WEEKDAYS, 5)}
    forecast = horizon(hass, c, FRAME, items, 0, None)
    assert forecast is not None
    assert _advice(FRAME, items, 0, frozenset(), {}, forecast)["joint"] == "no_useful_action"


@bp.HASS
@pytest.mark.usefixtures("real_reload")
async def test_commissioned_entry(hass, tmp_path, monkeypatch):
    from custom_components.daikin_cycle_ml import control, planner_automation, plan_builder, native_runtime
    from tests.native_backend_replay import channel

    installed, selected, sample = channel("p1p2", "ask")
    entry, cycle, config = await prepare(hass, tmp_path, backend="p1p2", run_mode="ask", min_offset=-3,
                                         house_settings=False, follow_advice=False, follow_room_setpoint=False)
    runtime = entry.runtime_data.control.native
    reg = er.async_get(hass).async_get(selected.target)
    endpoint = replace(selected.binding.endpoint, registry_id=reg.id, config_entry_id=reg.config_entry_id,
                       device_id=reg.device_id)
    binding = replace(selected.binding, endpoint=endpoint)
    selection = replace(selected, binding=binding, automation_id="automation.nc1", dcm_sensor=cycle.entity_id,
                        entry_id=entry.entry_id)
    installed = replace(installed, automation_id=selection.automation_id, inputs=config["use_blueprint"]["input"])
    plan = preview_trim((installed,), selection)
    site = Site(selection, replace(sample, binding=binding), plan, "ask")
    from custom_components.daikin_cycle_ml.native_feedback import SensorCommission
    bridge = hass.config_entries.async_get_entry(reg.config_entry_id)
    sensor = er.async_get(hass).async_get_or_create("sensor", "mqtt", "return_value", config_entry=bridge,
                                                    device_id=reg.device_id, suggested_object_id="return_value")
    evidence = SensorCommission(hass, site, sensor.entity_id, sensor.id, reg.device_id, reg.config_entry_id,
                                lambda state: site.feedback if state.attributes.get("verified_packet") else None)
    assert evidence.reading() is None

    def publish(value, unit="K"):
        hass.states.async_set(sensor.entity_id, str(value), {"verified_packet": True, "unit_of_measurement": unit})

    publish(-1)
    assert evidence.reading() is None
    writes = async_mock_service(hass, "climate", "set_temperature")
    original = planner_automation.async_trim_inventory

    async def missing(*args):
        return None

    async def edited(*args):
        result = await original(*args)
        return replace(result, original=dict(result.original, alias="edited"))

    try:
        with monkeypatch.context() as patch:
            patch.setattr(control, "discover_instances", lambda _: {})
            assert (await runtime.scan())["phase"] == "monitoring"
        with monkeypatch.context() as patch:
            patch.setattr(planner_automation, "async_trim_inventory", missing)
            assert (await runtime.scan())["phase"] == "monitoring"
        assert (await runtime.scan())["phase"] == "shadow"
        with monkeypatch.context() as patch:
            patch.setattr(planner_automation, "async_trim_inventory", missing)
            runtime.commission(evidence)
            runtime.commission(evidence)
            await hass.async_block_till_done(wait_background_tasks=True)
            assert runtime.status["phase"] == "recovery_required"
            patch.setattr(planner_automation, "async_trim_inventory", edited)
            assert (await runtime.scan())["phase"] == "recovery_required"
        with monkeypatch.context() as patch:
            patch.setattr(plan_builder, "_joint_heat_reason", lambda *_: "joint_model_unverified")
            patch.setattr(native_runtime, "horizon", lambda *_: None)
            runtime.schedule()
            await hass.async_block_till_done(wait_background_tasks=True)
            assert runtime.status["phase"] == "sending", runtime.status
        assert runtime.status["mode"] == "ask" and len(writes) == 1
        wanted = site.ask.proposal.requested
        site.observe(wanted, 2)
        publish("broken")
        assert evidence.reading() is None
        publish(wanted.magnitude, "°C")
        assert evidence.reading() is None
        publish(wanted.magnitude)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert runtime.status["phase"] == "held", runtime.status
        site.permission = ReturnPermit(binding, site.feedback.proposal_id, 2, site.clock, 5, True)
        runtime.schedule()
        await hass.async_block_till_done(wait_background_tasks=True)
        assert runtime.status["phase"] == "returning" and len(writes) == 2
        site.observe(sample.offset, 3)
        publish(sample.offset.magnitude)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert runtime.status["phase"] == "active"
        site.allowed = False
        assert (await runtime.scan())["mode"] == "off"

        def edit():
            import sqlite3
            from contextlib import closing
            with closing(sqlite3.connect(runtime.journal.path)) as db, db:
                db.execute("INSERT INTO model_state VALUES(?,?,?)", ("nc1.comfort_trim.preferences", "{}", 1))

        await hass.async_add_executor_job(edit)
        with pytest.raises(ValueError, match="preferences"):
            await runtime.journal.advance(replace(await runtime.journal.read(), command=""), "sending")
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
        with pytest.raises(ValueError, match="Invalid native entry"):
            runtime.commission(evidence)


def test_installed_files(tmp_path):
    from custom_components.daikin_cycle_ml.native_runtime import _installed
    source, _, _ = installation("ask")
    file = tmp_path / "automation" / source.path
    file.parent.mkdir(parents=True)
    instance = dict(domain="automation", blueprint=file.stem, inputs=source.inputs, enabled=True,
                    target="wrong", target_unique_entry="other")

    def scan():
        return _installed(tmp_path, "entry", "sensor.other", {"automation.example": instance})

    assert not scan()
    file.write_bytes(b"edited")
    assert not scan()
    file.write_bytes(source.blueprint)
    assert not scan()

def test_live_guard_and_schedule(tmp_path):
    from custom_components.daikin_cycle_ml.native_runtime import _installed, _advice
    from tests.test_1086_nc4_horizon import horizon
    data = horizon()
    assert _advice(data.frame, data.copies, 0, frozenset(), {}, data)["next"]["kind"] == "dhw"
    instances = {}
    folder = tmp_path / "automation" / "daikin_cycle_ml"
    folder.mkdir(parents=True)
    for name in ("learning_phase_guard", "cheap_hours_preheat"):
        file = bp.BP_ROOT / "automation" / "daikin_cycle_ml" / (name+".yaml")
        (folder / file.name).write_bytes(file.read_bytes())
        instances["automation."+name] = dict(domain="automation", blueprint=name, enabled=True,
                                              inputs={"dcm_sensor": "sensor.cycle"})
    guard = instances["automation.learning_phase_guard"]["inputs"]
    guard["automations"] = ["automation.cheap_hours_preheat"]
    items = _installed(tmp_path, data.frame.entry, "sensor.cycle", instances)
    result = _advice(replace(data.frame, learning=True), items, 0, frozenset(), {}, None)
    assert result["learning_pause_count"] == 1
    guard["automations"].append("automation.other")
    assert len(_installed(tmp_path, data.frame.entry, "sensor.cycle", instances)) == 1


def test_private_rows_never_enter_fixture(tmp_path):
    import sqlite3
    from contextlib import closing
    from tools.ingest_db import build

    path = tmp_path / "source.db"
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE cycles(id INTEGER PRIMARY KEY AUTOINCREMENT, start_ts REAL, end_ts REAL);
            CREATE TABLE cop_samples(ts REAL);
            CREATE TABLE model_state(key TEXT PRIMARY KEY, value_json TEXT);
        """)
        db.executemany("INSERT INTO model_state VALUES(?,?)", [
            ("native.runtime.1", "secret"), ("native.runtime.1.used.abc", "secret"),
            ("nc1.comfort_trim.original", "secret"), ("nc1.comfort_trim.preferences.revision.01", "secret"),
            ("public", "42")])
    exported, summary = build(path, 1)
    with closing(exported):
        assert summary["rows"]["model_state"] == 1
        assert exported.execute("SELECT * FROM model_state").fetchall() == [("public", "42")]


@bp.HASS
@pytest.mark.parametrize("returning", [False, True])
async def test_uncertain_transport_never_retried(hass, tmp_path, freezer, returning):
    from unittest.mock import patch
    from custom_components.daikin_cycle_ml.native_execution import Execution

    freezer.move_to("2026-12-14T12:01:30+00:00")
    site, plan, log, row, writes = await site_fixture(hass, tmp_path, "onecta", "act")
    session = Transfer(hass, log, lambda: True, site)
    try:
        for phase in ("disabling", "disabled", "active"):
            row = await session.advance(row)
            assert row.phase == phase
        if returning:
            row = await session.advance(row)
            site.observe(site.ask.proposal.requested, 3)
            row = await session.advance(row)
            site.permission = ReturnPermit(site.target.binding, site.feedback.proposal_id, 3, site.clock, 5, True)
        with patch.object(Execution, "_send", side_effect=TimeoutError) as send:
            with pytest.raises(TimeoutError):
                await session.advance(row)
            saved = await log.read()
            assert saved.phase == ("returning" if returning else "sending")
            site.undo = True
            recovered = Transfer(hass, log, lambda: True, site)
            assert await recovered.advance(saved) == saved
            assert send.await_count == 1
            assert hass.states.is_state("automation.bp", "off")
    finally:
        await bp._stop(hass)


@bp.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("backend", ["p1p2", "espaltherma_v2", "onecta"])
async def test_trim_managed_reload(hass, tmp_path, freezer, backend):
    """Only the temporary configuration has an exclusive, reversible editor."""
    import yaml
    from custom_components.daikin_cycle_ml.native_managed import Managed, REMOVE, Snapshot

    freezer.move_to("2026-12-14T12:01:30+00:00")
    site, _, log, row, writes = await site_fixture(hass, tmp_path, backend, "act")
    saved = json.loads(row.original)
    entity = saved["entity"]
    identity = er.async_get(hass).async_get(entity).id
    file = tmp_path / "configuration.yaml"
    sibling = {"id": "neighbor", "alias": "Neighbor", "triggers": [], "actions": []}
    initial = {"automation": [saved["config"], sibling]}
    await hass.async_add_executor_job(file.write_text, yaml.safe_dump(initial))

    class TemporaryOwner:
        revision = 0

        def inspect(self, instance):
            assert instance == entity
            absent = hass.data["automation"].get_entity(entity) is None
            state = "absent" if absent else "enabled" if hass.states.is_state(entity, "on") else "disabled"
            return Snapshot(row.entry, entity, editor.scope, str(self.revision), state,
                            "" if absent else editor.config, editor.source, REMOVE, (), True, True)

        async def compare_and_apply(self, expected, operation, original, transaction):
            assert expected == self.inspect(entity)
            assert json.loads(original) == saved["config"]
            assert operation == ("remove_disabled", "recreate_disabled")[self.revision]
            remaining = {"automation": [sibling]}

            def update():
                assert yaml.safe_load(file.read_text()) == (initial if not self.revision else remaining)
                file.write_text(yaml.safe_dump(remaining if not self.revision else initial))

            await hass.async_add_executor_job(update)
            self.revision += 1
            await hass.services.async_call("automation", "reload", {}, blocking=True)
            assert hass.states.is_state("automation.neighbor", "on")

    owner = TemporaryOwner()
    editor = Managed.trim(owner, row)

    async def step(phase):
        transfer = Transfer(hass, log, lambda: True, site, editor)
        updated = await transfer.advance(await log.read())
        assert updated.phase == phase

    try:
        for phase in ("disabling", "disabled", "active", "deleting", "active"):
            await step(phase)
        assert (await log.read()).removed and hass.data["automation"].get_entity(entity) is None
        site.undo = True
        await step("fenced")
        await step("recreating")
        assert hass.states.is_state(entity, "off")
        assert er.async_get(hass).async_get(entity).id == identity
        for phase in ("fenced", "enabling", "restored", "restored"):
            await step(phase)
        assert hass.states.is_state(entity, "on")
        assert owner.revision == 2 and not writes
        assert yaml.safe_load(await hass.async_add_executor_job(file.read_text)) == initial
    finally:
        await bp._stop(hass)


@bp.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("scan_failed", [False, True])
async def test_unloading_runtime_cannot_publish_stale_ownership(
    hass, tmp_path, monkeypatch, caplog, scan_failed,
):
    import asyncio
    from unittest.mock import Mock

    from custom_components.daikin_cycle_ml import native_notice

    entry, _, _ = await prepare(hass, tmp_path)
    coordinator = entry.runtime_data
    runtime = coordinator.control.native
    await hass.async_block_till_done(wait_background_tasks=True)
    prior = dict(runtime.status)
    scan_entered, release_scan = asyncio.Event(), asyncio.Event()
    unload_entered, release_unload = asyncio.Event(), asyncio.Event()

    async def delayed_scan():
        scan_entered.set()
        await release_scan.wait()
        if scan_failed:
            raise OSError("old scan database closed")
        return {"mode": "off", "phase": "recovery_required"}

    flush = coordinator._async_flush_accumulators

    async def delayed_unload_flush():
        unload_entered.set()
        await release_unload.wait()
        await flush()

    notice = Mock(wraps=native_notice.report)
    monkeypatch.setattr(native_notice, "report", notice)
    monkeypatch.setattr(runtime, "scan", delayed_scan)
    monkeypatch.setattr(coordinator, "_async_flush_accumulators", delayed_unload_flush)
    unloading = None
    try:
        runtime.schedule()
        await asyncio.wait_for(scan_entered.wait(), 2)
        unloading = asyncio.create_task(hass.config_entries.async_unload(entry.entry_id))
        await asyncio.wait_for(unload_entered.wait(), 2)
        assert not runtime.current()
        release_scan.set()
        assert runtime.task is not None
        await asyncio.wait_for(asyncio.shield(runtime.task), 2)
        notice.assert_not_called()
        assert runtime.status == prior
        assert "Native control paused for recovery" not in caplog.text
    finally:
        release_scan.set()
        release_unload.set()
        if unloading is not None:
            await unloading
        else:
            await hass.config_entries.async_unload(entry.entry_id)


@bp.HASS
@pytest.mark.usefixtures("real_reload")
async def test_current_runtime_still_reports_recovery_and_warns_once(
    hass, tmp_path, monkeypatch, caplog,
):
    from unittest.mock import AsyncMock

    entry, _, _ = await prepare(hass, tmp_path)
    runtime = entry.runtime_data.control.native
    try:
        await hass.async_block_till_done(wait_background_tasks=True)
        runtime.live.answers["room"] = ("old", 123)
        runtime.live.offers["water"] = object()
        runtime.live.declined["solar"] = ("declined", 456)
        runtime.function_reviews["curve"] = {"ticket": "old"}
        scan = AsyncMock(side_effect=OSError("test database unavailable"))
        monkeypatch.setattr(runtime, "scan", scan)
        caplog.clear()
        for _ in range(2):
            runtime.schedule()
            await hass.async_block_till_done(wait_background_tasks=True)
            assert runtime.status["phase"] == "recovery_required"
            assert runtime.ownership == "recovery"
        assert not runtime.live.answers and not runtime.live.offers and not runtime.function_reviews
        assert runtime.live.declined["solar"] == ("declined", 456)
        assert scan.await_count == 2
        assert caplog.text.count("Native control paused for recovery (OSError)") == 1
        import sqlite3
        error = sqlite3.OperationalError("private diagnostic detail")
        error.sqlite_errorcode = sqlite3.SQLITE_BUSY
        scan.side_effect = error
        runtime.status = {"mode": "off", "phase": "shadow"}
        runtime.schedule()
        await hass.async_block_till_done(wait_background_tasks=True)
        assert runtime.status["phase"] == "recovery_required"
        assert "OperationalError code=5" in caplog.text
        assert "private diagnostic detail" not in caplog.text
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
