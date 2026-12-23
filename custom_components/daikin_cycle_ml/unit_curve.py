"""#1572: the heating curve the unit itself runs, for the curve advice and card.

Field settings [1-00]..[1-03] (the two points) and [9-01] / [9-00] (lowest and
highest water temperature) as a P1/P2 bridge reads them. The bridge may be the
data source or stand next to another one (ESPAltherma, Onecta). Read only.

Without a bridge the user types the four numbers in on the Efficiency card
(service ``set_unit_curve``). A curve that is read always wins.

The last curve is kept in ``model_state``: a bridge that is starting shows no
values. ``since`` is the day the curve was last seen to change, so days that
ran on another curve are not compared with this one.
"""
from __future__ import annotations

import re
import time
from collections.abc import Mapping
from typing import Any, NamedTuple

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError

from .const import DOMAIN
from .engine import p1p2
from .engine.curve_evidence import number
from .ha_clock import ha_timezone

KEY = "unit_curve_v1"
LIMITS = (20.0, 55.0)           # used when the unit's own are not read
WATER_C, OUTDOOR_C = (15.0, 80.0), (-40.0, 35.0)
_POINT = re.compile(r"^sensor\.(.*)fieldsettings_1_00_")


class UnitCurve(NamedTuple):
    curve: dict[str, float] | None
    limits: tuple[float, float]
    since: str                  # "" = no change seen
    source: str | None = None   # "p1p2" (read) or "manual" (typed in on the card)


def _fields(hass: HomeAssistant, coordinator: Any) -> Mapping[str, Mapping[str, Any]]:
    """The field settings of this pump's bridge; {} when that is not certain."""
    own = getattr(coordinator, "_p1p2_fields", None)
    if isinstance(own, Mapping) and own:
        return own
    ids = [eid for eid in hass.states.async_entity_ids() if "fieldsettings_" in eid]
    prefixes = {m.group(1) for eid in ids if (m := _POINT.match(eid))}
    if len(prefixes) != 1 or len(hass.config_entries.async_entries(DOMAIN)) > 1:
        return {}               # several bridges or heat pumps: never guess
    states = {eid: st.state for eid in ids if (st := hass.states.get(eid)) is not None}
    return p1p2.field_settings(states, prefixes.pop())


def _value(fields: Mapping[str, Mapping[str, Any]], code: str, span: tuple[float, float]) -> float | None:
    v = number((fields.get(code) or {}).get("value"))
    return v if v is not None and span[0] <= v <= span[1] else None


def _curve(lo_a: float | None, lo: float | None, hi_a: float | None, hi: float | None) -> dict[str, float] | None:
    if lo_a is None or hi_a is None or lo is None or hi is None or lo_a >= hi_a:
        return None
    return {"low_ambient_c": lo_a, "low_lwt_c": lo, "high_ambient_c": hi_a, "high_lwt_c": hi}


def read_curve(fields: Mapping[str, Mapping[str, Any]]) -> dict[str, float] | None:
    """Both points, when all four settings are read and make a curve."""
    return _curve(_value(fields, "1-00", OUTDOOR_C), _value(fields, "1-02", WATER_C),
                  _value(fields, "1-01", OUTDOOR_C), _value(fields, "1-03", WATER_C))


async def _stored(coordinator: Any) -> Mapping[str, Any]:
    raw = await coordinator.db.async_get_model_state(KEY)
    return raw if isinstance(raw, Mapping) else {}


async def _store(coordinator: Any, stored: Mapping[str, Any], curve: dict[str, float], limits: Any,
                 source: str, day: str) -> Mapping[str, Any]:
    """Keep a curve; days up to a change ran on another one."""
    changed = stored.get("curve") not in (None, curve)
    new = {"curve": curve, "limits": limits, "since": day if changed else str(stored.get("since") or ""), "source": source}
    if new != stored:
        await coordinator.db.async_set_model_state(KEY, new)
    return new


async def async_unit_curve(hass: HomeAssistant, coordinator: Any, last_day: str) -> UnitCurve:
    """The unit's curve and water limits, else the last ones read or typed in."""
    fields = _fields(hass, coordinator)
    curve = read_curve(fields)
    stored = await _stored(coordinator)
    if curve is not None:
        lo, hi = _value(fields, "9-01", WATER_C), _value(fields, "9-00", WATER_C)
        limits = [lo, hi] if lo is not None and hi is not None and lo < hi else stored.get("limits")
        stored = await _store(coordinator, stored, curve, limits, "p1p2", last_day)
    old, limits = stored.get("curve"), stored.get("limits")
    if not isinstance(old, Mapping):
        return UnitCurve(None, LIMITS, "")
    pair = (float(limits[0]), float(limits[1])) if isinstance(limits, list) and len(limits) == 2 else LIMITS
    return UnitCurve(dict(old), pair, str(stored.get("since") or ""), str(stored.get("source") or "p1p2"))


async def async_handle_set(hass: HomeAssistant, coordinator: Any, data: Mapping[str, Any]) -> dict[str, Any]:
    """Service ``set_unit_curve``: the curve as the controller shows it. Only
    kept for the advice and the card, nothing is written to the unit."""
    from .curve_advice import async_refresh  # noqa: PLC0415
    from .storage.reports import local_day  # noqa: PLC0415
    if data.get("remove"):
        await coordinator.db.async_set_model_state(KEY, {})
    else:
        vals = [number(data.get(k)) for k in ("low_ambient_c", "low_lwt_c", "high_ambient_c", "high_lwt_c")]
        lo_a, lo, hi_a, hi = (v if v is not None and span[0] <= v <= span[1] else None
                              for v, span in zip(vals, (OUTDOOR_C, WATER_C) * 2, strict=True))
        curve = _curve(lo_a, lo, hi_a, hi)
        if curve is None or curve["low_lwt_c"] < curve["high_lwt_c"]:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="unit_curve_invalid")
        await _store(coordinator, await _stored(coordinator), curve, None, "manual", local_day(time.time(), ha_timezone(hass)))
    res = await async_refresh(hass, coordinator)
    await coordinator.async_request_refresh()
    return {"curve": res.get("current_curve"), "source": res.get("current_source")}
