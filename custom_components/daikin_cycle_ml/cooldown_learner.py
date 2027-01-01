"""#655 part 2: learn the house's cooling in Home Assistant.

Runs with the savings refresh (every 6 h). Off spans from the ``cycles``
table, the room from the recorder's hourly statistics of the room sensor
(kept for months), the outdoor temperature from the hourly statistics of
the home profile's outdoor sensor, else the day's mean outside
temperature. The result (model_state ``house_cooldown``) feeds the
heat-loss drift correction and the "keeps warm" time on radiator and
mixed homes (``coordinator.house_cooldown``).
"""
from __future__ import annotations

import datetime as dt
import time
from collections.abc import Mapping
from typing import Any

from homeassistant.core import HomeAssistant

from .const import CONF_OUTDOOR_SENSOR
from .engine import cooldown as cd
from .engine import day_expect as de
from .engine import period_reports as pr

STATE_KEY = "house_cooldown"
DAYS = 60
KEEP_WINDOWS = 12


async def _hourly(hass: HomeAssistant, entity: Any) -> dict[float, float]:
    if not entity:
        return {}
    from .coordinator import _room_statistics  # pylint: disable=import-outside-toplevel
    return {float(r["start"]): float(r["mean"]) for r in await _room_statistics(hass, str(entity), DAYS)
            if isinstance(r.get("mean"), (int, float))}


async def _runs(conn: Any, since: float) -> list[tuple[float, float]]:
    async with conn.execute("SELECT start_ts, end_ts FROM cycles WHERE end_ts >= ? AND end_ts IS NOT NULL "
                            "ORDER BY start_ts", (since,)) as cur:
        return [(float(s), float(e)) for s, e in await cur.fetchall()]


async def async_update(hass: HomeAssistant, coordinator: Any, conn: Any, *,
                       by_day: Mapping[str, Mapping[str, Mapping[str, Any]]], tz: dt.tzinfo,
                       now: float | None = None) -> dict[str, Any]:
    now = time.time() if now is None else now
    room = await _hourly(hass, getattr(coordinator, "indoor_temp_entity", None))
    windows: list[dict[str, Any]] = []
    if room:
        outdoor_h = await _hourly(hass, (getattr(coordinator, "options", None) or {}).get(CONF_OUTDOOR_SENSOR))
        day_out = {d: de.t_out_of(((m.get(pr.ALL) or {}).get("data")) or {}) for d, m in by_day.items()}

        def outdoor(ts: float) -> float | None:
            hour = ts - ts % 3600.0
            if hour in outdoor_h:
                return outdoor_h[hour]
            return day_out.get(dt.datetime.fromtimestamp(ts, tz).date().isoformat())

        for span in cd.off_spans(await _runs(conn, now - DAYS * 86400.0)):
            windows.extend(cd.night_windows(span, room, outdoor, tz))
    hl = getattr(coordinator, "_heat_loss", None) or {}
    ua = hl.get("ua_w_k") if hl.get("published") else None
    gains = hl.get("gains_w")
    res = cd.learn(windows, ua if isinstance(ua, (int, float)) else None, tz,
                   gains if isinstance(gains, (int, float)) else None)
    res["room_sensor"] = bool(room)
    res["windows"] = [{"start": round(w["start"]), "t_out": round(w["t_out"], 1),
                       "tau_h": None if (t := cd.fit_tau(w["points"], w["t_out"])) is None else round(t, 1)}
                      for w in windows[-KEEP_WINDOWS:]]
    from .room_comparison import diagnostic
    res["comparison"] = await diagnostic(hass, coordinator, conn, now, tz, ua, gains)
    stored = await coordinator.db.async_get_model_state(STATE_KEY)
    if not room and isinstance(stored, dict):
        # Keep previous evidence visible without reusing stale control inputs.
        previous = stored.get("nights") or stored.get("previous_nights")
        if isinstance(previous, int) and previous > 0:
            res["previous_nights"] = previous
    if stored != res:
        await coordinator.db.async_set_model_state(STATE_KEY, res)
    coordinator.house_cooldown = res
    return res
