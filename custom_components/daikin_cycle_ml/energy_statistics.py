"""#646 §9: running totals for Home Assistant's long-term statistics.

Called by ``savings_tracker.async_refresh`` every 6 h with the finalised
days. Each new day adds once to the totals of ``engine/energy_totals.py``
(model_state ``energy_totals``); the four total sensors read
``coordinator.energy_totals``. Prices come from the control ledger's price
lookup (#652). Green kWh from the recorder's hourly statistics: the heat
pump meter (the Energy dashboard's device line, else this integration's
own ``electrical_energy_total_today``), the solar lines and the grid
export lines.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from . import control_ledger
from .const import DOMAIN
from .engine import energy_totals as et
from .engine import period_reports as pr

TOTALS_KEY = "energy_totals"
HP_SENSOR_KEY = "electrical_energy_total_today"


def _lines(coordinator: Any) -> Mapping[str, Any]:
    return ((getattr(coordinator, "energy_setup", None) or {}).get("lines") or {})


def meters(hass: HomeAssistant, coordinator: Any) -> dict[str, Any]:
    """The statistic ids for green kWh: heat pump, solar, export."""
    lines = _lines(coordinator)
    hp = (lines.get("heat_pump_meter") or {}).get("entity")
    if not isinstance(hp, str):
        hp = er.async_get(hass).async_get_entity_id(
            "sensor", DOMAIN, f"{DOMAIN}_{coordinator.entry.entry_id}_{HP_SENSOR_KEY}")
    solar = [e for e in (lines.get("solar") or {}).get("entities") or [] if isinstance(e, str)]
    export = [e for e in (lines.get("grid") or {}).get("exports") or [] if isinstance(e, str)]
    return {"heat_pump": hp, "solar": solar, "export": export}


async def _hourly(hass: HomeAssistant, ids: Sequence[str], start: dt.datetime,
                  end: dt.datetime) -> dict[str, dict[float, float]]:
    """Hourly ``change`` per statistic id; {} without a recorder."""
    if not ids or "recorder" not in hass.config.components:
        return {}
    from homeassistant.components.recorder.statistics import (  # pylint: disable=import-outside-toplevel
        statistics_during_period,
    )
    from homeassistant.helpers.recorder import get_instance  # pylint: disable=import-outside-toplevel
    res = await get_instance(hass).async_add_executor_job(
        statistics_during_period, hass, start, end, set(ids), "hour", None, {"change"})
    out: dict[str, dict[float, float]] = {}
    for sid, rows in (res or {}).items():
        out[sid] = {float(r["start"]): float(ch) for r in rows
                    if isinstance(ch := r.get("change"), (int, float))}
    return out


def _sum(series: Sequence[Mapping[float, float]]) -> dict[float, float]:
    out: dict[float, float] = {}
    for s in series:
        for h, v in s.items():
            out[h] = out.get(h, 0.0) + v
    return out


async def green_by_day(hass: HomeAssistant, m: Mapping[str, Any], days: Sequence[str],
                       tz: dt.tzinfo) -> dict[str, float | None]:
    """Green kWh of each of ``days`` (sorted); None without solar or meter."""
    if not days or not m["solar"] or not isinstance(m["heat_pump"], str):
        return {d: None for d in days}
    start = dt.datetime.combine(dt.date.fromisoformat(days[0]), dt.time(), tzinfo=tz)
    end = dt.datetime.combine(dt.date.fromisoformat(days[-1]) + dt.timedelta(days=1), dt.time(), tzinfo=tz)
    stats = await _hourly(hass, [m["heat_pump"], *m["solar"], *m["export"]], start, end)
    hp = stats.get(m["heat_pump"]) or {}
    solar = _sum([stats.get(s) or {} for s in m["solar"]])
    export = _sum([stats.get(s) or {} for s in m["export"]])
    out: dict[str, float | None] = {}
    for d in days:
        lo = dt.datetime.combine(dt.date.fromisoformat(d), dt.time(), tzinfo=tz).timestamp()
        hi = dt.datetime.combine(dt.date.fromisoformat(d) + dt.timedelta(days=1), dt.time(), tzinfo=tz).timestamp()
        day_hp = {h: v for h, v in hp.items() if lo <= h < hi}
        out[d] = et.green_hours(day_hp, {h: v for h, v in solar.items() if lo <= h < hi}, export) \
            if day_hp else None
    return out


async def async_update(hass: HomeAssistant, coordinator: Any, *, final: Sequence[str],
                       by_day: Mapping[str, Mapping[str, Mapping[str, Any]]],
                       blocks: Mapping[str, Mapping[str, Any]], tz: dt.tzinfo) -> dict[str, Any]:
    """Add the finalised days after the stored ``through`` day."""
    db = coordinator.db
    stored = await db.async_get_model_state(TOTALS_KEY)
    acc = stored if isinstance(stored, dict) and stored.get("v") == et.TOTALS_VERSION else et.empty()
    new = [d for d in final if acc["through"] is None or d > acc["through"]]
    src = control_ledger.price_source(coordinator)
    m = meters(hass, coordinator)
    prices = await control_ledger.day_prices(hass, src, new, tz)
    green = await green_by_day(hass, m, new, tz)
    items = [et.day_item(d, blocks.get(d), ((by_day[d].get(pr.ALL) or {}).get("data") or {}).get("el_kwh"),
                         prices[d], green[d]) for d in new]
    res = et.fold(acc, items)
    if res != stored:
        await db.async_set_model_state(TOTALS_KEY, res)
    out = {**res, "price": src, "meters": m}
    coordinator.energy_totals = out
    return out
