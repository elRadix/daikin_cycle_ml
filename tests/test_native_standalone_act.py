"""Fresh HA installation, independent simulated gateway, no original writer."""
import time
from types import SimpleNamespace as NS

import pytest
from freezegun.api import real_monotonic
from homeassistant.helpers import entity_registry as er

from custom_components.daikin_cycle_ml.native_standalone import FEATURE, digest, observe
from tests.test_1086_live_provider import BUDGET, P12, V2, blueprint, call, pilot, real_reload  # noqa:F401
from tests.test_1086_device_reports import wire
from tests.test_1086_profiles import edit


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("backend", [P12, V2, "onecta"])
@pytest.mark.parametrize("mode", ["act", "ask", "drills"])
async def test_fresh_act(hass, tmp_path, monkeypatch, freezer, hass_admin_user, backend, mode):
    drills = mode == "drills"
    if drills:
        mode = "act"
    monkeypatch.setattr(hass.loop, "time", real_monotonic)
    entry, runtime, sensor, publish, writes, gate = await pilot(
        hass, tmp_path, monkeypatch, freezer, backend, mode, standalone=True)

    async def scan():
        runtime.schedule()
        await hass.async_block_till_done(wait_background_tasks=True)

    async def command(action, **kw):
        return await call(hass, entry, action, user=hass_admin_user.id, **kw)

    try:
        assert not hass.states.async_entity_ids("automation")
        if backend != P12:
            er.async_get(hass).async_update_entity(sensor, translation_key=(
                "lwt_target_feedback" if backend == V2 else "leaving_water_offset"))
        coordinator = runtime.tracker.coordinator
        coordinator._heat_loss = {"published": True}
        coordinator.indoor_temp_entity = "sensor.indoor"
        coordinator.backtest = {"history_days": 15, "blueprints": {FEATURE: {"days": 15}}}
        await scan()
        settings = edit(await command("read_profiles"), FEATURE, cooldown_hours=.5)
        if backend == P12:
            hass.states.async_remove(sensor)
            await command("save_profile", **settings)
            await scan()
            assert runtime.status["commissioning"]["reason"] == "missing_or_ambiguous_feedback"
            freezer.tick(-1900)
            publish(-1.0)
            freezer.tick(1900)
            publish(-1.0)
            await scan()
            assert not runtime.anchor and not writes
            settings = edit(await command("read_profiles"), FEATURE, cooldown_hours=.5)
        await command("save_profile", **dict(settings, mode=mode))
        await scan()
        assert runtime.anchor and not writes, runtime.status
        assert not runtime.native_gate["allowed"]
        if backend == P12:
            hass.states.async_remove(sensor)
            await scan()
            assert runtime.status["reason"] == "missing_or_ambiguous_feedback"
            freezer.tick(-1900)
            publish(-1.0)
            freezer.tick(1900)
            publish(-1.0)
            await scan()
        await command("review", error="use_planner_control")
        for n in range(31):
            ts = time.time() - 15*86400 + n*43200
            for stamp in (ts-1801, ts):
                await hass.async_add_executor_job(observe, runtime.journal, digest(runtime.anchor),
                                                 stamp, stamp, 1 if n else 0, .4, True)
        await scan()
        assert runtime.native_gate["allowed"], runtime.status
        s = await wire(hass, tmp_path, NS(), FEATURE, entry.entry_id)
        s.pin.update(ram_only=backend == V2, field_since=time.time(), expires=time.time()+18000)
        s.save()
        baseline = float(hass.states.get(sensor).state)

        async def sample(seq, value, **flags):
            freezer.tick(2)
            publish(value)
            await hass.async_block_till_done(wait_background_tasks=True)
            await s.call(await s.packet(seq, value, **flags))
            await scan()

        await sample(1, baseline)
        await sample(2, baseline)
        assert not writes
        view = await command("planner_status")
        assert (await command("field_status"))["backends"][backend]["supervised"]["status"] == "GO"
        assert "ticket" in view, runtime.status
        assert view["configured"] == mode
        if mode == "ask":
            await command("select_act", ticket=view["ticket"], error="stale_proposal")
            await command("decline", ticket=view["ticket"])
            await command("select_ask", ticket=view["ticket"], error="stale_proposal")
            assert not writes
            # Expire the declined offer without ageing the independent device readings.
            runtime.offer = (runtime.offer[0], "", time.monotonic() - 1)
            view = await command("planner_status")
            assert "requested" in view and view["ticket"] and not writes, view
        await command("select_" + mode, ticket=view["ticket"])
        assert len(writes) == 1, runtime.status
        await command("save_profile", error="stop_unattended_first", **settings)
        wanted = runtime.provider.wanted.magnitude
        await sample(4, wanted)
        await sample(5, wanted)
        assert runtime.status["commissioning"]["state"] == "verified", runtime.status
        assert (await command("read_profiles"))["profiles"][FEATURE]["effective"] == mode, runtime.status
        await sample(6, wanted, release=True)
        if mode == "ask":
            assert len(writes) == 1
            await command("ask_return", ticket=view["ticket"], error="stale_proposal")
            await command("ask_return", ticket=(await command("planner_status"))["ticket"])
        assert len(writes) == 2, runtime.status
        await sample(8, baseline, reserve=0)
        await sample(9, baseline, reserve=0)
        assert len(writes) == 2 and not (await runtime.journal.read()).command
        assert not hass.states.async_entity_ids("automation")
        if mode == "ask":
            assert not (await runtime.journal.read()).autonomy
            await sample(10, baseline)
            assert len(writes) == 2
            return
        if backend == V2 and not drills:
            cycle = runtime.provider.cycle()
            await command("stop_unattended")
            await scan()
            assert runtime.status["phase"] == "restored", runtime.status
            assert not (await runtime.journal.read()).autonomy
            from custom_components.daikin_cycle_ml.native_profiles import GUARD
            attrs = dict(cycle.attributes)
            attrs["automation"] = dict(attrs["automation"], curve_learning=True)
            hass.states.async_set(cycle.entity_id, cycle.state, attrs)
            await command("save_profile", **dict(edit(await command("read_profiles"), GUARD), mode="act"))
            await scan()
            view = await command("read_profiles")
            guard = view["profiles"][GUARD]
            await command("authorize_function", feature=GUARD, scope=guard["scope"],
                          revision=view["revision"], ticket=guard["function"]["ticket"])
            await scan()
            assert runtime.guard_pause and len(writes) == 2
            await command("save_profile", **dict(edit(await command("read_profiles"), FEATURE), mode="off"))
            await scan()
            assert not runtime.anchor and not writes[2:]
            return

        cycle = runtime.provider.cycle()
        if backend == P12 or drills:
            # Reload while idle. The saved mandate survives but live evidence must be renewed.
            assert await hass.config_entries.async_reload(entry.entry_id)
            runtime = entry.runtime_data.control.native
            coordinator = runtime.tracker.coordinator
            coordinator._heat_loss = {"published": True}
            coordinator.indoor_temp_entity = "sensor.indoor"
            coordinator.backtest = {"history_days": 15, "blueprints": {FEATURE: {"days": 15}}}
            await scan()
            assert len(writes) == 2 and (await runtime.journal.read()).autonomy
        if drills:
            freezer.tick(121)
            await scan()
            assert (await command("field_status"))["backends"][backend]["supervised"]["status"] == "NO-GO"
            hass.states.async_set(sensor, "unavailable")
            await scan()
            assert not (await runtime.journal.read()).command and len(writes) == 2
            # Republish the same bridge controls after entry setup. The HA
            # fixture has no MQTT discovery messages or live cloud coordinator.
            publish(baseline)
            await hass.async_block_till_done(wait_background_tasks=True)
            hass.states.async_set(cycle.entity_id, cycle.state, dict(cycle.attributes))
            coordinator.data.last_sample_ts = coordinator.data.last_success_ts = time.time()
            await scan()
            assert runtime.live.field.trim and runtime.live.field.trim.binding == s.scope["binding"], runtime.status
            target = writes[0].data["entity_id"]
            runtime.tracker.state["changes"].append(dict(
                ts=time.time(), by="user", entity=target[0] if isinstance(target, list) else target,
                new=baseline+1))
            await sample(10, baseline+1)
            await sample(11, baseline+1)
            assert len(writes) == 2 and float(hass.states.get(sensor).state) == baseline+1
            publish(baseline)
            await hass.async_block_till_done(wait_background_tasks=True)
        for turn in range(2 if drills else 1):
            seq = 12 + turn*8 if drills else 10
            freezer.tick(1905)
            await hass.async_block_till_done(wait_background_tasks=True)
            publish(baseline)
            await hass.async_block_till_done(wait_background_tasks=True)
            attrs = dict(cycle.attributes)
            attrs["automation"] = dict(attrs["automation"], room_c=20)
            hass.states.async_set(cycle.entity_id, cycle.state, attrs)
            entry.runtime_data.data.last_sample_ts = entry.runtime_data.data.last_success_ts = time.time()
            hass.states.async_set(BUDGET, "90")
            await runtime.tracker._on_hold_check()
            await sample(seq, baseline)
            assert len(writes) == 2+turn*2
            await sample(seq+1, baseline)
            assert len(writes) == 3+turn*2, runtime.status
            await sample(seq+2, wanted)
            await sample(seq+3, wanted)
            assert runtime.status["phase"] == "held"
            if drills:
                if turn:
                    await command("stop_unattended")
                else:
                    await sample(seq+4, wanted, release=True)
                await sample(seq+5, baseline, reserve=0)
                await sample(seq+6, baseline, reserve=0)
                assert len(writes) == 4+turn*2 and not (await runtime.journal.read()).command
        if drills:
            assert not (await runtime.journal.read()).autonomy
            key = "temperature" if backend == P12 else "value"
            assert [w.data[key] for w in writes] == [wanted, baseline]*3
            assert not hass.states.async_entity_ids("automation")
            return
        if backend == "onecta":
            runtime.detach()  # process loses the in-flight provider
            runtime.live.field.trim = None
            await scan()
            assert runtime.live.field.trim and runtime.status["reason"] == "interrupted_handoff"
            await command("stop_unattended")
            await scan()
            recovery = (await command("planner_status"))["recovery"]
            await sample(14, baseline)
            await sample(15, baseline)
            await command("reconcile_stopped", ticket=recovery, measured=baseline, verified_local_restore=True)
            await scan()
            assert len(writes) == 3 and not (await runtime.journal.read()).command
            return
        pending = (await runtime.journal.read()).command
        assert pending and await hass.config_entries.async_reload(entry.entry_id)
        runtime = entry.runtime_data.control.native
        await scan()
        assert len(writes) == 3 and (await runtime.journal.read()).command == pending
        assert runtime.status["recovery_pending"], runtime.status
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
