"""#1614: fill the hot-water history from everything Home Assistant still has, once.

The first import reads ten days. This adds the older readings the recorder kept
and, before those, the hourly statistics (kept for years), as far back as the
weekly pattern looks. Stored minutes are never overwritten, and an hour is only
rebuilt when nothing was stored in it. The caller then learns again from the
whole series, so days learned with an older version are worked out again too.
"""
from __future__ import annotations

import logging
from collections.abc import Sequence
from statistics import median
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .dhw_history_repair import MARKER as REPAIR_MARKER
from .engine import dhw_hourly as hourly
from .engine import dhw_profile as dprof
from .storage import dhw_samples as ds

if TYPE_CHECKING:
    from .dhw_usage import DhwUsage

_LOGGER = logging.getLogger(__name__)
MARKER = "dhw_tank_history_prefill_v1"
SPAN_S = dprof.WEEKS * 7 * 86400
RETRY_S = 600
PROOF_H, PROOF_K = 24, 1.0        # another sensor counts as the tank when a day of hours agrees


async def _statistics(hass: HomeAssistant, entity: str, start: float, end: float) -> list[hourly.Row]:
    """The hourly minimum, mean and maximum of a sensor in °C."""
    if "recorder" not in hass.config.components:
        return []
    from homeassistant.components.recorder import statistics  # pylint: disable=import-outside-toplevel
    from homeassistant.helpers.recorder import get_instance  # pylint: disable=import-outside-toplevel
    res = await get_instance(hass).async_add_executor_job(
        lambda: statistics.statistics_during_period(
            hass, dt_util.utc_from_timestamp(start), dt_util.utc_from_timestamp(end), {entity}, "hour",
            {"temperature": "°C"}, {"mean", "min", "max"}))
    out = []
    for row in res.get(entity, []):
        mean, low, high = row.get("mean"), row.get("min"), row.get("max")
        if mean is not None and low is not None and high is not None:
            out.append(hourly.Row(float(row["start"]), float(mean), float(low), float(high)))
    return out


def _same(hours: Sequence[hourly.Row], stored: Sequence[ds.Sample]) -> bool:
    """Do the hourly means of another sensor follow the stored tank temperature?"""
    seen: dict[int, list[float]] = {}
    for ts, temp, _ in stored:
        seen.setdefault(int(ts // hourly.HOUR), []).append(temp)
    # Repeated statistics for the same hour are not independent proof.
    unique = {int(row.start // hourly.HOUR): row for row in hours if hourly.valid(row)}
    off = [abs(row.mean - sum(v) / len(v)) for hour, row in unique.items()
           if len(v := seen.get(hour, [])) >= 50]
    return len(off) >= PROOF_H and median(off) <= PROOF_K


class HistoryPrefill:
    """One per DhwUsage, run from the minute tick after the import and its repair."""

    def __init__(self, usage: DhwUsage) -> None:
        self.usage = usage
        self.retry_at = 0.0
        self.result: dict[str, Any] | None = None

    async def async_run(self, now: float) -> bool:
        """True when readings were added."""
        if now < self.retry_at:
            return False
        self.retry_at = now + RETRY_S
        from . import dhw_usage as du  # pylint: disable=import-outside-toplevel,cyclic-import
        db = self.usage.coordinator.db
        saved = await db.async_get_model_state(MARKER) or {}
        if saved.get("completed"):
            self.retry_at = float("inf")
            self.result = saved
            return False
        repaired = await db.async_get_model_state(REPAIR_MARKER) or {}
        imported = await db.async_get_model_state(ds.BACKFILL_MARKER) or {}
        coordinator = self.usage.coordinator
        # At startup the combined sensor can be unavailable: the import says which one it was.
        found = ((str(imported["entity"]), True) if imported.get("attribute")
                 and imported.get("entity") == getattr(coordinator, "source_entity", None)
                 else du.history_entity(self.usage.hass, coordinator))
        if not repaired.get("completed") or found is None:
            return False
        entity, attr = found
        conn = self.usage._conn()
        options = getattr(coordinator, "options", None) or {}
        start = now - min(SPAN_S, int(options.get("cycle_retention_days") or 90) * 86400)
        runs = await ds.dhw_runs(conn, start)
        points = await du._recorder_points(self.usage.hass, entity, attr, start)
        readings = 0
        if points:
            rows = du.resample(points, runs, max(start, points[0][0]), now)
            readings = await ds.insert(conn, rows, preserve_existing=True)
        # An attribute has no statistics of its own. A separate sensor of the same probe may have them.
        sensor = du._bound_entity(self.usage.hass, coordinator, du.tank_sensors(self.usage.hass)) if attr else entity
        hours = await _statistics(self.usage.hass, sensor, start, now) if sensor else []
        series = await ds.fetch(conn, start)
        if attr and not _same(hours, series):
            hours = []
        stored = {int(ts // hourly.HOUR) for ts, _, _ in series}
        rebuilt = [s for s in hourly.minutes(hours, runs) if int(s[0] // hourly.HOUR) not in stored]
        await ds.insert(conn, rebuilt, preserve_existing=True)
        result = {"completed": True, "entity": entity, "readings": readings,
                  "hours": len(rebuilt) * 60 // hourly.HOUR, "first_ts": rebuilt[0][0] if rebuilt else None}
        await db.async_set_model_state(MARKER, result)
        self.result = result
        self.retry_at = float("inf")
        _LOGGER.info("Hot-water history filled: %s minutes and %s hours added", readings, self.result["hours"])
        return True
