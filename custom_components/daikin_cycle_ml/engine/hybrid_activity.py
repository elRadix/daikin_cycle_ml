"""Read-only, same-day measured P1/P2 hybrid activity."""
from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, TypeGuard

PHASES = ("heat_pump_only_s", "combined_s", "boiler_only_s", "defrost_s", "unknown_s")
ROLES = ("compressor_on", "compressor_hz", "gasboiler_active", "defrost")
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

    def tick(self, now: float, values: Mapping[str, Any]) -> None:
        compressor, phase = evidence(values)
        if self._last_ts is not None:
            elapsed = now - self._last_ts
            if elapsed <= 0:
                if elapsed < 0:
                    self._last_compressor, self._last_phase = None, "unknown_s"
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
        self._last_ts, self._last_compressor, self._last_phase = now, compressor, phase

    def summary(self) -> dict[str, Any]:
        return {
            "enabled": True, "day": self.day,
            "compressor_s": self.compressor_s, "compressor_starts": self.compressor_starts,
            "phases": dict(self.phases), "observed_s": self.observed_s,
        }

    def dump(self) -> dict[str, Any]:
        return {**self.summary(), "v": 1, "zone": self.zone, "source": list(self.source),
                "last_ts": self._last_ts}

    def restore(self, payload: Any, day_start: float, day_end: float) -> None:
        """Restore totals only; an outage cannot carry an observed edge across restart."""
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
