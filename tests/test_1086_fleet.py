"""Exercise native operations with real SQLite, Home Assistant services and simulated readback."""
from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml.native_actions import Conditions, Change, LEGACY_ORDER, ORDER, plan, supported
from custom_components.daikin_cycle_ml.native_archive import offline_config
from custom_components.daikin_cycle_ml.native_fleet import Evidence, Services, sweep
from custom_components.daikin_cycle_ml.native_journal import Journal, encode
from custom_components.daikin_cycle_ml.native_provider import Blocked
from custom_components.daikin_cycle_ml.native_profiles import (
    ROOM, MILD, GUARD, PRICE, HOT, CURVE, SUN, Source, transact,
)
from custom_components.daikin_cycle_ml.engine.native_feature_inventory import inventory
from tests.test_1086_nc3_comparisons import slot
from tests.test_1086_nc4_plan import FRAME
from tests.test_1086_nc1_trim_shadow import prepare, blueprint, real_reload  # noqa: F401
from tests.test_beta2_dhw_move import RAW, ENT, SID, _boost

NOW = 100
CASES = {
    ROOM: ({"house_settings": False}, "onecta", "climate", ("climate.hp",), ("heat",), ("off",)),
    MILD: ({"house_settings": False}, "p1p2", "quiet_mode", ("select.quiet",), ("Always off",), ("Always on",)),
    GUARD: ({"automations": ["automation.one", "automation.two"]}, "ha", "pause",
            ("automation.one", "automation.two"), ("on", "off"), ("off", "off")),
    HOT: ({"strategy": "extra"}, "espaltherma_v2", "target", ("number.water",), (51,), (56,)),
    CURVE: ({"reset_offset": False}, "p1p2", "curve", tuple("number.point"+str(i) for i in range(4)),
            (-8, 14, 33, 24), (-10, 15, 35, 25)),
    SUN: ({}, "onecta", "offset", ("number.hp",), (0,), (2,)),
    PRICE: ({}, "onecta", "offset", ("number.hp",), (0,), (2,)),
}


def scenario(name, mode, move, settings=None, entry="one"):
    inputs, backend, role, targets, readings, wanted = CASES[name]
    values = dict(inputs, run_mode=mode) | (settings or {})
    extra = {}
    if name in (PRICE, SUN):
        extra["slot"] = slot("solar" if name == SUN else "preheat")
    if name == HOT:
        extra.update(reserve_clear=True, disinfection_clear=True)
        if move:
            values.update(strategy="move")
            backend, role, targets, readings = "onecta", "schedule", (ENT,), (RAW[ENT]["schedules"],)
            extra["move"] = dict(raw=RAW, mode="heating", sched_id=SID, day_start=0, boost=_boost(0, 13),
                                 held=None, read_ts=99)
        else:
            extra["slot"] = replace(slot("boost"), backend=backend, role=role, minimum=30, maximum=60,
                                    current=51, tank_c=40, ram_only=True)
    f = replace(FRAME, entry=entry, observed=NOW, learning=name == GUARD, room_c=22 if name in (ROOM, MILD) else 20)
    conditions = Conditions(f, backend, role, targets, readings, curve_request="request", split_hybrid=True, days_since_sync=10, **extra)
    return values, conditions


def setup(hass, path, name, *, mode="act", move=False, settings=None, entry="one"):
    values, conditions = scenario(name, mode, move, settings, entry)
    domain = "script" if name == CURVE else "automation"
    file = "daikin_cycle_ml/" + name + ".yaml"
    raw = (Path("blueprints") / domain / file).read_bytes()
    item = inventory(entry, domain+(".original" if entry == "one" else ".second"), file, raw, True, values)
    assert item
    item = item.associate(entry, "main", frozenset(item.references))
    original = {"alias": "Example", "use_blueprint": {"path": file, "input": values}}
    if domain == "automation":
        original["id"] = "original" if entry == "one" else "second"
    journal = Journal(hass, path, entry)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE model_state(key TEXT PRIMARY KEY,value_json TEXT,updated_ts REAL)")
    source = Source(entry, "sensor.cycle", "scope", item, original=encode(original), artifact=raw)
    transact(journal, {name: source}, {})
    live = Evidence(entry, "scope", "hp", item.instance, mode, "enabled", conditions,
                    references=item.references, qualified=True, rollout=True, continuity=True, exclusive=True, drained=True,
                    independent=True, permitted=True, reserve=100, generation=1)
    return journal, item, original, live


class Installation:
    def __init__(self, hass, journal, item, original, live):
        self.hass, self.journal, self.item, self.original, self.live = hass, journal, item, original, live
        self.now = NOW
        self.adapter = Services(hass, self.read, self.edit, self.offer)
        self.history = []
        self.calls = []
        self.profiles = {name: {"source": "native", "reason": ""} for name in ORDER}
        self.profiles[item.feature] = {"source": "imported", "reason": "", "scope": "scope"}

    def read(self):
        return self.live

    def offer(self, ticket, change, returning):
        self.offered = ticket, change.service(returning)

    async def edit(self, operation, original):
        if operation == "recreate_disabled":
            def expand():
                with closing(sqlite3.connect(self.journal.path)) as db:
                    return offline_config(db, self.journal.entry, self.live.scope)
            self.recreated = await self.hass.async_add_executor_job(expand)
            assert self.recreated["alias"] == self.original["alias"]
            if self.item.feature != CURVE:
                assert self.recreated.pop("initial_state") is True
                self.recreated["initial_state"] = False
        self.edited = operation

    async def legacy(self, operation, original):
        if self.item.feature != CURVE and operation in ("disable", "enable"):
            log = async_mock_service(self.hass, "automation", "turn_off" if operation == "disable" else "turn_on")
            await self.adapter.legacy(operation, original)
            assert len(log) == 1
        else:
            await self.adapter.legacy(operation, original)
            assert self.edited == operation
        assert original["original"] == self.original
        self.history.append(operation)
        self.live = replace(self.live, legacy={"disable": "disabled", "enable": "enabled",
                                             "remove_disabled": "absent", "recreate_disabled": "disabled"}[operation])

    async def send(self, service, payload):
        assert self.live.legacy in ("disabled", "absent")
        domain, action = service.split(".")
        log = async_mock_service(self.hass, domain, action)
        await self.adapter.send(service, payload)
        assert len(log) == 1
        self.calls.append((service, payload))

    def observe(self, override=None):
        self.now += 1
        c = self.live.conditions
        service, payload = self.calls[-1]
        value = next((v for k, v in payload.items() if k != "entity_id"), service.split("_")[-1])
        values = list(c.readings)
        values[c.targets.index(payload["entity_id"])] = value if override is None else override
        self.live = replace(self.live, generation=self.live.generation+1, conditions=replace(
            c, frame=replace(c.frame, observed=self.now), readings=tuple(values)))

    async def run(self, **kw):
        self.live = replace(self.live, **kw)
        name = self.item.feature
        # Each pass uses a new journal handle. There is no in-memory ownership state.
        return (await sweep(replace(self.journal), self.profiles, {name: self}, self.now))[name]

    async def start(self):
        assert await self.run() == "disabling"
        assert await self.run() == "native"


async def make(hass, tmp_path, name=ROOM, **kw):
    def load():
        return setup(hass, tmp_path/"unit.db", name, **kw)
    return Installation(hass, *await hass.async_add_executor_job(load))


@pytest.mark.parametrize("name", LEGACY_ORDER)
async def test_cutover_and_return(hass, tmp_path, name):
    s = await make(hass, tmp_path, name)
    initial = s.live.conditions.readings
    await s.start()
    assert await s.run(cleanup=True) == "deleting"
    assert await s.run() == "removed"
    for _ in range(4 if name == CURVE else 1):
        assert await s.run() == "sending"
        assert await s.run() == "waiting_readback"
        s.observe()
        assert await s.run() == "confirmed"
    assert s.live.conditions.readings == CASES[name][-1]
    assert await s.run() == "holding"
    for _ in range(4 if name == CURVE else 1):
        assert await s.run(rollback=True) == "returning"
        s.observe()
        assert await s.run() == "confirmed"
    assert s.live.conditions.readings == initial
    assert await s.run() == "recreating"
    assert await s.run() == "handback_pending"
    assert await s.run() == "enabling"
    assert await s.run() == "restored"
    assert await s.run() == "restored"
    assert s.history == ["disable", "remove_disabled", "recreate_disabled", "enable"]


async def test_exact_ask_and_rollback(hass, tmp_path):
    s = await make(hass, tmp_path, mode="ask")
    for guard in ("qualified", "continuity", "independent", "exclusive", "rollout"):
        assert await s.run(**{guard:False}) == "unqualified"
        s.live = replace(s.live, **{guard:True})
    assert await s.run(drained=False) == "legacy_busy"
    assert not s.history
    assert await s.run(drained=True) == "disabling"
    assert await s.run(legacy="enabled") == "handoff_unconfirmed"
    assert await s.run(legacy="disabled") == "native"
    assert await s.run(reserve=1) == "write_reserve"
    response = await s.run(reserve=100)
    assert response.startswith("ask:")
    ticket = response[4:]
    assert s.offered == (ticket, ("climate.set_hvac_mode", {"entity_id": "climate.hp", "hvac_mode": "off"}))
    assert await s.run(approved=ticket, approved_at=1) == response
    assert await s.run(approved_at=NOW) == "sending"
    s.observe()
    assert await s.run() == "confirmed"
    assert await s.run(rollback=True, reserve=0) == "return_reserve"
    back = await s.run(reserve=1)
    assert back.startswith("ask:") and back != response
    assert await s.run(approved=back[4:]) == "returning"
    s.observe()
    assert await s.run() == "confirmed"
    assert await s.run() == "enabling"
    assert len(s.calls) == 2


async def test_moved_schedule_is_reversible(hass, tmp_path):
    s = await make(hass, tmp_path, HOT, move=True)
    await s.start()
    assert await s.run() == "sending"
    assert s.calls[-1][0] == "daikin_onecta.set_schedule_data"
    s.observe()
    assert await s.run() == "confirmed"
    assert await s.run(return_due=True) == "returning"
    s.observe()
    assert await s.run() == "confirmed"
    assert s.live.conditions.readings[0] == RAW[ENT]["schedules"]


async def test_durable_readback_fence(hass, tmp_path):
    s = await make(hass, tmp_path)
    await s.start()
    assert await s.run(permitted=False) == "protected"
    assert await s.run(permitted=True) == "sending"
    s.observe("cool")
    assert await s.run() == "recovery"
    s.observe()
    assert await s.run(rollback=True) == "recovery_required"
    assert len(s.calls) == 1
    assert await s.run(device="another") == "route_changed"
    assert await s.run(scope="missing") == "recovery_required"


async def test_advisory_migration(hass, tmp_path):
    s = await make(hass, tmp_path, mode="advise")
    await s.start()
    assert await s.run() == "advisory"
    assert await s.run(mode="act") == "authority_changed"
    assert not s.calls


async def test_alternate_routes_and_rejections(hass, tmp_path):
    s = await make(hass, tmp_path)
    c = s.live.conditions
    source = s.item
    def changes(**kw):
        return plan(source, replace(c, **kw), NOW)
    assert not changes(targets=())
    assert not changes(targets=("a","b"), readings=(1,2))
    assert not changes(frame=replace(c.frame, room_c=21))
    assert not changes(readings=("cool",))
    start = replace(c.frame, room_c=19, running=False)
    assert changes(frame=start, readings=("off",))[0].after == "heat"
    source = replace(source, inputs=tuple({**dict(source.inputs),"control_mode":"switch"}.items()))
    assert changes(targets=("switch.hp",), readings=("on",))[0].service(False)[0] == "switch.turn_off"
    assert not supported(source, replace(c, targets=()))
    assert not supported(source, replace(c, backend="espaltherma_v1"))
    for name in (MILD, CURVE, SUN, HOT):
        folder = tmp_path/name
        folder.mkdir()
        unit = await make(hass, folder, name)
        source, c = unit.item, unit.live.conditions
        if name == MILD:
            assert not changes(readings=("Manual",))
        if name == CURVE:
            assert not changes(curve_request="")
            assert not changes(readings=CASES[name][-1])
            assert changes(readings=(-15,-11,48,42))[0].entity == "number.point1"
        if name == SUN:
            assert not changes(slot=None)
            assert not changes(slot=replace(c.slot, peak_clear=False))
            assert not changes(targets=("sensor.x",))
            assert changes(targets=("climate.hp",), backend="p1p2",
                           slot=replace(c.slot, backend="p1p2",bridge_budget=100))[0].operation == "climate.set_temperature"
            assert not supported(replace(source, references=(("helper","sensor.x"),)), c)
        if name == HOT:
            assert not changes(reserve_clear=False)
            source = replace(source, inputs=tuple({**dict(source.inputs),"strategy":"move"}.items()))
            assert not changes()
            assert not changes(backend="onecta", targets=(ENT,), move=dict(raw=RAW, read_ts=1, mode=None,
                               sched_id=SID, day_start=0, boost=None, held=None))


async def test_room_stop_dwell_and_restart(hass, tmp_path):
    s = await make(hass, tmp_path)
    await s.start()
    c = s.live.conditions
    assert await s.run(conditions=replace(c, frame=replace(c.frame, room_c=21))) == "idle"
    assert await s.run(conditions=c) == "sending"
    s.observe()
    assert await s.run() == "confirmed"
    c = s.live.conditions
    cold = replace(c.frame, room_c=19, running=False)
    assert await s.run(conditions=replace(c, frame=cold)) == "holding"
    s.now += 2800
    assert await s.run(conditions=replace(c, frame=replace(cold, observed=s.now))) == "returning"
    assert s.calls[-1] == ("climate.set_hvac_mode", {"entity_id": "climate.hp", "hvac_mode": "heat"})


async def test_curve_reset_and_limits(hass, tmp_path):
    s = await make(hass, tmp_path, CURVE, settings={"reset_offset": True})
    c = s.live.conditions
    assert await s.run() == "unsupported_mapping"
    c = replace(c, targets=c.targets+("climate.deviation",), readings=c.readings+(2,))
    s.live = replace(s.live, conditions=c)
    await s.start()
    assert await s.run(conditions=replace(c, days_since_sync=6)) == "idle"
    assert await s.run(conditions=c, reserve=50) == "curve_budget"
    for _ in range(5):
        assert await s.run(reserve=100) == "sending"
        s.observe()
        assert await s.run() == "confirmed"
    assert s.calls[-1] == ("climate.set_temperature", {"entity_id": "climate.deviation", "temperature": 0})
    assert await s.run(rollback=True) == "returning"
    assert s.calls[-1][1]["temperature"] == 2


async def test_ownership_and_manual_takeover(hass, tmp_path):
    s = await make(hass, tmp_path)
    assert (await sweep(s.journal, s.profiles, {ROOM:s, SUN:s}, NOW))[ROOM] == "resource_in_use"
    assert (await sweep(s.journal, s.profiles, {ROOM:s}, NOW, lambda: False))[ROOM] == "installation_changed"
    assert await s.run(references=(("dcm_sensor", "sensor.other"),)) == "reference_changed"
    s.profiles[ROOM]["reason"] = "ambiguous"
    assert await s.run(references=s.item.references) == "profile_changed"
    assert not s.history
    s.profiles[ROOM]["reason"] = ""
    await s.start()
    assert await s.run() == "sending"
    s.observe()
    assert await s.run() == "confirmed"
    s.observe("cool")
    assert await s.run() == "manual_takeover"
    assert await s.run(rollback=True) == "recovery_required"
    assert len(s.calls) == 1


async def test_a_command_that_never_left_is_not_waited_for(hass, tmp_path):
    """#1581: a sensor changes between the note in the journal and the command."""
    s = await make(hass, tmp_path)
    await s.start()
    count = iter(range(99))
    stops = []

    def active():                       # the installation changes right after the note was written
        stops.append(next(count))
        return len(stops) != 3
    assert (await sweep(s.journal, s.profiles, {ROOM: s}, s.now, active))[ROOM] == "installation_changed"
    assert len(stops) == 3 and not s.calls
    s.now += 1
    c = s.live.conditions
    assert await s.run(conditions=replace(c, frame=replace(c.frame, observed=s.now))) == "sending" and len(s.calls) == 1


@pytest.mark.parametrize("why, outcome", (("cycle_changed", "sending"), ("protected", "waiting_readback")))
async def test_a_new_cycle_reading_does_not_leave_a_phantom_command(hass, tmp_path, monkeypatch, why, outcome):
    """#1581: the cycle sensor reports while the note is written, so the port refuses to be read."""
    s = await make(hass, tmp_path)
    await s.start()
    count, real = [], s.read

    def active():
        count.append(1)
        if len(count) == 3:
            def refuse():
                raise Blocked(why)
            monkeypatch.setattr(s, "read", refuse)
        return len(count) != 3
    assert (await sweep(s.journal, s.profiles, {ROOM: s}, s.now, active))[ROOM] == "installation_changed"
    monkeypatch.setattr(s, "read", real)
    assert not s.calls
    s.now += 1
    c = s.live.conditions
    generation = s.live.generation if outcome == "waiting_readback" else s.live.generation + 1
    frame = c.frame if outcome == "waiting_readback" else replace(c.frame, observed=s.now)
    assert await s.run(conditions=replace(c, frame=frame), generation=generation) == outcome


@pytest.mark.parametrize("tank, pending, reads, outcomes, sent", (
    (None, 1, "before", ["readback_timeout"], []),                              # Daikin never took the move
    (53.0, 1, 0.0, ["returning"], ["native.restore_curve"]),                    # the unit does not follow the target
    (53.0, -1, 0.0, ["waiting_readback"], []),                                  # the restore got lost: next pass sends it
))
async def test_a_command_the_unit_never_took(hass, tmp_path, tank, pending, reads, outcomes, sent):
    """#1581: the same three endings, without a real scan whose timing decides which line runs."""
    from dataclasses import asdict
    from custom_components.daikin_cycle_ml.native_actions import tank_change
    from custom_components.daikin_cycle_ml.native_fleet import State, execute
    from custom_components.daikin_cycle_ml.native_profiles import HOT

    s = await make(hass, tmp_path, HOT)
    c, calls = s.live.conditions, []
    change = Change(c.targets[0], "before", "after", "daikin_onecta.set_schedule_data", "schedules") if tank is None else (
        tank_change(c.targets[0], 58))
    state = State("b", phase="standalone", changes=[asdict(change)], count=int(pending < 0), pending=pending, sent=s.now,
                  generation=1, returning=pending < 0)
    now = s.now + 1000
    live = replace(s.live, slow=True, generation=2, conditions=replace(
        c, role="schedule" if tank is None else "target", readings=(reads,), tank_own_c=tank,
        tank_held_c=58 if tank is not None else None,
        frame=replace(c.frame, observed=now)))

    class Port:
        async def send(self, service, payload):
            calls.append(service)

    async def persist():
        return None
    assert [await execute(live, s.item, state, Port(), now, persist)] == outcomes and calls == sent
    assert state.pending == (-1 if sent else 0) and bool(state.changes) == (tank is not None)


async def test_late_independent_readback(hass, tmp_path):
    s = await make(hass, tmp_path)
    await s.start()
    assert await s.run() == "sending"
    s.now += 121
    c = s.live.conditions
    assert await s.run(conditions=replace(c, frame=replace(c.frame, observed=s.now))) == "readback_timeout"
    s.observe()
    assert await s.run() == "recovery_required"
    assert await s.run() == "recovery_required"
    assert len(s.calls) == 1


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_native_scan_is_entry_scoped(hass, tmp_path):
    entry, _, _ = await prepare(hass, tmp_path)
    try:
        runtime = entry.runtime_data.control.native
        assert set((await runtime.scan())["functions"]) == set(ORDER)
        s = await make(hass, tmp_path)
        runtime.function_ports[ROOM] = s
        assert (await runtime.scan())["functions"][ROOM] == "unqualified"
        assert not s.history
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


async def test_partial_learning_pause_unwinds_on_settle(hass, tmp_path):
    s = await make(hass, tmp_path, GUARD)
    s.live = replace(s.live, conditions=replace(s.live.conditions, readings=("on", "on")))
    await s.start()
    assert await s.run() == "sending"
    s.observe()
    assert await s.run() == "confirmed"
    c = s.live.conditions
    assert await s.run(conditions=replace(c, settled=True, frame=replace(c.frame, learning=False))) == "returning"
    assert s.calls[-1] == ("automation.turn_on", {"entity_id": "automation.one"})


@pytest.mark.parametrize(("pending", "held", "expected"), [
    (0, 58., "returning"),
    (0, 56., "manual_takeover"),
    (0, None, "manual_takeover"),
    (0, -1., "manual_takeover"),
    (1, 58., "returning"),
    (1, 56., "manual_takeover"),
    (1, None, "readback_timeout"),
    (1, -1., "readback_timeout"),
    (-1, 56., "manual_takeover"),
])
async def test_ask_ram_return_never_substitutes_another_held_intent(hass, tmp_path, pending, held, expected):
    from dataclasses import asdict

    from custom_components.daikin_cycle_ml.native_actions import tank_change
    from custom_components.daikin_cycle_ml.native_fleet import State, execute
    from custom_components.daikin_cycle_ml.native_profiles import HOT

    s = await make(hass, tmp_path, HOT, mode="ask")
    now = s.now + 1000
    c = s.live.conditions
    change = tank_change(c.targets[0], 58)
    state = State("b", phase="standalone", changes=[asdict(change)], count=int(pending <= 0),
                  pending=pending, sent=s.now, generation=1, returning=pending < 0,
                  last="tank:oneoff:authorized", until=s.now+900, held_since=s.now)
    live = replace(s.live, legacy="standalone", slow=True, generation=2, return_due=True,
                   conditions=replace(c, role="target", readings=(0.,), tank_own_c=53., tank_held_c=held,
                                      frame=replace(c.frame, observed=now)))
    calls = []

    class Port:
        async def send(self, service, payload):
            calls.append(service)

    async def persist():
        return None

    assert await execute(live, s.item, state, Port(), now, persist) == expected
    assert calls == (["native.restore_curve"] if expected == "returning" else [])
    if expected != "returning":
        assert state.phase == "recovery"
