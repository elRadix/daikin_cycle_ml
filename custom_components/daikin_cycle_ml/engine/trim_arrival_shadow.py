"""Read-only evidence for LWT trim; an HA observation is not hardware proof."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

TRIM = "damped_lwt_comfort_trim"
PAIR_S = 180.0
STEP_MAX_AGE_S = 8 * 3600.0
MATERIAL_KW = 0.05
SNAPSHOT_MAX_AGE_S = 18 * 60.0
MAX_OBSERVATIONS = 32


@dataclass(frozen=True)
class Snapshot:
    at: float
    pending_kw: tuple[float, float]
    basis: Any


@dataclass(frozen=True)
class Observation:
    at: float
    entity: str
    context: str | None
    parent: str | None
    old: float
    new: float


def _num(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        v = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return v if math.isfinite(v) else None


def target(entity: str, value: Any) -> float | None:
    """Parse only writable number offsets or a heating climate's offset."""
    if entity.startswith("number."):
        return _num(value)
    if entity.startswith("climate.") and isinstance(value, str) and value.startswith("heat/"):
        return _num(value.removeprefix("heat/"))
    return None


def observe(events: dict[str, Observation], *, at: float, entity: str, old: Any, new: Any,
            context: str | None, parent: str | None, user: bool) -> None:
    """Retain the latest context-bearing offset transition, never a guess."""
    events.pop(entity, None)
    a, b = target(entity, old), target(entity, new)
    if user or a is None or b is None or a == b or not (context or parent):
        return
    if len(events) >= MAX_OBSERVATIONS:
        events.pop(next(iter(events)))
    events[entity] = Observation(at, entity, context, parent, a, b)


def _matches(obs: Observation, action: Any) -> bool:
    if (action.get("kind") != "step" or action.get("blueprint") != TRIM
            or action.get("entity") != obs.entity or not action.get("context_id")
            or action["context_id"] not in (obs.context, obs.parent)):
        return False
    ts = _num(action.get("ts"))
    return (ts is not None and abs(obs.at - ts) <= PAIR_S
            and _num(action.get("old")) == obs.old and _num(action.get("new")) == obs.new)


def evidence(*, now: float, obs: Observation, current: Any, snapshot: Snapshot,
             last: Mapping[str, Any], other_reports: Sequence[Mapping[str, Any]],
             lag_h: Any) -> dict[str, Any] | None:
    """Join only the latest unambiguous HA target change with separate heat evidence."""
    lo, hi = snapshot.pending_kw
    if (not _matches(obs, last) or any(_matches(obs, action) for action in other_reports)
            or target(obs.entity, current) != obs.new or not 0 <= now - obs.at <= STEP_MAX_AGE_S
            or not obs.at <= snapshot.at <= now or now - snapshot.at > SNAPSHOT_MAX_AGE_S
            or not _material_range(lo, hi)):
        return None
    hours = _num(lag_h)
    return {
        "basis": "modeled_read_only",
        "target_observed_in_ha_ts": obs.at,
        "as_of_ts": snapshot.at,
        "arriving_kw": [round(lo, 2), round(hi, 2)],
        "reported_response_lag_h": hours if hours is not None and 0 < hours <= 8 else None,
    }


def _material_range(lo: float, hi: float) -> bool:
    return 0 <= lo <= hi <= 100 and hi >= MATERIAL_KW
