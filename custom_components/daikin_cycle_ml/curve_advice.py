"""#660: the two-point heating curve advice, worked out every hour from the
finalised days (``daily_stats``) with ``engine/curve_2pt.py``. Advice only:
nothing is written to the unit. Read by the ``heating_curve_advice``
sensor (attribute ``curve_2pt``) and the diagnostics section ``curve_2pt``.
"""
from __future__ import annotations

import time
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import aiosqlite
from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import async_track_time_interval

from .const import CONF_HEATING_SYSTEM, DEFAULT_COMFORT_MIN_C
from .engine import curve_2pt as c2
from .storage import reports as rp

DAYS = 120
EVERY = timedelta(hours=1)


def points(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Daily points of the finalised days (mode ``all`` + ``heating``)."""
    by_day: dict[str, dict[str, Any]] = {}
    for r in rows:
        if r["finalised"]:
            by_day.setdefault(r["day"], {})[r["mode"]] = r["data"]
    out = []
    for day, modes in sorted(by_day.items()):
        p = c2.day_point(modes.get("all") or {}, modes.get("heating"))
        if p is not None:
            out.append({"day": day, **p})
    return out


def target_c(hass: HomeAssistant, coordinator: Any) -> float:
    from .coordinator import resolve_room_setpoint  # noqa: PLC0415
    opts = getattr(coordinator, "options", None) or {}
    sp, _src = resolve_room_setpoint(hass, opts, None)
    if sp is not None:
        return float(sp)
    v = opts.get("comfort_min_c")
    return float(v) if isinstance(v, (int, float)) else DEFAULT_COMFORT_MIN_C


async def async_refresh(hass: HomeAssistant, coordinator: Any, now: float | None = None) -> dict[str, Any]:
    now = time.time() if now is None else now
    first = time.strftime("%Y-%m-%d", time.localtime(now - DAYS * 86400))
    last = time.strftime("%Y-%m-%d", time.localtime(now))
    rows = await rp.fetch_days(coordinator.db._require(), first, last)
    pts = points(rows)
    hl = getattr(coordinator, "_heat_loss", None) or {}
    house = hl if hl.get("published") and hl.get("ua_w_k") else None
    opts = getattr(coordinator, "options", None) or {}
    limit = hl.get("turnover_c")
    res = c2.advise(pts, house=house, target_c=target_c(hass, coordinator),
                    heating_system=str(opts.get(CONF_HEATING_SYSTEM) or "unknown"),
                    limit_c=float(limit) if isinstance(limit, (int, float)) else None)
    coordinator.curve_2pt = res
    coordinator.curve_2pt_points = pts
    return res


async def async_setup_curve_advice(hass: HomeAssistant, coordinator: Any) -> Callable[[], None] | None:
    db = getattr(coordinator, "db", None)
    if db is None or not isinstance(getattr(db, "_conn", None), aiosqlite.Connection):
        return None
    await async_refresh(hass, coordinator)

    async def _tick(_now: Any = None) -> None:
        await async_refresh(hass, coordinator)

    return async_track_time_interval(hass, _tick, EVERY, cancel_on_shutdown=True)


def diagnostics(coordinator: Any) -> dict[str, Any] | None:
    res = getattr(coordinator, "curve_2pt", None)
    if res is None:
        return None
    return {"advice": res, "points": getattr(coordinator, "curve_2pt_points", None)}
