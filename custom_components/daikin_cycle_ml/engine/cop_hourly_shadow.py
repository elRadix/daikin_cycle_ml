"""One-hour heating COP challenger, isolated from advice and control."""
from __future__ import annotations

from typing import Any

from . import cop_context, day_expect
from .cop_context_evidence import HOUR, MIN_SAMPLES, QUARTER

MODEL = "planner_persistence_half_v2"
TRAIN = 48
CALIBRATE = 16
KEEP = 192


def blend(planner: float, previous_cop: float) -> float:
    """Shrink the latest observed deviation from Planner halfway towards zero."""
    return (planner + previous_cop) / 2


def observe(state: dict[str, Any], row: dict[str, Any], quality: str) -> None:
    """Accumulate a single UTC hour. Issue before the next hour's first sample."""
    now = row["ts"]
    hour = int(now // HOUR)
    if now <= state.get("last", -1):
        return
    acc = state.get("bucket")
    if not acc or acc["hour"] != hour:
        if acc and not acc["closed"]:
            _miss(state)
        acc = {"hour": hour, "count": 0, "quarters": 0, "cop": 0., "outdoor": 0., "closed": False}
        state["bucket"] = acc
    if acc["closed"]:
        return
    gap = now - state.get("last", now)
    if not acc["count"] and "pending" in state and not 300 <= gap <= 360:
        _miss(state)
    state["last"] = now
    if (row["mode"] != "heating" or quality != "reported"
            or (acc["count"] and not 300 <= gap <= 360)):
        acc["closed"] = True
        _miss(state)
        return
    acc["quarters"] |= 1 << int(now % HOUR // QUARTER)
    acc["count"] += 1
    acc["cop"] += row["cop"]
    acc["outdoor"] += row["outdoor"]
    if now % HOUR < HOUR - 300:
        return
    acc["closed"] = True
    if acc["quarters"] != 15 or acc["count"] < MIN_SAMPLES:
        _miss(state)
        return
    _finish(state, hour, acc["cop"]/acc["count"], acc["outdoor"]/acc["count"], acc["count"])


def break_continuity(state: dict[str, Any]) -> None:
    """Keep mature evidence, but do not finish an hour across a source change."""
    state.pop("bucket", None)
    _miss(state)


def _miss(state: dict[str, Any]) -> None:
    if state.pop("pending", None) is not None:
        state["missed"] = state.get("missed", 0) + 1


def _finish(state: dict[str, Any], hour: int, cop: float, outdoor: float, count: int) -> None:
    previous = state.get("pending")
    train = state.setdefault("train", [])
    calibration = state.setdefault("calibration", [])
    if previous:
        if previous["target"] != hour:
            _miss(state)
        elif len(train) < TRAIN:
            train.append([previous["outdoor"], cop, count])
        elif previous["planner"] is not None:
            errors = [previous["planner"]-cop, previous["blend"]-cop]
            if len(calibration) < CALIBRATE:
                calibration.append(errors)
            else:
                state["errors"] = [*state.get("errors", []), errors][-KEEP:]
        else:
            state["unavailable"] = state.get("unavailable", 0) + 1
            # Slide an unsupported cohort only before any forecasts are evaluated.
            if not calibration and not day_expect.hourly_bands((x, y, n) for x, y, n in train):
                train.pop(0)
                train.append([previous["outdoor"], cop, count])
    base = None
    if len(train) == TRAIN:
        bands = day_expect.hourly_bands((x, y, n) for x, y, n in train)
        base = day_expect.cop_at(bands, outdoor)
    state["pending"] = {"outdoor": outdoor, "target": hour+1, "planner": base,
                        "blend": blend(base, cop) if base is not None else None}


def summary(state: dict[str, Any]) -> dict[str, Any]:
    """Report only paired errors. No raw samples, identifiers or forecast times."""
    errors = state.get("errors", [])
    cal = state.get("calibration", [])
    result: dict[str, Any] = {"model": MODEL, "training_pairs": len(state.get("train", [])),
                              "calibration_pairs": len(cal), "paired_hours": len(errors),
                              "missed_windows_total": state.get("missed", 0),
                              "unavailable_total": state.get("unavailable", 0)}
    for i, key in enumerate(("planner", "blend")):
        values = [pair[i] for pair in errors]
        radius = cop_context.interval_radius([pair[i] for pair in cal])
        result[key] = {"mae": sum(map(abs, values))/len(values) if values else None,
                       "bias": sum(values)/len(values) if values else None,
                       "radius": radius,
                       "coverage": sum(abs(e) <= radius for e in values)/len(values)
                       if values and radius is not None else None}
    return result
