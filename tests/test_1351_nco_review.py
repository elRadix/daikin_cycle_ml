"""#1351: ten Native Control review findings. Each test fails on beta 26503ad."""
import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import patch

import pytest
from homeassistant.components.automation import EVENT_AUTOMATION_RELOADED

from custom_components.daikin_cycle_ml import native_trim_shadow as shadow
from custom_components.daikin_cycle_ml.native_acceptance import completed
from custom_components.daikin_cycle_ml.native_commission import administer
from custom_components.daikin_cycle_ml.native_execution import FEATURE, Execution, ReturnPermit
from custom_components.daikin_cycle_ml.native_journal import Journal, Record, encode
from custom_components.daikin_cycle_ml.native_migration import Transfer
from custom_components.daikin_cycle_ml.native_provider import Blocked
from tests.test_1086_device_reports import wire
from tests.test_1086_fleet import make
from tests.test_1086_live_provider import P12, call, pilot
from tests.test_1086_nc1_trim_shadow import AUTO, blueprint as bp, prepare, read_row, real_reload  # noqa: F401
from tests.test_1086_nc_runtime import site_fixture
from tests.test_1086_unattended import enrolled


# 5: a guard that raises after the durable claim must not strand a command.
@bp.HASS
@pytest.mark.parametrize("returning", [False, True])
async def test_guard_after_claim_reverts_the_row(hass, tmp_path, freezer, returning):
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
            assert row.phase == "held"
            permit = ReturnPermit(site.target.binding, site.feedback.proposal_id, 3, site.clock, 5, True)
            calls = iter((permit, Blocked("heating_protection")))

            def release():
                value = next(calls)
                if isinstance(value, Exception):
                    raise value
                return value
            site.release = release
        else:
            selected = site.live
            calls = iter((selected, Blocked("heating_protection")))

            def select():
                value = next(calls)
                if isinstance(value, Exception):
                    raise value
                return value
            site.select = select
        with patch.object(Execution, "_send") as send, pytest.raises(Blocked, match="heating_protection"):
            await session.advance(row)
        saved = await log.read()
        assert not send.called and len(writes) == int(returning)
        assert saved.phase == ("held" if returning else "active"), saved
        assert bool(saved.command) is returning
    finally:
        await bp._stop(hass)


# 2: Stop unattended never leaves the in-memory veto behind.
async def test_stop_clears_the_veto():
    import asyncio

    async def read():
        return state.row

    state = NS(row=None)
    runtime = NS(lock=asyncio.Lock(), inhibit=False, current=lambda: True, journal=NS(read=read))
    with pytest.raises(Blocked, match="no_verified_original"):
        await administer(runtime, "u", {"action": "stop_unattended"})
    assert runtime.inhibit is False
    state.row = Record("e", "{}", revision=1)
    with pytest.raises(Blocked, match="not_enrolled"):
        await administer(runtime, "u", {"action": "stop_unattended"})
    assert runtime.inhibit is False


@bp.HASS
@pytest.mark.usefixtures("real_reload")
async def test_stop_after_enrolment_clears_the_veto(hass, tmp_path, freezer, monkeypatch, hass_admin_user):
    f = await enrolled(hass, tmp_path, monkeypatch, freezer, hass_admin_user, P12)
    try:
        assert (await f.command("stop_unattended"))["phase"] == "queued"
        await f.flush()
        assert not (await f.runtime.journal.read()).autonomy
        assert f.runtime.inhibit is False
    finally:
        await hass.config_entries.async_unload(f.entry.entry_id)


# 3: only the trim's own target can count as a manual takeover.
@bp.HASS
@pytest.mark.usefixtures("real_reload")
async def test_unrelated_change_does_not_block_return(hass, tmp_path, freezer, monkeypatch, hass_admin_user):
    f = await enrolled(hass, tmp_path, monkeypatch, freezer, hass_admin_user, P12)
    r = f.runtime
    try:
        await f.next_cycle()
        assert r.status["phase"] == "sending", r.status
        await f.observe(f.wanted)
        assert r.status["phase"] == "held", r.status
        r.tracker.state["changes"].append(
            dict(ts=time.time(), by="user", entity="number.dhw_target", old="48", new="52"))
        await f.telemetry(room=21)
        assert r.status["phase"] == "returning", r.status
    finally:
        await hass.config_entries.async_unload(f.entry.entry_id)


# 10: an attribute-only update of a climate target does not restart the cooldown.
@bp.HASS
@pytest.mark.usefixtures("real_reload")
async def test_climate_attribute_update_keeps_the_cooldown(hass, tmp_path, freezer, monkeypatch, hass_admin_user):
    f = await enrolled(hass, tmp_path, monkeypatch, freezer, hass_admin_user, P12)
    r = f.runtime
    try:
        target = r.provider.target
        freezer.tick(1905)
        await f.flush()
        f.publish(f.original)
        await f.flush()
        state = hass.states.get(target)
        hass.states.async_set(target, state.state, dict(state.attributes, current_temperature=31.5))
        assert hass.states.get(target).last_updated.timestamp() >= time.time() - 1
        await f.telemetry()
        assert r.status["phase"] == "sending", r.status
    finally:
        await hass.config_entries.async_unload(f.entry.entry_id)


# 8: a routine cycle update during a scan is not an ownership failure.
@bp.HASS
@pytest.mark.usefixtures("real_reload")
async def test_cycle_update_during_scan_keeps_status(hass, tmp_path, freezer, monkeypatch, hass_admin_user):
    f = await enrolled(hass, tmp_path, monkeypatch, freezer, hass_admin_user, P12)
    r = f.runtime
    try:
        await f.flush()
        assert r.status["phase"] == "shadow", r.status
        inventory = r.inventory
        seen = []

        async def moving(cycle):
            if not seen:
                seen.append(cycle)
                hass.states.async_set(cycle.entity_id, cycle.state, dict(cycle.attributes, poll=1))
                assert hass.states.get(cycle.entity_id) is not cycle
            return await inventory(cycle)

        monkeypatch.setattr(r, "inventory", moving)
        published = []
        report = r.ownership
        monkeypatch.setattr(type(r), "status", property(lambda s: s.__dict__["status"],
                                                        lambda s, v: (published.append(v["phase"]),
                                                                      s.__dict__.__setitem__("status", v))),
                            raising=False)
        r.status = dict(r.status)
        published.clear()
        r.schedule()
        await f.flush()
        assert seen and published and "recovery_required" not in published, published
        assert r.status["phase"] == "shadow" and r.ownership == report
    finally:
        await hass.config_entries.async_unload(f.entry.entry_id)


# 7: a rejected report that removed the sample is an audit gap, not a scan failure.
async def test_completed_without_sample(hass, tmp_path):
    field = NS(samples={}, pins={FEATURE: ("pin", "key")}, audit_failed=False)
    runtime = NS(live=NS(field=field), provider=NS(signed_trial=True), hass=hass)
    previous = Record("e", "{}", revision=3, phase="returning",
                      command=encode(dict(id="p", before=0, wanted=1, unit="kelvin_delta")))
    await completed(runtime, previous)
    assert field.audit_failed is True


# 4: a signed rollback undoes a held fleet change without a forward permit.
async def test_rollback_without_permit(hass, tmp_path):
    s = await make(hass, tmp_path)
    await s.start()
    assert await s.run() == "sending"
    assert await s.run() == "waiting_readback"
    s.observe()
    assert await s.run() == "confirmed"
    assert await s.run() == "holding"
    assert await s.run(rollback=True, permitted=False) == "returning"
    assert await s.run(rollback=True, permitted=False, reserve=0) != "sending"


# 9: the handoff's own switch-off is not a changed backup; a user toggle still is.
@bp.HASS
@pytest.mark.parametrize("phase", ["disabled", "shadow"])
async def test_handoff_switch_off_keeps_the_backup(hass, tmp_path, phase):
    from tests.test_1006_planner_automation import call as preview

    entry, cycle, _ = await prepare(hass, tmp_path)
    db = entry.runtime_data.db.path
    try:
        hass.bus.async_fire(EVENT_AUTOMATION_RELOADED)
        await hass.async_block_till_done(wait_background_tasks=True)
        before = await hass.async_add_executor_job(read_row, db)
        assert json.loads(before[0][0])["record"]["enabled"] is True
        journal = Journal(hass, Path(db), entry.entry_id)
        row = await journal.read()
        assert json.loads(row.original)["entity"] == AUTO
        await journal.advance(row, phase)
        await hass.services.async_call("automation", "turn_off", {"entity_id": AUTO}, blocking=True)
        hass.bus.async_fire(EVENT_AUTOMATION_RELOADED)
        await hass.async_block_till_done(wait_background_tasks=True)
        conn = await preview(hass, entry.entry_id, cycle.entity_id, automation=AUTO)
        expected = "saved" if phase == "disabled" else "changed"
        assert conn.send_result.call_args.args[1]["trim_preview"]["snapshot"] == expected
        assert await hass.async_add_executor_job(read_row, db) == before
    finally:
        await hass.services.async_call("automation", "turn_off", {"entity_id": AUTO}, blocking=True)
        await hass.config_entries.async_unload(entry.entry_id)


def test_handoff_toggle_rejects_other_rows():
    body = {"automation": AUTO, "enabled": True, "x": 1}
    stored = shadow._encode({"sha256": "s", "record": body})
    assert not shadow._handoff_toggle(stored, stored, None, AUTO)
    journal = shadow._encode(["d", shadow._encode({"phase": "held", "original": shadow._encode({"entity": "other"})})])
    assert not shadow._handoff_toggle(stored, stored, journal, AUTO)
    bad = shadow._encode({"sha256": "s", "record": dict(body, enabled="on")})
    ours = shadow._encode(["d", shadow._encode({"phase": "held", "original": shadow._encode({"entity": AUTO})})])
    assert not shadow._handoff_toggle(bad, stored, ours, AUTO)


# 6: an idle native row yields the slot to an installed legacy trim.
@bp.HASS
@pytest.mark.usefixtures("real_reload")
async def test_idle_native_row_yields_to_legacy_trim(hass, tmp_path, monkeypatch, freezer):
    entry, runtime, sensor, publish, writes, gate = await pilot(hass, tmp_path, monkeypatch, freezer, P12, "act")
    try:
        await hass.async_block_till_done(wait_background_tasks=True)
        row = await runtime.journal.read()
        assert row and not row.native and json.loads(row.original)["entity"] == "automation.nc1"
        anchor = encode(dict(anchor="native_trim_v1", entity="native.main_trim", zone="main", route="r",
                             scope="s", target="t", inputs={}))
        native = await runtime.journal.advance(row, "shadow", original=anchor)
        assert native.native
        runtime.schedule()
        await hass.async_block_till_done(wait_background_tasks=True)
        row = await runtime.journal.read()
        assert not row.native and json.loads(row.original)["entity"] == "automation.nc1", runtime.status
        assert not writes
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


# 1: Stop unattended (or a revoked admin) returns an Ask hold without ask_return.
@bp.HASS
@pytest.mark.usefixtures("real_reload")
async def test_ask_hold_returns_on_stop(hass, tmp_path, monkeypatch, freezer, hass_admin_user):
    from tests.test_1086_device_reports import _signed_pilot

    entry, runtime, sensor, publish, writes, gate = await _signed_pilot(hass, tmp_path, monkeypatch, freezer, P12, "ask")
    try:
        runtime.schedule()
        await hass.async_block_till_done(wait_background_tasks=True)
        s = await wire(hass, tmp_path, NS(), FEATURE, entry.entry_id)
        s.pin.update(ram_only=False, expires=time.time() + 5000, field_since=time.time())
        s.save()
        view = runtime.status["commissioning"]
        baseline = view["baseline"]

        async def sample(seq, value, **flags):
            freezer.tick(2)
            publish(value)
            await hass.async_block_till_done(wait_background_tasks=True)
            await s.call(await s.packet(seq, value, **flags))

        for seq in (1, 2, 3):
            await sample(seq, baseline)
        await call(hass, entry, "select_ask", ticket=view["ticket"], user=hass_admin_user.id)
        assert len(writes) == 1, runtime.status
        wanted = runtime.provider.wanted.magnitude
        await sample(4, wanted)
        await sample(5, wanted)
        assert runtime.status["phase"] == "held", runtime.status
        await sample(6, wanted)
        assert len(writes) == 1
        await call(hass, entry, "stop_unattended", user=hass_admin_user.id)
        await sample(7, wanted)
        assert len(writes) == 2, runtime.status
        assert writes[-1].data["temperature"] == baseline
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
