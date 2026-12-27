"""What asking for more heat in one hour does to the efficiency (#1839).

The measured COP belongs to the heat the house needs at that outdoor
temperature. More heat in the same hour needs warmer water, and a larger lift
lowers the COP. The home's own water temperatures show how much warmer.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from math import sqrt
from typing import Any, NamedTuple

APPROACH_K = 10.0       # both heat exchangers, as ``heat_dp.Params.hx_approach`` on each side
MIN_WATER_K = 2.0       # water this close to the room says nothing about the emitters
MAX_COP = 8.0


class Load(NamedTuple):
    ref_kw: float       # the heat the measured COP belongs to
    floor_kw: float     # the least the compressor makes: running shorter does not cool the water further
    per_kw: float       # relative extra lift per kW above it


def loads(fit: Mapping[str, Any], target: float, outdoor: Sequence[float],
          supply_c: Callable[[float], float]) -> list[Load] | None:
    """The load the measured COP belongs to, per hour. None without a usable water temperature."""
    ua, gains = float(fit["ua_w_k"]) / 1000.0, float(fit.get("gains_w") or 0.0) / 1000.0
    floor = float((fit.get("pmin") or {}).get("a_kw") or 0.0)

    def need(t: float) -> float:
        return max(0.0, ua * (target - t) - gains)
    cold = min([*outdoor, *(fit.get("t_out_range") or ())[:1]])
    water = supply_c(cold) - target
    emitter = max(need(cold), floor) / water if water >= MIN_WATER_K else 0.0      # kW per K of warmer water
    if emitter <= 0:
        return None
    out = []
    for t in outdoor:
        ref = max(need(t), floor)
        out.append(Load(ref, floor or ref, 1.0 / (emitter * max(APPROACH_K, supply_c(t) - t + APPROACH_K))))
    return out


def cop_at(cop: float, heat_kw: float, load: Load) -> float:
    lift = 1.0 + load.per_kw * (max(heat_kw, load.floor_kw) - load.ref_kw)
    return min(max(cop, MAX_COP), cop / max(0.5, lift))


def heat_cap(cop: float, power_kw: float, load: Load) -> float:
    """The heat from ``power_kw`` of electricity, at the COP of that heat."""
    s, b = load.per_kw, 1.0 - load.per_kw * load.ref_kw
    heat = (sqrt(b * b + 4.0 * s * power_kw * cop) - b) / (2.0 * s)
    return power_kw * cop_at(cop, heat, load)
