"""Read-only, generation-scoped E-series bus receipts for a reviewed offset pair.

The stock MQTT entities suppress unchanged updates. This observer is separate
from the signed gateway, never modifies HA state, and cannot grant authority.
Only the pinned E-series received offset and independent bridge budget are
decoded. No command, MQTT publish, discovery, or retained data is accepted.
"""
from __future__ import annotations

import re
import time
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from homeassistant.components import mqtt
from homeassistant.components.mqtt.models import DATA_MQTT
from homeassistant.core import HomeAssistant, State, callback
from homeassistant.exceptions import HomeAssistantError

from .native_p1p2 import OffsetPair, _offset_identity, live_offset
from .native_provider import Blocked, require

KEY = "daikin_cycle_ml.native_p1p2_receipts"
TTL = 30
# The bridge stamps frames with its own clock. Accept the same small lead
# over the HA clock as scripts/p1p2_preflight.py; a larger lead is a clock
# fault and never qualifies (#1464).
SKEW = 2
STEADY_S = 120.0  # the water target must stand still this long before a change
ANSWER_S = 30.0   # measured: two seconds
_FRAME = re.compile(
    r"R ?(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\s+"
    r"(?:(T)\s+\d+\.\d+:\s*|(P)\s+)([0-9A-Fa-f]+)\s*\Z"
)


@dataclass(frozen=True)
class Receipt:
    measured: float
    value: int


@dataclass(frozen=True)
class Answer(Receipt):
    """Packet 400014: the offset the heat pump received, and the water target it works out itself (#1462)."""

    water: float


@dataclass(frozen=True)
class Reading:
    offset: Receipt
    budget: Receipt
    previous: Receipt | None


def decode(payload: str, timezone: ZoneInfo, now: float) -> tuple[str, Receipt] | None:
    """Independent decoder of firmware 0.9.58rc34 receive frames; no clock guessing."""
    match = _FRAME.fullmatch(payload) if type(payload) is str and len(payload) <= 1024 else None
    if not match or len(match[4]) % 2:
        return None
    try:
        local = datetime.strptime(match[1], "%Y-%m-%d %H:%M:%S")
        candidates = set()
        for fold in (0, 1):
            utc = local.replace(tzinfo=timezone, fold=fold).astimezone(UTC)
            if utc.astimezone(timezone).replace(tzinfo=None) == local:
                candidates.add(utc.timestamp())
        if len(candidates) != 1:
            return None
        measured = candidates.pop()
        if not -SKEW <= now - measured <= TTL:
            return None
        frame = bytes.fromhex(match[4])
    except (ValueError, OverflowError):
        return None
    if len(frame) < 4:
        return None
    crc = 0
    for byte in frame[:-1]:
        for _ in range(8):
            crc = (crc >> 1) ^ (0xD9 if (crc ^ byte) & 1 else 0)
            byte >>= 1
    if crc != frame[-1]:
        return None
    if match[2] and frame[:3] == b"\x00\x00\x14" and 19 <= len(frame) <= 24:
        raw = frame[11]
        value = -(raw & 15) if raw & 16 else raw & 15
        return ("offset", Receipt(measured, value)) if -10 <= value <= 10 else None
    if match[2] and frame[:3] == b"\x40\x00\x14" and 21 <= len(frame) <= 24:
        raw = frame[11]
        value = -(raw & 15) if raw & 16 else raw & 15
        whole, tenths = frame[18] - 256 * (frame[18] > 127), frame[19]
        if -10 <= value <= 10 and tenths < 10 and 5 <= whole <= 80:
            return "answer", Answer(measured, value, whole + tenths / 10)
        return None
    if match[3] and frame[:3] == b"\x00\x00\x0f" and len(frame) == 24 and frame[5] <= 100:
        return "budget", Receipt(measured, frame[5])
    return None


def proves(answers: Sequence[Answer], sent: float, before: int, wanted: int) -> bool:
    """Did the heat pump act on this change, by its own answers alone?

    The offset it received proves only receipt. Its water target must take the same step, from a
    target that stood still before the command, promptly after it, and seen twice. The weather also
    moves that target, so anything less clear proves nothing."""
    prior = [a for a in answers if sent - STEADY_S <= a.measured <= sent]
    after = [a for a in answers if sent < a.measured]
    if (len(prior) < 2 or len(after) < 2 or before == wanted or sent - prior[-1].measured > TTL
            or prior[-1].measured - prior[0].measured < STEADY_S / 2
            or any((a.value, a.water) != (before, prior[0].water) for a in prior)):
        return False
    goal = (wanted, round(prior[0].water + wanted - before, 1))
    first = next((a for a in after if (a.value, round(a.water, 1)) == goal), None)
    return (first is not None and first.measured - sent <= ANSWER_S
            and all((a.value, round(a.water, 1)) == goal for a in after[-2:]))


class Receiver:
    """Only receives exact QoS0 live frames; independent signing still required."""

    def __init__(self, runtime: Any, pair: OffsetPair, topic: str, timezone: ZoneInfo) -> None:
        self.runtime, self.pair, self.topic, self.timezone = runtime, pair, topic, timezone
        self.transport = runtime.hass.data.get(DATA_MQTT)
        self.floor = time.time()
        self.connected = False
        self.closed = False
        self.receipts: dict[str, Receipt] = {}
        self.high: dict[str, float] = {}
        self.previous: Receipt | None = None
        self.answers: deque[Answer] = deque(maxlen=240)
        self.unsub: list[Callable[[], None]] = []

    @callback
    def connection(self, connected: bool) -> None:
        if self.closed:
            return
        changed = self.connected != connected
        self.connected = connected
        self.floor = time.time()
        self.receipts.clear()
        self.answers.clear()
        self.previous = None
        if changed:
            self.runtime.schedule()

    @callback
    def receive(self, msg: Any) -> None:
        # HA ReceiveMessage does not expose DUP; require actual QoS0 delivery
        # and a strictly newer embedded measurement for every accepted sample.
        if (self.closed or not self.connected or not self.runtime.current()
                or msg.topic != self.topic or msg.subscribed_topic != self.topic
                or msg.retain is not False or msg.qos != 0
                or self.runtime.hass.data.get(DATA_MQTT) is not self.transport):
            return
        decoded = decode(msg.payload, self.timezone, time.time())
        if decoded is None:
            return
        role, receipt = decoded
        if receipt.measured <= self.floor:
            return
        high = self.high.get(role, 0)
        if receipt.measured < high:
            return
        old = self.receipts.get(role)
        if receipt.measured == high:
            if old is not None and old != receipt:
                # A conflict in the same measured second cannot be repaired
                # by replaying either value. Wait for a new timestamp.
                self.receipts.pop(role, None)
                if role == "offset":
                    self.previous = None
                elif role == "answer":
                    self.answers.clear()
                self.runtime.schedule()
            return
        self.high[role] = receipt.measured
        if role == "offset":
            self.previous = old
        elif isinstance(receipt, Answer):
            self.answers.append(receipt)
        self.receipts[role] = receipt
        if old is None or old.value != receipt.value:
            self.runtime.schedule()

    def close(self) -> None:
        self.closed = True
        self.connected = False
        self.receipts.clear()
        self.answers.clear()
        self.previous = None
        for unsubscribe in self.unsub:
            unsubscribe()
        self.unsub.clear()

    def reading(self, now: float) -> Reading:
        from .native_pairing import reviewed_p1p2

        require(not self.closed and self.connected and self.runtime.current()
                and self.runtime.hass.data.get(DATA_MQTT) is self.transport
                and mqtt.is_connected(self.runtime.hass)
                and reviewed_p1p2(self.runtime.hass, self.runtime.entry) == self.pair,
                "p1p2_receipt_unavailable")
        offset, budget = self.receipts.get("offset"), self.receipts.get("budget")
        require(offset and budget and all(-SKEW <= now-r.measured <= TTL for r in (offset, budget)),
                "p1p2_receipt_stale")
        assert offset and budget
        hass = self.runtime.hass
        feedback, reserve = trusted_state(hass, self.pair.feedback), trusted_state(hass, self.pair.budget)
        target = live_offset(hass, self.pair.target)
        require(feedback.attributes.get("unit_of_measurement") in ("K", "°C")
                and float(feedback.state) == float(target.attributes["temperature"]) == offset.value
                and float(reserve.state) == budget.value, "p1p2_receipt_disagrees")
        return Reading(offset, budget, self.previous)


def trusted_state(hass: HomeAssistant, entity: str) -> State:
    """Validate actual decoded state identity/context; freshness comes from raw receipts."""
    state = hass.states.get(entity)
    require(state and state.state not in ("unknown", "unavailable")
            and not any(state.attributes.get(k) for k in ("retained", "assumed_state", "restored"))
            and not state.context.user_id and not state.context.parent_id, "untrusted_feedback")
    assert state
    return state


def registered(hass: HomeAssistant, binding: str) -> Receiver | None:
    return hass.data.get(KEY, {}).get(binding) if binding else None


def observation(hass: HomeAssistant, binding: str, target: str, feedback: str, budget: str,
                now: float) -> Reading | None:
    receiver = registered(hass, binding)
    if receiver is None:
        return None
    require((receiver.pair.target, receiver.pair.feedback, receiver.pair.budget) == (target, feedback, budget),
            "p1p2_receipt_binding_changed")
    return receiver.reading(now)


def close(runtime: Any) -> None:
    if (receiver := getattr(runtime, "raw_p1p2", None)) is not None:
        runtime.raw_p1p2 = None
        entries = runtime.hass.data.get(KEY, {})
        if entries.get(receiver.pair.binding) is receiver:
            entries.pop(receiver.pair.binding)
        receiver.close()


async def synchronize(runtime: Any) -> None:
    """One subscriber per confirmed pair and load; never enables bridge reporting."""
    from .native_pairing import reviewed_p1p2

    hass = runtime.hass
    try:
        pair = reviewed_p1p2(hass, runtime.entry)
        timezone = ZoneInfo(hass.config.time_zone) if pair is not None else None
    except (ZoneInfoNotFoundError, ValueError, KeyError, TypeError) as error:
        # A broken P1/P2 review blocks only the P1/P2 route: without a
        # receiver its observation stays unavailable, and every caller of
        # reviewed_p1p2 meets the same blocker. The rest of the scan, and the
        # return of commands already running elsewhere, must go on (#1464).
        close(runtime)
        runtime.raw_p1p2_blocker = str(error) if isinstance(error, Blocked) else "p1p2_review_invalid"
        return
    runtime.raw_p1p2_blocker = ""
    if pair is None or timezone is None:
        close(runtime)
        return
    old = getattr(runtime, "raw_p1p2", None)
    if (old is not None and old.pair == pair and old.timezone == timezone and old.unsub
            and old.transport is hass.data.get(DATA_MQTT)):
        return
    close(runtime)
    bridge, _ = _offset_identity(hass, pair.target, pair.feedback)
    topic = f"P1P2/R/P1P2MQTT/{bridge}"
    observers = hass.data.setdefault(KEY, {})
    require(pair.binding not in observers, "p1p2_receipt_scope_in_use")
    receiver = Receiver(runtime, pair, topic, timezone)
    observers[pair.binding] = runtime.raw_p1p2 = receiver
    try:
        receiver.unsub.append(mqtt.async_subscribe_connection_status(hass, receiver.connection))
        receiver.unsub.append(await mqtt.async_subscribe(hass, topic, receiver.receive, qos=0))
        receiver.connection(mqtt.is_connected(hass))
    except (HomeAssistantError, KeyError):
        # Keep the unavailable observer registered: a configured raw route
        # cannot silently fall back to stale or weaker state observations.
        for unsubscribe in receiver.unsub:
            unsubscribe()
        receiver.unsub.clear()
        receiver.connection(False)
