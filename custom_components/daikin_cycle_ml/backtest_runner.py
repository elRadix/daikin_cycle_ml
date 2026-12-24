"""#646 §4 + §5: backtest and readiness in Home Assistant.

``async_update`` runs with the savings refresh (every 6 h): it replays the
last 30 finalised days for every blueprint (``engine/backtest.py``) and
keeps the result on ``coordinator.backtest``. ``readiness`` builds the
checklist per blueprint (``engine/readiness.py``) from what the
integration knows now; the control sensor shows both (attributes
``backtest`` and ``readiness``).
"""
from __future__ import annotations

import datetime as dt
import time
from collections.abc import Mapping, Sequence
from typing import Any

from homeassistant.core import HomeAssistant

from .engine import backtest as bt
from .engine import control_tracker as ct
from .engine import day_expect as de
from .engine import period_reports as pr
from .engine import readiness as rd

BLUEPRINTS = tuple(rd.NEEDS)


async def _hours(conn: Any, first: str, last: str, tz: dt.tzinfo) -> list[dict[str, Any]]:
    start = dt.datetime.combine(dt.date.fromisoformat(first), dt.time(), tzinfo=tz).timestamp()
    end = dt.datetime.combine(dt.date.fromisoformat(last) + dt.timedelta(days=1), dt.time(), tzinfo=tz).timestamp()
    async with conn.execute(
        "SELECT ts_hour, outdoor_mean, lwt_mean, cop_mean, n_samples FROM cop_hourly "
        "WHERE mode = 'heating' AND ts_hour >= ? AND ts_hour < ?", (int(start // 3600), int(end // 3600)),
    ) as cur:
        rows = await cur.fetchall()
    return [{"ts": float(h) * 3600.0, "day": dt.datetime.fromtimestamp(float(h) * 3600.0, tz).date().isoformat(),
             "t_out": t, "lwt": lwt, "cop": cop, "n": n} for h, t, lwt, cop, n in rows]


async def _room(hass: HomeAssistant, coordinator: Any, days: int) -> dict[float, float]:
    entity = getattr(coordinator, "indoor_temp_entity", None)
    if not entity:
        return {}
    from .coordinator import _room_statistics  # pylint: disable=import-outside-toplevel
    out: dict[float, float] = {}
    for r in await _room_statistics(hass, str(entity), days + 1):
        if isinstance(r.get("mean"), (int, float)):
            out[float(r["start"])] = float(r["mean"])
    return out


def target_of(hass: HomeAssistant, coordinator: Any) -> float | None:
    from .coordinator import resolve_room_setpoint  # pylint: disable=import-outside-toplevel
    sp, _src = resolve_room_setpoint(hass, getattr(coordinator, "options", None) or {}, None)
    return sp


async def async_update(hass: HomeAssistant, coordinator: Any, conn: Any, *, final: Sequence[str],
                       by_day: Mapping[str, Mapping[str, Mapping[str, Any]]], tz: dt.tzinfo,
                       now: float | None = None) -> dict[str, Any]:
    days = list(final)[-bt.WINDOW_D:]
    hl = getattr(coordinator, "_heat_loss", None) or {}
    settings = ct.suggestions(getattr(coordinator, "options", None) or {}, hl.get("turnover_c"))
    target = target_of(hass, coordinator)
    ua = hl.get("ua_w_k")
    ua_kw = float(ua) / 1000.0 if isinstance(ua, (int, float)) and hl.get("published") else None
    hours: list[dict[str, Any]] = []
    past: dict[str, Any] = {"hours": [], "water_days": []}
    if days:
        day_map = {d: {"heat_el": ((by_day[d].get("heating") or {}).get("data") or {}).get("el_kwh"),
                       "t_in": ((by_day[d].get(pr.ALL) or {}).get("data") or {}).get("indoor_mean")}
                   for d in days}
        hourly = [h for h in await _hours(conn, days[0], days[-1], tz) if h["day"] in day_map]
        room = await _room(hass, coordinator, len(days))
        hours = bt.hours_of(day_map, hourly, room)
        # Observation days need the room of that hour, never the mean of the day (#1537).
        past = {"hours": [{**h, "room": room.get(h["ts"])} for h in hours],
                "water_days": [d for d in days if ((by_day[d].get("dhw") or {}).get("data") or {}).get("el_kwh")]}
    res = {"window_days": bt.WINDOW_D, "history_days": len(final), "target": target,
           "settings": {k: settings[k] for k in ("basis", "turnover_c", "turnover_learned", "cooldown_h")},
           "blueprints": {b: bt.run(b, hours, settings, target=target, ua_kw_k=ua_kw) for b in BLUEPRINTS},
           "ts": round(time.time() if now is None else now)}
    coordinator.backtest = res
    coordinator.observation_history = past
    return res


def readiness(hass: HomeAssistant, coordinator: Any, controls: Mapping[str, Any] | None) -> dict[str, Any]:
    """The checklist per blueprint and the #653 act gate inputs."""
    from .const import HOME_PROFILE_KEYS  # pylint: disable=import-outside-toplevel
    opts = getattr(coordinator, "options", None) or {}
    back = getattr(coordinator, "backtest", None) or {}
    f = rd.facts(heat_loss=getattr(coordinator, "_heat_loss", None), room_sensor=getattr(coordinator, "indoor_temp_entity", None),
                 controls=controls, energy_lines=(getattr(coordinator, "energy_setup", None) or {}).get("lines"),
                 history_days=int(back.get("history_days") or 0),
                 home_profile={k: opts.get(k) for k in HOME_PROFILE_KEYS})
    out = rd.all_checklists(f)
    for name, check in out.items():
        b = (back.get("blueprints") or {}).get(name) or {}
        check["backtest"] = b.get("reason") is None and bool(b)
    # #642 PR 2: the hot-water boost's check is the hot-water COP fitted on own runs
    out["smart_hot_water"]["backtest"] = bool((getattr(coordinator, "dhw_schedule", None) or {}).get("cop_model"))
    # #641 PR 4: the solar boost's check is the forecast learning with a score (7 days of an hour slot)
    learning = (getattr(coordinator, "solar_plan", None) or {}).get("learning") or {}
    out["solar_boost"]["backtest"] = learning.get("skill") is not None
    # #643 PR 4: the pre-heat's check is a feasible house plan on measured COP (replayed in tests)
    house = (getattr(coordinator, "day_plan", None) or {}).get("house") or {}
    out["cheap_hours_preheat"]["backtest"] = bool(house.get("ok")) and house.get("cop") == "measured"
    return out
