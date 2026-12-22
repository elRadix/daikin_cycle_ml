"""#1530: size the draws by the heat the next reheat put back.

One sensor halfway up a stratified tank sees when water is drawn, not how
much: a small draw barely moves it, a large one leaves it in cold water
while the top is still hot. Between two full reheats the tank ends equally
mixed, so the heat measured in between is what was drawn plus what was lost:

    drawn = heat in + stored at the first end - stored at the second end - loss

The draws found in that period share the difference in proportion, so their
times stay as measured. A period without a detected draw, with a heater, an
unmeasured run or an implausible factor keeps the sensor's own sizes.
Pure: no Home Assistant import (engine rule).
"""
from __future__ import annotations

from bisect import bisect_right
from collections.abc import Mapping, Sequence
from typing import Any

from . import dhw_tank as tank

FULL_WITHIN_K = 5.0            # a reheat this close to the warmest one mixes the whole tank
MAX_PERIOD_S = 3 * 86400
FACTOR = (0.3, 4.0)            # outside this the balance itself is not credible
END_AGE_S = 2 * tank.STEP_S


def _ends(
    samples: Sequence[tank.Sample], runs: Sequence[Mapping[str, Any]],
) -> list[tuple[Mapping[str, Any], float | None]]:
    """The tank temperature each run ended with; None without a fresh sample."""
    out: list[tuple[Mapping[str, Any], float | None]] = []
    for run in runs:
        end = float(run["end_ts"])
        i = bisect_right(samples, end, key=lambda s: s[0]) - 1
        fresh = i >= 0 and end - samples[i][0] <= END_AGE_S
        out.append((run, samples[i][1] if fresh else None))
    return out


def _covered(samples: Sequence[tank.Sample], start: float, end: float) -> bool:
    """No hole in which a draw could have been missed."""
    a = bisect_right(samples, start, key=lambda s: s[0])
    b = bisect_right(samples, end, key=lambda s: s[0])
    times = [start, *(s[0] for s in samples[a:b]), end]
    return all(y - x <= tank.GAP_S for x, y in zip(times, times[1:], strict=False))


def reconcile(draws: Sequence[dict[str, Any]], samples: Sequence[tank.Sample], runs: Sequence[Mapping[str, Any]],
              litres: float, loss_kwh_day: float | None) -> list[dict[str, Any]]:
    """``draws`` with the energy corrected where a full period allows it."""
    out = [dict(d) for d in draws]
    if loss_kwh_day is None:
        return out
    ends = _ends(samples, runs)
    known = [t for _, t in ends if t is not None]
    if not known:
        return out
    # A disinfection run is hotter than an ordinary one: compare with the median.
    usual = sorted(known)[len(known) // 2]
    full = [i for i, (_, t) in enumerate(ends) if t is not None and t >= usual - FULL_WITHIN_K]
    for a, b in zip(full, full[1:], strict=False):
        first, second = float(ends[a][0]["end_ts"]), float(ends[b][0]["end_ts"])
        heat = [ends[i][0].get("kwh") for i in range(a + 1, b + 1)]
        plain = all(ends[i][0].get("compressor_only") for i in range(a + 1, b + 1))
        mine = [d for d in out if first <= d["onset_ts"] < second]
        seen = sum(d["kwh"] for d in mine)
        if (not plain or any(k is None or k <= 0 for k in heat) or seen <= 0
                or second - first > MAX_PERIOD_S or not _covered(samples, first, second)):
            continue
        stored = tank.kwh(float(ends[a][1] or 0) - float(ends[b][1] or 0), litres)
        drawn = sum(float(k or 0) for k in heat) + stored - loss_kwh_day * (second - first) / 86400
        factor = drawn / seen
        if not FACTOR[0] <= factor <= FACTOR[1]:
            continue
        for d in mine:
            energy = d["kwh"] * factor
            d.update(kwh=round(energy, 2), litres_40=round(tank.litres_40(energy)), measured=True)
    return out
