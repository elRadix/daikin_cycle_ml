"""Conservative optional evidence for the two-point heating curve (#660)."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta, tzinfo
from itertools import pairwise
from math import isfinite
from statistics import median
from typing import Any

from . import control_tracker as ct
from .lwt_tracking import COLLECT_S, MAX_GAP_S, WINDOW_S, Reading

MIN_DAYS = 3
HISTORY_DAYS = 7
MAX_WINDOW_GAP_K = 3.0
MAX_TRIM_K = 10.0


def number(value: Any) -> float | None:
    """Physical evidence must be numeric, finite, and not a boolean."""
    if isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value):
        return float(value)
    return None


def _reading(row: Reading, limit_rps: float) -> tuple[float, float] | None:
    if not row.settled or not row.curve_ok:
        return None
    rps, lwt, sp = number(row.rps), number(row.lwt), number(row.sp)
    if rps is None or not 0 < rps <= limit_rps or lwt is None or sp is None:
        return None
    return (sp, lwt) if abs(sp - lwt) <= MAX_WINDOW_GAP_K else None


def low_load_gap(rows: Iterable[Reading], end: float, floor_rps: float) -> float | None:
    """Target minus measured LWT, from one supported and steady low-speed window.

    Never count a missed poll, defrost, startup, fresh target change or a
    stale telemetry pair as time. Compressor speed is a proxy for low load.
    """
    ceiling = floor_rps + max(2.0, floor_rps * 0.1)
    covered, total = 0.0, 0.0
    targets: list[float] = []
    waters: list[float] = []
    for left, right in pairwise(rows):
        if not end - WINDOW_S <= left.t < right.t <= end or right.t - left.t > MAX_GAP_S:
            continue
        a, b = _reading(left, ceiling), _reading(right, ceiling)
        if a is None or b is None:
            continue
        span = right.t - left.t
        covered += span
        total += ((a[0] - a[1]) + (b[0] - b[1])) * 0.5 * span
        targets.extend((a[0], b[0]))
        waters.extend((a[1], b[1]))
    if covered < COLLECT_S or max(targets) - min(targets) > 0.5 or max(waters) - min(waters) > 1.0:
        return None
    return round(total / covered, 2)


def tracking_summary(windows: Mapping[str, float], now: float, zone: tzinfo) -> dict[str, int | float | None]:
    """Two qualifying windows per completed local day, weighted equally by day."""
    today = datetime.fromtimestamp(now, tz=zone).date()
    first = today - timedelta(days=HISTORY_DAYS)
    days: dict[str, list[float]] = defaultdict(list)
    for hour, gap in windows.items():
        day = datetime.fromtimestamp(int(hour) * WINDOW_S, tz=zone).date()
        if first <= day < today:
            days[day.isoformat()].append(gap)
    medians = [median(gaps) for gaps in days.values() if len(gaps) >= 2]
    confident = len(medians) >= MIN_DAYS and max(medians) - min(medians) <= 1.0
    # Whole-degree changes only; a small systematic gap is not actionable.
    return {"days": len(medians), "gap_k": round(median(medians)) if confident else None}


def trim_summary(state: Mapping[str, Any], now: float, zone: tzinfo) -> dict[str, int | float | None]:
    """Median of logged trim steps, not an estimate of held time or another correction."""
    first = now - HISTORY_DAYS * 86400
    roles = state.get("entity_roles") or {}
    ctrls = state.get("controllers") or {}
    offsets: dict[tuple[str, str], list[tuple[float, float]]] = defaultdict(list)
    for automation, ctrl in ctrls.items():
        if ctrl.get("blueprint") != "damped_lwt_comfort_trim" or ctrl.get("mixed_blueprints"):
            continue
        for action in ctrl.get("actions") or ():
            ent = action.get("entity")
            ts, offset = number(action.get("ts")), number(action.get("new"))
            if (action.get("kind") == "step" and roles.get(ent) == "lwt_offset"
                    and ts is not None and first <= ts <= now and offset is not None and abs(offset) <= MAX_TRIM_K):
                offsets[(automation, ent)].append((ts, offset))
    if len(offsets) != 1:
        return {"days": 0, "offset_k": None}
    (automation, _), steps = next(iter(offsets.items()))
    # Do not mix a handover, restored value or manual offset with this controller's evidence.
    after = min(ts for ts, _ in steps)
    for auto, ctrl in ctrls.items():
        for action in ctrl.get("actions") or ():
            ts = number(action.get("ts"))
            if (roles.get(action.get("entity")) == "lwt_offset" and ts is not None and after <= ts <= now
                    and action.get("kind") in ct.WRITE_KINDS
                    and (auto != automation or action.get("kind") != "step")):
                after = ts
    for change in state.get("changes") or ():
        ts = number(change.get("ts"))
        if (roles.get(change.get("entity")) == "lwt_offset" and ts is not None and after <= ts <= now
                and change.get("by") in ("user", "external", "pending")):
            after = ts
    by_day: dict[str, list[float]] = defaultdict(list)
    for ts, offset in steps:
        if ts >= after:
            by_day[datetime.fromtimestamp(ts, tz=zone).date().isoformat()].append(offset)
    days = len(by_day)
    return {"days": days, "offset_k": round(median([median(v) for v in by_day.values()]), 2) if days >= MIN_DAYS else None}
