"""Read-only E-series P1/P2 packet preflight; never signs or issues commands.

Decoder pinned to P1P2MQTT 0.9.58rc34 (56fa520da628e480125ab091a955b59ac53c95c3).
Input: JSON lines containing MQTT metadata and a trusted receiver's UTC
receipt time. Output is diagnostic evidence only, not NCO qualification.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from threading import Event
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# Stock MQTT inserts a local time (or unsynced ESPuptime) AFTER R.
# Firmware 0.9.58rc34 in the field includes a leading space before the timestamp;
# accept that envelope and the compact form used by earlier capture tooling.
# Stripped console examples may have just "R T ...". T is receive; P is pseudo.
_RAW = re.compile(
    r"R(?: ?(?P<stamp>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})|"
    r" ?(?P<uptime>ESPuptime *\d+))?\s+"
    r"(?:(?P<bus>T)\s+\d+\.\d+:\s*|(?P<pseudo>P)\s+)"
    r"(?P<hex>[0-9A-Fa-f]+)\s*\Z"
)


def crc8(data: bytes) -> int:
    """Firmware E-series CRC, generator 0xD9, initial feed 0."""
    crc = 0
    for byte in data:
        for _ in range(8):
            crc = ((crc >> 1) ^ 0xD9) if (crc ^ byte) & 1 else crc >> 1
            byte >>= 1
    return crc


@dataclass(frozen=True)
class Observation:
    kind: str
    value: int | None = None
    timestamp_status: str = "unverified"
    signals: tuple[tuple[str, int], ...] = ()
    measured: float | None = None


def _timestamp_status(stamp: str | None, received: Any, local_tz: ZoneInfo | None) -> tuple[str, float | None]:
    """Compare a wall clock to independent receiver time; reject DST ambiguity."""
    if stamp is None or local_tz is None or not isinstance(received, str):
        return "unverified", None
    try:
        local = datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S")
        arrival = datetime.fromisoformat(received)
        if arrival.utcoffset() is None:
            return "invalid", None
        candidates = set()
        for fold in (0, 1):
            utc = local.replace(tzinfo=local_tz, fold=fold).astimezone(UTC)
            if utc.astimezone(local_tz).replace(tzinfo=None) == local:
                candidates.add(utc)
        if len(candidates) != 1:
            return "ambiguous_or_nonexistent", None
        measured = candidates.pop()
        age = (arrival - measured).total_seconds()
    except (ValueError, OverflowError):
        return "invalid", None
    if age < -2:
        return "future", None
    return ("stale", None) if age > 30 else ("recent", measured.timestamp())


def _temperature_deci(whole: int, fraction: int, low: int, high: int) -> int | None:
    """Pinned firmware f8s8 temperature: signed whole byte plus tenths."""
    if fraction > 9:
        return None
    value = (whole if whole < 128 else whole - 256) * 10 + fraction
    return value if low * 10 <= value <= high * 10 else None


def _dashboard_signals(frame: bytes) -> tuple[tuple[str, int], ...]:
    """Operation-specific observations, not proof the equipment accepts writes.

    Decode only complete E-series controller frames and preserve distinctions:
    global enable != room thermostat, quiet-active != selector preference, and
    DHW demand/tank temperature != boost or target readback. Values with the
    `_deci_c` suffix are integer tenths of a degree Celsius.
    """
    if frame[:3] == b"\x00\x00\x10" and len(frame) == 24:
        signals = [
            ("global_enable_observed", int(bool(frame[3] & 1))),
            ("heating_request_observed", int(bool(frame[4] & 1))),
            ("room_on_observed", int(bool(frame[4] & 128))),
            ("quiet_active_observed", int(bool(frame[13] & 4))),
            ("dhw_boost_observed", int(bool(frame[20] & 2))),
        ]
        room = _temperature_deci(frame[10], frame[11], 12, 30)
        tank = _temperature_deci(frame[21], frame[22], 30, 90)
        if room is not None:
            signals.append(("room_target_deci_c", room))
        if tank is not None:
            signals.append(("dhw_requested_target_deci_c", tank))
        return tuple(signals)
    # Separate indoor-unit response (S1_DHW_Setpoint_1), unlike the controller
    # request above (S0_DHW_Setpoint_0). The distinct response is necessary
    # for a future absolute-DHW route, not a substitute for boost mode.
    # Upstream packet 0x10, source 0x40, payload indices 4 and 5
    # (f8s8_LE). 400013 describes system settings/flow, not this reply.
    if frame[:3] == b"\x40\x00\x10" and len(frame) == 24:
        tank = _temperature_deci(frame[7], frame[8], 30, 90)
        return (("dhw_reply_target_deci_c", tank),) if tank is not None else ()
    return ()


def classify(event: dict[str, Any], expected_topic: str, local_tz: ZoneInfo | None = None) -> Observation:
    """Reject incorrect topics, retained/duplicate frames, bad CRCs, old timestamps."""
    if event.get("topic") != expected_topic:
        return Observation("wrong_topic")
    if event.get("retain") is not False or event.get("dup", False) is not False:
        return Observation("retained_or_duplicate")
    payload = event.get("payload")
    match = _RAW.fullmatch(payload) if type(payload) is str and len(payload) <= 1024 else None
    if not match or len(match["hex"]) % 2:
        return Observation("unsupported_envelope")
    frame = bytes.fromhex(match["hex"])
    if len(frame) < 4 or crc8(frame[:-1]) != frame[-1]:
        return Observation("invalid_crc")
    timestamp, measured = _timestamp_status(match["stamp"], event.get("received_at"), local_tz)
    if timestamp not in ("unverified", "recent"):
        return Observation("unusable_timestamp", timestamp_status=timestamp)
    # Genuine received controller packet source 00, type 14, payload index 8.
    if match["bus"] and frame[:3] == b"\x00\x00\x14":
        # Pinned conversion maps through payload index 14 and allocates 20
        # payload bytes. Do not infer a readback from a truncated fragment.
        if not 19 <= len(frame) <= 24:
            return Observation("unsupported_offset_length", timestamp_status=timestamp)
        raw = frame[11]
        magnitude = raw & 15
        value = -magnitude if raw & 16 else magnitude
        cooling = frame[12]
        cooling_magnitude = cooling & 15
        cooling_value = -cooling_magnitude if cooling & 16 else cooling_magnitude
        # Distinct deviation field at payload index 9. Seeing it does not
        # authorize a heating/cooling-mode transition.
        signals = (("cooling_offset_k", cooling_value),) if -10 <= cooling_value <= 10 else ()
        return (Observation("heating_offset_candidate", value, timestamp, signals, measured) if -10 <= value <= 10
                else Observation("out_of_range", timestamp_status=timestamp, signals=signals))
    # Bridge pseudo-packet 0F is 23 data bytes plus CRC; not device readback.
    if match["pseudo"] and frame[:3] == b"\x00\x00\x0f" and len(frame) == 24:
        return Observation("bridge_budget_candidate", frame[5], timestamp, measured=measured) if frame[5] <= 100 else Observation("out_of_range", timestamp_status=timestamp)
    return Observation("other_bus_frame" if match["bus"] else "other_pseudo_frame", timestamp_status=timestamp,
                       signals=_dashboard_signals(frame) if match["bus"] else ())


def capture_mqtt(client: Any, broker: str, port: int, topic: str, seconds: float,
                 local_tz: ZoneInfo | None) -> dict[str, Any]:
    """Subscribe only. No publish, HA writes, key handling or signing capability.

    Use a dedicated authenticated read-only broker principal and TLS. The
    callback preserves MQTT metadata and records arrival independently of the
    wall-clock stamp on the bridge. Connection faults fail the capture.
    """
    counts: Counter[str] = Counter()
    timestamps: Counter[str] = Counter()
    health: Counter[str] = Counter()
    failed = Event()
    stopping = Event()
    recent_candidates: Counter[str] = Counter()
    capability_signals: Counter[str] = Counter()
    recent_signals: Counter[str] = Counter()

    def on_connect(mqtt, _userdata, _flags, reason_code, _properties):
        if reason_code.is_failure:
            health["connection_refused"] += 1
            failed.set()
            return
        health["connections"] += 1
        status, _ = mqtt.subscribe(topic, qos=0)
        if status != 0:
            health["subscription_failed"] += 1
            failed.set()

    def on_subscribe(_mqtt, _userdata, _mid, reasons, _properties):
        if len(reasons) != 1 or reasons[0].is_failure:
            health["subscription_failed"] += 1
            failed.set()
        else:
            health["subscriptions"] += 1

    def on_disconnect(_mqtt, _userdata, _flags, _reason_code, _properties):
        if not stopping.is_set():
            health["unexpected_disconnects"] += 1
            failed.set()

    def on_message(_mqtt, _userdata, message):
        received_at = datetime.now(UTC).isoformat()
        try:
            payload = message.payload.decode("ascii", errors="strict")
        except UnicodeDecodeError:
            counts["unsupported_envelope"] += 1
            return
        result = classify(dict(topic=message.topic, payload=payload, retain=message.retain,
                               dup=message.dup, received_at=received_at), topic, local_tz)
        counts[result.kind] += 1
        timestamps[result.timestamp_status] += 1
        capability_signals.update(name for name, _ in result.signals)
        if result.timestamp_status == "recent":
            recent_candidates[result.kind] += 1
            recent_signals.update(name for name, _ in result.signals)

    client.on_connect = on_connect
    client.on_subscribe = on_subscribe
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    client.connect_async(broker, port, keepalive=30)
    client.loop_start()
    try:
        failed.wait(seconds)
    finally:
        stopping.set()
        client.disconnect()
        client.loop_stop()
    # A working capture needs raw bus frames. Freshness is separately
    # reported and never implied by transport health.
    healthy = not failed.is_set() and health["connections"] == 1 and health["subscriptions"] == 1
    healthy = healthy and bool(counts["heating_offset_candidate"] or counts["other_bus_frame"])
    return {"candidate_only": True, "can_write": False, "healthy_receive_path": healthy,
            "counts": dict(counts), "timestamp_status": dict(timestamps), "mqtt_health": dict(health),
            "recent_candidates": dict(recent_candidates),
            "capability_signals": dict(capability_signals), "recent_signals": dict(recent_signals)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--topic", required=True, help="exact raw receive topic")
    parser.add_argument("--bridge-timezone", help="reviewed bridge IANA timezone, e.g. Europe/Brussels")
    parser.add_argument("--broker", help="optional TLS MQTT broker hostname; otherwise read JSON lines")
    parser.add_argument("--port", type=int, default=8883)
    parser.add_argument("--ca", help="optional certificate authority bundle (system trust by default)")
    parser.add_argument("--seconds", type=int, default=30, help="bounded capture duration (1–300 s)")
    args = parser.parse_args()
    if not args.topic.startswith("P1P2/R/") or "+" in args.topic or "#" in args.topic:
        parser.error("a single raw receive topic is required")
    try:
        local_tz = ZoneInfo(args.bridge_timezone) if args.bridge_timezone else None
    except ZoneInfoNotFoundError:
        parser.error("unknown bridge timezone")
    if args.broker:
        if not 1 <= args.seconds <= 300 or not 1 <= args.port <= 65535:
            parser.error("invalid capture duration or port")
        try:
            import paho.mqtt.client as mqtt
        except ImportError:
            parser.error("TLS capture requires paho-mqtt>=2")
        username = os.environ.get("P1P2_MQTT_USERNAME")
        password = os.environ.get("P1P2_MQTT_PASSWORD")
        if not username or not password:
            parser.error("set dedicated read-only P1P2_MQTT_USERNAME and P1P2_MQTT_PASSWORD")
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, clean_session=True)
        client.tls_set(ca_certs=args.ca)
        client.username_pw_set(username, password)
        try:
            summary = capture_mqtt(client, args.broker, args.port, args.topic, args.seconds, local_tz)
        except (OSError, ValueError):
            parser.error("MQTT setup failed; check the TLS connection and credentials")
        print(json.dumps(summary, sort_keys=True))
        if not summary["healthy_receive_path"]:
            raise SystemExit(1)
        return
    counts: Counter[str] = Counter()
    times: Counter[str] = Counter()
    capability_signals: Counter[str] = Counter()
    recent_signals: Counter[str] = Counter()
    for line in sys.stdin:
        try:
            event = json.loads(line)
            result = classify(event, args.topic, local_tz) if isinstance(event, dict) else Observation("invalid_event")
        except (ValueError, TypeError):
            result = Observation("invalid_event")
        counts[result.kind] += 1
        times[result.timestamp_status] += 1
        capability_signals.update(name for name, _ in result.signals)
        if result.timestamp_status == "recent":
            recent_signals.update(name for name, _ in result.signals)
    print(json.dumps({"candidate_only": True, "can_write": False, "counts": dict(counts), "timestamp_status": dict(times),
                      "capability_signals": dict(capability_signals), "recent_signals": dict(recent_signals)}, sort_keys=True))


if __name__ == "__main__":
    main()
