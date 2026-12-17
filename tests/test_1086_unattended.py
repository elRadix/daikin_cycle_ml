"""Simulated device reports and a real HA administrator. No manual calls during a cycle."""
import time

import pytest

from tests.test_1086_live_provider import P12, V2, BUDGET, call, pilot, blueprint, real_reload  # noqa: F401


async def enrolled(hass, tmp_path, monkeypatch, freezer, user, backend):
    entry, runtime, sensor, publish, writes, gate = await pilot(hass, tmp_path, monkeypatch, freezer, backend, "act")
    cycle = next(s for s in hass.states.async_all("sensor")
                 if s.attributes.get("configured_entry_id") == entry.entry_id and "automation" in s.attributes)
    info = await call(hass, entry, "review", feedback=sensor, user=user.id)
    original, wanted = info["original"], info["requested"]

    async def command(action, **kw):
        return await call(hass, entry, action, ticket=info["ticket"], user=user.id, **kw)

    authority = dict(authorize_unattended=True, verified_independent_reports=True)
    await command("enable_unattended", error="verified_act_trial_required", **authority)
    await command("approve_act", measured=original, verified_pairing_and_limits=True)
    freezer.tick(1)
    publish(wanted)
    freezer.tick(2)
    publish(wanted)
    await hass.async_block_till_done(wait_background_tasks=True)
    await command("confirm_adjustment", measured=wanted)
    await command("restore", measured=wanted)
    freezer.tick(1)
    publish(original)
    freezer.tick(2)
    publish(original)
    await hass.async_block_till_done(wait_background_tasks=True)
    await command("confirm_return", measured=original)
    assert (await command("status"))["can_enable"]
    await command("enable_unattended", error="verified_act_trial_required")
    await command("enable_unattended", **authority)
    assert (await runtime.journal.read()).autonomy and len(writes) == 2, runtime.status
    assert (await command("status"))["phase"] == "shadow"
    await command("review", feedback=sensor, error="stop_unattended_first")

    async def flush():
        await hass.async_block_till_done(wait_background_tasks=True)

    async def telemetry(room=20, budget=90):
        attrs = dict(cycle.attributes)
        attrs["automation"] = dict(attrs["automation"], room_c=room)
        hass.states.async_set(cycle.entity_id, cycle.state, attrs)
        hass.states.async_set(BUDGET, str(budget))
        entry.runtime_data.data.last_sample_ts = entry.runtime_data.data.last_success_ts = time.time()
        await runtime.tracker._on_hold_check()
        await flush()

    async def next_cycle():
        freezer.tick(1905)
        await flush()
        publish(original)
        await flush()
        await telemetry()

    async def observe(v):
        freezer.tick(2)
        publish(v)
        await flush()
        assert runtime.status["phase"] in ("sending", "returning"), runtime.status
        freezer.tick(2)
        publish(v)
        await flush()

    from types import SimpleNamespace
    return SimpleNamespace(**locals())


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("backend", [P12, V2, "onecta"])
async def test_two_cycles_without_operator(hass, tmp_path, freezer, monkeypatch, hass_admin_user, backend):
    f = await enrolled(hass, tmp_path, monkeypatch, freezer, hass_admin_user, backend)
    r = f.runtime
    try:
        tokens = set()
        for index in range(2):
            await f.next_cycle()
            assert r.status["phase"] == "sending", r.status
            assert hass.states.is_state("automation.nc1", "off")
            tokens.add(r.provider.token)
            await f.observe(f.wanted)
            assert r.status["phase"] == "held", r.status
            await f.telemetry(room=21)
            assert r.status["phase"] == "returning", r.status
            await f.observe(f.original)
            assert r.status["phase"] == "active", r.status
            assert len(f.writes) == 4 + 2 * index
        assert len(tokens) == 2
        await f.command("stop_unattended")
        assert (await f.command("status"))["autonomous"] == "off"
        assert hass.states.is_state("automation.nc1", "on")
        assert [c.data["temperature" if backend == P12 else "value"] for c in f.writes] == [f.wanted, f.original] * 3
    finally:
        await hass.config_entries.async_unload(f.entry.entry_id)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("cut", ["stop", "guest", "replacement", "overlap", "reload", "budget", "manual",
                                 "released", "late", "rebound", "stale", "user", "restart_pending", "deadline", "metadata", "disable_race", "baseline", "idle_budget"])
async def test_unattended_boundaries(hass, tmp_path, freezer, monkeypatch, hass_admin_user, cut):
    from dataclasses import replace
    from homeassistant.core import Context
    from custom_components.daikin_cycle_ml.native_provider import Blocked
    from custom_components.daikin_cycle_ml.native_autonomy import drive

    f = await enrolled(hass, tmp_path, monkeypatch, freezer, hass_admin_user, P12)
    r = f.runtime
    try:
        site = r.provider
        if cut == "stop":
            assert (await f.command("stop_unattended"))["phase"] == "queued"
            assert not (await r.journal.read()).autonomy and len(f.writes) == 2
            return
        if cut == "guest":
            with monkeypatch.context() as patch:
                async def revoked(*_):
                    return None
                patch.setattr(hass.auth, "async_get_user", revoked)
                await f.telemetry()
                assert not (await r.journal.read()).autonomy
            return
        if cut == "replacement":
            site.mandate = replace(site.mandate, scope="wrong")
            with pytest.raises(Blocked, match="commission_changed"):
                site.verified()
            with monkeypatch.context() as patch:
                patch.setattr(r, "transfer", None)
                with pytest.raises(Blocked, match="owner_lost"):
                    await drive(r, await r.journal.read(), {})
            return
        if cut == "overlap":
            r.inhibit = True
            assert site.select() is None
            with pytest.raises(Blocked, match="dispatch_fenced"):
                site.dispatching("denied")
            return
        if cut == "disable_race":
            from custom_components.daikin_cycle_ml.native_journal import Journal
            original = Journal.advance

            async def interrupt(self, row, phase, **changes):
                saved = await original(self, row, phase, **changes)
                if phase == "disabling":
                    r.inhibit = True
                return saved

            monkeypatch.setattr(Journal, "advance", interrupt)
            await f.next_cycle()
            assert hass.states.is_state("automation.nc1", "on") and len(f.writes) == 2
            assert not (await r.journal.read()).autonomy
            return
        if cut == "baseline":
            hass.states.async_set(f.sensor, str(f.original), {"unit_of_measurement": "K", "extra": 1})
            await f.flush()
            assert not site.conflict
            await hass.services.async_call("climate", "set_temperature",
                                            {"entity_id": site.target, "temperature": f.original}, blocking=True)
            await f.flush()
            assert r.status["reason"] == "other_writer"
            return
        if cut == "idle_budget":
            r.tracker.state["changes"] = []
            await f.telemetry(budget=20)
            assert r.status["reason"] == "write_budget"
            return
        await f.next_cycle()
        assert r.status["phase"] == "sending", r.status
        if cut == "metadata":
            freezer.tick(1)
            hass.states.async_set(f.sensor, str(f.original), {"unit_of_measurement": "K", "other": 1})
            await f.flush()
            assert site.edge is None and not site.conflict
            return
        if cut == "late":
            site.sent_mono -= 121
            await f.observe(f.wanted)
            assert site.conflict and len(f.writes) == 3
            return
        if cut == "user":
            freezer.tick(1)
            hass.states.async_set(f.sensor, str(f.wanted), {"unit_of_measurement": "K"},
                                  context=Context(user_id=hass_admin_user.id))
            await f.flush()
            assert site.conflict
            return
        if cut == "restart_pending":
            r.detach()
            await f.telemetry()
            assert r.status["reason"] == "interrupted_handoff"
            await f.command("stop_unattended")
            info = await f.command("status")
            assert info["pending"] and len(f.writes) == 3
            await f.command("reconcile_stopped", error="stale_recovery", verified_local_restore=True)
            args = dict(ticket=info["ticket"], user=hass_admin_user.id, verified_local_restore=True)
            await call(hass, f.entry, "reconcile_stopped", measured=f.original, error="original_not_confirmed", **args)
            freezer.tick(2)
            f.publish(f.original)
            await f.flush()
            await call(hass, f.entry, "reconcile_stopped", measured=f.original, **args)
            assert len(f.writes) == 3 and hass.states.is_state("automation.nc1", "on")
            assert not (await r.journal.read()).autonomy
            return
        await f.observe(f.wanted)
        assert r.status["phase"] == "held", r.status
        if cut == "rebound":
            f.publish(f.original)
            f.publish(f.wanted)
            await f.flush()
            assert site.conflict and len(f.writes) == 3
            return
        if cut == "manual":
            await hass.services.async_call("climate", "set_temperature",
                                            {"entity_id": site.target, "temperature": f.wanted}, blocking=True)
            await f.flush()
            assert site.conflict
            await f.telemetry(room=21)
            assert r.status["phase"] == "held" and len(f.writes) == 4
            return
        if cut == "budget":
            await f.telemetry(room=21, budget=20)
            assert r.status["reason"] == "write_budget" and len(f.writes) == 3
        if cut == "stale":
            f.entry.runtime_data.data.last_sample_ts -= 150
            await r.tracker._on_hold_check()
            await f.flush()
            assert r.status["reason"] == "heating_protection" and len(f.writes) == 3
        if cut == "released":
            await f.command("stop_unattended")
        elif cut == "deadline":
            site.sent_mono -= 1801
            await f.telemetry()
        else:
            await f.telemetry(room=21)
        assert r.status["phase"] == "returning", r.status
        await f.observe(f.original)
        assert len(f.writes) == 4
        if cut == "released":
            assert hass.states.is_state("automation.nc1", "on") and not (await r.journal.read()).autonomy
        elif cut == "reload":
            # Reopen the same on-disk grant with a fresh authority generation.
            old = (await r.journal.read()).route
            r.detach()
            await f.telemetry()
            assert r.provider is not site and (await r.journal.read()).route != old
            assert len(f.writes) == 4
    finally:
        await hass.config_entries.async_unload(f.entry.entry_id)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_real_reload_preserves_scope_without_replaying(hass, tmp_path, freezer, monkeypatch, hass_admin_user):
    f = await enrolled(hass, tmp_path, monkeypatch, freezer, hass_admin_user, P12)
    try:
        row = await f.runtime.journal.read()
        assert await hass.config_entries.async_reload(f.entry.entry_id)
        await f.flush()
        runtime = f.entry.runtime_data.control.native
        assert runtime is not f.runtime and not f.runtime.current()
        assert await runtime.journal.read() == row
        assert (await f.command("status"))["feedback"] == f.sensor
        assert len(f.writes) == 2 and hass.states.is_state("automation.nc1", "on")
        await f.command("stop_unattended")
        assert not (await runtime.journal.read()).autonomy
    finally:
        await hass.config_entries.async_unload(f.entry.entry_id)
