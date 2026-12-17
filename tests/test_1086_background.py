"""Automatic check, one explicit mode choice and independent physical report simulation."""

import pytest
from homeassistant.helpers import entity_registry as er

from tests.test_1086_live_provider import P12, V2, call, pilot, blueprint, real_reload  # noqa: F401


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("backend", [P12, V2, "onecta"])
@pytest.mark.parametrize("mode", ["act", "ask", "advise"])
async def test_planner(hass, tmp_path, monkeypatch, freezer, hass_admin_user, backend, mode):
    entry, runtime, sensor, publish, writes, gate = await pilot(hass, tmp_path, monkeypatch, freezer, backend, mode)
    async def flush():
        runtime.schedule()
        await hass.async_block_till_done(wait_background_tasks=True)

    def report():
        return runtime.status["commissioning"]

    async def command(action, ticket, error=None):
        return await call(hass, entry, action, ticket=ticket, user=hass_admin_user.id, error=error)

    async def observe(value):
        for _ in range(2):
            freezer.tick(2)
            publish(value)
            await flush()

    try:
        if backend != P12:
            assert report()["reason"] == "missing_or_ambiguous_feedback", runtime.status
            er.async_get(hass).async_update_entity(sensor, translation_key=(
                "lwt_target_feedback" if backend == V2 else "leaving_water_offset"))
        await flush()
        view = report()
        assert (await command("planner_status", "0"*32))["feedback"] == sensor
        assert view["state"] == "ready" and view["configured"] == mode, view
        assert not writes and runtime.status["mode"] == "off"
        await command("select_act", "0"*32, "stale_proposal")
        if mode == "advise":
            assert "ticket" not in view and not writes
            return
        await command("select_" + mode, view["ticket"])
        assert len(writes) == 1 and report()["state"] == "verifying", runtime.status
        await command("select_" + mode, view["ticket"], "owner_busy")
        wanted = runtime.provider.wanted.magnitude
        await observe(wanted)
        assert report()["state"] == "verified", runtime.status
        if mode == "ask":
            assert wanted == view["requested"]
            await command("ask_return", view["ticket"], "stale_proposal")
            assert len(writes) == 1
            await command("ask_return", report()["ticket"])
        else:
            await command("stop_unattended", view["ticket"])
        assert len(writes) == 2, runtime.status
        await observe(view["baseline"])
        assert not (await runtime.journal.read()).autonomy and len(writes) == 2, runtime.status
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("failure", ["wrong", "timeout", "interrupted", "disagree"])
async def test_failed_first_readback(hass, tmp_path, monkeypatch, freezer, hass_admin_user, failure):
    entry, runtime, sensor, publish, writes, gate = await pilot(hass, tmp_path, monkeypatch, freezer, P12, "act")
    try:
        view = runtime.status["commissioning"]
        await call(hass, entry, "select_act", user=hass_admin_user.id, ticket=view["ticket"])
        assert len(writes) == 1
        wanted = runtime.provider.wanted.magnitude
        if failure == "timeout":
            runtime.provider.sent_mono -= 121
        elif failure == "wrong":
            freezer.tick(2)
            publish(wanted + 1)
        elif failure == "disagree":
            for _ in range(2):
                freezer.tick(2)
                hass.states.async_set(sensor, str(wanted), {"unit_of_measurement": "K"})
                await hass.async_block_till_done(wait_background_tasks=True)
        else:
            runtime.detach()
        runtime.schedule()
        await hass.async_block_till_done(wait_background_tasks=True)
        for _ in range(2):
            freezer.tick(2)
            publish(wanted)
            runtime.schedule()
            await hass.async_block_till_done(wait_background_tasks=True)
        check = runtime.status["commissioning"]
        assert check["state"] == "blocked" and check["reason"] in ("uncertain_command", "interrupted_handoff")
        assert len(writes) == 1 and (await runtime.journal.read()).command
        if failure == "interrupted":
            admin = hass_admin_user.id
            await call(hass, entry, "stop_unattended", user=admin)
            stopped = await call(hass, entry, "planner_status", user=admin)
            assert stopped["stopping"] and stopped["pending"]
            recovery = dict(ticket=stopped["recovery"], user=admin, measured=view["baseline"],
                            verified_local_restore=True)
            await call(hass, entry, "reconcile_stopped", **recovery, error="original_not_confirmed")
            freezer.tick(2)
            publish(view["baseline"])
            await call(hass, entry, "reconcile_stopped", **recovery)
            assert len(writes) == 1 and hass.states.is_state("automation.nc1", "on")
            assert (await runtime.journal.read()).phase == "restored"
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_ask_expires_without_a_write(hass, tmp_path, monkeypatch, freezer, hass_admin_user):
    from custom_components.daikin_cycle_ml.native_autonomy import Autonomous
    entry, runtime, sensor, publish, writes, gate = await pilot(hass, tmp_path, monkeypatch, freezer, P12, "ask")
    try:
        ticket = runtime.status["commissioning"]["ticket"]
        with monkeypatch.context() as patch:
            patch.setattr(Autonomous, "veto", lambda self: "protect_tank_reserve")
            await call(hass, entry, "select_ask", ticket=ticket, user=hass_admin_user.id)
            assert not writes
        # Age just the consent. Advancing every HA timer also refreshes live heating telemetry.
        from dataclasses import replace
        from custom_components.daikin_cycle_ml.native_autonomy import Mandate
        row = await runtime.journal.read()
        mandate = Mandate.load(row)
        await runtime.journal.advance(row, row.phase, autonomy=replace(mandate, since=mandate.since - 31).dump())
        runtime.schedule()
        await hass.async_block_till_done(wait_background_tasks=True)
        assert not writes and not (await runtime.journal.read()).autonomy, (runtime.status.get("phase"), runtime.status.get("commissioning"), runtime.status.get("reason"))
        await call(hass, entry, "select_ask", ticket=ticket, user=hass_admin_user.id, error="stale_proposal")
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_planner_only(hass, tmp_path, monkeypatch, freezer, hass_admin_user):
    import time
    entry, runtime, sensor, publish, writes, gate = await pilot(hass, tmp_path, monkeypatch, freezer, P12, "ask")

    async def cmd(action="planner_status", **kw):
        return await call(hass, entry, action, user=hass_admin_user.id, **kw)

    try:
        view = await cmd("read_profiles")
        assert len(view["profiles"]) == 8
        name, profile = next((k, v) for k, v in view["profiles"].items() if not v["reason"])
        await cmd("save_profile", feature=name, scope=profile["scope"], values=profile["values"],
                  mode="off", revision=view["revision"])
        assert (await cmd("read_profiles"))["profiles"][name]["effective"] == "off"
        proposal = await cmd()
        assert proposal["entry"] == entry.entry_id and proposal["feedback"] == sensor
        assert proposal["room"] < proposal["setpoint"] and proposal["target"].startswith("climate.")
        ticket = proposal["ticket"]
        with monkeypatch.context() as patch:
            patch.setattr(runtime, "offer", ("expired", ticket, time.monotonic() - 1))
            await cmd("select_ask", ticket=ticket, error="stale_proposal")
        await cmd("decline", ticket=ticket)
        assert (await cmd())["reason"] == "declined" and not writes
        await cmd("select_ask", ticket=ticket, error="stale_proposal")
        runtime.offer = ("", "", 0)
        new = await cmd()
        assert new["ticket"] != ticket
        await cmd("select_ask", ticket=new["ticket"])
        assert (await cmd())["pending"] and len(writes) == 1
        for value in (proposal["requested"], proposal["baseline"]):
            for _ in range(2):
                freezer.tick(2)
                publish(value)
                await hass.async_block_till_done(wait_background_tasks=True)
            if value == proposal["requested"]:
                held = await cmd()
                assert held["state"] == "verified"
                assert "ticket" not in await call(hass, entry, "planner_status", user="other")
                await cmd("decline", ticket=held["ticket"])
                await cmd("ask_return", ticket=held["ticket"], error="stale_proposal")
                assert len(writes) == 1
                runtime.offer = ("", "", 0)
                await cmd("ask_return", ticket=(await cmd())["ticket"])
        assert len(writes) == 2 and (await cmd())["phase"] == "restored"
        assert hass.states.is_state("automation.nc1", "on")
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
