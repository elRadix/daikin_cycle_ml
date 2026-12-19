"""Attested transport replay, exact configuration transactions and interrupted cleanup."""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import closing
from dataclasses import replace
from types import SimpleNamespace as NS

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml.native_field import Authority, Report
from custom_components.daikin_cycle_ml.native_fleet import PREFIX
from custom_components.daikin_cycle_ml.native_journal import Record, digest, encode
from custom_components.daikin_cycle_ml.native_live import Live
from custom_components.daikin_cycle_ml.native_managed import Managed, REMOVE, Snapshot
from custom_components.daikin_cycle_ml.native_profiles import ROOM, CURVE, HOT, SUN, PRICE, MILD, GUARD
from custom_components.daikin_cycle_ml.native_provider import Blocked
from custom_components.daikin_cycle_ml.native_routes import observe
from custom_components.daikin_cycle_ml.native_runtime import NativeRuntime
from tests.test_1086_live_routes import site


class Owner:
    """Isolated managed configuration authority, distinct from HA's state cache."""
    def __init__(self, s):
        self.s = s
        s.hass.data[s.item.instance.split(".")[0]].get_entity = lambda name: (
            NS(raw_config=s.original) if s.hass.states.get(name) else None)
        self.editor = Managed(self, "one", s.item.instance, "scope", encode(s.original), s.item.digest)
        self.doc = Snapshot("one", s.item.instance, "scope", "0", "enabled", encode(s.original),
                            self.editor.source, REMOVE | {"disable", "enable"}, (), True, True)
        self.operations = []
        self.failure = ""

    def inspect(self, instance):
        assert self.doc.instance == instance
        return self.doc

    async def compare_and_apply(self, expected, operation, original, transaction):
        assert expected == self.doc and original == encode(self.s.original)
        assert transaction not in self.operations
        self.operations.append(transaction)
        if self.failure == "deny":
            self.doc = replace(self.doc, refused=True)
            return
        if self.failure == "unknown":
            raise TimeoutError
        state = {"disable":"disabled","enable":"enabled","remove_disabled":"absent",
                 "recreate_disabled":"disabled"}[operation]
        self.doc = replace(self.doc, state=state, config="" if state == "absent" else original,
                           revision=str(int(self.doc.revision)+1))
        if state == "absent":
            self.s.hass.states.async_remove(self.doc.instance)
        else:
            self.s.legacy("off")
        if self.failure == "lost_ack":
            raise TimeoutError


def connect(s, generation="load"):
    r = s.runtime
    r.live, r.current, r.generation, r.schedule = s.owner, lambda: True, generation, lambda: None
    r.tracker.state["advise"] = {s.item.instance: dict(blueprint=s.name, verified_write=True, grandfathered=True)}
    s.owner.review(r, s.cycle, s.stored, s.profiles, s.local, {})
    route = s.owner.routes[s.name]
    return Authority("one", generation, route.binding, s.item.instance, "act", time.time()+900,
                     True, True, True, True, split_hybrid=True, retirement=True)


def packet(s, seq, auth, **changes):
    route = s.owner.routes[s.name]
    values, stamp = observe(s.hass, route, time.time())
    return replace(Report(auth, seq, stamp, route.sensors, values, True, True, 100), **changes)


def submit(s, report, owner=None):
    NativeRuntime.field_report(s.runtime, s.name, report, owner)


def tick(s, freezer, seconds=1):
    freezer.tick(seconds)
    s.coordinator.data.last_sample_ts = time.time()
    s.publish(s.live.conditions.readings)


async def start(s, freezer, owner=None, rollback=False, generation="load"):
    auth = connect(s, generation)
    submit(s, packet(s, 1, auth, rollback=rollback), owner)
    assert await s.scan() == "fresh_reports_required"
    tick(s, freezer)
    submit(s, packet(s, 2, auth, rollback=rollback), owner)
    return auth


async def disable(s, owner=None):
    calls = async_mock_service(s.hass, "automation", "turn_off")
    assert await s.scan() == "disabling"
    assert len(calls) == 1
    s.legacy("off")
    if owner:
        owner.doc = replace(owner.doc, state="disabled", revision="1")
    assert await s.scan() == "native"


async def test_independent_reports_and_readiness(hass, tmp_path, freezer):
    s = await site(hass, tmp_path, freezer)
    auth = connect(s)
    for reason, report in [
        ("field_binding_changed", packet(s, 1, replace(auth, generation="old"))),
        ("field_authority_missing", packet(s, 2, replace(auth, continuity=False))),
        ("packet_mismatch", packet(s, 3, auth, readings=("off",))),
        ("replayed_report", packet(s, 3, auth)),
    ]:
        with pytest.raises(Blocked, match=reason):
            submit(s, report)
    assert await s.scan() == "qualification_required"
    submit(s, packet(s, 4, auth))
    submit(s, packet(s, 5, auth))
    assert await s.scan() == "fresh_reports_required"
    tick(s, freezer)
    submit(s, packet(s, 6, auth))
    prior = s.runtime.tracker.state.pop("advise")
    assert await s.scan() == "readiness_required"
    s.runtime.tracker.state["advise"] = prior
    tick(s, freezer)
    assert await s.scan() == "field_observation_changed"
    submit(s, packet(s, 7, auth))
    await disable(s)
    calls = async_mock_service(hass, "climate", "set_hvac_mode")
    assert await s.scan() == "sending"
    assert s.owner.cleanup[ROOM] == "managed_editor_unavailable"
    assert len(calls) == 1
    freezer.tick(120)
    assert await s.scan() == "fresh_reports_required"
    assert len(calls) == 1


@pytest.mark.parametrize("failure", ["", "lost_ack", "unknown", "deny"])
async def test_conditional_retirement_and_resume(hass, tmp_path, freezer, failure):
    s = await site(hass, tmp_path, freezer)
    owner = Owner(s)
    await start(s, freezer, owner)
    await disable(s, owner)
    owner.failure = failure
    result = await s.scan()
    expected = {"": "deleting", "lost_ack":"recovery_required", "unknown":"recovery_required",
                "deny":"edit_unconfirmed"}
    assert result == expected[failure]
    assert len(owner.operations) == 1
    s.owner = Live()
    owner.failure = ""
    await start(s, freezer, owner, True, "restart")
    if failure == "unknown":
        assert await s.scan() == "handoff_unconfirmed"
        assert await s.scan() == "handoff_unconfirmed"
        assert len(owner.operations) == 1
        return
    if failure == "deny":
        assert await s.scan() == "cleanup_pending"
        assert s.owner.cleanup[ROOM] == "removal_denied"
        assert len(owner.operations) == 1
    else:
        assert await s.scan() == "removed"
        assert await s.scan() == "recreating"
        assert await s.scan() == "handback_pending"
        assert len(owner.operations) == 2
    calls = async_mock_service(hass,"automation","turn_on")
    assert await s.scan() == "enabling"
    assert len(calls) == 1
    s.legacy("on")
    owner.doc = replace(owner.doc, state="enabled")
    assert await s.scan() == "restored"
    assert await s.scan() == "restored"
    assert len(calls) == 1

    def audit():
        with closing(sqlite3.connect(s.journal.path)) as db:
            rows = db.execute("SELECT value_json FROM model_state WHERE key LIKE ? ORDER BY rowid",
                              (PREFIX+ROOM+".audit.%",)).fetchall()
        return [json.loads(json.loads(v)[1])[1] for v, in rows]
    history = await hass.async_add_executor_job(audit)
    assert history.count("deleting") == 1 and history[-1] == "restored"


async def test_preflight_retains_disabled_source(hass, tmp_path, freezer):
    s = await site(hass, tmp_path, freezer)
    owner = Owner(s)
    await start(s, freezer, owner)
    await disable(s, owner)
    owner.doc = replace(owner.doc, references=("script.dependent",))
    assert owner.editor.pending() == "references_unresolved"
    owner.doc = replace(owner.doc, references=(), permissions=frozenset({"remove_disabled"}))
    assert owner.editor.pending() == "recreation_unproven"
    owner.doc = replace(owner.doc, config="changed")
    assert await s.scan() == "managed_source_changed"
    assert not owner.operations


async def test_managed_script_and_trim(hass, tmp_path, freezer):
    s = await site(hass, tmp_path, freezer, CURVE)
    owner = Owner(s)
    await start(s, freezer, owner)
    assert await s.scan() == "disabling"
    assert await s.scan() == "native"
    assert await s.scan() == "deleting"
    assert await s.scan() == "removed"
    assert len(owner.operations) == 2

    from tests.test_1086_nc1_trim_shadow import TRIM_PATH, blueprint
    artifact = (blueprint.BP_ROOT/"automation"/TRIM_PATH).read_text()
    s.original = {"id":"trim", "use_blueprint":{"path":TRIM_PATH, "input":{"run_mode":"act"}}}
    row = Record("one",encode(dict(entity="automation.trim",config=s.original,artifact=artifact,enabled=True)),
                 phase="deleting")
    editor = Managed.trim(owner,row)
    owner.doc = replace(owner.doc, instance=editor.instance, state="disabled", source=editor.source,
                        scope=editor.scope, config=editor.config)
    assert editor.removable(row)
    await editor.remove_disabled(row)
    assert editor.absent(row)
    await editor.recreate_disabled(replace(row, phase="recreating"))
    assert editor.snapshot().state == "disabled"


async def test_unbound_input_rejected(hass, tmp_path, freezer):
    s = await site(hass, tmp_path, freezer)
    auth = connect(s)
    report = packet(s, 1, auth)
    s.owner.routes.clear()
    with pytest.raises(Blocked, match="field_binding_changed"):
        submit(s, report)


async def managed_reload(hass, runtime, tmp_path, trim, room, freezer):
    """Simulate an exclusive configuration owner only in the temporary HA directory."""
    import yaml
    from homeassistant.helpers import entity_registry as er
    from custom_components.daikin_cycle_ml.native_profiles import CATALOG

    entity = "automation.testroom"
    entry = runtime.entry.entry_id
    original = er.async_get(hass).async_get(entity).id
    scope = (await runtime.preferences({}))["profiles"][ROOM]["scope"]
    file = tmp_path/"configuration.yaml"

    class Config:
        revision = 0

        def inspect(self, instance):
            assert instance == entity
            state = hass.states.get(instance)
            status = "absent" if self.revision == 1 else "enabled" if state.state == "on" else "disabled"
            return Snapshot(entry, instance, scope, str(self.revision), status,
                            "" if status == "absent" else encode(room), managed.source, REMOVE, (), True, True)

        async def compare_and_apply(self, expected, operation, archived, transaction):
            assert self.inspect(entity) == expected
            assert json.loads(archived) == room
            removing = operation == "remove_disabled"
            assert removing or operation == "recreate_disabled"

            def update():
                assert yaml.safe_load(file.read_text()) == {"automation":[trim, room] if removing else [trim]}
                config = {"automation":[trim] if removing else [trim, json.loads(archived)]}
                file.write_text(yaml.safe_dump(config))
                assert yaml.safe_load(file.read_text()) == config
            await hass.async_add_executor_job(update)
            self.revision += 1
            await hass.services.async_call("automation","reload",{},blocking=True)
            assert hass.states.is_state("automation.nc1","on")
            if removing:
                assert hass.data["automation"].get_entity(entity) is None
            else:
                assert hass.states.is_state(entity,"off")
                assert er.async_get(hass).async_get(entity).id == original

    owner = Config()
    managed = Managed(owner, entry, entity, scope, encode(room), CATALOG[ROOM])
    runtime.tracker.state["advise"] = {entity: dict(blueprint=ROOM, verified_write=True, grandfathered=True)}
    route = runtime.live.routes[ROOM]
    authority = Authority(entry, runtime.generation, route.binding, entity, "act", time.time()+300,
                          True, True, True, True, retirement=True)

    latest = None

    def send(seq, rollback=False):
        nonlocal latest
        freezer.tick(1)
        hass.states.async_set("sensor.zone","heat", force_update=True)
        values, observed = observe(hass, route, time.time())
        latest = Report(authority, seq, observed, route.sensors, values, True, True, 100, rollback=rollback)

    async def verify(phase):
        status = await runtime.scan()
        assert status["functions"][ROOM] == phase, status

    async with runtime.lock:
        log = async_mock_service(hass, "climate", "set_hvac_mode")
        runtime.live.field.attach(runtime, ROOM, lambda: latest, owner)
        await verify("transport_unavailable")
        send(1)
        await verify("fresh_reports_required")
        send(2)
        await verify("disabling")
        await verify("native")
        await verify("deleting")
        await verify("removed")
        send(3, True)
        await verify("recreating")
        await verify("handback_pending")
        send(4)
        await verify("handback_pending")
        send(5, True)
        await verify("enabling")
        await verify("restored")
        assert owner.revision == 2 and not log
        assert hass.states.is_state(entity,"on")
        latest = None
        await verify("transport_unavailable")
        assert (await runtime.scan())["migration_phases"][ROOM] == "restored"


def ready(s, name):
    s.coordinator.backtest = {"history_days": 60}
    s.coordinator._heat_loss = {"published":True}
    s.coordinator.solar_plan = {"learning":{"skill":.8}}
    s.coordinator.energy_setup = {"lines":{"solar":{"forecast_entries":["pv"]},"import_price":{"status":"found"}}}
    s.coordinator.day_plan.update(house={"ok":True,"cop":"measured"}, price_kind="dynamic")
    s.coordinator.dhw_schedule["cop_model"] = {"ok":True}
    if name in (HOT, SUN, PRICE):
        s.runtime.tracker.state["advise"][s.item.instance] = {
            "blueprint":name, "done":time.time()-1, "dynamic_tariff_verified":True}


@pytest.mark.parametrize("name", [ROOM, HOT, SUN, PRICE, MILD, CURVE, GUARD])
async def test_field_to_first_verified_adjustment(hass, tmp_path, freezer, name):
    """Issue a role-specific qualification without supplying a finished proof."""
    s = await site(hass, tmp_path, freezer, name)
    auth = replace(connect(s), ram_only=name == HOT, retirement=False)
    owner = Owner(s) if name == CURVE else None
    ready(s, name)

    def send(n):
        submit(s, packet(s, n, auth, disinfection_clear=True, curve_request="request",
                         last_sync=time.time()-864000), owner)

    send(1)
    assert await s.scan() == "fresh_reports_required"
    tick(s, freezer)
    send(2)
    if name == CURVE:
        assert await s.scan() == "disabling"
        assert await s.scan() == "native"
    else:
        await disable(s)
    service = {ROOM:("climate","set_hvac_mode"),MILD:("select","select_option"),
               GUARD:("automation","turn_off")}.get(name, ("number","set_value"))
    calls = async_mock_service(hass,*service)
    assert await s.scan() == "sending"
    assert len(calls) == 1
    assert await s.scan() == "waiting_readback"
    freezer.tick(1)
    s.coordinator.data.last_sample_ts = time.time()
    values = list(s.live.conditions.readings)
    values[0] = {GUARD:"off",ROOM:"off",MILD:"Always on",HOT:56,CURVE:-10,SUN:2,PRICE:2}[name]
    s.publish(values)
    assert await s.scan() == "field_observation_changed"
    send(3)
    assert await s.scan() == "confirmed"
    assert len(calls) == 1


@pytest.mark.parametrize("operation,prior,after", [
    ("disable", "enabled", "disabled"),
    ("remove_disabled", "disabled", "absent"),
    ("recreate_disabled", "absent", "disabled"),
    ("enable", "disabled", "enabled"),
])
async def test_two_editors_one_revision(hass, tmp_path, freezer, operation, prior, after):
    """Both readers see the same version before the owner admits the first edit."""
    import asyncio

    barrier = asyncio.Barrier(2)
    attempts = []

    class ContendedOwner(Owner):
        async def compare_and_apply(self, expected, action, original, transaction):
            attempts.append((expected, transaction))
            await asyncio.wait_for(barrier.wait(), timeout=5)
            if self.doc != expected:
                raise Blocked("stale_revision")
            await super().compare_and_apply(expected, action, original, transaction)

    s = await site(hass, tmp_path, freezer)
    owner = ContendedOwner(s)
    owner.doc = replace(owner.doc, state=prior, config="" if prior == "absent" else owner.doc.config)
    if prior == "absent":
        hass.states.async_remove(s.item.instance)
    results = await asyncio.gather(owner.editor.apply(operation), replace(owner.editor).apply(operation),
                                   return_exceptions=True)
    assert results.count(None) == 1
    refused, = (r for r in results if r is not None)
    assert isinstance(refused, Blocked) and str(refused) == "stale_revision"
    assert len(attempts) == 2 and attempts[0] == attempts[1]
    assert owner.operations == [attempts[0][1]]
    assert owner.doc.revision == "1" and owner.editor.snapshot().state == after
    assert owner.doc.config == ("" if after == "absent" else encode(s.original))
    assert not s.calls
