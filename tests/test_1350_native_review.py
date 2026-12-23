"""#1350 review: return paths of enrolled native functions and native Ask.

Each test replays the registered integration with signed field reports, as
tests/test_native_function_act.py does, and fails on the code before the fix.
"""
import json
import sqlite3
import time
from contextlib import closing
from dataclasses import asdict
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest
from freezegun.api import real_monotonic
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml import native_enrollment
from custom_components.daikin_cycle_ml.native_fleet import PREFIX, State, clear_restored, finish_stop
from custom_components.daikin_cycle_ml.native_journal import digest, encode
from custom_components.daikin_cycle_ml.native_profiles import PRICE, SUN
from custom_components.daikin_cycle_ml.native_observation import observe, source
from tests.test_1086_live_provider import blueprint, call, pilot, real_reload  # noqa:F401
from tests.test_1086_device_reports import disable, reporter, tick, wire
from tests.test_1086_profiles import edit

INITIAL, DESIRED = [0], [2]


async def enroll(hass, tmp_path, monkeypatch, freezer, user, mode="act"):
    """Save a native Sun Boost in mode, sign reports and reach awaiting_consent."""
    monkeypatch.setattr(hass.loop, "time", real_monotonic)
    entry, runtime, sensor, _, trim, _ = await pilot(hass, tmp_path, monkeypatch, freezer, "onecta", "act",
                                                     standalone=True)
    coordinator = entry.runtime_data
    registry = er.async_get(hass)
    origin = registry.async_get(sensor)
    bridge = hass.config_entries.async_get_entry(origin.config_entry_id)
    now = time.time()
    t = NS(entry=entry, runtime=runtime, trim=trim, coordinator=coordinator, sequence=0)

    async def command(action, **kw):
        return await call(hass, entry, action, user=user, **kw)

    async def scan():
        runtime.schedule()
        await hass.async_block_till_done(wait_background_tasks=True)
        return runtime.status["functions"][SUN]

    data = dict(entry.data)
    data.pop("p1p2_map")
    hass.config_entries.async_update_entry(entry, data=data)
    coordinator._heat_loss = {"published": True}
    coordinator.indoor_temp_entity = "sensor.indoor"
    coordinator.backtest = {"history_days": 15, "blueprints": {SUN: {"days": 15}}}
    coordinator.solar_plan = {"learning": {"skill": .8}}
    coordinator.energy_setup = {"lines": {"solar": {"forecast_entries": ["pv"]}, "import_price": {"status": "found"}}}
    coordinator.day_plan = {"now": now, "house": {"ok": True, "cop": "measured"}, "price_kind": "dynamic"}
    for key, ident in (("number", "hp"), ("sensor", "hp_feedback")):
        row = registry.async_get_or_create(key, bridge.domain, ident, suggested_object_id=ident,
                                           device_id=origin.device_id, config_entry=bridge)
    feedback = row.entity_id
    cycle = hass.states.get(registry.async_get_entity_id("sensor", "daikin_cycle_ml",
                                                         f"daikin_cycle_ml_{entry.entry_id}_cycle_state"))
    auto = dict(cycle.attributes["automation"], room_c=20, outdoor_c=12, running=True, run_min=90, defrost=False,
                curve_learning=False, safe_to_adjust=True,
                price_shift={"want": "preheat", "window": {"start": now-50, "end": now+500}},
                solar_boost={"want": True, "boost": dict(start=now-20, end=now+7200, extra_k=.6, heat_kwh=6,
                                                         boost_kwh=1.5, window_spare_kwh=4.2)})

    def publish(values):
        coordinator.data.last_sample_ts = coordinator.data.last_success_ts = time.time()
        hass.states.async_set("number.hp", str(values[0]), {"min": -10, "max": 10}, force_update=True)
        hass.states.async_set(feedback, str(values[0]), {"unit_of_measurement": "K"}, force_update=True)
        hass.states.async_set(cycle.entity_id, cycle.state, dict(cycle.attributes, automation=dict(auto),
                              controls={"onecta": {"lwt_offset": "number.hp"}}))

    publish(INITIAL)
    await hass.async_block_till_done(wait_background_tasks=True)
    request = edit(await command("read_profiles"), SUN)
    await command("save_profile", **dict(request, mode=mode))
    await scan()
    s = await wire(hass, tmp_path, NS(), SUN, entry.entry_id)
    s.pin.update(expires=now+3600)
    s.save()

    async def report(values, rollback=False):
        t.sequence += 1
        freezer.tick(2)
        publish(values)
        await hass.async_block_till_done(wait_background_tasks=True)
        await s.call(dict(channel=await s.call(), sequence=t.sequence, measured=time.time(), cached=False,
                          rows=[["K", v] for v in values], exclusive=True, permitted=True, reserve=100,
                          disinfection_clear=True, settled=False, release=False, rollback=rollback,
                          curve_request="request", last_sync=now-864000))
        return await scan()

    await report(INITIAL)
    assert await report(INITIAL) == "readiness_required"
    for n in range(31):
        ts = now - 15*86400 + n*43200
        for stamp in (ts-1801, ts):
            await hass.async_add_executor_job(observe, runtime.journal, source(runtime, cycle),
                                              stamp, stamp, 1, 0, True, "native.observation."+SUN)
    assert await scan() == "awaiting_consent"
    t.view = await command("read_profiles")
    t.row = t.view["profiles"][SUN]
    t.args = dict(feature=SUN, scope=t.row["scope"], revision=t.view["revision"])
    t.calls = async_mock_service(hass, "number", "set_value")
    t.command, t.scan, t.report, t.publish, t.field, t.auto = command, scan, report, publish, s, auto

    async def authorize(**kw):
        return await command("authorize_function", **t.args, ticket=t.row["function"]["ticket"], **kw)

    async def stop():
        view = await command("read_profiles")
        await command("stop_function", feature=SUN, revision=view["revision"])

    async def enrolled():
        return (await command("read_profiles"))["profiles"][SUN]["enrolled"]
    t.authorize, t.stop, t.enrolled = authorize, stop, enrolled
    return t


async def applied(t):
    """Authorize in Act and confirm the forward change."""
    await t.authorize()
    assert await t.scan() == "waiting_readback" and len(t.calls) == 1
    await t.report(DESIRED)
    assert await t.scan() == "holding"


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_stop_after_manual_takeover(hass, tmp_path, monkeypatch, freezer, hass_admin_user):
    """Finding 1: Stop ends ownership once the unit reads its original value again."""
    t = await enroll(hass, tmp_path, monkeypatch, freezer, hass_admin_user.id)
    try:
        def unreadable(_journal):
            raise sqlite3.OperationalError("locked")
        with monkeypatch.context() as patch:
            # Unknown ownership must block both forward control and new consent tickets.
            patch.setattr(native_enrollment, "holding", unreadable)
            assert await t.scan() == "recovery_required"
            assert "ticket" not in t.runtime.function_reviews[SUN] and not t.calls
        assert await t.scan() == "awaiting_consent"
        old_ticket = t.row["function"]["ticket"]
        t.row = (await t.command("read_profiles"))["profiles"][SUN]
        assert t.row["function"]["ticket"] != old_ticket
        await applied(t)
        # The signed report itself schedules a scan: the takeover is already journaled.
        assert await t.report([1]) == "recovery_required"
        assert t.runtime.status["migration_phases"][SUN] == "recovery"
        await t.stop()
        assert await t.report([1]) == "recovery_required"
        assert t.runtime.status["migration_phases"][SUN] == "recovery"
        assert len(t.calls) == 1
        assert await t.enrolled()
        # Restored locally: the report's own scan ends ownership, the next one the permit.
        await t.report(INITIAL)
        assert not await t.enrolled() and len(t.calls) == 1
        assert SUN not in t.runtime.status["migration_phases"]
    finally:
        await hass.config_entries.async_unload(t.entry.entry_id)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("loss", ["owner", "readiness", "audit"])
async def test_return_survives_lost_gates(hass, tmp_path, monkeypatch, freezer, hass_admin_user, loss):
    """Findings 2 and 3: a held change returns when a forward gate is lost."""
    t = await enroll(hass, tmp_path, monkeypatch, freezer, hass_admin_user.id)
    try:
        await applied(t)
        blocked = {"owner": "owner_lost", "readiness": "readiness_required",
                   "audit": "waiting_for_independent_report"}[loss]
        if loss == "owner":
            hass_admin_user.is_active = False
        elif loss == "readiness":
            t.coordinator.backtest = {}
        else:
            t.runtime.live.field.audit_failed = True
        assert await t.report(DESIRED) == "waiting_readback" and len(t.calls) == 2
        assert t.calls[-1].data["value"] == INITIAL[0]
        await t.report(INITIAL)
        # Nothing held: the lost gate blocks the next forward change again.
        assert await t.scan() == blocked and len(t.calls) == 2
    finally:
        await hass.config_entries.async_unload(t.entry.entry_id)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_grant_rechecks_owners(hass, tmp_path, monkeypatch, freezer, hass_admin_user):
    """Finding 4: the 90 s review is rechecked at the grant, and the slot is held at once."""
    t = await enroll(hass, tmp_path, monkeypatch, freezer, hass_admin_user.id)
    try:
        runtime = t.runtime
        with monkeypatch.context() as patch:
            patch.setattr(type(runtime.journal), "read", AsyncMock(return_value=NS(autonomy="{}", command="")))
            await t.authorize(error="competing_owner")
        monkeypatch.setattr(runtime, "schedule", lambda: None)
        runtime.live.adapters[PRICE] = object()
        runtime.live.routes[PRICE] = NS(targets=("number.hp",))
        await t.authorize(error="resource_in_use")
        del runtime.live.adapters[PRICE], runtime.live.routes[PRICE]
        assert not runtime.reserved
        await t.authorize()
        assert runtime.reserved and not runtime.live.adapters
    finally:
        await hass.config_entries.async_unload(t.entry.entry_id)


def _row(db, state):
    payload = encode(asdict(state))
    db.execute("INSERT OR REPLACE INTO model_state(key,value_json,updated_ts) VALUES(?,?,?)",
               (PREFIX+SUN, encode([digest(payload), payload]), 0))


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_legacy_row_under_native_key(hass, tmp_path, monkeypatch, freezer, hass_admin_user):
    """Finding 5: a finished legacy handoff no longer blocks native enrollment."""
    t = await enroll(hass, tmp_path, monkeypatch, freezer, hass_admin_user.id)
    try:
        path = t.runtime.journal.path
        with closing(sqlite3.connect(path)) as db, db:
            _row(db, State("legacy-binding", phase="native", changes=[{"entity": "number.hp"}], count=1))
        await t.authorize(error="legacy_handoff_open")
        with closing(sqlite3.connect(path)) as db, db:
            _row(db, State("legacy-binding", phase="restored", revision=4))
        await t.authorize()
        assert await t.scan() == "waiting_readback" and len(t.calls) == 1
    finally:
        await hass.config_entries.async_unload(t.entry.entry_id)


def test_finish_stop_leaves_legacy_rows():
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE model_state(key TEXT PRIMARY KEY, value_json TEXT, updated_ts REAL)")
        _row(db, State("b", phase="restored"))
        assert finish_stop(db, SUN)
        assert db.execute("SELECT count(*) FROM model_state").fetchone()[0] == 1
        _row(db, State("b", phase="native", changes=[{}], count=1))
        assert not clear_restored(db, SUN)
        _row(db, State("b", phase="disabling"))
        assert not clear_restored(db, SUN)
        _row(db, State("b", phase="standalone"))
        assert clear_restored(db, SUN)
        _row(db, State("b", phase="restored"))
        assert clear_restored(db, SUN)
        assert not db.execute("SELECT count(*) FROM model_state").fetchone()[0]


async def test_guard_pauses_imported_writer(hass, tmp_path, freezer):
    """Finding 6: an enrolled learning guard also pauses imported adapters."""
    s = await reporter(hass, tmp_path, freezer, SUN)
    s.save()
    await s.call(await s.packet(1))
    tick(s, freezer)
    await s.call(await s.packet(2))
    await disable(s)
    calls = async_mock_service(hass, "number", "set_value")
    s.runtime.guard_pause = True
    assert await s.scan() == "learning_paused" and not calls
    s.runtime.guard_pause = False
    assert await s.scan() == "sending" and len(calls) == 1


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_enrolled_readiness_latches(hass, tmp_path, monkeypatch, freezer, hass_admin_user):
    """Finding 7: advice days and the shadow score cannot age out an enrolled mandate."""
    t = await enroll(hass, tmp_path, monkeypatch, freezer, hass_admin_user.id)
    try:
        # The advice window ages out once enrolled: no days and no shadow score any more.
        monkeypatch.setattr(native_enrollment, "observe", lambda *a: (0, False))
        with monkeypatch.context() as patch:
            patch.setattr(t.runtime, "schedule", lambda: None)
            await t.authorize()
        assert await t.scan() == "sending" and len(t.calls) == 1
        await t.report(DESIRED)
        await t.stop()
        await t.report(DESIRED)
        assert len(t.calls) == 2
        await t.report(INITIAL)
        assert not await t.enrolled()
    finally:
        await hass.config_entries.async_unload(t.entry.entry_id)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_native_ask(hass, tmp_path, monkeypatch, freezer, hass_admin_user):
    """Native Ask: every forward change waits for an answer, Stop returns without one."""
    t = await enroll(hass, tmp_path, monkeypatch, freezer, hass_admin_user.id, mode="ask")
    try:
        assert t.row["effective"] == "advise" and t.row["mode"] == "ask"
        await t.authorize()
        assert await t.scan() == "ask_pending" and not t.calls
        row = (await t.command("read_profiles"))["profiles"][SUN]
        assert row["enrolled"] and row["effective"] == "ask"
        assert t.runtime.status["function_modes"][SUN] == "ask"
        offer = await t.command("function_status", feature=SUN)
        assert offer["service"] == "number.set_value" and offer["payload"]["value"] == DESIRED[0]
        await t.command("function_decline", feature=SUN, ticket=offer["ticket"])
        assert await t.scan() == "declined" and not t.calls
        # A new solar window is a new proposal: the decline covered the old one only.
        t.auto["solar_boost"]["boost"]["end"] += 600
        await t.report(INITIAL)
        assert await t.scan() == "ask_pending"
        offer = await t.command("function_status", feature=SUN)
        await t.command("function_approve", feature=SUN, ticket=offer["ticket"])
        # The answer schedules the scan that sends.
        assert t.runtime.status["functions"][SUN] == "sending" and len(t.calls) == 1
        await t.report(DESIRED)
        assert await t.scan() == "holding"
        await t.stop()
        await t.report(DESIRED)
        assert len(t.calls) == 2 and t.calls[-1].data["value"] == INITIAL[0]
        await t.report(INITIAL)
        view = await t.command("read_profiles")
        assert not view["profiles"][SUN]["enrolled"] and view["profiles"][SUN]["mode"] == "advise"
    finally:
        await hass.config_entries.async_unload(t.entry.entry_id)


def test_ask_profiles_contract():
    """Only the internal learning guard has no Ask mode."""
    from custom_components.daikin_cycle_ml.native_profiles import GUARD, Source, fields, materialize
    from custom_components.daikin_cycle_ml.native_provider import Blocked
    values = {k: v.default for k, v in fields(GUARD).items()}
    with pytest.raises(Blocked, match="invalid_preferences"):
        materialize(GUARD, Source("one", "sensor.cycle", "s", None), {"mode": "ask", "values": values})
    row = {"enrolled": True, "stopping": False, "mode": "ask", "effective": "advise"}
    assert native_enrollment.mode(row, "ask:" + "0"*64) == "ask"
    assert native_enrollment.mode(dict(row, stopping=True), "holding") == "advise"
    assert json.dumps(native_enrollment.ENROLLED) == '["act", "ask"]'
