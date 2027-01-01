"""Optional recorder diagnostics, isolated from the published cooldown fit."""
from __future__ import annotations

import logging
import math
from datetime import timedelta, tzinfo
from typing import Any, Literal

from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import TemperatureConverter

from .const import CONF_OUTDOOR_SENSOR, CONF_ROOM_SOURCE
from .engine.room_shadow import analyse

_LOGGER = logging.getLogger(__name__)


async def collect(hass: HomeAssistant, coordinator: Any, conn: Any, now: float, tz: tzinfo,
                  ua: float | None, gains: float | None) -> dict[str, Any]:
    options = coordinator.options or {}
    room = getattr(coordinator, "indoor_temp_entity", None)
    outside = options.get(CONF_OUTDOOR_SENSOR)
    if not room or options.get("indoor_temp_sensor", room) != room or (
        options.get(CONF_ROOM_SOURCE) or "auto"
    ) not in ("auto", "sensor") or room == outside:
        return {"status": "room_binding"}
    if not outside or "recorder" not in hass.config.components:
        return {"status": "history_missing"}
    from homeassistant.components.recorder.statistics import statistics_during_period
    from homeassistant.helpers.recorder import get_instance

    from .room_context import contacts, exclusions
    ids = contacts(hass, room)
    async with conn.execute(
        "SELECT start_ts,end_ts,CASE WHEN mode='heating' AND buh_used=0 AND defrost_used=0 "
        "AND is_reconstructed=0 AND boiler_heat_samples=0 THEN thermal_kw_avg END FROM cycles "
        "WHERE end_ts >= ? AND end_ts <= ? ORDER BY start_ts", (now - 365 * 86400, now)
    ) as cur:
        runs = [(a, b, kw) for a, b, kw in await cur.fetchall() if a and a < b]

    def read() -> dict[str, Any]:
        result: dict[str, Any] = {}
        period: Literal["hour", "5minute"]
        end = dt_util.utc_from_timestamp(now)
        for period, step, days in (("hour", 3600, 365), ("5minute", 300, 10)):
            data = statistics_during_period(
                hass, end - timedelta(days=days), end, {room, outside}, period,
                {TemperatureConverter.UNIT_CLASS: UnitOfTemperature.CELSIUS}, {"mean"}
            ) or {}

            def series(entity: str, records: Any = data) -> dict[float, float]:
                return {float(r["start"]): float(r["mean"]) for r in records.get(entity, [])
                        if isinstance(r.get("mean"), (int, float)) and math.isfinite(r["mean"])}

            indoor, outdoor = series(room), series(outside)
            if not indoor or not outdoor:
                result[period] = {"status": "missing", "room": len(indoor), "outdoor": len(outdoor)}
                continue
            subset = [row for row in runs if row[1] >= now - days * 86400]
            sun, mask = exclusions(hass, ids, end - timedelta(days=days), end, indoor, step)
            result[period] = analyse(subset, indoor, outdoor, tz, now, ua, gains, step, mask, sun)
            result[period]["coverage_days"] = round((max(indoor) - min(indoor)) / 86400, 2)
        return result

    return await get_instance(hass).async_add_executor_job(read)


async def diagnostic(*args: Any) -> dict[str, Any]:
    try:
        return await collect(*args)
    except Exception:  # pylint: disable=broad-exception-caught
        _LOGGER.warning("Optional room comparison unavailable", exc_info=True)
        return {"status": "unavailable"}
