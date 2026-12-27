"""Read-only, same-day observed P1/P2 and ESPAltherma hybrid activity."""
from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, TypeGuard

from ..const import (
    ATTR_BOILER_DHW_DEMAND,
    ATTR_BOILER_OPERATION_DEMAND,
    ATTR_DEFROST_OPERATION,
    ATTR_INV_FREQUENCY_RPS,
    ATTR_IU_OPERATION_MODE,
    ATTR_OPERATION_MODE,
)

PHASES = ("heat_pump_only_s", "combined_s", "boiler_only_s", "defrost_s", "unknown_s")
ROLES = ("compressor_on", "compressor_hz", "gasboiler_active", "defrost")
ESP_LABELS = (ATTR_INV_FREQUENCY_RPS, ATTR_BOILER_OPERATION_DEMAND, ATTR_BOILER_DHW_DEMAND,
              ATTR_DEFROST_OPERATION, ATTR_IU_OPERATION_MODE, ATTR_OPERATION_MODE)
MAX_SESSIONS = 12
MAX_SEGMENTS = 32
MAX_OTHERS = 2             # other sources of the same day kept for their return
EVIDENCE_TTL_S = 90.0
MAX_INTERVAL_S = 90.0  # allow two missed 30s polls, never bridge a longer gap


def source_key(mapping: Mapping[str, str]) -> tuple[str, ...] | None:
    """Only explicit bridge roles, not inferred ESPAltherma-compatible attributes."""
    ids = tuple(mapping.get(role, "") for role in ROLES)
    nonempty = [eid for eid in ids if eid]
    return ids if (ids[0] or ids[1]) and ids[2] and len(nonempty) == len(set(nonempty)) else None


def _number(raw: Any) -> TypeGuard[float | int]:
    return type(raw) in (float, int)


def evidence(values: Mapping[str, Any]) -> tuple[bool | None, str]:
    def binary(role: str) -> bool | None:
        raw = values.get(role)
        return True if raw == "ON" else False if raw == "OFF" else None

    compressor = binary("compressor_on")
    hz = values.get("compressor_hz")
    if _number(hz) and math.isfinite(hz) and hz >= 0:
        speed = hz > 0
        if compressor is not None and compressor != speed:
            compressor = None
        else:
            compressor = speed
    boiler, defrost = binary("gasboiler_active"), binary("defrost")
    if defrost is True:
        return compressor, "defrost_s"
    if defrost is None or boiler is None or compressor is None:
        return compressor, "unknown_s"
    if boiler:
        return compressor, "combined_s" if compressor else "boiler_only_s"
    return compressor, "heat_pump_only_s" if compressor else "idle"


def esp_values(attrs: Mapping[str, Any]) -> dict[str, Any]:
    """Translate only real, normalized ESP attributes, not derived hybrid states."""
    out: dict[str, Any] = {"compressor_hz": attrs.get(ATTR_INV_FREQUENCY_RPS)}
    for label, role in (
        (ATTR_BOILER_OPERATION_DEMAND, "gasboiler_active"), (ATTR_DEFROST_OPERATION, "defrost"),
        (ATTR_BOILER_DHW_DEMAND, "dhw_demand"),
    ):
        value = attrs.get(label)
        if value is True or (isinstance(value, str) and value.lower() == "on"):
            out[role] = "ON"
        elif value is False or (isinstance(value, str) and value.lower() == "off"):
            out[role] = "OFF"
    mode = attrs.get(ATTR_IU_OPERATION_MODE) or attrs.get(ATTR_OPERATION_MODE)
    if isinstance(mode, str):
        m = mode.strip().casefold()
        if m in {"heat", "heating"}:
            out["op_heating"] = "ON"
        elif m in {"off", "standby", "dhw", "hot water", "cooling", "cool", "fan only"}:
            out["op_heating"] = "OFF"
    return out


@dataclass
class Segment:
    start_ts: float
    end_ts: float
    phase: str


@dataclass
class Session:
    unknown_start: bool
    unknown_end: bool = False
    segments: list[Segment] = field(default_factory=list)

    def extend(self, start: float, end: float, phase: str) -> None:
        if self.segments and self.segments[-1].phase == phase and self.segments[-1].end_ts == start:
            self.segments[-1].end_ts = end
        else:
            self.segments.append(Segment(start, end, phase))
            if len(self.segments) > MAX_SEGMENTS:
                self.segments.pop(0)
                self.unknown_start = True

    def snapshot(self, active: bool, stale: bool) -> dict[str, Any]:
        return {
            "start_ts": self.segments[0].start_ts, "end_ts": self.segments[-1].end_ts,
            "active": active and not stale, "unknown_start": self.unknown_start,
            "unknown_end": self.unknown_end or (active and stale),
            "segments": [{"start_ts": s.start_ts, "end_ts": s.end_ts, "phase": s.phase} for s in self.segments],
        }

    @classmethod
    def from_snapshot(cls, data: Any, start: float, end: float) -> Session | None:
        if not isinstance(data, dict) or not isinstance(segments := data.get("segments"), list):
            return None
        if not 0 < len(segments) <= MAX_SEGMENTS:
            return None
        session = cls(data.get("unknown_start") is True,
                      data.get("active") is True or data.get("unknown_end") is True)
        cursor = start
        for item in segments:
            if not isinstance(item, dict):
                return None
            a, b, phase = item.get("start_ts"), item.get("end_ts"), item.get("phase")
            if not (_number(a) and _number(b) and cursor <= a < b <= end and phase in PHASES[:-1]):
                return None
            session.segments.append(Segment(float(a), float(b), phase))
            cursor = float(b)
        return session


@dataclass
class Activity:
    day: str
    zone: str
    source: tuple[str, ...]
    phases: dict[str, float] = field(default_factory=lambda: dict.fromkeys(PHASES, 0.0))
    observed_s: float = 0.0
    compressor_s: float | None = None
    compressor_starts: int | None = None
    _last_ts: float | None = None
    _last_compressor: bool | None = None
    _last_phase: str = "unknown_s"
    boiler_evidence: str = "bridge_status"
    _sessions: list[Session] = field(default_factory=list)
    _session: Session | None = None
    _session_phase: str = "unknown_s"

    def _close_session(self, *, unknown: bool) -> None:
        if self._session is not None:
            self._session.unknown_end = unknown
            self._session = None

    def _tick_session(self, start: float, now: float, phase: str, values: Mapping[str, Any]) -> None:
        prior = self._session_phase
        if now - start > MAX_INTERVAL_S:
            self._close_session(unknown=True)
            prior = "unknown_s"
        # A reversal during a verified heating episode is defrost, not cooling.
        if phase == "defrost_s" and prior in PHASES[:-1]:
            current = phase
        elif phase == "idle":
            current = "idle"
        elif phase == "unknown_s":
            current = phase
        elif values.get("op_heating") == "ON":
            current = phase
        elif values.get("op_heating") == "OFF":
            current = "idle"
        else:
            current = "unknown_s"
        if current == "unknown_s":
            self._close_session(unknown=True)
        elif current == "idle":
            self._close_session(unknown=False)
        elif prior in PHASES[:-1]:
            if self._session is None:
                # The episode may be seen before its first full phase interval.
                self._session = Session(self._episode_unknown_start)
            if current == prior:
                if not self._session.segments:
                    self._sessions.append(self._session)
                    if len(self._sessions) > MAX_SESSIONS:
                        self._sessions.pop(0)
                self._session.extend(start, now, current)
        else:
            self._episode_unknown_start = prior != "idle"
        self._session_phase = current

    _episode_unknown_start: bool = True

    def tick(self, now: float, values: Mapping[str, Any]) -> None:
        compressor, phase = evidence(values)
        if self._last_ts is not None:
            elapsed = now - self._last_ts
            if elapsed <= 0:
                if elapsed < 0:
                    self._last_compressor, self._last_phase = None, "unknown_s"
                    self._close_session(unknown=True)
                    self._session_phase = "unknown_s"
                return
            if elapsed > MAX_INTERVAL_S:
                self.phases["unknown_s"] += elapsed
            else:
                if compressor is not None and self._last_compressor is not None:
                    self.compressor_s = (self.compressor_s or 0.0) + (
                        elapsed if compressor and self._last_compressor else 0.0
                    )
                    self.compressor_starts = (self.compressor_starts or 0) + int(
                        compressor and not self._last_compressor
                    )
                accounted = phase if phase == self._last_phase else "unknown_s"
                if accounted != "unknown_s":
                    self.observed_s += elapsed
                if accounted != "idle":
                    self.phases[accounted] += elapsed
            self._tick_session(self._last_ts, now, phase, values)
        else:
            # Prime the episode evidence at the first sample, with no duration.
            self._tick_session(now, now, phase, values)
        self._last_ts, self._last_compressor, self._last_phase = now, compressor, phase

    def summary(self, now: float | None = None) -> dict[str, Any]:
        stale = now is not None and self._last_ts is not None and not 0 <= now - self._last_ts <= EVIDENCE_TTL_S
        return {
            "enabled": True, "day": self.day,
            "compressor_s": self.compressor_s, "compressor_starts": self.compressor_starts,
            "phases": dict(self.phases), "observed_s": self.observed_s,
            "boiler_evidence": self.boiler_evidence,
            "sessions": [s.snapshot(s is self._session, stale) for s in self._sessions],
        }

    def dump(self) -> dict[str, Any]:
        return {**self.summary(), "v": 1, "zone": self.zone, "source": list(self.source),
                "last_ts": self._last_ts}

    def restore(self, payload: Any, day_start: float, day_end: float) -> None:
        """Restore totals and recorded fragments, never a transition across restart."""
        if not isinstance(payload, dict) or (
            payload.get("v"), payload.get("day"), payload.get("zone"), payload.get("source")
        ) != (1, self.day, self.zone, list(self.source)):
            return

        day_length = day_end - day_start

        def bounded(raw: Any) -> TypeGuard[float | int]:
            return _number(raw) and 0 <= raw <= day_length

        phases = payload.get("phases")
        observed = payload.get("observed_s")
        compressor, starts = payload.get("compressor_s"), payload.get("compressor_starts")
        if (
            not isinstance(phases, dict) or not all(bounded(phases.get(k)) for k in PHASES)
            or not bounded(observed) or observed + phases["unknown_s"] > day_length
            or sum(phases[k] for k in PHASES[:-1]) > observed
            or (compressor is not None and not bounded(compressor))
            or (starts is not None and (type(starts) is not int or not 0 <= starts <= day_length))
        ):
            return
        self.phases = {k: float(phases[k]) for k in PHASES}
        self.observed_s = float(observed)
        self.compressor_s = float(compressor) if compressor is not None else None
        self.compressor_starts = starts
        last_ts = payload.get("last_ts")
        if _number(last_ts) and day_start <= last_ts < day_end:
            # Keep the elapsed gap visible without restoring the last known
            # compressor/phase; an HA outage never proves a transition.
            self._last_ts = float(last_ts)
            sessions = payload.get("sessions")
            if isinstance(sessions, list):
                cursor = day_start
                for item in sessions[-MAX_SESSIONS:]:
                    session = Session.from_snapshot(item, cursor, self._last_ts)
                    if session is not None:
                        self._sessions.append(session)
                        cursor = session.segments[-1].end_ts
