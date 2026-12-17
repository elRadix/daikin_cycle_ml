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

from custom_components.daikin_cycle_ml.native_device import COMMAND, DOMAIN
from custom_components.daikin_cycle_ml.native_execution import FEATURE
from custom_components.daikin_cycle_ml.native_runtime import NativeRuntime
from custom_components.daikin_cycle_ml.planner_automation import async_register_planner_automation
from tests.test_1086_field_recovery import connect, disable, tick, ready, Owner
from tests.test_1086_live_routes import site, MILD, HOT, SUN
from tests.test_1086_live_provider import BUDGET, P12, V2, call, pilot, blueprint, real_reload  # noqa: F401


async def reporter(hass, tmp_path, freezer, name):
    s = await site(hass, tmp_path, freezer, name)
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
        unit = {"quiet_mode":"state", "target":"°C", "offset":"K"}[s.scope["role"]]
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
    await s.call(await s.packet(2), "stale_measurement")
    tick(s, freezer)
    await s.call(first, "wrong_channel")
    await s.call(await s.packet(3, cached=True), "invalid_report")
    await s.call(await s.packet(4, rows=[["K",51]]), "invalid_measurement")
    tick(s, freezer)
    await s.call(await s.packet(5, 53), "packet_mismatch")
    tick(s, freezer)
    s.pin["ram_only"] = False
    s.save()
    await s.call(await s.packet(6), "invalid_limits")
    tick(s, freezer)
    s.pin["ram_only"] = True
    s.save()
    await s.call(await s.packet(7))
    tick(s, freezer)
    await s.call(await s.packet(8, exclusive=False), "field_authority_missing")
    assert await s.scan() == "qualification_required"
    tick(s, freezer)
    await s.call(await s.packet(9))
    s.path.write_text("invalid")
    await s.call(error="untrusted_route", packet=await s.packet(10))
    assert not s.owner.field.samples
    s.save()
    tick(s, freezer)
    await s.call(await s.packet(11))
    s.path.unlink()
    await NativeRuntime.scan(s.runtime)
    assert not s.owner.field.samples


@pytest.mark.parametrize("name", [MILD, HOT, SUN])
async def test_signed_handoff_and_recovery(hass, tmp_path, freezer, name):
    from dataclasses import replace
    s = await reporter(hass, tmp_path, freezer, name)
    owner = Owner(s)
    s.owner.field.owners[s.scope["binding"]] = owner
    s.pin["retirement"] = True
    s.save()
    await s.call(await s.packet(1))
    tick(s, freezer)
    await s.call(await s.packet(2))
    await disable(s, owner)
    del s.owner.field.owners[s.scope["binding"]]
    assert await s.scan() == "configuration_owner_changed"
    assert not owner.operations
    s.owner.field.owners[s.scope["binding"]] = owner
    assert await s.scan() == "deleting"
    assert await s.scan() == "removed"
    tick(s, freezer)
    await s.call(await s.packet(3, rollback=True, permitted=False))
    assert await s.scan() == "recreating"
    assert await s.scan() == "handback_pending"
    calls = async_mock_service(hass, "automation", "turn_on")
    assert await s.scan() == "enabling"
    s.legacy("on")
    owner.doc = replace(owner.doc, state="enabled")
    assert await s.scan() == "restored"
    assert len(calls) == 1 and len(owner.operations) == 2


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("backend", [P12, V2, "onecta"])
@pytest.mark.parametrize("mode,signal", [("act", "release"), ("act", "rollback"), ("ask", "release")])
async def test_trim(hass, tmp_path, monkeypatch, freezer, hass_admin_user, backend, mode, signal):
    entry, runtime, sensor, publish, writes, gate = await pilot(hass, tmp_path, monkeypatch, freezer, backend, mode)
    try:
        if backend != P12:
            er.async_get(hass).async_update_entity(sensor, translation_key=(
                "lwt_target_feedback" if backend == V2 else "leaving_water_offset"))
        runtime.schedule()
        await hass.async_block_till_done(wait_background_tasks=True)
        s = await wire(hass, tmp_path, NS(), FEATURE, entry.entry_id)
        s.pin["ram_only"] = backend == V2
        s.pin["expires"] = time.time() + 3600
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
        await command("select_" + mode)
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
            await command("stop_unattended")
            await sample(14, baseline)
            await sample(15, baseline)
            assert len(writes) == 4
        assert not (await runtime.journal.read()).autonomy
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("name", [MILD, HOT, SUN])
async def test_gateway_sender(hass, tmp_path, freezer, name):
    from scripts.native_device_reporter import Reporter
    s = await reporter(hass, tmp_path, freezer, name)
    s.save()

    class Relay:
        async def send_json(self, msg):
            self.msg = msg

        async def receive_json(self):
            handler, schema = hass.data["websocket_api"][COMMAND]
            conn = Mock(user=NS(is_admin=True, is_active=True))
            handler(hass, conn, schema(self.msg))
            await hass.async_block_till_done(wait_background_tasks=True)
            return dict(id=self.msg["id"], type="result", success=True, result=conn.send_result.call_args.args[-1])

    client = Reporter(Relay(), s.scope, s.key)
    event = await s.packet(1)
    del event["channel"]
    event.update(binding=s.scope["binding"], source=s.scope["source"])
    with pytest.raises(ValueError):
        await client.publish(dict(event, cached=True))
    assert await client.publish(event) == {"received": 1}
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


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("backend", [P12, V2, "onecta"])
@pytest.mark.parametrize("mode", ["ask", "act"])
async def test_supervised_signed_trial(hass, tmp_path, monkeypatch, freezer, backend, mode):
    entry, runtime, sensor, publish, writes, _ = await pilot(hass, tmp_path, monkeypatch, freezer, backend, mode)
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
