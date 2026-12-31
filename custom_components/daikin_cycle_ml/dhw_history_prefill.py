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
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .dhw_history_repair import MARKER as REPAIR_MARKER
from .engine import dhw_hourly as hourly
from .engine import dhw_profile as dprof
from .engine import dhw_tank as tank
from .storage import dhw_samples as ds

if TYPE_CHECKING:
    from .dhw_usage import DhwUsage

_LOGGER = logging.getLogger(__name__)
MARKER = "dhw_tank_history_prefill_v1"
SPAN_S = dprof.WEEKS * 7 * 86400
RETRY_S = 600
EMPTY_RETRY_S = 86400
MAX_CANDIDATES = 8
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


def _same(hours: Sequence[hourly.Row], stored: Sequence[ds.Sample], *, require_variation: bool = False) -> bool:
    """Do the hourly means of another sensor follow the stored tank temperature?"""
    seen: dict[int, list[float]] = {}
    for ts, temp, flags in stored:
        if flags & tank.HOURLY:
            continue
        seen.setdefault(int(ts // hourly.HOUR), []).append(temp)
    # Repeated statistics for the same hour are not independent proof.
    unique = {int(row.start // hourly.HOUR): row for row in hours if hourly.valid(row)}
    paired = [(row.mean, sum(v) / len(v)) for hour, row in unique.items()
              if len(v := seen.get(hour, [])) >= 50]
    if len(paired) < PROOF_H:
        return False
    if require_variation and (max(v for _, v in paired) - min(v for _, v in paired) < 3.0
                              or max(v for v, _ in paired) - min(v for v, _ in paired) < 3.0):
        return False
    errors = [abs(a - b) for a, b in paired]
    return max(errors) <= 3.0 and sum(error <= PROOF_K for error in errors) >= 0.9 * len(paired)



async def _matching_statistics(hass: HomeAssistant, coordinator: Any, start: float, end: float,
                               series: Sequence[ds.Sample]) -> list[hourly.Row]:
    """Only a uniquely corroborated source; never borrow from another known device."""
    from homeassistant.helpers import entity_registry as er
    from . import dhw_usage as du
    registry = er.async_get(hass)
    source = registry.async_get(getattr(coordinator, "source_entity", "") or "")
    candidates = []
    for entity in du.tank_sensors(hass):
        entry = registry.async_get(entity)
        if entry and entry.disabled_by:
            continue
        if not (entry and entry.device_id) or (source and source.device_id
                and entry and entry.device_id == source.device_id):
            candidates.append(entity)
    if len(candidates) > MAX_CANDIDATES:
        return []
    matches = []
    for entity in candidates:
        rows = await _statistics(hass, entity, start, end)
        entry = registry.async_get(entity)
        source = registry.async_get(getattr(coordinator, "source_entity", "") or "")
        if entry and entry.disabled_by:
            continue
        proven_device = bool(source and source.device_id and entry and source.device_id == entry.device_id)
        if entry and entry.device_id and not proven_device:
            continue
        if _same(rows, series, require_variation=not proven_device):
            matches.append(rows)
    return matches[0] if len(matches) == 1 else []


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
        if saved.get("completed") and (saved.get("hours", 0) > 0 or saved.get("checked_v2")):
            self.retry_at = float("inf")
            self.result = saved
            return False
        if now < saved.get("retry_after", 0):
            self.retry_at = saved["retry_after"]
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
        start = max(dprof.history_start(dt_util.as_local(dt_util.utc_from_timestamp(now)).date(),
                                        dt_util.get_default_time_zone()),
                    now - int(options.get("cycle_retention_days") or 90) * 86400)
        runs = await ds.dhw_runs(conn, start)
        points = await du._recorder_points(self.usage.hass, entity, attr, start)
        readings = 0
        if points:
            rows = du.resample(points, runs, max(start, points[0][0]), now)
            readings = await ds.insert(conn, rows, preserve_existing=True)
        # An attribute has no statistics of its own. Corroborate candidates against
        # non-hourly history; a previously rebuilt series cannot prove its own source.
        series = await ds.fetch(conn, start)
        hours = (await _matching_statistics(self.usage.hass, coordinator, start, now, series)
                 if attr else await _statistics(self.usage.hass, entity, start, now))
        stored = {int(ts // hourly.HOUR) for ts, _, _ in series}
        rebuilt = [s for s in hourly.minutes(hours, runs)
                   if start <= s[0] < now and int(s[0] // hourly.HOUR) not in stored]
        added = await ds.insert(conn, rebuilt, preserve_existing=True)
        # Missing stats (or insufficient overlap proof) is not a successful import.
        # Retry at most daily, persisted across restarts. A fully covered window
        # needs no import, and successful historical reads remain one-shot.
        complete_hours = range(int(start // hourly.HOUR) + 1, int(now // hourly.HOUR))
        complete = bool(added or (complete_hours and all(h in stored for h in complete_hours)))
        result = {"completed": complete, "checked_v2": True, "entity": entity,
                  "readings": readings, "hours": added // 60,
                  "first_ts": rebuilt[0][0] if rebuilt else None}
        if not complete:
            result["retry_after"] = now + EMPTY_RETRY_S
        await db.async_set_model_state(MARKER, result)
        self.result = result
        self.retry_at = float("inf") if complete else now + EMPTY_RETRY_S
        _LOGGER.info("Hot-water history filled: %s minutes and %s hours added", readings, result["hours"])
        return bool(readings or added)
