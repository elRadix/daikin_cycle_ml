"""#646 §8: the season the blueprints work in (no Home Assistant import).

- **heating**: the default; every blueprint may act.
- **summer**: the last complete days were all warmer than the heating limit:
  hot water only. Space-heating blueprints are paused and what they hold is
  put back (fail-safe release, reason ``season``).
- **cooling**: the unit cools (its live mode, or a climate entity set to
  ``cool``). Space-heating blueprints are paused too: a start / stop that
  sets ``heat`` or a trim that raises the water would work against cooling.

The heating limit is the learned turnover (the outdoor temperature where
the house stops needing heat, #495) within LIMIT_RANGE_C, else
DEFAULT_LIMIT_C. Only complete days decide summer, so the season changes
at most once a day; today's mean so far only stops it on a cold day.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

SEASONS = ("heating", "summer", "cooling")
DEFAULT_LIMIT_C = 16.0          # the usual heating limit of a Belgian / Dutch house
LIMIT_RANGE_C = (10.0, 22.0)    # a learned turnover outside this is not trusted
MIN_DAYS = 2                    # complete days above the limit before summer
TODAY_MARGIN_K = 3.0            # today may be this much colder and stay summer

# Blueprints that heat the house: paused in summer and while cooling. The
# guards (learning phase), hot water and the curve sync keep running.
SPACE_HEATING = frozenset({
    "damped_lwt_comfort_trim", "mild_weather_turnover_guard",
    "room_temp_climate_start_stop", "solar_boost", "cheap_hours_preheat",
    "hybrid_price_switch",
})


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x == x and abs(x) != float("inf") else None


def heating_limit(turnover_c: Any) -> tuple[float, str]:
    """The heating limit and where it comes from (``turnover`` / ``default``)."""
    t = _num(turnover_c)
    if t is not None and LIMIT_RANGE_C[0] <= t <= LIMIT_RANGE_C[1]:
        return round(t, 1), "turnover"
    return DEFAULT_LIMIT_C, "default"


def classify(prev_means: Mapping[str, Any] | None, today_mean: Any, turnover_c: Any,
             live_mode: Any = None, hvac_states: Iterable[Any] = ()) -> dict[str, Any]:
    """The season now: {"season", "reason", "limit_c", "limit_source", "days"}.

    ``prev_means``: day -> outdoor mean of the complete days before today.
    ``reason``: unit_cooling / warm_days / cold_day / too_few_days."""
    limit, src = heating_limit(turnover_c)
    days = {str(d): round(m, 1) for d, v in sorted((prev_means or {}).items())
            if (m := _num(v)) is not None}
    out: dict[str, Any] = {"limit_c": limit, "limit_source": src, "days": days}
    if str(live_mode or "").lower() == "cooling" or any(str(h).lower() == "cool" for h in hvac_states):
        return {"season": "cooling", "reason": "unit_cooling", **out}
    if len(days) < MIN_DAYS:
        return {"season": "heating", "reason": "too_few_days", **out}
    today = _num(today_mean)
    if all(m >= limit for m in days.values()) and (today is None or today >= limit - TODAY_MARGIN_K):
        return {"season": "summer", "reason": "warm_days", **out}
    return {"season": "heating", "reason": "cold_day", **out}


def paused(season: Mapping[str, Any] | None, blueprint: Any) -> bool:
    """A space-heating blueprint outside the heating season."""
    return (season or {}).get("season") in ("summer", "cooling") and str(blueprint) in SPACE_HEATING
