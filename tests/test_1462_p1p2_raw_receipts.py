"""Fresh independent bus receipts and Ed25519 gateway must agree, never write."""
from __future__ import annotations

import json
import time
from dataclasses import replace
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from homeassistant.components.mqtt.client import MQTT
from pytest_homeassistant_custom_component.common import async_fire_mqtt_message

from custom_components.daikin_cycle_ml import native_p1p2_receipts as receipts
from custom_components.daikin_cycle_ml.native_device import ingest
from custom_components.daikin_cycle_ml.native_live import Live
from custom_components.daikin_cycle_ml.native_profiles import SUN
from custom_components.daikin_cycle_ml.native_provider import Blocked
from custom_components.daikin_cycle_ml.native_routes import Route, observe, route_budget
from tests.test_1461_p1p2_review import attach_receipts, confirm, site
from tests.test_1462_p1p2_gateway import mqtt_frame

TOPIC = "P1P2/R/P1P2MQTT/fixture"


def frame(stamp, **kwargs):
    message = mqtt_frame(stamp, topic=TOPIC, **kwargs)
    return message.payload.decode()


def test_independent_decoder_rejects_bad_envelopes_crc_and_ambiguous_time():
    stamp = 1798000000
    tz = ZoneInfo("UTC")
    payload = frame(stamp, offset=0x13)
    assert receipts.decode(payload, tz, stamp) == ("offset", receipts.Receipt(stamp, -3))
    assert receipts.decode(payload.replace("R", "R ", 1), tz, stamp) == ("offset", receipts.Receipt(stamp, -3))
    assert receipts.decode(frame(stamp, budget=95), tz, stamp) == ("budget", receipts.Receipt(stamp, 95))
    for value in (payload[:-2] + ("00" if payload[-2:] != "00" else "01"),
                  payload.replace(" T ", " D "), payload[1:], "R ESPuptime 10 T 1.0: 0000",
                  payload[:-1], payload + "0", "R" * 1025, frame(stamp, budget=255),
                  frame(stamp, offset=15)):
        assert receipts.decode(value, tz, stamp) is None
    assert receipts.decode(payload, tz, stamp+31) is None
    # #1464: the bridge clock may lead HA by up to SKEW seconds (as the preflight allows), not more.
    assert receipts.decode(payload, tz, stamp-receipts.SKEW) is not None
    assert receipts.decode(payload, tz, stamp-receipts.SKEW-1) is None
    assert receipts.decode(payload.replace(payload[1:20], "2026-10-25 02:30:00"), ZoneInfo("Europe/Brussels"), stamp) is None


async def test_real_ha_raw_subscription_and_signed_gateway_cross_check(
    hass, mqtt_mock_entry, mock_hass_config, monkeypatch, freezer,
):
    monkeypatch.setattr(MQTT, "_async_start_misc_periodic", lambda _self: None)
    await mqtt_mock_entry()
    await hass.config.async_set_time_zone("UTC")
    (mqtt_entry,) = hass.config_entries.async_entries("mqtt")
    runtime = None
    try:
        s = site(hass, mqtt_entry)
        pair = await confirm(hass, s)
        runtime = NS(hass=hass, entry=s.entry, current=lambda: True, schedule=lambda: None,
                     generation="fresh", live=Live())
        runtime.field_report = lambda name, report, owner: runtime.live.field.receive(runtime, name, report, owner)
        route = Route("p1p2", "offset", (s.target,), (s.readback,), s.budget, "feature-binding", True, pair.binding)
        runtime.live.routes[SUN] = route
        runtime.live.field.roles[SUN] = "native." + SUN, "act"
        with pytest.raises(Blocked, match="p1p2_receipt_unavailable"):
            observe(hass, route, time.time())
        await receipts.synchronize(runtime)
        rx = runtime.raw_p1p2
        assert rx.topic == TOPIC
        await receipts.synchronize(runtime)
        assert runtime.raw_p1p2 is rx
        freezer.tick(121)
        old = hass.states.get(s.readback).last_reported
        old_budget = hass.states.get(s.budget).last_reported

        async def send(*, offset=0, budget=100, retain=False):
            freezer.tick(2)
            stamp = int(time.time())
            for kwargs in ({"budget": budget}, {"offset": offset}):
                async_fire_mqtt_message(hass, TOPIC, frame(stamp, **kwargs), qos=0, retain=retain)
            await hass.async_block_till_done()
            return stamp

        await send(retain=True)
        with pytest.raises(Blocked, match="p1p2_receipt_stale"):
            observe(hass, route, time.time())
        measured = await send()
        assert observe(hass, route, time.time()) == ((0.0,), measured)
        assert route_budget(hass, route, time.time()) == 100
        assert hass.states.get(s.readback).last_reported == old
        assert hass.states.get(s.budget).last_reported == old_budget
        # A local receipt is observation, not an authority or a signed report.
        assert runtime.live.field.samples == {}
        key = Ed25519PrivateKey.generate()
        scope = ingest(runtime, SUN, {}, {})["scope"]
        pin = dict(scope=scope, public_key=key.public_key().public_bytes_raw().hex(),
                   expires=time.time()+300, reserve=100, continuity=True, independent=True,
                   rollout=True, local_restore=True)

        def sign(stamp, seq, reserve=100, value=0, signing_key=key):
            packet = dict(channel=ingest(runtime, SUN, {}, {}), sequence=seq, measured=stamp,
                          rows=[["K", value]], reserve=reserve, exclusive=True, permitted=True,
                          disinfection_clear=True, settled=True, release=False, rollback=False,
                          curve_request="", last_sync=0, cached=False)
            raw = json.dumps(packet)
            return dict(packet=raw, signature=signing_key.sign(b"DCM-device-v1\0" + raw.encode()).hex())

        pins = {route.binding: pin}
        ingest(runtime, SUN, sign(measured, 1), pins)
        assert not runtime.live.field.samples[SUN].repeated
        measured = await send()
        ingest(runtime, SUN, sign(measured, 2), pins)
        assert runtime.live.field.samples[SUN].repeated
        # A fresh signature cannot lie about the bus receipt or the write budget.
        measured = await send()
        with pytest.raises(Blocked, match="p1p2_signed_receipt_mismatch"):
            ingest(runtime, SUN, sign(measured, 3, reserve=99), pins)
        # #1464: refused, but a frame the two sides have not both seen yet is
        # "not caught up", not a contradiction: the current sample stays.
        assert runtime.live.field.samples[SUN].repeated
        measured = await send()
        with pytest.raises(Blocked, match="p1p2_signed_receipt_mismatch"):
            ingest(runtime, SUN, sign(measured-1, 4), pins)
        assert runtime.live.field.samples[SUN].repeated   # #1464: same, for an offset frame
        # Decoded mismatch blocks even with new CRC-valid raw measurement.
        hass.states.async_set(s.budget, "99")
        with pytest.raises(Blocked, match="p1p2_receipt_disagrees"):
            observe(hass, route, time.time())
        hass.states.async_set(s.budget, "100")
        await send()
        rx.connection(False)
        with pytest.raises(Blocked, match="p1p2_receipt_unavailable"):
            observe(hass, route, time.time())
        from custom_components.daikin_cycle_ml.native_p1p2 import diagnostic
        assert diagnostic(hass, pair) == {
            "feedback_age_s": None, "budget_age_s": None,
            "blockers": ["p1p2_raw_receipts_unavailable"],
            "max_age_s": 30, "requires_independent_gateway": True,
        }
        rx.connection(True)
        with pytest.raises(Blocked, match="p1p2_receipt_stale"):
            observe(hass, route, time.time())
        await send()
        assert observe(hass, route, time.time())[0] == (0.0,)
        freezer.tick(31)
        with pytest.raises(Blocked, match="p1p2_receipt_stale"):
            observe(hass, route, time.time())
        await administer_remove(hass, s)
        await receipts.synchronize(runtime)
        assert runtime.raw_p1p2 is None and rx.closed
        with pytest.raises(Blocked, match="p1p2_receipt_unavailable"):
            observe(hass, route, time.time())
    finally:
        if runtime is not None:
            receipts.close(runtime)
        await hass.config_entries.async_unload(mqtt_entry.entry_id)
        await hass.async_block_till_done()


async def administer_remove(hass, s):
    from custom_components.daikin_cycle_ml.native_pairing import administer

    await administer(hass, s.entry, "admin", {"action": "remove", **s.pick})


async def test_conflicting_replay_different_bridge_and_user_state_fail_closed(hass, freezer, monkeypatch):
    s = site(hass)
    pair = await confirm(hass, s)
    report = attach_receipts(hass, s, monkeypatch, freezer)
    rx = receipts.registered(hass, pair.binding)
    route = Route("p1p2", "offset", (s.target,), (s.readback,), s.budget, "feature-bound", True, pair.binding)
    stamp = int(time.time())
    raw = frame(stamp, offset=1)
    for qos, topic, retained in ((1, TOPIC, False), (0, TOPIC+"/other", False), (0, TOPIC, True)):
        rx.receive(NS(topic=topic, subscribed_topic=topic, qos=qos, retain=retained, payload=raw))
    assert observe(hass, route, time.time())[0] == (0.0,)
    rx.receive(NS(topic=TOPIC, subscribed_topic=TOPIC, qos=0, retain=False, payload=raw))
    rx.receive(NS(topic=TOPIC, subscribed_topic=TOPIC, qos=0, retain=False, payload=frame(stamp, offset=0)))
    with pytest.raises(Blocked, match="p1p2_receipt_stale"):
        observe(hass, route, time.time())
    report()
    with pytest.raises(Blocked, match="p1p2_receipt_binding_changed"):
        observe(hass, replace(route, budget="number.foreign"), time.time())
    from homeassistant.core import Context
    hass.states.async_set(s.readback, "0", {"unit_of_measurement": "°C"}, context=Context(user_id="operator"))
    # HA does not rewrite a same-value/same-attrs state unless force_update.
    hass.states.async_set(s.readback, "1", {"unit_of_measurement": "°C"}, context=Context(user_id="operator"))
    with pytest.raises(Blocked, match="untrusted_feedback"):
        observe(hass, route, time.time())


def test_post_command_repetition_requires_two_actual_new_same_value_bus_reports():
    from datetime import UTC, datetime
    from homeassistant.core import Context
    from custom_components.daikin_cycle_ml.native_provider import Provider

    state = NS(last_changed=datetime.fromtimestamp(100, UTC), context=Context(), attributes={})
    reading = receipts.Reading(receipts.Receipt(103, 1), receipts.Receipt(102, 95), receipts.Receipt(101, 1))
    provider = NS(raw_reading=lambda: reading, sent_at=99, context_id="command")
    assert Provider.repeated_reading(provider, state)
    for older in (None, receipts.Receipt(99, 1), receipts.Receipt(101, 2)):
        reading = replace(reading, previous=older)
        assert not Provider.repeated_reading(provider, state)
    reading = replace(reading, previous=receipts.Receipt(102, 1))
    state.attributes["retained"] = True
    assert not Provider.repeated_reading(provider, state)
    state.attributes.clear()
    state.context = Context(user_id="operator")
    assert not Provider.repeated_reading(provider, state)


def test_decoder_rejects_nonexistent_invalid_clock_and_short_frames():
    payload = frame(1798000000)
    for clock in ("2026-03-29 02:30:00", "2026-02-31 00:00:00"):
        assert receipts.decode(payload.replace(payload[1:20], clock), ZoneInfo("Europe/Brussels"), 1798000000) is None
    assert receipts.decode(payload.rsplit(" ", 1)[0] + " 0000", ZoneInfo("UTC"), 1798000000) is None


async def test_receiver_pre_generation_replay_and_budget_conflict(hass, freezer, monkeypatch):
    s = site(hass)
    pair = await confirm(hass, s)
    report = attach_receipts(hass, s, monkeypatch, freezer)
    rx = receipts.registered(hass, pair.binding)
    route = Route("p1p2", "offset", (s.target,), (s.readback,), s.budget, "feature-bound", True, pair.binding)

    def send(payload):
        rx.receive(NS(topic=TOPIC, subscribed_topic=TOPIC, qos=0, retain=False, payload=payload))

    send("nonsense")
    send(frame(int(rx.floor), budget=99))
    stamp = int(time.time())
    report()
    send(frame(stamp, budget=99))  # older than latest; must not modify the budget
    assert route_budget(hass, route, time.time()) == 100
    send(frame(int(time.time()), budget=99))
    with pytest.raises(Blocked, match="p1p2_receipt_stale"):
        observe(hass, route, time.time())
    report()
    assert route_budget(hass, route, time.time()) == 100
    # Closing a stale generation never deletes a newer registration.
    replacement = NS()
    runtime = NS(hass=hass, raw_p1p2=rx)
    hass.data[receipts.KEY][pair.binding] = replacement
    receipts.close(runtime)
    assert rx.closed and hass.data[receipts.KEY][pair.binding] is replacement
    rx.connection(True)
    send(frame(int(time.time()), budget=100))
    assert rx.closed and not rx.receipts


async def test_subscribe_failure_unavailable_retry_and_invalid_timezone(hass, monkeypatch):
    from homeassistant.exceptions import HomeAssistantError

    s = site(hass)
    pair = await confirm(hass, s)
    runtime = NS(hass=hass, entry=s.entry, current=lambda: True, schedule=lambda: None)
    cleanups = []
    monkeypatch.setattr(receipts.mqtt, "async_subscribe_connection_status", lambda *_: lambda: cleanups.append("status"))

    async def unavailable(*_, **__):
        raise HomeAssistantError("mqtt unavailable")

    monkeypatch.setattr(receipts.mqtt, "async_subscribe", unavailable)
    await receipts.synchronize(runtime)
    first = runtime.raw_p1p2
    assert not first.connected and not first.unsub and cleanups == ["status"]
    with pytest.raises(Blocked, match="p1p2_receipt_unavailable"):
        receipts.observation(hass, pair.binding, pair.target, pair.feedback, pair.budget, time.time())
    await receipts.synchronize(runtime)
    assert first.closed and runtime.raw_p1p2 is not first
    monkeypatch.setattr(hass.config, "time_zone", "Invalid/Zone")
    # #1464: a broken P1/P2 setup blocks only that route; the scan goes on.
    await receipts.synchronize(runtime)
    assert runtime.raw_p1p2 is None and not hass.data[receipts.KEY]
    assert runtime.raw_p1p2_blocker == "p1p2_review_invalid"
