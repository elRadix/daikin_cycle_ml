"""#1530: put back the hot-water history the first import got wrong, once.

The import read the state changes of a combined sensor, not the reports that
carry the tank temperature, and stretched each value until the next change.
Days of real use were stored as one constant temperature, so the pattern
counted them as "away". This removes those constant stretches and reads the
real reports, as far back as the recorder still has them.
"""
from __future__ import annotations

import logging
from bisect import bisect_right
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from .engine import dhw_tank as dt_
from .storage import dhw_samples as ds

if TYPE_CHECKING:
    from .dhw_usage import DhwUsage

_LOGGER = logging.getLogger(__name__)
MARKER = "dhw_tank_history_repair_v1"
FROZEN_S = 12 * 3600       # no tank keeps one temperature this long
RETRY_S = 600              # the recorder clears its oldest day every night


def mark_reported(rows: Sequence[ds.Sample], points: Sequence[tuple[float, float | None]],
                  litres: float) -> list[ds.Sample]:
    """OBSERVED for minutes with a genuine report, on days with a draw. A day
    without one stays unproven: a past holiday cannot be ruled out."""
    def day(ts: float) -> Any:
        return dt_util.as_local(dt_util.utc_from_timestamp(ts)).date()

    drawn = {day(d["onset_ts"]) for d in dt_.draws(rows, litres)}
    # The same report can be held for several resampled points; only the
    # minute that actually follows that report is independently observed.
    times = sorted(ts for ts, value in points if value is not None)
    out = []
    for ts, temp, flags in rows:
        i = bisect_right(times, ts) - 1
        if i >= 0 and ts - times[i] < dt_.STEP_S and day(ts) in drawn:
            flags |= dt_.OBSERVED
        out.append((ts, temp, flags))
    return out


class HistoryRepair:
    """One per DhwUsage. Runs from the minute tick, never during setup: reading two
    weeks of reports takes a while and the heat pump's sensor may not be up yet."""

    def __init__(self, usage: DhwUsage) -> None:
        self.usage = usage
        self.retry_at = 0.0
        self.result: dict[str, Any] | None = None

    async def async_run(self, now: float) -> bool:
        """True when the stored series changed."""
        from . import dhw_usage as du
        if now < self.retry_at:
            if (self.retry_at != float("inf") or not self.result
                    or du.history_marker_status(self.result, du.history_marker_binding(self.usage, self.result)) is not False):
                return False
        self.retry_at = now + RETRY_S
        db = self.usage.coordinator.db
        saved = await db.async_get_model_state(MARKER) or {}
        if saved.get("completed"):
            status = du.history_marker_status(saved, du.history_marker_binding(self.usage, saved))
            if status is not False:
                self.retry_at = float("inf")
                self.result = saved
                return False
        conn = self.usage._conn()
        imported = await db.async_get_model_state(ds.BACKFILL_MARKER) or {}
        binding = du.history_binding(self.usage, imported)
        found = binding[0]

        def current() -> bool:
            return (self.usage.coordinator.db is db and getattr(db, "is_open", True) is not False
                    and du.history_binding(self.usage, imported) == binding)

        # A bound incomplete receipt still owns the older source's history.
        # Do not qualify its statistics/repair for the replacement probe.
        if (imported.get("completed") or "binding" in imported) and du.history_marker_status(imported, binding) is not True:
            return False
        if (getattr(self.usage.coordinator, "source_type", None) is not None
                and found and imported.get("completed") and imported.get("entity") and found != (
                imported["entity"], bool(imported.get("attribute")))):
            return False
        span = await ds.unobserved_span(conn)
        if not saved:
            # Remember the period first: removing the stretches shortens it.
            if not imported.get("completed") or span is None:
                await self._save({"completed": True, "restored": 0, "removed": 0})
                return False
            saved = {"completed": False, "from_ts": span[0], "to_ts": span[1]}
            await self._save(saved)
            removed = await ds.drop_frozen(conn, FROZEN_S)
            saved["removed"] = removed
            await self._save(saved)
        rows = await self._history(str(imported.get("entity")), saved["from_ts"], saved["to_ts"], found)
        if rows is None:
            return bool(saved.get("removed"))
        restored = await ds.restore_bound_history(db.path, rows, current, owner=self.usage.history_owner(binding))
        if restored is None:
            return bool(saved.get("removed"))
        result = await du.persist_history_marker(db, MARKER,
            {**saved, "completed": True, "restored": restored,
             "first_restored_ts": rows[0][0] if rows else None}, binding, current)
        self.result = result
        if not result.get("completed"):
            return bool(saved.get("removed"))
        self.retry_at = float("inf")
        _LOGGER.info("Hot-water history repaired: %s stale minutes removed, %s read again",
                     saved.get("removed"), restored)
        return True

    async def _save(self, state: dict[str, Any]) -> None:
        result = dict(state)
        await self.usage.coordinator.db.async_set_model_state(MARKER, result)
        self.result = result
        if state["completed"]:
            self.retry_at = float("inf")

    async def _history(self, entity: str, start: float, end: float,
                       found: tuple[str, bool] | None) -> list[ds.Sample] | None:
        """The minutes of the period from the same sensor; None to try again later."""
        from . import dhw_usage as du  # pylint: disable=import-outside-toplevel,cyclic-import
        if found is None:
            return None
        if found[0] != entity:      # another tank sensor by now: never mix two series
            return []
        points = [p for p in await du._recorder_points(self.usage.hass, *found, start)
                  if p[0] <= end + dt_.STEP_S]
        if not any(value is not None for _, value in points):
            return None
        runs = await ds.dhw_runs(self.usage._conn(), start)
        rows = du.resample(points, runs, max(start, points[0][0]), end + dt_.STEP_S)
        return mark_reported(rows, points, du.litres_of(self.usage.coordinator))
