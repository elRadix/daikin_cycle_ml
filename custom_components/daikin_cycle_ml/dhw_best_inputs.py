"""What the best hot-water start needs to know about this home today (#1581)."""
from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from homeassistant.core import HomeAssistant

from .control_ledger import price_source
from .engine import weather_forecast as wf
from .engine.dhw_comfort import _num

SOLAR_FRESH_S = 2 * 3600.0
REFRESH_S = 3600.0
RECHECK_S = 900.0           # a moved run is compared more often in the hour before it starts


def _battery(coordinator: Any) -> bool:
    line = ((getattr(coordinator, "energy_setup", None) or {}).get("lines") or {}).get("battery") or {}
    return bool(line) and line.get("status") != "not_used"


def solar(coordinator: Any, now: float) -> tuple[dict[float, float], dict[float, float]]:
    """(kWh above the house per hour, the part that would be sold), today and tomorrow.

    The heat pump itself is left out: during a hot-water run it does not heat the
    house. With a battery only what the solar plan leaves after charging is sold.
    """
    data = getattr(coordinator, "solar_plan", None) or {}
    stamp = _num(data.get("ts"))
    today = data.get("plan") or {}
    if stamp is None or not 0 <= now - stamp <= SOLAR_FRESH_S or today.get("base_src") != "learned":
        return {}, {}
    own: dict[float, float] = {}
    spare: dict[float, float] = {}
    for row in today.get("rows") or ():
        if row["ts"] >= stamp:              # the hour that runs holds only what is left of it
            own[row["ts"]] = max(0.0, row["pv"] - row["base"])
            spare[row["ts"]] = row["spare"]
    for row in data.get("tomorrow") or ():
        own[row["ts"]] = max(0.0, row["pv"] - row["base"])
    return own, spare if _battery(coordinator) else own


def spare_kwh(coordinator: Any, now: float, start: float, end: float) -> float:
    """#1957: solar power that nothing else takes between two moments: not the house, the battery or the usual heating."""
    data = getattr(coordinator, "solar_plan", None) or {}
    stamp, plan = _num(data.get("ts")), data.get("plan") or {}
    if stamp is None or not 0 <= now - stamp <= SOLAR_FRESH_S or plan.get("base_src") != "learned":
        return 0.0
    return float(sum(row["spare"] * max(0.0, min(end, row["ts"] + 3600.0) - max(start, row["ts"])) / 3600.0
                     for row in plan.get("rows") or () if row["ts"] >= stamp))


def price(coordinator: Any, now: float) -> Callable[[float], float | None]:
    """The import price of an hour: the fixed tariff, else today's price rows."""
    source = price_source(coordinator) or {}
    if source.get("kind") == "fixed":
        return lambda _: float(source["number"])
    day = getattr(coordinator, "day_plan", None) or {}
    stamp = _num(day.get("ts"))
    rows = {r["ts"]: r.get("v") for r in (day.get("price") or [])
            } if stamp is not None and 0 <= now - stamp <= wf.STALE_S else {}
    return lambda ts: _num(rows.get(ts))


def due(hass: HomeAssistant, coordinator: Any, judged: float, now: float | None = None) -> bool:
    """Solar and prices change during the day: compare again every hour, at once when they first arrive."""
    now = time.time() if now is None else now
    plan = ((getattr(coordinator, "dhw_schedule", None) or {}).get("move_plan") or {}).get("compare")
    if not plan:
        return False
    own, _ = solar(coordinator, now)
    moved = getattr(getattr(coordinator, "dhw_tank", None), "moved", None)
    if moved is not None and 0 < min(moved) - now <= REFRESH_S and now - judged >= RECHECK_S:
        return True
    known = bool(own) or price(coordinator, now)(plan["usual_ts"] - plan["usual_ts"] % 3600) is not None
    missing = bool(own) and not plan["solar_known"] and any(h <= plan["usual_ts"] < h + 86400 for h in own)
    return known and (now - judged >= REFRESH_S or missing and now - judged >= 300)
