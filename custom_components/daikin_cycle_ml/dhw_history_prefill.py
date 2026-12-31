"""#1614: fill the hot-water history from everything Home Assistant still has, once.

The first import reads ten days. This adds the older readings the recorder kept
and, before those, the hourly statistics (kept for years), as far back as the
weekly pattern looks. Stored minutes are never overwritten, and an hour is only
rebuilt when nothing was stored in it. The caller then learns again from the
whole series, so days learned with an older version are worked out again too.
"""
from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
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
                               series: Sequence[ds.Sample], *,
                               proof: list[Callable[[], bool]] | None = None) -> list[hourly.Row]:
    """Only a uniquely corroborated source; never borrow from another known device."""
    from homeassistant.helpers import entity_registry as er
    from . import dhw_usage as du
    registry = er.async_get(hass)
    source_entity = getattr(coordinator, "source_entity", "") or ""
    source = registry.async_get(source_entity)
    # A same-device template may expose the very same probe under a
    # conventional tank-temperature name instead of the R5T catalog name.
    # Do not widen discovery to similarly named unbound or foreign sensors.
    named = set(du.tank_sensors(hass))
    aliases = set()
    if source and source.device_id:
        for state in hass.states.async_all("sensor"):
            entity = state.entity_id
            if (entity not in named and not entity.startswith("sensor.daikin_cycle_ml")
                    and entity.endswith(("_tank_temp", "_tank_temperature", "_watertanktemperature"))):
                entry = registry.async_get(entity)
                if entry and entry.device_id == source.device_id and not entry.disabled_by:
                    aliases.add(entity)
    candidates = []
    for entity in sorted(named | aliases):
        entry = registry.async_get(entity)
        if entry and entry.disabled_by:
            continue
        if not (entry and entry.device_id) or (source and source.device_id
                and entry and entry.device_id == source.device_id):
            candidates.append(entity)
    if len(candidates) > MAX_CANDIDATES:
        return []
    entries = {entity: registry.async_get(entity) for entity in candidates}

    def current() -> bool:
        # RegistryEntry is immutable; identity changes on an update, including
        # a reassignment followed by restoration to the same values.
        return ((getattr(coordinator, "source_entity", "") or "") == source_entity
                and registry.async_get(source_entity) is source
                and all(registry.async_get(entity) is entry for entity, entry in entries.items()))

    matches = []
    for entity in candidates:
        rows = await _statistics(hass, entity, start, end)
        if not current():
            return []
        entry = entries[entity]
        proven_device = bool(source and source.device_id and entry and source.device_id == entry.device_id)
        if (entry and entry.device_id and not proven_device) or (entity in aliases and not proven_device):
            continue
        if _same(rows, series, require_variation=not proven_device or entity in aliases):
            matches.append(rows)
    if len(matches) != 1 or not current():
        return []
    if proof is not None:
        proof.append(current)
    return matches[0]


class HistoryPrefill:
    """One per DhwUsage, run from the minute tick after the import and its repair."""

    def __init__(self, usage: DhwUsage) -> None:
        self.usage = usage
        self.retry_at = 0.0
        self.result: dict[str, Any] | None = None

    async def async_run(self, now: float) -> bool:
        """True when readings were added."""
        from . import dhw_usage as du  # pylint: disable=import-outside-toplevel,cyclic-import
        if now < self.retry_at:
            if (self.retry_at != float("inf") or not self.result
                    or du.history_marker_status(self.result, du.history_marker_binding(self.usage, self.result)) is not False):
                return False
        self.retry_at = now + RETRY_S
        db = self.usage.coordinator.db
        saved = await db.async_get_model_state(MARKER) or {}
        if saved.get("completed") and (saved.get("hours", 0) > 0 or saved.get("checked_v2")):
            status = du.history_marker_status(saved, du.history_marker_binding(self.usage, saved))
            if status is not False:
                self.retry_at = float("inf")
                self.result = saved
                return False
        if saved.get("checked_v3") and now < saved.get("retry_after", 0):
            self.retry_at = saved["retry_after"]
            self.result = saved
            return False
        repaired = await db.async_get_model_state(REPAIR_MARKER) or {}
        imported = await db.async_get_model_state(ds.BACKFILL_MARKER) or {}
        coordinator = self.usage.coordinator
        # At startup the combined sensor can be unavailable: the import says which one it was.
        binding = du.history_binding(self.usage, imported)
        found = binding[0]
        if found is None or du.history_marker_status(repaired, binding) is not True:
            return False
        # A bound incomplete receipt still owns the older source's history.
        # Do not qualify its statistics/repair for the replacement probe.
        if (imported.get("completed") or "binding" in imported) and du.history_marker_status(imported, binding) is not True:
            return False
        # The older import belongs to a different source. Do not mix series.
        if imported.get("completed") and imported.get("entity") and (
                imported["entity"], bool(imported.get("attribute"))) != found:
            return False
        entity, attr = found
        conn = self.usage._conn()
        options = getattr(coordinator, "options", None) or {}
        start = max(dprof.history_start(dt_util.as_local(dt_util.utc_from_timestamp(now)).date(),
                                        dt_util.get_default_time_zone()),
                    now - int(options.get("cycle_retention_days") or 90) * 86400)
        runs = await ds.dhw_runs(conn, start)
        points = await du._recorder_points(self.usage.hass, entity, attr, start)
        proofs: list[Callable[[], bool]] = []

        def current() -> bool:
            return (all(check() for check in proofs)
                    and self.usage.coordinator.db is db and getattr(db, "is_open", True) is not False
                    and du.history_binding(self.usage, imported) == binding)

        if not current():
            return False
        rows = du.resample(points, runs, max(start, points[0][0]), now) if points else []
        # Stage the would-be raw readings, so corroboration sees exactly the
        # same preserved series without a partial commit during Recorder I/O.
        series = {int(row[0]): row for row in await ds.fetch(conn, start)}
        for row in rows:
            series.setdefault(int(row[0]), row)
        hours = (await _matching_statistics(self.usage.hass, coordinator, start, now, list(series.values()), proof=proofs)
                 if attr else await _statistics(self.usage.hass, entity, start, now))
        stored = {int(ts // hourly.HOUR) for ts, _, _ in series.values()}
        rebuilt = [s for s in hourly.minutes(hours, runs)
                   if start <= s[0] < now and int(s[0] // hourly.HOUR) not in stored]
        inserted = await ds.insert_history(db.path, rows, rebuilt, current, owner=self.usage.history_owner(binding) if rows or rebuilt else None)
        if inserted is None:
            return False
        readings, added = inserted
        # Missing stats (or insufficient overlap proof) is not a successful import.
        # Retry at most daily, persisted across restarts. A fully covered window
        # needs no import, and successful historical reads remain one-shot.
        complete_hours = range(int(start // hourly.HOUR) + 1, int(now // hourly.HOUR))
        complete = bool(added or (complete_hours and all(h in stored for h in complete_hours)))
        result = {"completed": complete, "checked_v2": True, "checked_v3": True, "entity": entity,
                  "readings": readings, "hours": added // 60,
                  "first_ts": rebuilt[0][0] if rebuilt else None}
        if not complete:
            result["retry_after"] = now + EMPTY_RETRY_S
        result = await du.persist_history_marker(db, MARKER, result, binding, current)
        self.result = result
        if result.get("reason") == "source_changed":
            return False
        self.retry_at = float("inf") if complete else now + EMPTY_RETRY_S
        _LOGGER.info("Hot-water history filled: %s minutes and %s hours added", readings, result["hours"])
        return bool(readings or added)
