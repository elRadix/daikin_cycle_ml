"""Prospective manual queue transaction proof without enabling the runtime route."""
import json
import sqlite3

import pytest

from custom_components.daikin_cycle_ml import native_dhw_queue as queue
from custom_components.daikin_cycle_ml.native_journal import digest, encode
from custom_components.daikin_cycle_ml.native_provider import Blocked


def fixture(role):
    entity, action = {
        "target": ("number.water", dict(before=45, after=52, attribute="value", operation="number.set_value")),
        "switch": ("switch.water", dict(before="off", after="on", operation="switch")),
        "performance": ("water_heater.water", dict(before="heat_pump", after="performance",
                                                    operation="water_heater.set_operation_mode", attribute="operation_mode")),
    }[role]
    row = dict(source="native", state="scheduled", request_id="a"*32, route_binding="route", scope="scope",
               profile_revision=3, mode="ask", method=role, entity=entity, start_ts=1000, end_ts=1600,
               ready_by_ts=1700, target_c=52, checked_ts=1000)
    pending = dict(last=queue.request_key(row), binding="journal", phase="standalone", pending=1, count=0,
                   sent=1010, until=1600, changes=[dict(action, entity=entity)], returning=False, held_since=0)
    return row, pending, dict(binding="route", scope="scope", profile_revision=3, mode="ask", role=role,
                              entity=entity, limit=52, now=1010)


def store(db, row):
    db.execute("INSERT OR REPLACE INTO model_state VALUES(?,?,?)", (queue.KEY, encode(row), 1000))
    db.commit()


def load(db):
    return json.loads(db.execute("SELECT value_json FROM model_state WHERE key=?", (queue.KEY,)).fetchone()[0])


@pytest.mark.parametrize("role", ["target", "switch", "performance"])
def test_native_queue_atomic_claim_and_recovery(role, tmp_path):
    db = sqlite3.connect(tmp_path / "requests.db")
    db.execute("CREATE TABLE model_state(key TEXT PRIMARY KEY, value_json TEXT, updated_ts REAL)")
    row, pending, args = fixture(role)
    store(db, row)
    assert queue.reconcile(row, None) == "unclaimed"
    with pytest.raises(Blocked, match="native_request_not_atomic"):
        queue.claim(db, pending=pending, **args)
    for changes in (dict(binding="other"), dict(scope="other"), dict(profile_revision=4), dict(mode="act")):
        with pytest.raises(Blocked, match="native_request_changed"), db:
            db.execute("BEGIN IMMEDIATE")
            queue.claim(db, pending=pending, **(args | changes))
        assert load(db) == row
    store(db, dict(row, state="cancelled"))
    with pytest.raises(Blocked, match="native_request_changed"), db:
        db.execute("BEGIN IMMEDIATE")
        queue.claim(db, pending=pending, **args)
    store(db, row)
    if role != "target":
        for limit in (None, 51, 53):
            with pytest.raises(Blocked, match="native_request_changed"), db:
                db.execute("BEGIN IMMEDIATE")
                queue.claim(db, pending=pending, **(args | {"limit": limit}))
    db.execute("BEGIN IMMEDIATE")
    queue.claim(db, pending=pending, **args)
    db.rollback()  # simulated journal transaction rollback cannot consume the request
    assert load(db) == row
    with db:
        db.execute("BEGIN IMMEDIATE")
        queue.claim(db, pending=pending, **args)
        raw = encode(pending)
        db.execute("INSERT INTO model_state VALUES(?,?,?)", ("journal", encode([digest(raw), raw]), 1010))
    db.close()
    db = sqlite3.connect(tmp_path / "requests.db")
    claimed = load(db)
    assert claimed["state"] == "dispatched"
    with pytest.raises(Blocked, match="native_request_changed"), db:
        db.execute("BEGIN IMMEDIATE")
        queue.claim(db, pending=pending, **args)
    assert queue.reconcile(claimed, None) == "recovery"
    for change, expected in (({}, "waiting_readback"), ({"pending": 0, "count": 1, "held_since": 1011}, "application_confirmed"),
                             ({"pending": -1, "count": 1, "returning": True}, "return_pending"),
                             ({"pending": 0, "count": 0, "changes": []}, "return_confirmed"),
                             ({"phase": "recovery"}, "recovery"), ({"last": "other"}, "recovery")):
        raw = encode(pending | change)
        assert queue.reconcile(claimed, encode([digest(raw), raw])) == expected
    assert queue.reconcile(claimed, "invalid JSON") == "recovery"
    db.close()


@pytest.mark.parametrize("backend,role", [("p1p2","switch"), ("onecta","performance"), ("espaltherma_v2","target")])
@pytest.mark.parametrize("mode", ["ask", "act"])
@pytest.mark.parametrize("finish", ["cancel", "expire"])
async def test_native_admin_one_off_claim_readback_return(hass, tmp_path, hass_admin_user, backend, role, mode, finish):
    import time
    from dataclasses import replace
    from types import SimpleNamespace

    from custom_components.daikin_cycle_ml import native_routes
    from custom_components.daikin_cycle_ml.services import async_register_services
    from homeassistant.core import State
    from tests.test_894_dhw_one_off import _Rig
    from tests.test_1355_routes import HOT, route_conditions, standalone_site

    site = await standalone_site(hass, tmp_path, HOT, role, mode)
    site.item = replace(site.item, zone="main")
    site.now = time.time()
    r = _Rig(hass, hass_admin_user)
    r.advance(site.now)
    r.start = site.now + 10
    r.due = r.start + 7200
    candidate = dict(source="native", automation=site.item.instance, entity="", method=role,
                     route_binding=site.live.device, scope=site.live.scope, profile_revision=2, mode=mode)
    base = route_conditions(site, HOT, backend, role)
    base = replace(base, frame=replace(base.frame, observed=site.now, running=False), slot=None, boost_limit_c=r.goal)
    candidate["entity"] = base.targets[0]
    if role in ("switch", "performance"):
        candidate["boost_limit_c"] = r.goal
    attrs = {"min":30,"max":60,"step":1} if role == "target" else {}
    target = State(base.targets[0], str(base.readings[0]), attrs)
    hass.states.async_set(target.entity_id, target.state, attrs)

    class SharedDB:
        async def async_get_model_state(self, key):
            def read():
                with sqlite3.connect(site.journal.path) as db:
                    data = db.execute("SELECT value_json FROM model_state WHERE key=?", (key,)).fetchone()
                    return json.loads(data[0]) if data else None
            return await hass.async_add_executor_job(read)

        async def async_set_model_state(self, key, value):
            def write():
                with sqlite3.connect(site.journal.path) as db:
                    db.execute("INSERT OR REPLACE INTO model_state VALUES(?,?,?)", (key, encode(value), time.time()))
            await hass.async_add_executor_job(write)

    r.coord.db = SharedDB()
    r.coord.control.native = SimpleNamespace(enrolled={HOT}, native_water_candidate=candidate, current=lambda: True)
    await async_register_services(hass)
    await r.usage.one_off.async_load()
    from custom_components.daikin_cycle_ml.emhass_loop import DHW
    r.coord.control.native.entry = SimpleNamespace(options={DHW:"rev"})
    assert (await r.call(mode="queue"))["reason"] == "native_queue_emhass"
    r.coord.control.native.entry.options = {}
    if role in ("switch", "performance"):
        candidate["boost_limit_c"] = r.goal + 1
        assert (await r.call(mode="queue"))["reason"] == "target_limit"
        candidate["boost_limit_c"] = r.goal
    a = await r.call(mode="queue")
    assert a["state"] == "scheduled" and a["can_cancel"] and a["request_id"]
    assert (await r.call(mode="queue"))["request_id"] == a["request_id"]
    assert not r.usage.one_off.signal(site.now) and not site.calls and not r.writes
    site.now = r.start
    r.advance(site.now)
    schedule = dict(source="schedule", current={"enabled": True}, ts=site.now,
                    legionella={"status":"off", "scheduled":{"enabled":0}}, reheats=[])
    r.coord.dhw_schedule = schedule
    r.usage.setpoint = lambda: (55, "espaltherma")
    r.usage.fresh_setpoint = lambda _now: (55, "espaltherma")
    r.usage.schedule_current = lambda: True
    r.coord.dhw_usage = dict(comfort_plan=dict(status="enough", tank_sample_ts=site.now, tank_c=r.tank), hp_max_tank_c=56)
    q = r.usage.one_off
    # A recalculation below the native bound is an invalid prospective target.
    old_goal = r.goal
    r.goal = 44
    await q.async_tick(site.now)
    assert not q.native_signal(site.now)["want"]
    r.goal = old_goal
    await q.async_tick(site.now)
    signal = q.native_signal(site.now)
    assert signal and signal["want"]
    c = native_routes.window(site.item, replace(base, frame=replace(base.frame, observed=site.now)), {}, target,
                             site.now, 100, r.coord, manual=signal, connection=(site.live.device, site.live.scope, 2))
    assert c.slot is not None, c.veto
    def proposed(changed=base, request=signal, conn=(site.live.device,site.live.scope,2), revision=None):
        return native_routes.window(site.item, replace(changed, frame=replace(changed.frame, observed=site.now)),
                                    {}, target, site.now, 100, r.coord, revision, manual=request, connection=conn)
    assert proposed(conn=("other",site.live.scope,2)).veto == "dhw_competing_plan"
    assert proposed(revision="emhass").veto == "dhw_competing_plan"
    assert proposed(request=dict(signal,want=False)).veto
    assert proposed(changed=replace(base,disinfection_clear=False)).veto == "dhw_reserve_required"
    r.coord.dhw_schedule["current"]["enabled"] = False
    assert proposed().veto == "dhw_schedule_unverified"
    r.coord.dhw_schedule["current"]["enabled"] = True
    assert proposed(request=dict(signal,tank_c=80)).veto
    r.usage.fresh_setpoint = lambda _now: (None, None)
    assert proposed().veto
    r.usage.fresh_setpoint = lambda _now: (55, "espaltherma")
    if role == "target":
        from custom_components.daikin_cycle_ml import native_actions
        assert proposed(request=dict(signal,target_c=53.3)).veto
        assert not native_actions.plan(site.item,replace(c,slot=None),site.now)
    else:
        assert proposed(changed=replace(base,boost_limit_c=r.goal+1)).veto
    assert proposed(changed=replace(base,role="schedule"),request=dict(signal,method="schedule")).veto
    if mode == "ask":
        r.coord.control.native.status = {"functions":{HOT:"ask_pending"}}
        assert q.public(site.now)["state"] == "ask_pending"
        r.coord.control.native.status = {}

    async def run(**kwargs):
        async def sweep():
            return {HOT: await site.run(**kwargs)}
        return (await q.native_sweep(site.journal, sweep))[HOT]

    outcome = await run(conditions=c)
    if mode == "ask":
        assert outcome.startswith("ask:") and not site.calls and q.row["state"] == "scheduled"
        outcome = await run(approved=outcome[4:], approved_at=site.now)
    assert outcome == "sending", outcome
    assert q.row["state"] == "dispatched" and len(site.calls) == 1 and not r.writes
    assert not await q.async_claim(a["request_id"], site.item.instance, target.entity_id, site.now)
    # Restart queue before readback; actual command is not re-sent.
    r.usage = r._new_tracker()
    q = r.usage.one_off
    await q.async_load()
    assert q.row["state"] == "dispatched"
    assert await run() == "waiting_readback" and len(site.calls) == 1
    site.observe()
    assert await run() == "confirmed"
    assert q.row["native_applied"] is True
    r.advance(site.now)
    r.coord.data.state = "running"
    r.coord.data.mode = "dhw"
    await q.async_tick(site.now)
    assert q.public(site.now)["state"] == "active"
    if finish == "cancel":
        cancelled = await r.call("cancel_dhw_boost", request_id=a["request_id"])
        assert cancelled["state"] == "return_pending"
    else:
        site.now = q.row["end_ts"]
        r.advance(site.now)
        await q.async_tick(site.now)
        assert q.public(site.now)["state"] == "return_pending"
    assert q.native_signal(site.now)["want"] is False
    current = replace(site.live.conditions, slot=None, tank_request="", veto="dhw_demand_unverified")
    # Restart while the boost is held; lose the original approval and plan.
    r.usage = r._new_tracker()
    q = r.usage.one_off
    await q.async_load()
    current = replace(current, frame=replace(current.frame, observed=site.now))
    outcome = await run(conditions=current, return_due=True, approved="", approved_at=0)
    assert outcome == "returning"
    site.observe()
    assert await run() == "confirmed"
    assert q.row["native_returned"] is True
    r.advance(site.now)
    await q.async_tick(site.now)
    assert q.row["state"] == ("cancelled" if finish == "cancel" else "expired")
    assert len(site.calls) == 2 and not r.writes
    assert site.live.conditions.readings == base.readings


def test_journal_uncertainty_never_claims_return(tmp_path):
    from types import SimpleNamespace

    from custom_components.daikin_cycle_ml.native_fleet import PREFIX
    from custom_components.daikin_cycle_ml.native_profiles import HOT

    path = tmp_path / "test.db"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE model_state(key TEXT PRIMARY KEY, value_json TEXT, updated_ts REAL)")
    assert queue.persisted(SimpleNamespace(path=path)) is None
    row, pending, args = fixture("switch")
    store(db, dict(row, source="legacy"))
    assert queue.persisted(SimpleNamespace(path=path)) is None
    store(db, row)
    with db:
        db.execute("BEGIN IMMEDIATE")
        queue.claim(db, pending=pending, **args)
    claimed = load(db)
    assert queue.persisted(SimpleNamespace(path=path))["native_recovery"] is True
    queue.note(db, pending, dict(pending, phase="recovery"), 1011)
    assert load(db)["native_recovery"] is True
    store(db, claimed)
    queue.note(db, pending, dict(pending,pending=0,count=0,changes=[]), 1011)
    assert load(db)["native_recovery"] and not load(db).get("native_returned")
    store(db, claimed)
    queue.note(db, pending, dict(pending,last="refused:1011"), 1011)
    assert load(db)["native_recovery_key"] == "refused:1011"
    raw = encode(dict(pending,pending=0,count=2))
    assert queue.reconcile(claimed,encode([digest(raw),raw])) == "recovery"
    for steps,status in ((dict(pending=0,count=1,held_since=1011),"native_applied"),
                         (dict(pending=0,count=0,changes=[]),"native_returned")):
        raw = encode(dict(pending,**steps))
        db.execute("INSERT OR REPLACE INTO model_state VALUES(?,?,?)", (PREFIX+HOT,encode([digest(raw),raw]), 1011))
        db.commit()
        assert queue.persisted(SimpleNamespace(path=path))[status] is True
    db.execute("UPDATE model_state SET value_json='corrupt' WHERE key=?", (queue.KEY,))
    queue.note(db,pending,pending,1011)  # unrelated queue reporting cannot prevent a return
    db.close()


async def test_native_queue_status_guards_after_claim(hass, monkeypatch, hass_admin_user):
    from types import SimpleNamespace

    from custom_components.daikin_cycle_ml.dhw_one_off import ACK_WAIT_S, _safe_record
    from tests.test_894_dhw_one_off import _Rig

    r = _Rig(hass,hass_admin_user)
    q = r.usage.one_off
    row,_,_ = fixture("switch")
    row.update(automation="native.smart_hot_water",created_ts=990,state="dispatched",claimed_ts=1010,
               native_request="request",native_journal_binding="opaque")
    assert _safe_record(dict(row,scope="")) == {}
    assert _safe_record(dict(row,end_ts=None)) == {}
    q._loaded = True
    q.row = row
    for changes, tank, now, expected in (
        (dict(native_recovery=True),None,1010,"recovery"),
        (dict(native_recovery=True,state="recovery"),None,1011,"recovery"),
        (dict(state="return_pending"),None,1010,"return_pending"),
        ({},52,1020,"return_pending"),
        ({},40,1600,"return_pending"),
        ({},40,1010+ACK_WAIT_S,"return_pending"),
        (dict(native_returned=True),52,1020,"satisfied"),
        (dict(native_returned=True),40,1020,"unavailable"),
        (dict(native_returned=True,finish_state="cancelled"),40,1020,"cancelled"),
    ):
        q.row = dict(row,**changes)
        await q._advance_native(now,tank,q.row)
        assert q.row["state"] == expected
    assert q.native_signal(1020) is None
    q.row = dict(row,state="active",native_applied=True)
    r.coord.data.state = "running"
    r.coord.data.mode = "dhw"
    r.coord.data.last_success_ts = 1011
    await q._advance_native(1012,40,q.row)
    assert q.row["state"] == "active"
    q.row = row
    q._loaded = True
    def unavailable(*_):
        raise OSError("private DB unavailable")
    monkeypatch.setattr(queue,"persisted",unavailable)
    async def idle(): return {}
    assert await q.native_sweep(SimpleNamespace(),idle) == {}
    assert q._loaded is False and q._checked is None


@pytest.mark.parametrize("key", ["profile_revision", "route_binding", "scope", "mode", "entity", "method", "automation"])
async def test_unclaimed_native_request_expires_on_known_identity_change(hass, monkeypatch, hass_admin_user, key):
    from tests.test_894_dhw_one_off import _Rig

    r = _Rig(hass, hass_admin_user)
    q = r.usage.one_off
    row, _, _ = fixture("switch")
    row.update(automation="native.smart_hot_water", created_ts=990)
    candidate = {k: row[k] for k in ("source", "profile_revision", "route_binding", "scope", "mode", "entity", "method", "automation")}
    q._loaded = True
    q.row = row
    monkeypatch.setattr(q, "_tank", lambda _: 40)
    monkeypatch.setattr(q, "_candidate", lambda: (None, "native_queue_unavailable"))
    await q.async_tick(995)
    assert q.row["state"] == "scheduled" and q.native_signal(995) is not None
    candidate[key] = "changed" if key != "profile_revision" else 4
    monkeypatch.setattr(q, "_candidate", lambda: (candidate, ""))
    await q.async_tick(996)
    assert q.row["state"] == "expired" and q.row["reason"] == "profile_changed"
    assert q.native_signal(996) is None


async def test_manual_native_queue_rejects_bad_deadline_and_defers_only_once(hass, monkeypatch, hass_admin_user):
    from types import SimpleNamespace

    from custom_components.daikin_cycle_ml.engine import dhw_extra
    from tests.test_894_dhw_one_off import _Rig

    r = _Rig(hass, hass_admin_user)
    q = r.usage.one_off
    candidate = dict(source="native", automation="native.smart_hot_water", entity="switch.boost",
                     method="switch", route_binding="route", scope="scope", profile_revision=3,
                     mode="ask", boost_limit_c=r.goal)
    r.coord.control.native = SimpleNamespace(enrolled={"smart_hot_water"}, native_water_candidate=candidate,
                                            current=lambda: True)
    hass.states.async_set(candidate["entity"], "off")
    await q.async_load()
    with monkeypatch.context() as patch:
        patch.setattr(r.usage, "extra_boost_preview",
                      lambda *_args, **_kw: dict(r._preview(r.now), ready_by_ts=None))
        assert (await q.async_request(r.now))["reason"] == "plan_unavailable"
    assert (await q.async_request(r.now))["state"] == "scheduled"
    initial, deadline = q.row["start_ts"], q.row["ready_by_ts"]
    r.advance(initial)
    r.start += 600
    await q.async_tick(r.now)
    assert q.row["start_ts"] == r.start and q.row["replanned"]
    assert q.row["end_ts"] == min(r.start+dhw_extra.RUN_S, deadline)
    assert q.row["ready_by_ts"] == deadline and not q.native_signal(r.now)["want"]
    postponed = r.start
    r.advance(postponed)
    r.start += 600
    await q.async_tick(r.now)
    assert q.row["start_ts"] == postponed and q.row["ready_by_ts"] == deadline
    assert not q.native_signal(r.now)["want"] and not r.writes


@pytest.mark.parametrize("role,backend", [("switch","p1p2"),("performance","onecta")])
async def test_admitted_native_mode_candidate_carries_the_exact_signed_limit(hass, tmp_path, monkeypatch, hass_admin_user, role, backend):
    from dataclasses import replace
    from types import SimpleNamespace as NS

    from custom_components.daikin_cycle_ml import native_enrollment, native_routes
    from tests.test_1355_routes import HOT, route_conditions, standalone_site

    site = await standalone_site(hass, tmp_path, HOT, role, "ask")
    conditions = replace(route_conditions(site, HOT, backend, role), boost_limit_c=54.)
    live = replace(site.live, conditions=conditions)
    route = NS(role=role, targets=conditions.targets, sensors=("sensor.independent",), binding="scope:exact")
    adapter = NS(item=site.item, scope=live.scope, route_scope="route", local=None,
                 forced=False, read=lambda: live, edit=None, offer=None, notice_offer=None)
    runtime = NS(hass=hass, journal=site.journal, function_reviews={}, native_water_candidate=None,
                 entry=None, tracker=NS(coordinator=None),
                 live=NS(routes={HOT:route}, adapters={}, field=NS(sources={})))
    monkeypatch.setattr(native_enrollment, "NativeAdapter", lambda *_: adapter)
    monkeypatch.setattr(native_enrollment.Adapter, "read", lambda _: live)
    monkeypatch.setattr(native_routes, "route_options", lambda *_, **_kw: [])
    async def qualify(*_):
        return None
    monkeypatch.setattr(native_enrollment, "qualify", qualify)
    archive = {HOT: dict(original=None, current={"mode":"ask"}, scope=site.live.scope,
                         permit={"stopping":False,"user":hass_admin_user.id})}
    view = {"revision":3,"profiles":{HOT:{"reason":"","scope":site.live.scope,"values":{}}}}
    ports, errors = {}, {}
    await native_enrollment.prepare(runtime, None, archive, view, ports, errors, False)
    assert HOT in ports and not errors
    assert runtime.native_water_candidate == dict(source="native", automation=site.item.instance,
        entity=conditions.targets[0], method=role, route_binding=route.binding, scope=site.live.scope,
        profile_revision=3, mode="ask", boost_limit_c=54.)


@pytest.fixture(autouse=True)
def _fresh_installer_fields(monkeypatch):
    from tests.test_1614_tank_target import simulated_installer_fields
    monkeypatch.setattr("custom_components.daikin_cycle_ml.dhw_target.hygiene_fields", simulated_installer_fields)
