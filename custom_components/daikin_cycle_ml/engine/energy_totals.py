"""#646 §9: running totals for long-term statistics and the Energy dashboard.

Four totals, each a sum over finalised days that is added once and never
taken out again (a statistic that goes down because an old day left a
window would read as a loss in Home Assistant's history):

- ``savings_kwh``: the saved kWh of every judged day after the freeze
  (#639); it goes down on a day that used more than the baseline.
- ``avoided_cost``: ``saved_kwh`` x the day's import price.
- ``heat_cost``: the heat pump's electricity of the day x the day's price.
- ``green_kwh``: the heat pump's electricity covered by the home's own
  solar, hour by hour: ``min(heat pump, solar - export)``. The heat pump
  gets the first claim on the solar the home used itself, so this is an
  upper bound when other loads ran in the same hour.

A day without a price adds nothing to the two cost totals; a day without
solar data adds nothing to ``green_kwh``. ``days_*`` count the days each
total holds. Pure: no Home Assistant import.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

TOTALS_VERSION = 1
KEYS = ("savings_kwh", "avoided_cost", "heat_cost", "green_kwh")


def _num(x: Any) -> float | None:
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def empty() -> dict[str, Any]:
    return {"v": TOTALS_VERSION, "through": None, **{k: 0.0 for k in KEYS},
            **{f"days_{k}": 0 for k in KEYS}, "first_day": None}


def green_hours(hp: Mapping[float, float], solar: Mapping[float, float],
                export: Mapping[float, float]) -> float | None:
    """Heat pump kWh covered by own solar over the hours of ``hp``; None
    when no solar hour is known."""
    if not solar:
        return None
    total = 0.0
    for hour, el in hp.items():
        own = max(0.0, solar.get(hour, 0.0) - export.get(hour, 0.0))
        total += min(max(0.0, el), own)
    return total


def day_item(day: str, block: Mapping[str, Any] | None, el_kwh: Any, price: Any,
             green_kwh: Any) -> dict[str, Any]:
    """What one finalised day adds."""
    saved = _num((block or {}).get("saved_kwh")) if (block or {}).get("reason") is None else None
    p, el = _num(price), _num(el_kwh)
    return {"day": day,
            "savings_kwh": saved,
            "avoided_cost": saved * p if saved is not None and p is not None else None,
            "heat_cost": el * p if el is not None and p is not None else None,
            "green_kwh": _num(green_kwh)}


def fold(acc: Mapping[str, Any] | None, items: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Add the days after ``acc['through']`` in day order."""
    out = dict(acc) if isinstance(acc, Mapping) and acc.get("v") == TOTALS_VERSION else empty()
    for it in sorted(items, key=lambda i: str(i["day"])):
        if out["through"] is not None and str(it["day"]) <= str(out["through"]):
            continue
        for k in KEYS:
            if (val := _num(it.get(k))) is not None:
                out[k] = round(float(out[k]) + val, 4)
                out[f"days_{k}"] = int(out[f"days_{k}"]) + 1
        out["first_day"] = out["first_day"] or it["day"]
        out["through"] = it["day"]
    return out


def state(acc: Mapping[str, Any] | None, key: str) -> float | None:
    """The sensor value: None until the total holds a day."""
    if not isinstance(acc, Mapping) or not acc.get(f"days_{key}"):
        return None
    return round(float(acc[key]), 3)
