"""#1572: the heating curve the unit itself runs, for the curve advice and card.

Field settings [1-00]..[1-03] (the two points of the main zone) and [9-01] /
[9-00] (lowest and highest water temperature) as a P1/P2 bridge reads them.
The bridge is the data source itself, or one the user confirmed as belonging
to this heat pump (a P1/P2 connection of native control). A bridge that merely
stands next to another source is not used: it may sit on another heat pump.
Read only, and no control is granted by it.

Without such a bridge the user types the four numbers in on the Efficiency card
(service ``set_unit_curve``). A curve that is read always wins.

``state`` says what the points are worth now: ``active`` (read, and the unit
works weather-dependent), ``fixed`` (read, but the unit runs a fixed water
temperature), ``last_read`` (the points or that mode cannot be read now) or
``manual``. ``since`` is the first day of this very situation: days before it
ran on something else, or nobody knows, so they are not compared with it.
"""
from __future__ import annotations

import re
import time
from collections.abc import Mapping
from typing import Any, NamedTuple

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er

from .blueprint_support import _setpoint_of
from .const import DOMAIN, SOURCE_TYPE_P1P2
from .engine import p1p2
from .engine.curve_evidence import number
from .ha_clock import ha_timezone

KEY = "unit_curve_v1"
LIMITS = (20.0, 55.0)           # used when the unit's own are not read
WATER_C, OUTDOOR_C = (15.0, 80.0), (-40.0, 35.0)
IN_USE = ("active", "manual")
OWN = "source:"
_POINT = re.compile(r"^sensor\.(.*)fieldsettings_1_00_")


class UnitCurve(NamedTuple):
    curve: dict[str, float] | None
    limits: tuple[float, float]
    since: str
    source: str | None = None   # "p1p2" (read) or "manual" (typed in on the card)
    state: str | None = None
    unconfirmed: bool = False   # a bridge is there, but not confirmed for this heat pump


async def _confirmed(hass: HomeAssistant, coordinator: Any) -> set[str]:
    """Prefixes of the bridges the user confirmed for this heat pump."""
    from .native_autoconnect import _related  # noqa: PLC0415
    from .native_pairing import _devices, _review, load_reviews  # noqa: PLC0415
    entry = getattr(coordinator, "entry", None)
    if entry is None:
        return set()
    await load_reviews(hass)
    links = (_review(hass).saved or {}).get(entry.entry_id, {})
    known = {dev for key, link in links.items() if key.startswith("p1p2:") and not link.get("auto") for dev in _devices(link)}
    return {m.group(1) for row in er.async_get(hass).entities.values()
            if (m := _POINT.match(row.entity_id)) and _related(hass, row.device_id, known)}


async def _bridge(hass: HomeAssistant, coordinator: Any) -> tuple[str | None, str | None]:
    """(what the curve is bound to, entity prefix); (None, None) without a sure bridge."""
    if getattr(coordinator, "source_type", None) == SOURCE_TYPE_P1P2:
        prefix = getattr(coordinator, "_p1p2_field_prefix", None)
        return OWN + (prefix or ""), prefix
    found = await _confirmed(hass, coordinator)
    prefix = next(iter(found)) if len(found) == 1 else None
    return prefix, prefix


def _fields(hass: HomeAssistant, prefix: str | None) -> Mapping[str, Mapping[str, Any]]:
    if prefix is None:
        return {}
    return p1p2.field_settings({st.entity_id: st.state for st in hass.states.async_all("sensor")
                                if "fieldsettings_" in st.entity_id}, prefix)


async def async_field(hass: HomeAssistant, coordinator: Any, code: str, span: tuple[float, float]) -> float | None:
    """One installer setting of this heat pump, from a bridge that surely belongs to it."""
    _, prefix = await _bridge(hass, coordinator)
    return _value(_fields(hass, prefix), code, span)


def _mode(hass: HomeAssistant, prefix: str | None) -> str | None:
    """weather_dependent / fixed for heating, as the bridge reports it."""
    start = "select." + (prefix or "").split(".", 1)[-1]
    states = [st.state for st in hass.states.async_all("select")
              if st.entity_id.startswith(start) and st.entity_id.endswith("program_wd_abs")]
    return _setpoint_of(states[0]) if prefix is not None and len(states) == 1 else None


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


async def _store(coordinator: Any, stored: Mapping[str, Any], curve: dict[str, float],
                 source: str, bridge: str | None, active: bool, day: str) -> Mapping[str, Any]:
    """Keep a curve. Days up to its first reading or any change ran on something else."""
    same = (stored.get("curve") == curve and stored.get("source") == source and stored.get("bridge") == bridge
            and (stored.get("active") or not active))
    new = {"curve": curve, "since": str(stored["since"]) if same else day, "source": source, "bridge": bridge, "active": active}
    if new != stored:
        await coordinator.db.async_set_model_state(KEY, new)
    return new


async def async_unit_curve(hass: HomeAssistant, coordinator: Any, last_day: str) -> UnitCurve:
    """The unit's curve and water limits, else the last ones read or typed in."""
    bridge, prefix = await _bridge(hass, coordinator)
    fields = _fields(hass, prefix)
    curve, mode = read_curve(fields), _mode(hass, prefix)
    stored = await _stored(coordinator)
    state = "last_read"
    if curve is not None:
        state = {"weather_dependent": "active", "fixed": "fixed"}.get(mode or "", "last_read")
        active = state == "active" or (state == "last_read" and bool(stored.get("active")))
        stored = await _store(coordinator, stored, curve, "p1p2", bridge, active, last_day)
    unconfirmed = bridge is None and any(_POINT.match(eid) for eid in hass.states.async_entity_ids("sensor"))
    old, source = stored.get("curve"), stored.get("source")
    bound = stored.get("bridge") == bridge or (bridge == OWN and str(stored.get("bridge")).startswith(OWN))
    if not isinstance(old, Mapping) or (source != "manual" and not bound):     # another or removed bridge
        return UnitCurve(None, LIMITS, "", unconfirmed=unconfirmed)
    lo, hi = _value(fields, "9-01", WATER_C), _value(fields, "9-00", WATER_C)
    limits = (lo, hi) if lo is not None and hi is not None and lo < hi else LIMITS   # only what is read now
    return UnitCurve(dict(old), limits, str(stored["since"]), source, "manual" if source == "manual" else state, unconfirmed)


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
        await _store(coordinator, await _stored(coordinator), curve, "manual", None, True, local_day(time.time(), ha_timezone(hass)))
    res = await async_refresh(hass, coordinator)
    await coordinator.async_request_refresh()
    return {"curve": res.get("current_curve"), "source": res.get("current_source")}
