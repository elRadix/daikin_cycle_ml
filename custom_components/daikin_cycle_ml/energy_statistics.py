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
import logging
import math
from collections.abc import Mapping, Sequence
from typing import Any

from homeassistant.const import UnitOfEnergy
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util.unit_conversion import EnergyConverter

from . import control_ledger
from .const import DOMAIN
from .engine import energy_totals as et
from .engine import period_reports as pr

_LOGGER = logging.getLogger(__name__)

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
        get_metadata, statistics_during_period,
    )
    from homeassistant.helpers.recorder import get_instance  # pylint: disable=import-outside-toplevel
    def read() -> dict[str, Any]:
        # Recorder forbids combining explicit IDs with a statistic type.
        meta = get_metadata(hass, statistic_ids=set(ids))
        valid = {sid for sid, (_, m) in meta.items()
                 if m["has_sum"] and m["unit_class"] == EnergyConverter.UNIT_CLASS
                 and m["unit_of_measurement"] in EnergyConverter.VALID_UNITS}
        if not valid:
            return {}
        return statistics_during_period(
            hass, start, end, valid, "hour", {EnergyConverter.UNIT_CLASS: UnitOfEnergy.KILO_WATT_HOUR}, {"change"},
        )

    try:
        res = await get_instance(hass).async_add_executor_job(read)
    except Exception:
        _LOGGER.warning("Unable to read hourly energy statistics; will retry", exc_info=True)
        return {}
    out: dict[str, dict[float, float]] = {}
    for sid, rows in (res or {}).items():
        out[sid] = {float(r["start"]): float(ch) for r in rows
                    if isinstance(ch := r.get("change"), (int, float))
                    and not isinstance(ch, bool) and math.isfinite(ch)}
    return out


def _sum(series: Sequence[Mapping[float, float]]) -> dict[float, float]:
    out: dict[float, float] = {}
    for s in series:
        for h, v in s.items():
            out[h] = out.get(h, 0.0) + v
    return out


GREEN_RETRY_DAYS = 60
HOUR_S = 3600


def _green_day_bounds(day: str, tz: dt.tzinfo) -> tuple[float, float]:
    d = dt.date.fromisoformat(day)
    return (dt.datetime.combine(d, dt.time(), tzinfo=tz).timestamp(),
            dt.datetime.combine(d + dt.timedelta(days=1), dt.time(), tzinfo=tz).timestamp())


def _aligned(bounds: tuple[float, float]) -> bool:
    return all(ts % HOUR_S == 0 for ts in bounds)


async def green_by_day(hass: HomeAssistant, m: Mapping[str, Any], days: Sequence[str],
                       tz: dt.tzinfo) -> dict[str, float | None]:
    """Green kWh of each of ``days`` (sorted); None without solar or meter."""
    if not days or not m["solar"] or not isinstance(m["heat_pump"], str):
        return {d: None for d in days}
    start = dt.datetime.combine(dt.date.fromisoformat(days[0]), dt.time(), tzinfo=tz)
    end = dt.datetime.combine(dt.date.fromisoformat(days[-1]) + dt.timedelta(days=1), dt.time(), tzinfo=tz)
    # Recorder can carry an unobserved hour's consumption into the next
    # bucket. Read one prior UTC hour even at a local calendar boundary.
    lookback = dt.datetime.fromtimestamp(start.timestamp() - HOUR_S, dt.UTC)
    stats = await _hourly(hass, [m["heat_pump"], *m["solar"], *m["export"]], lookback, end)
    hp = stats.get(m["heat_pump"]) or {}
    solar = _sum([stats.get(s) or {} for s in m["solar"]])
    export = _sum([stats.get(s) or {} for s in m["export"]])
    out: dict[str, float | None] = {}
    for d in days:
        bounds = _green_day_bounds(d, tz)
        lo, hi = bounds
        day_hp = {h: v for h, v in hp.items() if lo <= h < hi}
        # Recorder hours are UTC buckets. A fractional local midnight cannot
        # be resolved by these coarse rows; leave the day's total incomplete.
        # Missing PV at an active heat-pump hour is not measured zero.
        incomplete_pv = any(
            h not in stats.get(s, {}) for h, v in day_hp.items() if v > 0
            for s in m["solar"]
        )
        # A configured export meter is not a measured zero during an outage.
        incomplete_export = any(
            h not in stats.get(s, {}) for h, v in day_hp.items() if v > 0 and solar.get(h, 0) > 0
            for s in m["export"]
        )
        day_solar = {h: v for h, v in solar.items() if lo <= h < hi}
        # Only a gap relevant to sunny hours can change this attribution.
        # An explicit zero in the current bucket is still valid evidence.
        incomplete_hp = any(
            h not in day_hp or (day_hp[h] > 0 and h - HOUR_S not in hp)
            for h, v in day_solar.items() if v > 0
        )
        out[d] = (
            et.green_hours(day_hp, day_solar, export)
            if day_hp and _aligned(bounds) and not (incomplete_pv or incomplete_export or incomplete_hp) else None
        )
    return out


async def _green_for_totals(
    hass: HomeAssistant, m: Mapping[str, Any], new: Sequence[str], final: Sequence[str],
    tz: dt.tzinfo, acc: Mapping[str, Any],
) -> dict[str, float | None]:
    todo = sorted(set(new) | (set(acc.get("green_retry") or ()) & set(final)))
    return await green_by_day(hass, m, todo, tz)


def _merge_green_retries(
    res: dict[str, Any], green: Mapping[str, float | None], new: Sequence[str],
    m: Mapping[str, Any], tz: dt.tzinfo, final: Sequence[str],
) -> None:
    for d, v in green.items():
        if d not in new and v is not None:
            res["green_kwh"] = round(float(res["green_kwh"]) + v, 4)
            res["days_green_kwh"] += 1
    pending = []
    if m["solar"] and isinstance(m["heat_pump"], str) and final:
        cutoff = dt.date.fromisoformat(final[-1]) - dt.timedelta(days=GREEN_RETRY_DAYS - 1)
        pending = [d for d, v in green.items() if v is None and d >= cutoff.isoformat()
                   and _aligned(_green_day_bounds(d, tz))]
    if pending:
        res["green_retry"] = pending
    else:
        res.pop("green_retry", None)


def _complete_cost(row: Mapping[str, Any]) -> bool:
    expected = row.get("expected_hours")
    return isinstance(expected, int) and expected > 0 and row.get("priced_hours") == expected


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
    green = await _green_for_totals(hass, m, new, final, tz, acc)
    items = [et.day_item(d, blocks.get(d), ((by_day[d].get(pr.ALL) or {}).get("data") or {}).get("el_kwh"),
                         prices[d], green[d]) for d in new]
    if src is not None and src["kind"] != "fixed":
        from .price_cost_tracker import BACKFILL_DAYS, STATE_KEY  # pylint: disable=import-outside-toplevel
        ledger = await db.async_get_model_state(STATE_KEY)
        priced = (ledger.get("days") or {}) if isinstance(ledger, dict) else {}
        for it in items:
            row = priced.get(it["day"]) or {}
            it["heat_cost"] = row.get("cost") if _complete_cost(row) else None
        # The existing cumulative watermark advances even if today's meter
        # read failed. Retry only newly tracked gaps, not old priced totals.
        recent = set(final[-BACKFILL_DAYS:])
        source = {"price": src, "meter": m["heat_pump"]}
        pending = {d: context for d, context in (acc.get("pending_heat_cost") or {}).items() if d in recent}
        for it in items:
            if it["day"] in recent and it["heat_cost"] is None:
                pending[it["day"]] = source
        recovered: list[float] = []
        for d, context in list(pending.items()):
            row = priced.get(d) or {}
            if context == source and _complete_cost(row) and isinstance(cost := row.get("cost"), (int, float)):
                recovered.append(float(cost))
                del pending[d]
    else:
        pending, recovered = {}, []
    res = et.fold(acc, items)
    _merge_green_retries(res, green, new, m, tz, final)
    if recovered:
        res["heat_cost"] = round(res["heat_cost"] + sum(recovered), 4)
        res["days_heat_cost"] += len(recovered)
    if pending:
        res["pending_heat_cost"] = pending
    else:
        res.pop("pending_heat_cost", None)
    if res != stored:
        await db.async_set_model_state(TOTALS_KEY, res)
    out = {**res, "price": src, "meters": m}
    coordinator.energy_totals = out
    return out
