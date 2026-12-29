"""#643 PR 2: what the heat pump's electricity cost, hour by hour.

For each finalised day (``day_item``):

- ``cost``: the heat pump's kWh of every hour x that hour's price as you
  pay it (the tariff formula of #643 PR 1 is applied by the caller);
- ``eur_per_kwh_heat``: ``cost`` / the day's heat (``th_kwh``);
- ``normal_cost``: the same kWh at the usual times: spread over the
  heat pump's usual hourly shape (``profile``: its mean share per local
  hour over the days before) and priced hour by hour. ``saved`` =
  ``normal_cost`` - ``cost``: what running at other hours than usual
  gained (negative: lost). Only with a price that changes during the day
  and a shape from at least ``PROFILE_MIN_DAYS`` days;
- ``cheap_share``: the share of the kWh bought in the cheapest quarter
  of the day's hours.

``aggregate`` sums days into a period. Pure: no Home Assistant import.
"""
from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Any

COST_VERSION = 1
PROFILE_DAYS = 28            # the usual shape: the days before
PROFILE_MIN_DAYS = 7
MIN_DAY_KWH = 0.5            # a day below this is not judged (nothing to shift)
MIN_HOURS = 20               # hours with a price and a meter reading before a day counts
CHEAP_QUARTER = 0.25
MIN_SPREAD = 0.02            # (max - min) / mean of the day's prices before a counterfactual means anything


def _r(x: float | None, n: int = 3) -> float | None:
    return None if x is None else round(x, n)


def profile(days: Iterable[Mapping[int, float]]) -> dict[int, float] | None:
    """The mean share of a day's kWh per local hour (0..23), from days with
    kWh per local hour; None below ``PROFILE_MIN_DAYS`` usable days."""
    shares: list[dict[int, float]] = []
    for d in days:
        tot = sum(v for v in d.values() if v > 0)
        if tot >= MIN_DAY_KWH:
            shares.append({h: max(0.0, v) / tot for h, v in d.items()})
    if len(shares) < PROFILE_MIN_DAYS:
        return None
    out = {h: sum(s.get(h, 0.0) for s in shares) / len(shares) for h in range(24)}
    tot = sum(out.values())
    return {h: v / tot for h, v in out.items()}


def day_item(day: str, hours: Mapping[float, tuple[int, float | None, float | None]], *,
             heat_kwh: Any, usual: Mapping[int, float] | None, fixed: bool,
             expected_hours: int | None = None) -> dict[str, Any]:
    """``hours``: hour start -> (local hour, heat pump kWh, price)."""
    rows = [(lh, kwh, p) for lh, kwh, p in hours.values() if kwh is not None and p is not None and math.isfinite(kwh) and math.isfinite(p) and kwh >= 0]
    expected = len(hours) if expected_hours is None else expected_hours
    base: dict[str, Any] = {"v": COST_VERSION, "day": day, "priced_hours": len(rows), "expected_hours": expected}
    if len(rows) < MIN_HOURS:
        return {**base, "reason": "no_data"}
    kwh = sum(max(0.0, k) for _, k, _ in rows)
    cost = sum(max(0.0, k) * p for _, k, p in rows)
    prices = sorted(p for _, _, p in rows)
    mean_p = sum(prices) / len(prices)
    complete = len(rows) == expected
    heat = float(heat_kwh) if complete and isinstance(heat_kwh, (int, float)) and not isinstance(heat_kwh, bool) else None
    out: dict[str, Any] = {**base, "reason": None, "kwh": _r(kwh), "cost": _r(cost, 4),
                           "price_paid": _r(cost / kwh, 4) if kwh > 0 else None, "price_mean": _r(mean_p, 4),
                           "heat_kwh": _r(heat), "eur_per_kwh_heat": _r(cost / heat, 4) if heat else None,
                           "normal_cost": None, "saved": None, "cheap_share": None}
    if not complete:
        return {**out, "reason": "partial"}
    if kwh < MIN_DAY_KWH:
        return {**out, "reason": "idle"}
    spread = prices[-1] - prices[0]
    if fixed or spread == 0 or spread < MIN_SPREAD * (sum(abs(p) for p in prices) / len(prices)):
        return {**out, "reason": "flat_price"}
    cut = prices[max(0, int(len(prices) * CHEAP_QUARTER) - 1)]
    out["cheap_share"] = _r(sum(max(0.0, k) for _, k, p in rows if p <= cut) / kwh)
    if usual is None:
        return {**out, "reason": "no_profile"}
    repeat = Counter(lh for lh, _, _ in rows)
    weights = [usual.get(lh, 0.0) / repeat[lh] for lh, _, _ in rows]
    tot_w = sum(weights)
    if tot_w <= 0:
        return {**out, "reason": "no_profile"}
    normal = kwh * sum(w * p for w, (_, _, p) in zip(weights, rows, strict=True)) / tot_w
    return {**out, "normal_cost": _r(normal, 4), "saved": _r(normal - cost, 4)}


def aggregate(items: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """A period: sums of the days with a cost; the saving over the days
    that have one (``days_saved``)."""
    days = [i for i in items if i.get("cost") is not None]
    judged = [i for i in days if i.get("saved") is not None]
    kwh = sum(float(i["kwh"]) for i in days)
    cost = sum(float(i["cost"]) for i in days)
    heat = sum(float(i["heat_kwh"]) for i in days if i.get("heat_kwh"))
    cost_heat = sum(float(i["cost"]) for i in days if i.get("heat_kwh"))
    cheap = [i for i in days if i.get("cheap_share") is not None]
    ck = sum(float(i["kwh"]) for i in cheap)
    return {"days": len(days), "days_partial": sum(i.get("reason") == "partial" for i in days), "kwh": _r(kwh), "cost": _r(cost, 2),
            "price_paid": _r(cost / kwh, 4) if kwh > 0 else None,
            "eur_per_kwh_heat": _r(cost_heat / heat, 4) if heat > 0 else None,
            "days_saved": len(judged),
            "normal_cost": _r(sum(float(i["normal_cost"]) for i in judged), 2) if judged else None,
            "saved": _r(sum(float(i["saved"]) for i in judged), 2) if judged else None,
            "cheap_share": _r(sum(float(i["cheap_share"]) * float(i["kwh"]) for i in cheap) / ck) if ck > 0 else None}
