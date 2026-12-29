"""Bind read-only charge comparison to the exact Planner source receipts."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import math
import sqlite3
from collections.abc import Mapping, Sequence
from itertools import pairwise
from typing import Any

from astral import Observer
from astral.sun import sunrise, sunset

from homeassistant.core import HomeAssistant

from . import solar_planner as sp
from . import solar_tracker
from .const import MODE_DHW, tolerant_on
from .engine import battery_advice as ba
from .engine import battery_advice_journal as journal
from .engine import dhw_comfort as dc
from .engine import dhw_schedule as ds
from .engine import solar_plan

MAX_PROFILE_AGE = 75 * 60
_LOGGER = logging.getLogger(__name__)


def _withheld(reason: str) -> dict[str, Any]:
    return {"status": "withheld", "reason": reason}


def _soc(hass: HomeAssistant, line: Mapping[str, Any], now: float) -> float | None:
    if line.get("soc_aggregation") == "capacity_weighted":
        units = line.get("units") or []
        values = [sp._fleet_soc_sample(hass, u["soc"], now) for u in units]  # pylint: disable=protected-access
        capacity = ba.number(line.get("capacity_kwh"))
        if capacity is None or capacity <= 0 or not values or any(v is None for v in values):
            return None
        return float(sum(u["capacity_kwh"] * float(v or 0.) for u, v in zip(units, values, strict=True)) / capacity)
    if "units" in line and line.get("soc_aggregation") != "user":
        return None  # a known member override cannot certify the bank
    entity = line.get("soc")
    return sp._fleet_soc_sample(hass, entity, now) if isinstance(entity, str) else None  # pylint: disable=protected-access


def soc_entities(line: Mapping[str, Any]) -> tuple[str, ...]:
    """Only the exact bank entities admitted by the same SoC binding rules."""
    if line.get("soc_aggregation") == "capacity_weighted":
        found = [u.get("soc") for u in line.get("units") or []]
        if all(isinstance(e, str) and e.startswith("sensor.") for e in found):
            return tuple(found)
        return ()
    if "units" in line and line.get("soc_aggregation") != "user":
        return ()
    entity = line.get("soc")
    return (entity,) if isinstance(entity, str) and entity.startswith("sensor.") else ()


def _soc_expiry(hass: HomeAssistant, line: Mapping[str, Any], now: float) -> float | None:
    """Do not give an old-but-fresh observation another full 15 minutes."""
    entities = soc_entities(line)
    stamps = [s.last_reported.timestamp() for e in entities if (s := hass.states.get(e)) is not None]
    if not stamps or len(stamps) != len(entities) or not all(0 <= now - t < sp.BATTERY_SOC_FRESH_S for t in stamps):
        return None
    return min(stamps) + sp.BATTERY_SOC_FRESH_S


def _night_end(now: float, tz: dt.tzinfo, site: Observer, deadline: float | None) -> tuple[float, str] | None:
    """Use actual local sunrise; do not assume midnight or an 08:00 tariff."""
    day = dt.datetime.fromtimestamp(now, tz).date()
    local_day = day
    try:
        rise, dusk = sunrise(site, day, tzinfo=tz).timestamp(), sunset(site, day, tzinfo=tz).timestamp()
        if rise <= now < dusk:
            return None  # future battery state at sunset is not yet known
        if now >= dusk:
            day += dt.timedelta(days=1)
            rise = sunrise(site, day, tzinfo=tz).timestamp()
    except ValueError:
        return None  # polar day/night: no reliable comparison boundary
    if deadline is not None:
        wall = dt.datetime.combine(local_day, dt.time(hour=int(deadline)))
        stamp = wall.replace(tzinfo=tz, fold=0)
        if stamp.timestamp() <= now:
            wall += dt.timedelta(days=1)
            stamp = wall.replace(tzinfo=tz, fold=0)
        if dt.datetime.fromtimestamp(stamp.timestamp(), tz).replace(tzinfo=None) != wall:
            return None  # nonexistent local configured target hour
        rise = min(rise, stamp.timestamp())
    return (now + math.floor((rise - now) / ba.H) * ba.H, day.isoformat()) if rise - now >= ba.H else None


def _water(coordinator: Any, native: Sequence[float], t: Mapping[float, float], hours: Sequence[float],
           now: float) -> dict[float, float] | None:
    if getattr(coordinator, "dhw_present", None) is False:
        return dict.fromkeys(hours, 0.)
    sch = getattr(coordinator, "dhw_schedule", None) or {}
    snap = getattr(coordinator, "data", None)
    if getattr(snap, "mode", None) == MODE_DHW and getattr(snap, "state", None) == "running":
        return None
    stamp, heat, power = (ba.number(sch.get(k)) for k in ("ts", "heat_kwh", "learned_kw"))
    hygiene = sch.get("legionella") or {}
    model = sch.get("learned_cop")
    if (getattr(coordinator, "dhw_present", None) is not True or sch.get("source") != "schedule"
            or stamp is None or not 0 <= now - stamp <= dc.SCHEDULE_FRESH_S
            or (sch.get("current") or {}).get("enabled") is not True
            or hygiene.get("status") not in ("ok", "off")
            or tolerant_on((hygiene.get("scheduled") or {}).get("enabled"))
            or heat is None or power is None or not 0 < heat <= 40 or not 0 < power <= 30
            or not isinstance(model, Mapping) or not all(ba.number(model.get(k)) is not None for k in ("a", "b", "t_min", "t_max"))):
        return None
    duration = heat / power * ba.H
    if duration > 6 * ba.H:
        return None
    out = dict.fromkeys(hours, 0.)
    # Original schedule only. An advisory move is not a verified device change.
    starts = sorted({start for start in native if start + duration > now and start < hours[-1] + ba.H})
    if any(b < a + duration for a, b in pairwise(starts)):
        return None  # one compressor cannot perform parallel native reheats
    for start in starts:
        if start < now < start + duration:
            return None  # still part of an unobserved, possibly ongoing reheat
        for h in hours:
            overlap = min(h + ba.H, start + duration) - max(h, start)
            if overlap <= 0:
                continue
            outside = t.get(h)
            if outside is None or not float(model["t_min"]) - 3 <= outside <= float(model["t_max"]) + 3:
                return None
            cop = ds.cop_at(model, outside)
            if not 1 <= cop <= 10:
                return None
            out[h] += power * overlap / ba.H / cop
    return out


def _load(profile: Mapping[str, Sequence[float | None]], h: float, tz: dt.tzinfo) -> float | None:
    """Integrate learned local-hour consumption over rolling hour edges."""
    end = h + ba.H
    total = 0.0
    cursor = h
    while cursor < end:
        loc = dt.datetime.fromtimestamp(cursor, tz)
        step = min(end - cursor, ba.H - loc.minute * 60 - loc.second - loc.microsecond / 1e6)
        kind = "weekend" if loc.weekday() >= 5 else "workday"
        value = solar_plan.base_at(profile, kind, loc.hour)
        if value is None or ba.number(value) is None or value < 0:
            return None
        total += value * step / ba.H
        cursor += step
    return total


def _indexed(rows: Sequence[Mapping[str, Any]], key: str) -> dict[float, float]:
    return {ts: val for row in rows if (ts := ba.number(row.get("ts"))) is not None and (val := ba.number(row.get(key))) is not None}


def advise(hass: HomeAssistant, coordinator: Any, rolling: Mapping[str, Any], *, now: float,
           tz: dt.tzinfo, capacity_limit: Mapping[str, Any] | None, export_rate: float | None,
           native_reheats: Sequence[float]) -> dict[str, Any] | None:
    """Display-only. The ordinary Planner / native controls never consume this result."""
    lines = (getattr(coordinator, "energy_setup", None) or {}).get("lines") or {}
    line = lines.get("battery") or {}
    if not line or line.get("status") == "not_used" or not (line.get("ins") or line.get("soc")):
        return None
    opts = getattr(coordinator, "options", None) or {}
    reserve, eta = (ba.number(opts.get(k)) for k in ("battery_reserve_soc", "battery_charge_efficiency_pct"))
    if reserve is None or eta is None:
        return _withheld("configuration")
    solar = getattr(coordinator, "solar_plan", None) or {}
    stamp = ba.number(solar.get("ts"))
    model = solar.get("battery") or {}
    profile = solar.get("charge_base_load")
    if (stamp is None or not 0 <= now - stamp < MAX_PROFILE_AGE or not profile
            or getattr(coordinator, "_charge_advice_sources", None) != solar_tracker.charge_source_receipt(
                hass, solar_tracker.meters(hass, coordinator), line)):
        return _withheld("profile")
    soc, capacity, rate = _soc(hass, line, now), ba.number(line.get("capacity_kwh")), ba.number(model.get("max_charge_kw"))
    expiry = _soc_expiry(hass, line, now)
    if soc is None or capacity is None or rate is None or expiry is None:
        return _withheld("battery")
    # Use a configured capacity, not a learned effective AC capacity in a
    # formula with an independent DC efficiency (would charge losses twice).
    target, _ = sp.battery_target(coordinator, now, tz)
    deadline = ba.number(opts.get("battery_target_hour"))
    if deadline is not None and not 0 <= deadline <= 23:
        return _withheld("configuration")
    night = _night_end(now, tz, Observer(hass.config.latitude, hass.config.longitude), deadline)
    if night is None:
        return _withheld("night")
    dawn, night_date = night
    proof = rolling.get("price_evidence") or {}
    freshness = rolling.get("input_freshness") or {}
    if (proof.get("status") != "confirmed" or proof.get("currency") != hass.config.currency
            or (freshness.get("price") or {}).get("status") in ("cached", "partial", "unavailable")):
        return _withheld("price")
    if (freshness.get("pv") or {}).get("status") != "fresh":
        return _withheld("pv")
    if (freshness.get("weather") or {}).get("status") in ("cached", "partial", "unavailable"):
        return _withheld("heat")
    prices, pv, hp = (_indexed(rolling.get(k) or [], key) for k, key in (("price", "v"), ("solar", "kw"), ("hp_plan", "kw")))
    hours = [now + i * ba.H for i in range(24)]
    if not set(hours).issubset(set(proof.get("verified_price_ts") or []) & set(prices)):
        return _withheld("price")
    if not set(hours).issubset(pv):
        return _withheld("pv")
    # No invented compressor schedule from a provisional whole-house model.
    house = rolling.get("house") or {}
    if house.get("ok") is not True or house.get("cop") != "measured" or not set(hours).issubset(hp):
        return _withheld("heat")
    base = {h: _load(profile, h, tz) for h in hours}
    if any(v is None for v in base.values()):
        return _withheld("profile")
    water = _water(coordinator, native_reheats, _indexed(rolling.get("t_out") or [], "v"), hours, now)
    if water is None:
        return _withheld("water")
    if any(water[h] > ba.EPS and hp[h] > ba.EPS for h in hours):
        # Whole-hour room heating has no qualified sub-hour compressor
        # allocation; counting a native tank run in that slot invents comfort.
        return _withheld("water_overlap")
    # An additional EV schedule is not separately known. The measured base
    # profile includes historical EV/home consumption, never a zero claim.
    slots = [ba.Slot(h, h + ba.H, pv[h], float(base[h] or 0.), hp[h], water[h], 0., prices[h]) for h in hours]
    # A live entity feed-in rate only attests the present quote. Comparing
    # tomorrow's opportunity cost requires a verified fixed export contract.
    export_contract = ba.number((lines.get("export_price") or {}).get("number"))
    qualified_export = (export_rate if proof.get("export_status") == "confirmed"
                        and export_contract is not None and export_rate == export_contract else None)
    # A prior monthly peak is neither a physical limit nor proof of a fee.
    limit = ba.number((capacity_limit or {}).get("limit_kw")) if (capacity_limit or {}).get("source") == "option" else None
    result = ba.compare(slots, capacity=capacity, soc=soc, target_soc=target, reserve_soc=reserve,
                        efficiency=eta / 100, max_kw=rate, dawn=dawn,
                        limit_kw=limit,
                        export_rate=qualified_export)
    result.update({"night": night_date, "issued_ts": now, "valid_until": min(expiry, stamp + MAX_PROFILE_AGE), "currency": hass.config.currency,
                   "household_basis": "historical_including_ev", "charge_power_kw": rate})
    return result


def _journal_binding(hass: HomeAssistant, coordinator: Any, tz: dt.tzinfo) -> tuple[str, tuple[Any, ...]]:
    lines = (getattr(coordinator, "energy_setup", None) or {}).get("lines") or {}
    line = lines.get("battery") or {}
    meters = solar_tracker.meters(hass, coordinator)
    receipt = solar_tracker.charge_source_receipt(hass, meters, line)
    # Private stable source fingerprint, not published entity identifiers.
    source = hashlib.sha256(json.dumps([receipt, (lines.get("solar") or {}).get("forecast_entries"),
        *[(lines.get(k) or {}).get("entity", (lines.get(k) or {}).get("number")) for k in ("import_price", "export_price")],
        hass.config.currency, str(tz)],
        default=str, sort_keys=True).encode()).hexdigest()
    return source, receipt


async def async_journal(hass: HomeAssistant, coordinator: Any, advice: dict[str, Any],
                        now: float, tz: dt.tzinfo) -> None:
    """Freeze the first nightly input forecast and score measured load/PV only."""
    options = getattr(coordinator, "options", None) or {}
    if options.get("battery_reserve_soc") is None or options.get("battery_charge_efficiency_pct") is None:
        return
    zone = hass.config.time_zone
    source, receipt = _journal_binding(hass, coordinator, tz)
    observations = (getattr(coordinator, "_charge_advice_observed", None) or {}) if (
        getattr(coordinator, "_charge_advice_sources", None) == receipt) else {}
    db = coordinator.db
    try:
        previous = await db.async_get_model_state(journal.KEY)
        current_options = getattr(coordinator, "options", None) or {}
        if (source != _journal_binding(hass, coordinator, tz)[0] or zone != hass.config.time_zone
                or current_options.get("battery_reserve_soc") is None
                or current_options.get("battery_charge_efficiency_pct") is None):
            advice["forecast_receipt"] = {"status": "unavailable"}
            return
        records = journal.restore(previous)
        night = str(advice.get("night") or dt.datetime.fromtimestamp(now, tz).date().isoformat())
        current = journal.update(records, now=now, night=night, source=source, status=advice, observations=observations)
        if current != records:
            await db.async_set_model_state(journal.KEY, {"records": current})
    except sqlite3.Error:
        _LOGGER.warning("Battery input forecast receipt could not be saved; advice is unchanged")
        advice["forecast_receipt"] = {"status": "unavailable"}
        return
    advice["forecast_receipt"] = journal.public(current)
