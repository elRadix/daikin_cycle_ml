"""Main-zone P1/P2 offset gateway for the independent device-report relay.

This component requires a trusted local authority provider and exact reviewed
scope, a dedicated read-only TLS MQTT subscriber, and an authenticated Reporter
with an Ed25519 key held outside Home Assistant. It does not configure or send
commands to the bridge. No JSON capture playback is accepted by the gateway.
"""
from __future__ import annotations

import asyncio
import time
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from scripts.native_device_reporter import Reporter
from scripts.p1p2_preflight import classify

_FEATURES = frozenset({"damped_lwt_comfort_trim", "solar_boost", "cheap_hours_preheat"})
_MAX_AGE = 30
_SKEW = 2  # same bridge clock lead as the preflight and Home Assistant (#1464)


@dataclass(frozen=True)
class AuthorityEvidence:
    """Current facts supplied by the site's independent local safety authority."""

    binding: str
    measured: float
    exclusive: bool
    permitted: bool
    disinfection_clear: bool
    settled: bool
    release: bool = False
    rollback: bool = False


class OffsetGateway:
    """Use only timestamped live bus offsets and separate bridge budget reports."""

    def __init__(self, reporter: Reporter, topic: str, timezone: ZoneInfo,
                 authority: Callable[[], AuthorityEvidence | None]):
        scope = reporter.scope
        if (scope.get("version") != 1 or scope.get("feature") not in _FEATURES
                or scope.get("backend") != "p1p2" or scope.get("source") != "bus_receive"
                or scope.get("role") != "offset" or scope.get("mode") not in ("ask", "act")
                or len(scope.get("targets", [])) != 1 or len(scope.get("sensors", [])) != 1
                or not scope.get("binding") or not re.fullmatch(r"P1P2/R/P1P2MQTT/[A-Za-z0-9_-]+", topic)):
            raise ValueError("a reviewed, single P1/P2 heating-offset scope is required")
        self.reporter, self.topic, self.timezone, self.authority = reporter, topic, timezone, authority
        self.binding = scope["binding"]
        self.budget: tuple[float, int] | None = None
        self.last_budget = 0.0
        self.last_offset = 0.0
        self.last_report = 0.0
        self.connected = False
        self.counts: Counter[str] = Counter()

    def start(self) -> None:
        """Call after a new successful subscription; never reuse an old budget."""
        self.budget = None
        self.connected = True

    def stop(self) -> None:
        self.connected = False
        self.budget = None

    async def receive(self, message: Any, received: float) -> None:
        """Live MQTT callback data and the receiver's own wall-clock time."""
        if not self.connected:
            self.counts["disconnected"] += 1
            return
        try:
            payload = message.payload.decode("ascii", errors="strict")
            event = dict(topic=message.topic, payload=payload, retain=message.retain, dup=message.dup,
                         received_at=datetime.fromtimestamp(received, UTC).isoformat())
        except (AttributeError, UnicodeDecodeError, TypeError, ValueError, OverflowError, OSError):
            self.counts["invalid_event"] += 1
            return
        observation = classify(event, self.topic, self.timezone)
        self.counts[observation.kind] += 1
        if observation.kind not in ("heating_offset_candidate", "bridge_budget_candidate"):
            return  # unrelated legitimate traffic is frequent; it is not an offset or budget
        now = time.time()
        measured = observation.measured
        if measured is None or not -_SKEW <= now - measured <= _MAX_AGE:
            self.counts["unusable_measurement"] += 1
            return
        assert observation.value is not None
        if observation.kind == "bridge_budget_candidate":
            if measured > self.last_budget:
                self.last_budget = measured
                self.budget = measured, observation.value
            elif measured == self.last_budget and self.budget is not None and observation.value != self.budget[1]:
                # Second-resolution clocks can produce different budgets in
                # one second. Treat this as ambiguous until a later report.
                self.budget = None
                self.counts["ambiguous_budget"] += 1
            return
        if observation.kind != "heating_offset_candidate" or measured <= self.last_offset:
            self.counts["replayed_offset"] += 1
            return
        self.last_offset = measured
        if self.budget is None or not -_SKEW <= now - self.budget[0] <= _MAX_AGE:
            self.counts["budget_missing_or_stale"] += 1
            return
        facts = await asyncio.to_thread(self.authority)
        if not self.connected or self.budget is None:
            return
        # Authority may be sampled synchronously by the provider. Validate
        # it against the clock after the callback, while rechecking all ages.
        now = time.time()
        if not -_SKEW <= now - measured <= _MAX_AGE or not -_SKEW <= now - self.budget[0] <= _MAX_AGE:
            self.counts["unusable_measurement"] += 1
            return
        if (not isinstance(facts, AuthorityEvidence) or facts.binding != self.binding
                or type(facts.measured) not in (int, float) or not 0 <= now - facts.measured <= _MAX_AGE
                or not all(type(getattr(facts, name)) is bool for name in (
                    "exclusive", "permitted", "disinfection_clear", "settled", "release", "rollback"))):
            self.counts["authority_missing_or_stale"] += 1
            return
        # Never invent permission, boost limits, recovery drills or protection
        # flags from the offset/budget frames. Preserve authority facts exactly.
        try:
            result = await self.reporter.publish(dict(binding=self.binding, source="bus_receive", cached=False,
                                             sequence=int(measured), measured=measured,
                                             rows=[["K", observation.value]], reserve=self.budget[1],
                                             exclusive=facts.exclusive, permitted=facts.permitted,
                                             disinfection_clear=facts.disinfection_clear, settled=facts.settled,
                                             release=facts.release, rollback=facts.rollback,
                                             curve_request="", last_sync=0), expected_observed=measured)
        except (ValueError, KeyError, TypeError, RuntimeError, OSError, TimeoutError):
            self.counts["relay_failed"] += 1
            self.stop()  # No automatic retry of uncertain delivery or stale data.
            raise
        if result is not None:
            self.last_report = measured
        self.counts["reports_waiting" if result is None else "reports_received"] += 1

    def diagnostics(self) -> dict[str, Any]:
        """No raw packet, topic, scope identity, credential, or key exposure."""
        return dict(connected=self.connected, can_write=False,
                    operation="heating_offset", backend="p1p2", zone="main",
                    feature=self.reporter.scope["feature"], mode=self.reporter.scope["mode"],
                    unsupported=["dhw_boost", "room_power", "quiet", "field_settings"],
                    budget=None if self.budget is None else self.budget[1],
                    report_age_s=None if not self.last_report else round(time.time() - self.last_report, 1),
                    budget_age_s=None if self.budget is None else round(time.time() - self.budget[0], 1),
                    offset_age_s=None if not self.last_offset else round(time.time() - self.last_offset, 1),
                    counts=dict(self.counts))


async def serve(gateway: OffsetGateway, client: Any, broker: str, port: int = 8883) -> None:
    """Consume only a dedicated TLS MQTT subscription; stop on transport faults.

    Configure paho TLS with hostname verification and a read-only principal
    before calling. The caller must provision Reporter/scope and AuthorityEvidence
    independently. This adapter cannot publish MQTT or configure P1/P2.
    """
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[tuple[Any, float]] = asyncio.Queue(maxsize=128)
    failure = asyncio.Event()
    stopping = False
    subscribed = asyncio.Event()

    def fail() -> None:
        gateway.stop()
        failure.set()

    def enqueue(message: Any, now: float) -> None:
        if not gateway.connected or failure.is_set():
            return
        try:
            queue.put_nowait((message, now))
        except asyncio.QueueFull:
            fail()  # Don't continue past an unobserved budget/offset transition.

    def connected() -> None:
        if failure.is_set() or subscribed.is_set():
            fail()
        else:
            gateway.start()
            subscribed.set()

    def on_connect(mqtt, _userdata, _flags, reason_code, _properties):
        if reason_code.is_failure or mqtt.subscribe(gateway.topic, qos=0)[0] != 0:
            loop.call_soon_threadsafe(fail)

    def on_subscribe(_mqtt, _userdata, _mid, reasons, _properties):
        if len(reasons) != 1 or reasons[0].is_failure:
            loop.call_soon_threadsafe(fail)
        else:
            loop.call_soon_threadsafe(connected)

    def on_disconnect(_mqtt, _userdata, _flags, _reason, _properties):
        if not stopping:
            loop.call_soon_threadsafe(fail)

    def on_message(_mqtt, _userdata, message):
        loop.call_soon_threadsafe(enqueue, message, time.time())

    client.on_connect, client.on_subscribe = on_connect, on_subscribe
    client.on_disconnect, client.on_message = on_disconnect, on_message
    client.connect_async(broker, port, keepalive=30)
    client.loop_start()
    try:
        deadline = loop.time() + 10
        while not failure.is_set():
            if not subscribed.is_set() and loop.time() >= deadline:
                fail()
                break
            try:
                item = await asyncio.wait_for(queue.get(), 1)
            except TimeoutError:
                continue
            if not failure.is_set():
                await gateway.receive(*item)
        if failure.is_set():
            raise RuntimeError("P1/P2 receive transport unavailable")
    finally:
        stopping = True
        gateway.stop()
        client.disconnect()
        await asyncio.to_thread(client.loop_stop)
