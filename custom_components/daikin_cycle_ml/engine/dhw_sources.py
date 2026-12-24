"""Which power heated the tank: own solar, the battery or the grid, minute by minute.

The energy meters count kWh. The energy between two readings is spread evenly over
the time between them, so a meter that steps 0.1 kWh still gives the power of a slot.
A step after a long silence belongs to its last half hour. The heat pump gets the same
mix as the whole house, or solar first when the user chose that (``solar_share``).
Pure: no Home Assistant import.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

SLOT_S = 300.0
SPREAD_S = 1800.0
RESET = 0.9                 # a counter that falls below this part of its value started again
NAMES = ("hp", "solar", "import", "export", "b_in", "b_out")

Steps = list[tuple[float, float, float]]          # (from, to, kWh)


def steps(points: Sequence[tuple[float, float | None]]) -> Steps:
    """The energy between the readings of one meter; an outage is spread over its whole gap."""
    out: Steps = []
    last: tuple[float, float] | None = None
    gap = False
    for ts, value in points:
        if value is None:
            gap = True
            continue
        if last is not None and ts > last[0]:
            used = value - last[1] if value >= last[1] else value if value < last[1] * RESET else 0.0
            if used > 0:
                out.append((last[0] if gap else max(last[0], ts - SPREAD_S), ts, used))
        last, gap = (ts, value), False
    return out


def between(found: Steps, a: float, b: float) -> float:
    return sum(kwh * (min(b, t1) - max(a, t0)) / (t1 - t0) for t0, t1, kwh in found if t1 > a and t0 < b)


def split(row: Mapping[str, float], *, first: bool) -> tuple[float, float, float]:
    """(direct solar, battery, grid) kWh of the heat pump in one slot."""
    hp = row["hp"]
    kept = max(0.0, row["solar"] - row["export"])
    charge = min(row["b_in"], kept)
    sun, battery = kept - charge, row["b_out"]
    if first:
        direct = min(hp, sun)
        stored = min(hp - direct, battery)
        return direct, stored, hp - direct - stored
    grid = max(0.0, row["import"] - (row["b_in"] - charge))
    house = sun + battery + grid
    if house <= 0:
        return 0.0, 0.0, hp
    return hp * sun / house, hp * battery / house, hp * grid / house


def run(found: Mapping[str, Steps], start: float, end: float, *, first: bool) -> dict[str, Any] | None:
    """The kWh of one run, slot by slot; None while the heat pump meter shows nothing."""
    total = {"hp": 0.0, "solar": 0.0, "direct": 0.0, "battery": 0.0, "grid": 0.0}
    ts = start
    while ts < end:
        to = min(end, ts + SLOT_S)
        row = {name: between(found.get(name, []), ts, to) for name in NAMES}
        parts = split(row, first=first)
        for name, kwh in zip(total, (row["hp"], row["solar"], *parts), strict=True):
            total[name] += kwh
        ts = to
    if total["hp"] <= 0:
        return None
    return {"start_ts": start, "end_ts": end, "kwh": {name: round(kwh, 2) for name, kwh in total.items()}}
