"""Simulated independent reporters through the registered HA transport."""
import asyncio
import json
import time
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.daikin_cycle_ml.native_acceptance import review, history, completed
from custom_components.daikin_cycle_ml.native_device import COMMAND, DOMAIN
from custom_components.daikin_cycle_ml.native_execution import FEATURE
from custom_components.daikin_cycle_ml.native_notification_center import NotificationCenter
from custom_components.daikin_cycle_ml.native_runtime import NativeRuntime
from custom_components.daikin_cycle_ml.planner_automation import async_register_planner_automation
from tests.test_1086_field_recovery import connect, disable, tick, ready, Owner
from tests.test_1086_live_routes import site, MILD, HOT, SUN
from tests.test_1086_live_provider import BUDGET, P12, V2, call, pilot


async def reporter(hass, tmp_path, freezer, name, mode="act"):
    s = await site(hass, tmp_path, freezer, name, mode)
    connect(s)
    ready(s, name)
    s.owner.proofs.clear()
    r = s.runtime
    r.lock = asyncio.Lock()
    r.journal = s.journal
    r.field_report = lambda *args: NativeRuntime.field_report(r, *args)
    entry = MockConfigEntry(domain=DOMAIN, entry_id="one")
    entry.add_to_hass(hass)
    entry.runtime_data = NS(control=NS(native=r))
    async_register_planner_automation(hass)
    hass.config.config_dir = str(tmp_path)
    return await wire(hass, tmp_path, s, name, entry.entry_id)


async def wire(hass, tmp_path, s, name, entry_id):
    handler, schema = hass.data["websocket_api"][COMMAND]
    s.key = Ed25519PrivateKey.generate()
    s.path = tmp_path / "daikin_cycle_ml_field.json"

    async def call(packet=None, error=None, key=None, active=True):
        conn = Mock(user=NS(is_admin=True, is_active=active))
        msg = dict(id=1, type=COMMAND, entry_id=entry_id, feature=name)
        if packet is not None:
            raw = packet if isinstance(packet, str) else json.dumps(packet)
            signature = (key or s.key).sign(b"DCM-device-v1\0" + raw.encode())
            msg.update(packet=raw, signature=signature.hex())
        handler(hass, conn, schema(msg))
        await hass.async_block_till_done(wait_background_tasks=True)
        assert not conn.async_handle_exception.called, conn.async_handle_exception.call_args
        if error:
            assert conn.send_error.call_args.args[-1] == error
            return
        assert not conn.send_error.called, conn.send_error.call_args
        return conn.send_result.call_args.args[-1]

    s.call = call
    s.scope = (await call())["scope"]
    s.pin = dict(scope=s.scope, public_key=s.key.public_key().public_bytes_raw().hex(),
                 expires=time.time()+300, reserve=100, continuity=True, independent=True, rollout=True,
                 local_restore=True, ram_only=name == HOT)
    s.save = lambda: s.path.write_text(json.dumps({s.scope["binding"]: s.pin}))

    async def packet(sequence, value=None, **kw):
        unit = {"switch":"state", "performance":"state", "quiet_mode":"state", "target":"°C", "offset":"K"}[s.scope["role"]]
        data = dict(channel=await call(), sequence=sequence, measured=time.time(), cached=False,
                    rows=[[unit, s.live.conditions.readings[0] if value is None else value]],
                    exclusive=True, permitted=True, reserve=120, disinfection_clear=True, settled=False,
                    release=False, rollback=False, curve_request="", last_sync=0)
        return {**data, **kw}

    s.packet = packet
    return s


@pytest.mark.parametrize("name,source,result", [(MILD,"bus_receive","Always on"),
                                               (HOT,"ram_readback",56), (SUN,"gateway_poll",2)])
async def test_independent_readback(hass, tmp_path, freezer, name, source, result):
    s = await reporter(hass, tmp_path, freezer, name)
    assert s.scope["source"] == source
    s.save()
    assert await s.call(await s.packet(1)) == {"received":1}
    assert await s.scan() == "fresh_reports_required"
    tick(s, freezer)
    await s.call(await s.packet(2))
    assert s.owner.field.samples[name].report.reserve == 100
    await disable(s)
    service = ("select","select_option") if name == MILD else ("number","set_value")
    calls = async_mock_service(hass,*service)
    freezer.tick(1)
    sent = time.time()
    assert await s.scan() == "sending"
    tick(s, freezer)
    s.publish([result])
    assert await s.scan() == "field_observation_changed"
    await s.call(await s.packet(3, result, measured=sent-.1))
    assert await s.scan() == "waiting_readback"
    tick(s, freezer)
    s.publish([result])
    await s.call(await s.packet(4, result))
    assert await s.scan() == "confirmed"
    assert len(calls) == 1


async def test_denials(hass, tmp_path, freezer):
    s = await reporter(hass, tmp_path, freezer, HOT)
    await s.call(error="unknown_installation", active=False)
    first = await s.packet(1)
    await s.call(first, "untrusted_route")
    s.save()
    await s.call('{"a":0,"a":1}', "duplicate_field")
    await s.call(first, "invalid_device_report", Ed25519PrivateKey.generate())
    await s.call(first)
    await s.call(first, "replayed_report")
    await s.call(await s.packet(2, drills={"stop": True}), "invalid_drills")
    await s.call(await s.packet(3), "stale_measurement")
    tick(s, freezer)
    await s.call(first, "wrong_channel")
    await s.call(await s.packet(4, cached=True), "invalid_report")
    await s.call(await s.packet(5, rows=[["K",51]]), "invalid_measurement")
    tick(s, freezer)
    await s.call(await s.packet(6, 53), "packet_mismatch")
    tick(s, freezer)
    s.pin["ram_only"] = False
    s.save()
    await s.call(await s.packet(7), "invalid_limits")
    tick(s, freezer)
    s.pin["ram_only"] = True
    s.save()
    await s.call(await s.packet(8))
    tick(s, freezer)
    await s.call(await s.packet(9, exclusive=False), "field_authority_missing")
    assert await s.scan() == "qualification_required"
    tick(s, freezer)
    await s.call(await s.packet(10))
    s.path.write_text("invalid")
    await s.call(error="untrusted_route", packet=await s.packet(12))
    assert not s.owner.field.samples
    s.save()
    tick(s, freezer)
    await s.call(await s.packet(11))
    s.path.unlink()
    # This fixture calls the production scan on a lightweight runtime. Give
    # it the same opt-out notification center as a fresh real installation.
    s.runtime.entry.options = {}
    s.runtime.notifications = NotificationCenter(s.runtime)
    # NativeRuntime.__init__ creates empty per-load discretionary Advice history.
    s.runtime._trim_advice = None
    s.runtime._trim_advice_pending = None
    await NativeRuntime.scan(s.runtime)
    assert not s.runtime.notifications.settings.enabled
    assert not s.runtime.notifications.view()
    assert not s.owner.field.samples


@pytest.mark.parametrize("name", [MILD, HOT, SUN])
async def test_signed_handoff_and_recovery(hass, tmp_path, freezer, name, monkeypatch):
    from dataclasses import replace
    s = await reporter(hass, tmp_path, freezer, name)
    # Executor threads do not inherit the fixture clock.
    from custom_components.daikin_cycle_ml import native_fleet
    monkeypatch.setattr(native_fleet, "time", NS(time=Mock(return_value=time.time())))
    owner = Owner(s)
    s.owner.field.owners[s.scope["binding"]] = owner
    s.pin["retirement"] = True
    s.pin["field_since"] = time.time()-2
    backend = s.scope["backend"]

    async def retirement():
        return (await review(s.runtime))["backends"][backend]["removal"]
    s.save()
    await s.call(await s.packet(1))
    tick(s, freezer)
    await s.call(await s.packet(2, meter_windows=[{}]))
    assert (await review(s.runtime))["backends"][backend]["attribution"][name]["matched"] == 0
    assert (await retirement())["status"] == "NO-GO"
    await disable(s, owner)
    del s.owner.field.owners[s.scope["binding"]]
    assert await s.scan() == "configuration_owner_changed"
    assert not owner.operations
    s.owner.field.owners[s.scope["binding"]] = owner
    assert await s.scan() == "deleting"
    assert await s.scan() == "removed"
    tick(s, freezer)
    await s.call(await s.packet(3, rollback=True, permitted=False, meter_windows=[{}]))
    assert "attribution" not in (await review(s.runtime))["backends"][backend]
    assert await s.scan() == "recreating"
    assert await s.scan() == "handback_pending"
    calls = async_mock_service(hass, "automation", "turn_on")
    assert await s.scan() == "enabling"
    s.legacy("on")
    owner.doc = replace(owner.doc, state="enabled")
    assert await s.scan() == "restored"
    assert len(calls) == 1 and len(owner.operations) == 2
    tick(s, freezer)
    await s.call(await s.packet(4, drills={"edit_refused": s.pin["field_since"]}))
    assert (await retirement())["missing"] == ["edit_refused"]
    tick(s, freezer)
    await s.call(await s.packet(5, drills={"edit_refused": time.time()}))
    assert (await retirement())["status"] == "GO"
    del s.owner.field.owners[s.scope["binding"]]
    assert (await retirement())["missing"] == ["owner"]
    if name != SUN:
        # A fresh pair cannot import handback proof obtained under another
        # policy, even when the owner, route and current device are unchanged.
        s.owner.field.owners[s.scope["binding"]] = owner
        s.pin["reserve"] = 99
        s.save()
        for seq in (6, 7):
            tick(s, freezer)
            await s.call(await s.packet(seq, drills={"edit_refused": time.time()}))
        assert (await retirement())["missing"] == ["recovery"]
        assert len(calls) == 1 and len(owner.operations) == 2
    if name == SUN:
        from custom_components.daikin_cycle_ml import native_acceptance
        s.owner.field.owners[s.scope["binding"]] = owner
        expires = (await retirement())["expires"]
        freezer.tick(expires - time.time() - 0.5)
        run = hass.async_add_executor_job

        async def delayed(fn, *args):
            result = await run(fn, *args)
            if fn is native_acceptance.recovery:
                freezer.tick(0.5)
            return result

        monkeypatch.setattr(hass, "async_add_executor_job", delayed)
        checked = await review(s.runtime)
        assert checked["checked"] == expires
        group = checked["backends"][backend]
        assert group["trials"][name] == {"missing": ["invalid_window"]}
        for gate in (group["originals"][name], group["removal"]):
            assert gate["status"] == "NO-GO" and gate["missing"] == ["invalid_window"]


async def _signed_pilot(hass, tmp_path, monkeypatch, freezer, backend, mode):
    """Advance signed device timestamps without jumping asyncio deadlines."""
    from tests import loop_clock

    monkeypatch.setattr(hass.loop, "time", loop_clock.moving())
    return await pilot(hass, tmp_path, monkeypatch, freezer, backend, mode)


async def check_signed_trim(hass, tmp_path, monkeypatch, freezer, hass_admin_user, backend, mode, signal):
    entry, runtime, sensor, publish, writes, gate = await _signed_pilot(hass, tmp_path, monkeypatch, freezer, backend, mode)
    try:
        if backend != P12:
            er.async_get(hass).async_update_entity(sensor, translation_key=(
                "lwt_target_feedback" if backend == V2 else "leaving_water_offset"))
        runtime.schedule()
        await hass.async_block_till_done(wait_background_tasks=True)
        s = await wire(hass, tmp_path, NS(), FEATURE, entry.entry_id)
        s.pin["ram_only"] = backend == V2
        s.pin["expires"] = time.time() + 5000
        s.pin["field_since"] = time.time()
        async def panel():
            data = await call(hass, entry, "field_status", user=hass_admin_user.id)
            assert data["entry"] == entry.entry_id and len(data["backends"]) == 3
            assert "public_key" not in str(data) and sensor not in str(data)
            return data["backends"][backend]

        assert (await panel())["supervised"]["status"] == "NO-GO"
        s.save()
        view = runtime.status["commissioning"]
        baseline = view["baseline"]

        async def sample(seq, value, **flags):
            freezer.tick(2)
            publish(value)
            await hass.async_block_till_done(wait_background_tasks=True)
            await s.call(await s.packet(seq, value, **flags))

        async def command(action, error=None):
            await call(hass, entry, action, ticket=view["ticket"], user=hass_admin_user.id, error=error)

        await sample(1, baseline)
        await command("select_" + mode, "waiting_for_independent_report")
        assert not writes
        s.path.write_text("invalid")
        await command("select_" + mode, "invalid_policy")
        s.save()
        await sample(2, baseline)
        await sample(3, baseline)
        check = await panel()
        assert check["supervised"]["status"] == "GO", check
        assert check["autonomous"]["status"] == "NO-GO" and not writes
        await command("select_" + mode)
        assert (await panel())["supervised"]["missing"] == ["pending"]
        assert len(writes) == 1, runtime.status
        wanted = runtime.provider.wanted.magnitude
        await sample(4, wanted)
        await sample(5, wanted)
        assert runtime.status["commissioning"]["state"] == "verified", runtime.status
        if mode == "ask":
            await sample(6, wanted, release=True)
            assert len(writes) == 1
            view = runtime.status["commissioning"]
            await command("ask_return")
        elif signal == "release":
            await sample(6, wanted, release=True)
            assert not json.loads((await runtime.journal.read()).autonomy)["stopping"]
        else:
            await sample(6, wanted, rollback=True, permitted=False)
            assert len(writes) == 1
            assert json.loads((await runtime.journal.read()).autonomy)["stopping"]
            await sample(7, wanted, rollback=True)
        assert len(writes) == 2, runtime.status
        await sample(8, baseline, reserve=0)
        await sample(9, baseline, reserve=0)
        assert len(writes) == 2
        if mode == "act" and signal == "release":
            first = runtime.provider.token
            cycle = runtime.provider.cycle()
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
            await sample(10, baseline)
            assert len(writes) == 2
            await sample(11, baseline)
            assert len(writes) == 3 and runtime.provider.token != first, runtime.status.get("reason")
            await sample(12, wanted)
            await sample(13, wanted)
            assert runtime.status["phase"] == "held"
            await sample(14, wanted, release=True)
            await sample(15, baseline)
            await sample(16, baseline)
            # Let the observed bridge changes age out. Keep the room in the deadband.
            freezer.tick(1801)
            await hass.async_block_till_done(wait_background_tasks=True)
            publish(baseline)
            await hass.async_block_till_done(wait_background_tasks=True)
            attrs = dict(cycle.attributes)
            attrs["automation"] = dict(attrs["automation"], room_c=21)
            hass.states.async_set(cycle.entity_id, cycle.state, attrs)
            entry.runtime_data.data.last_sample_ts = entry.runtime_data.data.last_success_ts = time.time()
            hass.states.async_set(BUDGET, "80")
            await runtime.tracker._on_hold_check()
            drills = {k: time.time() for k in ("override", "outage", "restart", "stop")}
            await sample(17, baseline)
            await sample(18, baseline, drills=drills)
            assert "stale" in (await panel())["autonomous"]["missing"]
            drills["stale"] = time.time()
            await sample(19, baseline, drills=drills)
            check = await panel()
            assert check["autonomous"]["status"] == "GO", check
            assert check["autonomous"]["cycles"] == 2
            events = check["autonomous"]["events"]
            assert len(events) == 2
            assert all(e["proposal"] and 0 < e["applied_at"] < e["measured"]
                       and e["before"] == e["restored"] != e["requested"] for e in events)
            from tests.test_1355_attribution import windows
            await sample(20, baseline, drills=drills, meter_windows=windows(events[0]["applied_at"]))
            result = (await panel())["attribution"][FEATURE]
            assert result["matched"] == 1 and result["estimated_cost_saved"] == .06, result
            s.path.unlink()
            assert (await panel())["autonomous"]["status"] == "NO-GO"
            await command("stop_unattended")
            assert len(writes) == 4
        assert not (await runtime.journal.read()).autonomy
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


def gateway(hass, s):
    from scripts.native_device_reporter import Reporter

    class Relay:
        async def send_json(self, msg):
            self.msg = msg

        async def receive_json(self):
            handler, schema = hass.data["websocket_api"][COMMAND]
            conn = Mock(user=NS(is_admin=True, is_active=True))
            handler(hass, conn, schema(self.msg))
            await hass.async_block_till_done(wait_background_tasks=True)
            return dict(id=self.msg["id"], type="result", success=True, result=conn.send_result.call_args.args[-1])

    return Reporter(Relay(), s.scope, s.key)


@pytest.mark.parametrize("name", [MILD, HOT, SUN])
async def test_gateway_sender(hass, tmp_path, freezer, name):
    s = await reporter(hass, tmp_path, freezer, name)
    s.save()

    client = gateway(hass, s)
    event = await s.packet(1)
    del event["channel"]
    event.update(binding=s.scope["binding"], source=s.scope["source"])
    with pytest.raises(ValueError):
        await client.publish(dict(event, cached=True))
    with pytest.raises(ValueError, match="untrusted"):
        await client.publish(dict(event, drills={"restart": time.time()}))
    binding = s.scope["binding"]
    now = time.time()
    with pytest.raises(ValueError, match="invalid incident"):
        client.observe_incident("other", "stop", now)
    with pytest.raises(ValueError, match="unmatched"):
        client.observe_incident(binding, "restart", now, resolved=True, safe=True)
    for kind in ("stop", "outage", "override", "restart", "edit_refused"):
        client.observe_incident(binding, kind, now-2)
        client.observe_incident(binding, kind, now-1, resolved=True, safe=kind != "outage")
    client.observe_incident(binding, "override", now)
    assert await client.publish(event) == {"received": 1}
    received = dict(s.owner.field.samples[name].report.drills)
    assert received == {"stop": now-1, "restart": now-1, "edit_refused": now-1}
    assert await s.scan() == "fresh_reports_required"


@pytest.mark.parametrize("name", [MILD, HOT, SUN])
async def test_failed_adjustment_is_latched(hass, tmp_path, freezer, name):
    s = await reporter(hass, tmp_path, freezer, name)
    s.save()
    await s.call(await s.packet(1))
    tick(s, freezer)
    await s.call(await s.packet(2))
    await disable(s)
    service = ("select","select_option") if name == MILD else ("number","set_value")
    writes = async_mock_service(hass, *service)
    assert await s.scan() == "sending"
    tick(s, freezer)
    await s.call(await s.packet(3))
    assert await s.scan() == "recovery"
    tick(s, freezer)
    await s.call(await s.packet(4))
    assert await s.scan() == "recovery_required"
    assert len(writes) == 1


async def check_supervised_signed_trial(hass, tmp_path, monkeypatch, freezer, backend, mode):
    entry, runtime, sensor, publish, writes, _ = await _signed_pilot(hass, tmp_path, monkeypatch, freezer, backend, mode)
    try:
        info = await call(hass, entry, "review", feedback=sensor)
        s = await wire(hass, tmp_path, NS(), FEATURE, entry.entry_id)
        s.pin["ram_only"] = backend == V2
        s.save()
        before, wanted = info["original"], info["requested"]

        async def send(action, value, **kw):
            await call(hass, entry, action, ticket=info["ticket"], measured=value, **kw)

        async def reading(seq, value, **kw):
            freezer.tick(2)
            publish(value)
            await hass.async_block_till_done(wait_background_tasks=True)
            await s.call(await s.packet(seq, value, **kw))

        await reading(1, before)
        await reading(2, before, release=True)
        await send("approve_" + mode, before, verified_pairing_and_limits=True, error="waiting_for_independent_report")
        assert not writes
        await reading(3, before)
        await send("approve_" + mode, before, verified_pairing_and_limits=True)
        assert len(writes) == 1
        freezer.tick(2)
        publish(wanted)
        await send("confirm_adjustment", wanted, error="waiting_for_independent_report")
        await reading(4, wanted, reserve=1)
        await send("confirm_adjustment", wanted)
        await send("restore", wanted)
        assert len(writes) == 2
        await reading(5, before, reserve=0)
        await send("confirm_return", before)
        assert runtime.status["phase"] == "restored" and len(writes) == 2
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


async def test_cycle_evidence_is_bounded_and_scoped(hass, tmp_path, freezer):
    from unittest.mock import AsyncMock
    from custom_components.daikin_cycle_ml.native_journal import Record
    from custom_components.daikin_cycle_ml.native_provider import Blocked

    s = await reporter(hass, tmp_path, freezer, HOT)
    for n in range(12):
        await hass.async_add_executor_job(history, s.journal, "a", {"revision": n})
    rows = await hass.async_add_executor_job(history, s.journal, "a", {"revision": 11})
    assert [r["revision"] for r in rows] == list(range(2, 12))
    assert not await hass.async_add_executor_job(history, s.journal, "b")
    row = Record("one", "original", command=json.dumps(dict(before=1, wanted=2, unit="K")))
    field = s.owner.field
    runtime = NS(live=s.owner, provider=NS(signed_trial=False), journal=s.journal,
                 hass=NS(async_add_executor_job=AsyncMock(side_effect=OSError)))
    await completed(runtime, row)
    runtime.hass.async_add_executor_job.assert_not_called()
    runtime.provider.signed_trial = True
    field.samples[FEATURE] = NS(report=NS(measured=1, readings=(1,)))
    field.pins[FEATURE] = "route", "pin"
    await completed(runtime, row)
    assert field.audit_failed
    s.runtime.current = lambda: False
    with pytest.raises(Blocked, match="runtime_offline"):
        await review(s.runtime)


async def test_unqualified_and_local_only_routes(hass, tmp_path, freezer):
    s = await reporter(hass, tmp_path, freezer, HOT)
    s.owner.routes["local"] = NS(backend="ha")
    s.save()
    assert (await review(s.runtime))["backends"]["espaltherma_v2"]["removal"]["missing"] == ["reports"]
    await s.call(await s.packet(1))
    tick(s, freezer)
    await s.call(await s.packet(2))
    assert (await review(s.runtime))["backends"]["espaltherma_v2"]["removal"]["missing"] == ["invalid_window"]


def test_single_registry_owner_takes_precedence():
    from custom_components.daikin_cycle_ml.native_trim_discovery import device_belongs_to

    device = NS(config_entries={"old"})
    assert device_belongs_to(device, "old")
    device.config_entry_id = "current"
    assert device_belongs_to(device, "current")
    assert not device_belongs_to(device, "old")
