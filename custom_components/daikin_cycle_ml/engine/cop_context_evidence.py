"""Conservative interval evidence for offline contextual COP comparisons (#831)."""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from math import floor
from typing import Any

from . import cop_context as c

MODES = ("heating", "dhw", "cooling")
HOUR = 3600
QUARTER = HOUR // 4
MAX_ROWS = 32_768
MIN_SAMPLES = 5
_FIELDS = ("outdoor", "lwt", "power_w")
_CLEAR_FLAGS = ("is_transition_artifact", "boiler_active", "buh_active", "is_reconstructed")
_COP_TAGS = frozenset({"cop_sensor", "computed_power_meter", "computed_espaltherma_v2_stats",
                       "computed_inverter_estimated_v1", "espaltherma_heat_output"})


@dataclass(frozen=True)
class EvidenceHour:
    """One same-mode sampled hour; not a whole-cycle or certified meter value."""

    ts: int
    mode: str
    x: c.Context | None
    outdoor: float | None
    cop: float
    count: int
    provenance: str


@dataclass(frozen=True)
class _Sample:
    ts: float
    cop: float
    x: c.Context | None
    outdoor: float | None
    tag: str


def _number(value: Any, lo: float, hi: float) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and lo <= value <= hi:
        return float(value)
    return None


def _mode(value: Any) -> str:
    return value if isinstance(value, str) and value in MODES else "unknown"


def _known_flags(row: Mapping[str, Any]) -> str | None:
    """#1222: rows that record ``power_stability`` (data migration v38) are
    judged by it; ``unknown`` never qualifies. Older archives only have the
    legacy ``power_stable`` flag, which the source path set on every sample:
    their rows are still read but counted as ``legacy_power_flag``."""
    flags = [row.get(k) for k in (*_CLEAR_FLAGS, "power_stable")]
    if any(not isinstance(v, int) or v not in (0, 1) for v in flags):
        return "flag_unrecorded"
    if any(flags[:-1]):
        return "reported_exclusion"
    if "power_stability" in row:
        stability = row["power_stability"]
        if stability == "step":
            return "reported_exclusion"
        return None if stability == "similar_endpoints" else "power_stability_unknown"
    return "reported_exclusion" if flags[-1] != 1 else None


def _sample(row: Mapping[str, Any], ts: float, cop: float) -> _Sample:
    limits = (c.BOUNDS[0], c.BOUNDS[1], tuple(x * 1000 for x in c.BOUNDS[2]))
    outdoor, lwt, power = (_number(row.get(key), lo, hi)
                            for key, (lo, hi) in zip(_FIELDS, limits, strict=True))
    context = (outdoor, lwt, power / 1000) if outdoor is not None and lwt is not None and power is not None else None
    tag = row.get("cop_source")
    return _Sample(ts, cop, context, outdoor, tag if isinstance(tag, str) and tag in _COP_TAGS else "unrecorded")


def _spans_hour(samples: Sequence[_Sample], hour: int) -> bool:
    # Distribution of observations, not proof of continuous coverage.
    return (len(samples) >= MIN_SAMPLES
            and len({floor((sample.ts - hour) / QUARTER) for sample in samples}) == 4)


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values)


def aggregate(rows: Sequence[Mapping[str, Any]]) -> tuple[list[EvidenceHour], dict[str, int]]:
    """Aggregate only bounded input; never synthesize context from disjoint rows."""
    if len(rows) > MAX_ROWS:
        raise ValueError("Too many COP rows: choose a bounded chronological window")
    timestamps = [_number(row.get("ts"), 0, 253402300799) for row in rows]
    duplicates = Counter(ts for ts in timestamps if ts is not None)
    audit: Counter[str] = Counter(raw_rows=len(rows))
    by_hour: dict[int, list[_Sample]] = defaultdict(list)
    modes: dict[int, set[str]] = defaultdict(set)
    for row, ts in zip(rows, timestamps, strict=True):
        if ts is None:
            audit["invalid_timestamp"] += 1
            continue
        if row.get("source") != "interval":
            audit["not_interval"] += 1
            continue
        hour = floor(ts / HOUR) * HOUR
        mode = _mode(row.get("mode"))
        modes[hour].add(mode)
        if duplicates[ts] > 1:
            audit["duplicate_timestamp"] += 1
        elif mode == "unknown":
            audit["unknown_mode"] += 1
        elif (reason := _known_flags(row)) is not None:
            audit[reason] += 1
        elif (cop := _number(row.get("cop"), 1, 8)) is None:
            audit["invalid_cop"] += 1
        else:
            audit["sampled_cop_rows"] += 1
            if "power_stability" not in row:
                audit["legacy_power_flag"] += 1   # #1222: stability not observed
            by_hour[hour].append(_sample(row, ts, cop))

    hours = []
    for hour, samples in sorted(by_hour.items()):
        if len(modes[hour]) != 1:
            audit["mixed_mode_hours"] += 1
            continue
        if not _spans_hour(samples, hour):
            audit["sparse_target_hours"] += 1
            continue
        matched = [sample for sample in samples if sample.x is not None]
        weather = [sample for sample in samples if sample.outdoor is not None]
        x: c.Context | None = None
        outdoor = None
        if _spans_hour(matched, hour):
            complete = [s.x for s in matched if s.x is not None]
            x = (_mean([v[0] for v in complete]), _mean([v[1] for v in complete]), _mean([v[2] for v in complete]))
            audit["matched_context_hours"] += 1
        if _spans_hour(weather, hour):
            outdoor = _mean([s.outdoor for s in weather if s.outdoor is not None])
        if x is None:
            audit["weather_only_hours" if outdoor is not None else "target_only_hours"] += 1
        tags = {s.tag for s in samples}
        mode = next(iter(modes[hour]))
        hours.append(EvidenceHour(hour, mode, x, outdoor, _mean([s.cop for s in samples]), len(samples),
                                  next(iter(tags)) if len(tags) == 1 else "mixed"))
    audit["target_hours"] = len(hours)
    return hours, dict(sorted(audit.items()))
