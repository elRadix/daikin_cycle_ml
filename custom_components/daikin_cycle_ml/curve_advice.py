"""#660: the two-point heating curve advice, worked out every hour from the
finalised days (``daily_stats``) with ``engine/curve_2pt.py``. Advice only:
nothing is written to the unit. Read by the ``heating_curve_advice``
sensor (attribute ``curve_2pt``) and the diagnostics section ``curve_2pt``.

The unit's own curve (field settings [1-00]..[1-03], read by a P1/P2 bridge
next to any data source, ``unit_curve.py``) is the ``current`` curve. One notification per change of the advised points, at
most one a day (the last one sent is kept in ``model_state``).
"""
from __future__ import annotations

import logging
import time
from collections.abc import Callable, Mapping
from datetime import date, timedelta
from typing import Any

import aiosqlite
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_time_interval

from .const import CONF_HEATING_SYSTEM, DEFAULT_COMFORT_MIN_C
from .curve_tracking import async_evidence
from .engine import curve_2pt as c2
from .ha_clock import ha_timezone
from .storage import reports as rp
from .unit_curve import IN_USE, async_unit_curve

_LOGGER = logging.getLogger(__name__)

DAYS = 120
EVERY = timedelta(hours=1)
NOTIFIED_KEY = "curve_2pt_notified"
NOTIFY_GAP_S = 86400.0
MOVE_K = 1.0          # #660: notify when either point moves >= 1 °C
ROOM_BAND_K = 0.5     # daily point colour: room within target ± 0.5 K = ok
TEXT = {
    "en": ("Heating curve advice", "Set the heating curve to {lo} °C at {la} °C outside and {hi} °C at {ha} °C outside "
           "(field settings [1-00]..[1-03]){now}. Worked out from {d} days of your house. Advice only: nothing was changed.",
           ", now {clo} / {chi} °C"),
    "pl": ("Zalecenie dla krzywej grzewczej", "Ustaw krzywą grzewczą na {lo} °C przy {la} °C na zewnątrz i {hi} °C przy {ha} °C na zewnątrz "
           "(ustawienia instalatora [1-00]..[1-03]){now}. Obliczono z {d} dni pracy w Twoim domu. Tylko zalecenie: niczego nie zmieniono.",
           ", teraz {clo} / {chi} °C"),
    "nl": ("Advies stooklijn", "Zet de stooklijn op {lo} °C bij {la} °C buiten en {hi} °C bij {ha} °C buiten "
           "(veldinstellingen [1-00]..[1-03]){now}. Berekend uit {d} dagen van je huis. Alleen advies: er is niets veranderd.",
           ", nu {clo} / {chi} °C"),
    "fr": ("Conseil loi d'eau", "Réglez la loi d'eau sur {lo} °C à {la} °C dehors et {hi} °C à {ha} °C dehors "
           "(réglages sur site [1-00]..[1-03]){now}. Calculé sur {d} jours de votre maison. Conseil seulement : rien n'a été modifié.",
           ", actuellement {clo} / {chi} °C"),
    "it": ("Consiglio curva climatica", "Imposta la curva climatica a {lo} °C con {la} °C esterni e {hi} °C con {ha} °C esterni "
           "(impostazioni locali [1-00]..[1-03]){now}. Calcolato da {d} giorni della tua casa. Solo un consiglio: non è stato cambiato nulla.",
           ", ora {clo} / {chi} °C"),
    "de": ("Empfehlung zur Heizkurve", "Stelle die Heizkurve auf {lo} °C bei {la} °C außen und {hi} °C bei {ha} °C außen "
           "(Vor-Ort-Einstellungen [1-00]..[1-03]){now}. Berechnet aus {d} Tagen deines Hauses. Nur eine Empfehlung: Es wurde nichts geändert.",
           ", jetzt {clo} / {chi} °C"),
}


def message(res: Mapping[str, Any], lang: str) -> tuple[str, str]:
    title, body, now = TEXT.get(lang, TEXT["en"])
    cur = (res.get("current_curve") or {}) if res.get("current_state", "active") in IN_USE else {}
    tail = now.format(clo=f"{cur['low_lwt_c']:g}", chi=f"{cur['high_lwt_c']:g}") if cur else ""
    return title, body.format(lo=res["low_lwt_c"], la=f"{res['low_ambient_c']:g}", hi=res["high_lwt_c"],
                              ha=f"{res['high_ambient_c']:g}", now=tail, d=res["days"])


async def async_notify_change(hass: HomeAssistant, coordinator: Any, res: Mapping[str, Any], now: float) -> bool:
    """One notification when the advised points change (at most one a day)."""
    if res.get("low_lwt_c") is None or res.get("qualification") != "consistent":
        return False
    key = [res["low_ambient_c"], res["low_lwt_c"], res["high_ambient_c"], res["high_lwt_c"]]
    if "measured" not in (res.get("confidence") or {}).values():   # not confident: no point measured
        return False
    last = await coordinator.db.async_get_model_state(NOTIFIED_KEY) or {}
    old = last.get("points")
    moved = not old or old[0] != key[0] or old[2] != key[2] or max(abs(key[1] - old[1]), abs(key[3] - old[3])) >= MOVE_K
    if not moved or now - float(last.get("ts") or 0.0) < NOTIFY_GAP_S:
        return False
    from .blueprint_support import async_notify  # noqa: PLC0415
    title, body = message(res, coordinator._notify_language())
    try:
        await async_notify(hass, coordinator, {"title": title, "message": body})
    except HomeAssistantError as err:       # e.g. persistent_notification not loaded: try at the next refresh
        _LOGGER.debug("curve advice notification failed: %s", err)
        return False
    await coordinator.db.async_set_model_state(NOTIFIED_KEY, {"points": key, "ts": now})
    return True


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


def target_with_source(hass: HomeAssistant, coordinator: Any) -> tuple[float, str]:
    from .coordinator import _stooklijn_room, resolve_room_setpoint  # noqa: PLC0415
    from .binary_sensor import _is_source_stale  # noqa: PLC0415
    opts = getattr(coordinator, "options", None) or {}
    snap = getattr(coordinator, "data", None)
    controller = None
    if snap is not None and not _is_source_stale(snap, coordinator):
        controller = _stooklijn_room(getattr(snap, "attrs", None)).get("room_setpoint_c")
    sp, src = resolve_room_setpoint(hass, opts, controller)
    if sp is not None:
        return float(sp), str(src)
    v = opts.get("comfort_min_c")
    return (float(v) if isinstance(v, (int, float)) else DEFAULT_COMFORT_MIN_C), "comfort_floor"


def target_c(hass: HomeAssistant, coordinator: Any) -> float:
    return target_with_source(hass, coordinator)[0]


def live_advice(snapshot: Any, coordinator: Any, live: Mapping[str, Any]) -> Mapping[str, Any]:
    """Cached advice is not live evidence when the source frame is unavailable."""
    from .binary_sensor import _is_source_stale  # noqa: PLC0415
    if snapshot is None:
        return {}
    stamp = getattr(snapshot, "last_success_ts", 0)
    if not isinstance(stamp, (int, float)) or not stamp > 0:
        return {}
    hold = getattr(snapshot, "report_hold", None)
    if isinstance(hold, str) and hold and hold not in ("repeated_report", "mixed_reports"):
        return {}
    if _is_source_stale(snapshot, coordinator):
        return {}
    return live


def qualification(res: Mapping[str, Any], live: Mapping[str, Any]) -> str:
    """A fitted curve is not a live action. Withhold actionable wording on disagreement."""
    if res.get("low_lwt_c") is None:
        return "learning"
    if "extrapolated" in (res.get("confidence") or {}).values():
        return "extrapolated"
    if res.get("target_source") == "comfort_floor":
        return "target_unknown"
    state = live.get("state")
    if state not in ("raise_lwt", "lower_lwt", "keep"):
        return "live_unavailable"
    if live.get("reason") in ("dhw_active", "buh_active", "no_indoor_sensor"):
        return "live_unavailable"
    if live.get("room_target_c") != res.get("target_c"):
        return "target_mismatch"
    delta = res.get("delta_at") or {}
    if not delta or res.get("current_state", "active") not in IN_USE:
        return "current_unknown"
    direction = {"raise_lwt": 1, "lower_lwt": -1, "keep": 0}[state]
    if any((1 if v > 0 else -1 if v < 0 else 0) not in (0, direction) for v in delta.values()):
        return "live_disagreement"
    return "consistent"


def presented(res: Any, live: Mapping[str, Any]) -> dict[str, Any] | None:
    if not isinstance(res, dict):
        return None
    return {**res, "qualification": qualification(res, live),
            "live_state": live.get("state"), "live_target_c": live.get("room_target_c"),
            "live_target_source": live.get("room_target_source")}


async def async_refresh(hass: HomeAssistant, coordinator: Any, now: float | None = None) -> dict[str, Any]:
    now = time.time() if now is None else now
    last = rp.local_day(now, ha_timezone(hass))
    first = (date.fromisoformat(last) - timedelta(days=DAYS)).isoformat()
    rows = await rp.fetch_days(coordinator.db._require(), first, last)
    pts = points(rows)
    hl = getattr(coordinator, "_heat_loss", None) or {}
    house = hl if hl.get("published") and hl.get("ua_w_k") else None
    opts = getattr(coordinator, "options", None) or {}
    limit = hl.get("turnover_c")
    unit = await async_unit_curve(hass, coordinator, last)
    cur = unit.curve
    # points that are not in use now (fixed water, or not read) are shown, not reckoned with;
    # they only say at which outdoor temperatures the unit wants its two settings
    used = cur if unit.state in IN_USE else None
    tgt, target_source = target_with_source(hass, coordinator)
    anchors = (cur["low_ambient_c"], cur["high_ambient_c"]) if cur and cur["low_ambient_c"] < cur["high_ambient_c"] else c2.ANCHORS
    evidence = await async_evidence(hass, coordinator, now)
    # #1572: the days hold water that was delivered; the advice is a setting
    gap = c2.delivered_gap([p for p in pts if p["day"] > unit.since], used)
    res = c2.advise(pts, house=house, target_c=tgt, anchors=anchors, lwt_range=unit.limits,
                    tracking_gap_k=gap if gap is not None else evidence["tracking"]["gap_k"] or 0.0,
                    heating_system=str(opts.get(CONF_HEATING_SYSTEM) or "unknown"),
                    limit_c=float(limit) if isinstance(limit, (int, float)) else None, current=used)
    res["curve_evidence"] = evidence
    if cur:
        res.setdefault("current_curve", dict(cur))      # also shown while the advice still learns
        res["current_source"], res["current_state"], res["current_since"] = unit.source, unit.state, unit.since
    res["bridge_unconfirmed"] = unit.unconfirmed
    res["delivered_gap_k"] = gap
    res["target_c"] = round(tgt, 1)
    res["target_source"] = target_source
    res["points"] = [{"day": p["day"], "t_out": round(p["t_out"], 1), "t_in": round(p["t_in"], 1), "lwt": round(p["lwt"], 1),
                      "room": "cool" if p["t_in"] < tgt - ROOM_BAND_K else "warm" if p["t_in"] > tgt + ROOM_BAND_K else "ok"}
                     for p in pts]
    coordinator.curve_2pt = res
    coordinator.curve_2pt_points = pts
    live = live_advice(getattr(coordinator, "data", None), coordinator,
                       getattr(coordinator, "_stooklijn_cache", None) or {})
    await async_notify_change(hass, coordinator, presented(res, live) or {}, now)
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
