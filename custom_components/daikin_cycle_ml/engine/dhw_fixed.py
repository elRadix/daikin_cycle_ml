"""#1964: what a tank that follows the use saves against one fixed temperature.

The better COP of cooler water is already in the measured day (#1918). Here is the
rest: the heat that a cooler tank loses less, and a warmer one more. The same hot
water is drawn from both, so the difference made by a run stays until the next run.
Pure: no Home Assistant import.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

ROOM_C = 20.0             # around the tank
MIN_DIFF_K = 5.0          # below this the measured loss says nothing about the tank


def spans(log: Sequence[Mapping[str, Any]], now: float) -> list[tuple[float, float]]:
    """When DCM chose the temperature. An entry without ``c`` is the moment that it stopped."""
    ends = [row["ts"] for row in log[1:]] + [max(now, log[-1]["ts"])] if log else []
    return [(row["ts"], end) for row, end in zip(log, ends, strict=True) if row["c"] is not None]


def less_loss_kwh(log: Sequence[Mapping[str, Any]], start: float, end: float, *, kwh_k: float,
                  loss_kph: float, tank_c: float) -> float:
    """Heat that did not leak away between two moments; negative when the tank was hotter than the fixed temperature."""
    per_h = loss_kph / max(MIN_DIFF_K, tank_c - ROOM_C)                 # share of the difference that is lost per hour
    total = 0.0
    for i, row in enumerate(log):
        until = log[i + 1]["ts"] if i + 1 < len(log) else end
        hours = max(0.0, min(end, until) - max(start, row["ts"])) / 3600.0
        if row["c"] is not None:
            total += (row["base"] - row["c"]) * per_h * hours
    return round(total * kwh_k, 3)
