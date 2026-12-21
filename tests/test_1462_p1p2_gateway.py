"""Independent P1/P2 offset reports, not HA state echoes or simulated authority."""
import asyncio
import json
import time
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from scripts import p1p2_gateway as gateway
from scripts.native_device_reporter import Reporter
from scripts.p1p2_preflight import crc8

TOPIC = "P1P2/R/P1P2MQTT/bridge0"
NOW = 1_798_000_000
SCOPE = dict(version=1, entry="test", feature="solar_boost", binding="reviewed-binding",
             instance="native.test", mode="act", backend="p1p2", role="offset",
             targets=["climate.offset"], sensors=["sensor.deviation"], source="bus_receive")


def mqtt_frame(stamp, *, offset=0, budget=None, retain=False, dup=False, topic=TOPIC):
    if budget is None:
        raw = bytes.fromhex("000014") + bytes(8) + bytes([offset]) + bytes(6)
        kind = "T  0.041:"
    else:
        raw = bytes.fromhex("00000F0000") + bytes([budget]) + bytes(17)
        kind = "P"
    frame = (raw + bytes([crc8(raw)])).hex().upper()
    wall = datetime.fromtimestamp(stamp, UTC).strftime("%Y-%m-%d %H:%M:%S")
    return SimpleNamespace(topic=topic, retain=retain, dup=dup, payload=f"R{wall} {kind} {frame}".encode())


class Relay:
    def __init__(self, key):
        self.key = key
        self.packets = []
        self.observed = None

    async def send_json(self, msg):
        self.msg = msg

    async def receive_json(self):
        channel = dict(scope=SCOPE, generation="test", observed=int(time.time()) if self.observed is None else self.observed)
        if "packet" in self.msg:
            raw = self.msg["packet"]
            self.key.public_key().verify(bytes.fromhex(self.msg["signature"]), b"DCM-device-v1\0" + raw.encode())
            packet = json.loads(raw)
            assert packet["channel"] == channel
            self.packets.append(packet)
            channel = dict(received=packet["sequence"])
        return dict(id=self.msg["id"], type="result", success=True, result=channel)


def make(monkeypatch, *, facts=None):
    clock = [NOW]
    monkeypatch.setattr(gateway.time, "time", lambda: clock[0])
    key = Ed25519PrivateKey.generate()
    relay = Relay(key)
    reporter = Reporter(relay, SCOPE, key)
    if facts is None:
        def facts():
            return gateway.AuthorityEvidence(SCOPE["binding"], clock[0], True, True, True, True)
    receiver = gateway.OffsetGateway(reporter, TOPIC, ZoneInfo("UTC"), facts)
    receiver.start()
    return receiver, relay, clock


async def test_real_signatures_for_new_same_value_and_changed_value(monkeypatch):
    receiver, relay, clock = make(monkeypatch)
    await receiver.receive(mqtt_frame(NOW - 1, budget=99), NOW)
    for value, stamp in ((0, NOW), (0, NOW + 1), (2, NOW + 2)):
        clock[0] = stamp
        await receiver.receive(mqtt_frame(stamp, offset=value), stamp)
    assert [p["rows"] for p in relay.packets] == [[["K", 0]], [["K", 0]], [["K", 2]]]
    assert [p["sequence"] for p in relay.packets] == [NOW, NOW + 1, NOW + 2]
    assert [p["measured"] for p in relay.packets] == [NOW, NOW + 1, NOW + 2]
    assert all(p["reserve"] == 99 and p["cached"] is False for p in relay.packets)
    assert receiver.diagnostics()["counts"]["reports_received"] == 3
    assert TOPIC not in json.dumps(receiver.diagnostics())


async def test_replays_stale_wrong_topic_retained_and_no_budget_never_sign(monkeypatch):
    receiver, relay, clock = make(monkeypatch)
    await receiver.receive(mqtt_frame(NOW - 1), NOW)  # No independent write budget
    await receiver.receive(mqtt_frame(NOW - 1, budget=99), NOW)
    for message in (mqtt_frame(NOW, retain=True), mqtt_frame(NOW, dup=True),
                    mqtt_frame(NOW, topic="P1P2/W/other"), mqtt_frame(NOW - 40), mqtt_frame(NOW - 1)):
        await receiver.receive(message, NOW)
    assert not relay.packets
    await receiver.receive(mqtt_frame(NOW), NOW)
    await receiver.receive(mqtt_frame(NOW, offset=4), NOW)
    assert len(relay.packets) == 1
    clock[0] += 31
    await receiver.receive(mqtt_frame(clock[0]), clock[0])
    assert len(relay.packets) == 1
    receiver.stop()
    receiver.start()
    clock[0] += 1
    await receiver.receive(mqtt_frame(clock[0]), clock[0])
    assert len(relay.packets) == 1


async def test_conflicting_budget_same_second_does_not_restore_on_replay(monkeypatch):
    receiver, relay, clock = make(monkeypatch)
    for budget in (99, 98, 99):
        await receiver.receive(mqtt_frame(NOW - 1, budget=budget), NOW)
    await receiver.receive(mqtt_frame(NOW), NOW)
    assert not relay.packets
    clock[0] += 1
    await receiver.receive(mqtt_frame(NOW, budget=98), clock[0])
    await receiver.receive(mqtt_frame(clock[0]), clock[0])
    assert relay.packets[0]["reserve"] == 98


@pytest.mark.parametrize("facts", [None, gateway.AuthorityEvidence("other", NOW, True, True, True, True),
                                  gateway.AuthorityEvidence(SCOPE["binding"], NOW - 31, True, True, True, True),
                                  gateway.AuthorityEvidence(SCOPE["binding"], NOW, 1, True, True, True)])
async def test_absent_invalid_or_stale_local_authority_never_signs(monkeypatch, facts):
    receiver, relay, _ = make(monkeypatch, facts=lambda: facts)
    await receiver.receive(mqtt_frame(NOW - 1, budget=99), NOW)
    await receiver.receive(mqtt_frame(NOW), NOW)
    assert not relay.packets
    assert receiver.counts["authority_missing_or_stale"] == 1


async def test_negative_protection_report_not_fabricated_and_relay_error_stops(monkeypatch):
    facts = gateway.AuthorityEvidence(SCOPE["binding"], NOW, False, False, False, False, True, True)
    receiver, relay, clock = make(monkeypatch, facts=lambda: facts)
    await receiver.receive(mqtt_frame(NOW - 1, budget=0), NOW)
    await receiver.receive(mqtt_frame(NOW), NOW)
    packet = relay.packets[0]
    assert packet["reserve"] == 0
    assert not any(packet[k] for k in ("exclusive", "permitted", "disinfection_clear", "settled"))
    assert packet["release"] and packet["rollback"]
    receiver.reporter.publish = AsyncMock(side_effect=RuntimeError("rejected"))
    clock[0] += 1
    with pytest.raises(RuntimeError, match="rejected"):
        await receiver.receive(mqtt_frame(clock[0]), clock[0])
    assert not receiver.connected and receiver.budget is None


@pytest.mark.parametrize("changes", [{"source": "gateway_poll"}, {"role": "switch"}, {"feature": "smart_hot_water"},
                                    {"targets": ["climate.a", "climate.b"]}, {"mode": "off"}])
def test_scope_cannot_authorize_other_operations(changes):
    reporter = SimpleNamespace(scope=SCOPE | changes)
    with pytest.raises(ValueError, match="scope"):
        gateway.OffsetGateway(reporter, TOPIC, ZoneInfo("UTC"), lambda: None)


async def test_service_disconnect_subscriber_only(monkeypatch):
    receiver, _, _ = make(monkeypatch)
    class MQTT:
        def connect_async(self, host, port, keepalive):
            self.peer = host, port, keepalive

        def subscribe(self, topic, qos):
            self.subscription = topic, qos
            return 0, 1

        def loop_start(self):
            ok = SimpleNamespace(is_failure=False)
            self.on_connect(self, None, None, ok, None)
            self.on_subscribe(self, None, 1, [ok], None)
            asyncio.get_running_loop().call_soon(self.on_disconnect, self, None, None, ok, None)

        def disconnect(self):
            self.closed = True

        def loop_stop(self):
            self.stopped = True

    client = MQTT()  # No publish operation, even in the fixture.
    with pytest.raises(RuntimeError, match="transport"):
        await gateway.serve(receiver, client, "broker.example")
    assert client.subscription == (TOPIC, 0) and client.closed and client.stopped
    assert not receiver.connected


async def test_authority_sampled_during_callback_uses_post_callback_clock(monkeypatch):
    receiver, relay, clock = make(monkeypatch)

    def current_facts():
        clock[0] += 0.1
        return gateway.AuthorityEvidence(SCOPE["binding"], clock[0], True, True, True, True)

    receiver.authority = current_facts
    await receiver.receive(mqtt_frame(NOW - 1, budget=99), NOW)
    await receiver.receive(mqtt_frame(NOW), NOW)
    assert len(relay.packets) == 1
    assert relay.packets[0]["measured"] == NOW

    def slow_authority():
        clock[0] += 31
        return gateway.AuthorityEvidence(SCOPE["binding"], clock[0], True, True, True, True)

    receiver.authority = slow_authority
    clock[0] = NOW + 1
    await receiver.receive(mqtt_frame(NOW + 1), NOW + 1)
    assert len(relay.packets) == 1
    assert receiver.counts["unusable_measurement"] == 1


async def test_gateway_waits_for_matching_ha_receipt_before_signing(monkeypatch):
    receiver, relay, clock = make(monkeypatch)
    await receiver.receive(mqtt_frame(NOW - 1, budget=99), NOW)
    relay.observed = NOW - 1
    await receiver.receive(mqtt_frame(NOW), NOW)
    assert receiver.connected and not relay.packets and receiver.counts["reports_waiting"] == 1
    clock[0] += 1
    relay.observed = None
    await receiver.receive(mqtt_frame(clock[0]), clock[0])
    assert receiver.counts["reports_received"] == 1
    assert relay.packets[0]["measured"] == clock[0]


async def test_gateway_ignores_valid_unrelated_bus_traffic(monkeypatch):
    receiver, relay, _ = make(monkeypatch)
    msg = mqtt_frame(NOW)
    # Authentic CRC-valid but unrelated 0x10 bus packet, not an offset.
    raw = bytes.fromhex("000010") + bytes(20)
    prefix = msg.payload.rsplit(b" ", 1)[0]
    msg.payload = prefix + b" " + (raw + bytes([crc8(raw)])).hex().upper().encode()
    await receiver.receive(msg, NOW)
    assert receiver.connected and not relay.packets
    assert receiver.counts["other_bus_frame"] == 1
    await receiver.receive(mqtt_frame(NOW - 1, budget=99), NOW)
    await receiver.receive(mqtt_frame(NOW), NOW)
    assert receiver.counts["reports_received"] == 1


async def test_definitive_receipt_rejection_waits_but_uncertain_response_stops(monkeypatch):
    receiver, relay, clock = make(monkeypatch)
    await receiver.receive(mqtt_frame(NOW - 1, budget=99), NOW)
    real = relay.receive_json

    async def lag():
        return dict(id=relay.msg["id"], type="result", success=False,
                    error={"code": "device_blocked", "message": "p1p2_receipt_stale"})

    relay.receive_json = lag
    await receiver.receive(mqtt_frame(NOW), NOW)
    assert receiver.connected and receiver.counts["reports_waiting"] == 1
    assert not relay.packets
    clock[0] += 1
    relay.receive_json = real
    await receiver.receive(mqtt_frame(clock[0]), clock[0])
    assert receiver.counts["reports_received"] == 1

    async def uncertain():
        return dict(id=relay.msg["id"] + 1, type="result", success=False,
                    error={"code": "device_blocked", "message": "p1p2_receipt_stale"})

    relay.receive_json = uncertain
    clock[0] += 1
    with pytest.raises(RuntimeError, match="unexpected relay response"):
        await receiver.receive(mqtt_frame(clock[0]), clock[0])
    assert not receiver.connected
