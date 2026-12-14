"""Opt-in, offline healthy COP reference and persistent low-COP shadow (#831).

The commissioning set is explicit; validation labels do not train the model.
Sealing freezes the reference independently of the adaptive v2 baseline. No
runtime alert, control, cadence, or existing model is changed here.
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from statistics import median
from typing import Any

VERSION = 2
MODES = frozenset({"heating", "dhw", "cooling"})
SLOT_S = 6 * 3600
MAX_AGE_S = 10 * 60
MAX_EVIDENCE_GAP_S = 30 * 3600
MAX_REFERENCE_AGE_S = 180 * 86400
MIN_COVERAGE = 0.80
MIN_POINTS = 12
MAX_POINTS = 24
MAX_CONTEXTS = 24
SCALE_FLOOR = 0.12
MAX_REFERENCE_SPREAD = 0.30
CUSUM_ALLOWANCE = 0.75
CUSUM_LIMIT = 7.5
MAX_Z = 4.0
MIN_STREAK = 3
Bin = tuple[int, int, int]


def _finite(v: Any) -> bool:
    try:
        return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
    except OverflowError:
        return False


def _between(v: Any, lo: float, hi: float) -> bool:
    return _finite(v) and lo <= v <= hi


@dataclass(frozen=True)
class Observation:
    """One completed COP measurement, with source-age and quality evidence."""

    ts: float
    mode: str
    outdoor_c: float
    lwt_c: float
    load_fraction: float
    cop: float
    coverage: float
    source_age_s: float
    cofire: bool = False
    defrost: bool = False
    confirmed_fault: bool = False


@dataclass(frozen=True)
class Assessment:
    """Shadow evidence; a suspicion is not a diagnosed fault or an alert."""

    reason: str
    confidence: str = "unavailable"
    reference_count: int = 0
    expected_cop: float | None = None
    residual: float | None = None
    drift_suspected: bool = False


@dataclass(frozen=True)
class _Reference:
    n: int
    center: float
    spread: float
    last_slot: int


@dataclass(frozen=True)
class _Accum:
    ts: float
    total: float
    streak: int


def _context(o: Observation) -> Bin:
    # No interpolation across an unseen context in the P1 shadow.
    return math.floor(o.outdoor_c / 4), math.floor(o.lwt_c / 5), min(3, int(o.load_fraction * 4))


def _reject(o: Observation, mode: str, as_of: float, last_ts: float | None) -> str | None:
    if o.mode != mode:
        return "wrong_mode"
    if (not _finite(as_of) or not _between(o.ts, 0, as_of)
            or not _between(o.source_age_s, 0, MAX_AGE_S) or as_of - o.ts + o.source_age_s > MAX_AGE_S):
        return "stale_or_future"
    if last_ts is not None and o.ts <= last_ts:
        return "out_of_order"
    if o.confirmed_fault:
        return "confirmed_fault"
    if o.cofire is not False or o.defrost is not False:
        return "assisted_or_defrost"
    if not _between(o.coverage, MIN_COVERAGE, 1):
        return "coverage"
    if (
        not _between(o.outdoor_c, -35, 40) or not _between(o.lwt_c, 5, 85)
        or not _between(o.load_fraction, 0.1, 1) or not _between(o.cop, 0.3, 10)
    ):
        return "invalid_context"
    return None


class HealthyReference:
    """Bounded, one-mode shadow evaluator with explicit commissioning/reset."""

    def __init__(self, mode: str, epoch: str) -> None:
        if mode not in MODES:
            raise ValueError("Invalid healthy reference mode")
        self._mode = mode
        self._epoch = _valid_epoch(epoch)
        self._training: dict[Bin, list[tuple[int, float]]] = {}
        self._references: dict[Bin, _Reference] = {}
        self._accum: dict[Bin, _Accum] = {}
        self._last_ts: float | None = None
        self._seal: tuple[float, float] | None = None  # training through, evidence available

    @property
    def sealed(self) -> bool:
        return self._seal is not None

    def reset(self, *, epoch: str) -> None:
        """Explicitly recommission; don't silently mix equipment/settings epochs."""
        self._epoch = _valid_epoch(epoch)
        self._training.clear()
        self._references.clear()
        self._accum.clear()
        self._last_ts = None
        self._seal = None

    def commission(self, o: Observation, *, as_of: float, known_healthy: bool = False) -> Assessment:
        """Add a qualified, explicitly healthy observation to an unsealed cohort."""
        if self.sealed:
            return Assessment("already_sealed")
        if known_healthy is not True:
            return Assessment("health_not_confirmed")
        reason = _reject(o, self._mode, as_of, self._last_ts)
        if reason is not None:
            return Assessment(reason)
        self._last_ts = o.ts
        key = _context(o)
        if key not in self._training and len(self._training) >= MAX_CONTEXTS:
            return Assessment("capacity")
        samples = self._training.setdefault(key, [])
        slot = math.floor(o.ts / SLOT_S)
        if (samples and samples[-1][0] == slot) or len(samples) >= MAX_POINTS:
            return Assessment("capacity", reference_count=len(samples))
        samples.append((slot, o.cop))
        return Assessment("commissioned", reference_count=len(samples))

    def seal(self, *, evidence_available_at: float) -> bool:
        """Freeze only after evidence was available, not when it was measured.

        The trusted replay caller supplies the as-of availability bound; it
        is not a certification or an equipment-health claim. Never backdate a
        sealed reference or reconstruct a missing cutoff from sample times.
        """
        if self._seal is not None:
            return _finite(evidence_available_at) and evidence_available_at == self._seal[1]
        through = self._last_ts
        if through is None or not _finite(evidence_available_at) or evidence_available_at < through:
            return False
        for key, samples in self._training.items():
            if len(samples) >= MIN_POINTS:
                values = [v for _, v in samples]
                center = median(values)
                spread = 1.4826 * median([abs(v - center) for v in values])
                self._references[key] = _Reference(len(values), center, spread, samples[-1][0])
        if not self._references:
            return False
        self._training.clear()
        self._seal = (through, evidence_available_at)
        return True

    def assess(self, o: Observation, *, as_of: float) -> Assessment:
        """Compare with prior frozen evidence, then update only the shadow streak."""
        reason = _reject(o, self._mode, as_of, self._last_ts)
        if reason is not None:
            return Assessment(reason)
        if self._seal is None:
            return Assessment("not_sealed")
        if o.ts <= self._seal[1]:
            return Assessment("reference_not_yet_available")
        self._last_ts = o.ts
        key = _context(o)
        ref = self._references.get(key)
        if ref is None:
            return Assessment("no_reference")
        if o.ts - (ref.last_slot + 1) * SLOT_S > MAX_REFERENCE_AGE_S:
            return Assessment("stale_reference", reference_count=ref.n)
        residual = o.cop - ref.center
        if ref.spread > MAX_REFERENCE_SPREAD:
            return Assessment("unstable_reference", "limited", ref.n, ref.center, residual)
        previous = self._accum.get(key)
        if previous is not None and math.floor(o.ts / SLOT_S) == math.floor(previous.ts / SLOT_S):
            return Assessment("same_slot", "supported", ref.n, ref.center, residual)
        if previous is None or o.ts - previous.ts > MAX_EVIDENCE_GAP_S:
            previous = _Accum(o.ts, 0.0, 0)
        z = max(-MAX_Z, min(MAX_Z, -residual / max(SCALE_FLOOR, ref.spread)))
        total = min(2 * CUSUM_LIMIT, max(0.0, previous.total + z - CUSUM_ALLOWANCE))
        streak = min(MIN_STREAK, previous.streak + 1) if z > CUSUM_ALLOWANCE else 0
        self._accum[key] = _Accum(o.ts, total, streak)
        return Assessment("scored", "supported", ref.n, ref.center, residual,
                          total >= CUSUM_LIMIT and streak >= MIN_STREAK)

    def to_state(self) -> dict[str, Any]:
        """Serialize only bounded summaries and unfinished calibration slots."""
        return {
            "version": VERSION, "mode": self._mode, "epoch": self._epoch, "last_ts": self._last_ts,
            "seal": list(self._seal) if self._seal is not None else None,
            "training": [[list(k), [[slot, cop] for slot, cop in rows]] for k, rows in self._training.items()],
            "references": [[list(k), val.n, val.center, val.spread, val.last_slot] for k, val in self._references.items()],
            "accum": [[list(k), val.ts, val.total, val.streak] for k, val in self._accum.items()],
        }

    @classmethod
    def from_state(cls, data: Any, *, mode: str, epoch: str) -> HealthyReference | None:
        """Reject an invalid or mismatched generation; callers may recommission."""
        if (not isinstance(data, Mapping) or data.get("version") != VERSION
                or data.get("mode") != mode or data.get("epoch") != epoch):
            return None
        try:
            model = cls(mode, epoch)
            model._restore(data)
        except (KeyError, TypeError, ValueError):
            return None
        return model

    def _restore(self, data: Mapping[str, Any]) -> None:
        last = data["last_ts"]
        if last is not None and (not _finite(last) or last < 0):
            raise ValueError("Invalid last observation")
        self._last_ts = last
        for key, samples in _section(data, "training", 2):
            self._training[key] = _restore_samples(samples, last)
        for key, n, center, spread, slot in _section(data, "references", 5):
            if (last is None or not _integer(n, MIN_POINTS, MAX_POINTS) or not _between(center, 0.3, 10)
                    or not _between(spread, 0, 15) or not _integer(slot, 0, math.floor(last / SLOT_S))):
                raise ValueError("Invalid reference")
            self._references[key] = _Reference(n, center, spread, slot)
        if self._references and self._training:
            raise ValueError("Mixed training and sealed reference")
        seal = data["seal"]
        if self._references:
            if (last is None or not isinstance(seal, list) or len(seal) != 2 or not _between(seal[0], 0, last)
                    or not _finite(seal[1]) or seal[1] < seal[0]
                    or any(ref.last_slot > math.floor(seal[0] / SLOT_S) for ref in self._references.values())):
                raise ValueError("Invalid reference availability")
            self._seal = (seal[0], seal[1])
        elif seal is not None:
            raise ValueError("Unexpected seal without references")
        for key, ts, total, streak in _section(data, "accum", 4):
            if (key not in self._references or last is None or not _between(ts, 0, last)
                    or self._seal is None or ts <= self._seal[1]
                    or not _between(total, 0, 2 * CUSUM_LIMIT) or not _integer(streak, 0, MIN_STREAK)):
                raise ValueError("Invalid drift state")
            self._accum[key] = _Accum(ts, total, streak)


def _valid_epoch(epoch: str) -> str:
    if not isinstance(epoch, str) or not 0 < len(epoch) <= 64:
        raise ValueError("Invalid healthy reference epoch")
    return epoch


def _integer(value: Any, lo: int, hi: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and lo <= value <= hi


def _section(data: Mapping[str, Any], name: str, width: int) -> list[list[Any]]:
    rows = data[name]
    if not isinstance(rows, list) or len(rows) > MAX_CONTEXTS:
        raise ValueError("Invalid context list")
    result: list[list[Any]] = []
    seen: set[Bin] = set()
    for row in rows:
        if not isinstance(row, list) or len(row) != width:
            raise ValueError("Invalid context row")
        key = row[0]
        if (not isinstance(key, list) or len(key) != 3 or not _integer(key[0], -9, 10)
                or not _integer(key[1], 1, 17) or not _integer(key[2], 0, 3)):
            raise ValueError("Invalid context index")
        context = (key[0], key[1], key[2])
        if context in seen:
            raise ValueError("Repeated context")
        seen.add(context)
        result.append([context, *row[1:]])
    return result


def _restore_samples(samples: Any, last: float | None) -> list[tuple[int, float]]:
    if last is None or not isinstance(samples, list) or not 0 < len(samples) <= MAX_POINTS:
        raise ValueError("Invalid commissioning samples")
    out: list[tuple[int, float]] = []
    for row in samples:
        if not isinstance(row, list) or len(row) != 2:
            raise ValueError("Invalid commissioning sample")
        slot, cop = row
        if (not isinstance(slot, int) or isinstance(slot, bool) or not 0 <= slot <= math.floor(last / SLOT_S)
                or (out and slot <= out[-1][0]) or not _between(cop, 0.3, 10)):
            raise ValueError("Invalid commissioning evidence")
        out.append((slot, cop))
    return out
