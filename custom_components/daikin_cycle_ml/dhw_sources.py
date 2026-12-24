"""#1616: the measured solar power during today's hot-water runs, from the energy meters."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT, UnitOfEnergy
from homeassistant.util.unit_conversion import EnergyConverter

from . import solar_tracker
from .engine import dhw_sources as sources
from .storage import dhw_samples as ds

if TYPE_CHECKING:
    from .dhw_usage import DhwUsage

EVERY_S = 300.0
LEAD_S = 7200.0             # a slow meter needs its reading from before the run
SETTLE_S = 1800.0           # and its first reading after the run
MIN_RUN_S = 300.0
BACK_S = 2 * 86400.0
KEEP = 2


class RunSources:
    """One per DhwUsage. Today's runs, or the last one when there is none today."""

    def __init__(self, usage: DhwUsage) -> None:
        self.usage = usage
        self.next = 0.0
        self.done: dict[tuple[float, float], dict[str, Any]] = {}
        self.result: dict[str, Any] | None = None

    async def _runs(self, now: float, day_start: float) -> list[tuple[float, float, dict[str, Any]]]:
        from .coordinator import _open_cycle_from_detector  # pylint: disable=import-outside-toplevel,cyclic-import
        rows = [(r["start_ts"], r["end_ts"], {"live": False, "cop": r["cop"], "outdoor": r["outdoor"]})
                for r in await ds.dhw_cycles(self.usage._conn(), now - BACK_S, all_runs=True)
                if r["end_ts"] - r["start_ts"] >= MIN_RUN_S]
        live = _open_cycle_from_detector(getattr(self.usage.coordinator, "detector", None))
        if live and live["mode"] == "dhw" and now - live["start_ts"] >= MIN_RUN_S:
            rows.append((live["start_ts"], now, {"live": True, "cop": None, "outdoor": None}))
        return ([r for r in rows if r[1] > day_start] or rows[-1:])[-KEEP:]

    async def _meter(self, entity: str, start: float) -> sources.Steps:
        from .dhw_usage import _recorder_points  # pylint: disable=import-outside-toplevel,cyclic-import
        state = self.usage.hass.states.get(entity)
        unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) if state else None
        factor = (EnergyConverter.convert(1.0, unit, UnitOfEnergy.KILO_WATT_HOUR)
                  if unit in EnergyConverter.VALID_UNITS else 1.0)
        points = await _recorder_points(self.usage.hass, entity, False, start)
        return [(a, b, kwh * factor) for a, b, kwh in sources.steps(points)]

    async def async_update(self, now: float, day_start: float) -> bool:
        """True when there is something new to show."""
        if now < self.next:
            return False
        self.next = now + EVERY_S
        coordinator = self.usage.coordinator
        meters = solar_tracker.meters(self.usage.hass, coordinator)
        runs = await self._runs(now, day_start) if solar_tracker.reason(meters) is None else []
        new = [r for r in runs if r[:2] not in self.done]
        if new:
            found = {name: [step for entity in dict.fromkeys(ids) for step in
                            await self._meter(entity, min(r[0] for r in new) - LEAD_S)]
                     for name, ids in meters.items()}
            first = solar_tracker.mode_of(coordinator) == "hp_first" or not meters["import"]
        shown = []
        for start, end, facts in runs:
            row = self.done.get((start, end)) or sources.run(found, start, end, first=first)
            if row is None:
                continue
            if not facts["live"] and now - end >= SETTLE_S:
                self.done[(start, end)] = row
            shown.append({**row, **facts})
        self.done = {key: row for key, row in self.done.items() if key in {r[:2] for r in runs}}
        before, self.result = self.result, ({"runs": shown, "today": shown[-1]["end_ts"] > day_start} if shown else None)
        return self.result != before
