"""#1616: the solar energy during today's hot-water runs, from the energy meters."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT, UnitOfEnergy
from homeassistant.helpers import entity_registry as er
from homeassistant.util.unit_conversion import EnergyConverter

from . import solar_tracker
from .engine import dhw_sources as sources
from .storage import dhw_samples as ds

if TYPE_CHECKING:
    from .dhw_usage import DhwUsage

EVERY_S = 300.0
LEAD_S = 7200.0             # a slow meter needs its reading from before the run
SETTLE_S = 1800.0           # and its first reading after the run
LATE_S = 6 * 3600.0         # a meter that stays silent longer than this tells nothing about the run any more
MIN_RUN_S = 300.0
BACK_S = 10 * 86400.0       # the Recorder keeps the readings about this long
OLDER = 3                   # without a usable run today: how many earlier ones are tried

Run = tuple[float, float, dict[str, Any]]


class RunSources:
    """One per DhwUsage. Today's runs, or the last one when there is none today."""

    def __init__(self, usage: DhwUsage) -> None:
        self.usage = usage
        self.next = 0.0
        self.meters: Any = None
        self.done: dict[tuple[float, float], dict[str, Any] | None] = {}
        self.result: dict[str, Any] | None = None

    async def _runs(self, now: float) -> list[Run]:
        from .coordinator import _open_cycle_from_detector  # pylint: disable=import-outside-toplevel,cyclic-import
        rows: list[Run] = [(r["start_ts"], r["end_ts"], {"live": False, "cop": r["cop"], "outdoor": r["outdoor"]})
                           for r in await ds.dhw_cycles(self.usage._conn(), now - BACK_S, all_runs=True)
                           if r["end_ts"] - r["start_ts"] >= MIN_RUN_S]
        live = _open_cycle_from_detector(getattr(self.usage.coordinator, "detector", None))
        if live and live["mode"] == "dhw" and now - live["start_ts"] >= MIN_RUN_S:
            rows.append((live["start_ts"], now, {"live": True, "cop": None, "outdoor": None}))
        return rows

    def _unit(self, entity: str) -> str | None:
        state = self.usage.hass.states.get(entity)
        row = er.async_get(self.usage.hass).async_get(entity)
        return (state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) if state else None) or (row.unit_of_measurement if row else None)

    async def _meter(self, entity: str, start: float, end: float, until: float) -> tuple[sources.Steps, bool]:
        """The energy of one meter, and whether it had readings during the whole run."""
        from .dhw_usage import _recorder_points  # pylint: disable=import-outside-toplevel,cyclic-import
        unit = self._unit(entity)
        if unit not in EnergyConverter.VALID_UNITS:
            return [], False
        factor = EnergyConverter.convert(1.0, unit, UnitOfEnergy.KILO_WATT_HOUR)
        points = await _recorder_points(self.usage.hass, entity, False, start - LEAD_S, until)
        return [(a, b, kwh * factor) for a, b, kwh in sources.steps(points)], sources.covers(points, start, end)

    async def _row(self, start: float, end: float, live: bool, now: float) -> dict[str, Any] | None:
        """One run. It is kept once every meter has told all it can, so a late reading still counts."""
        if (start, end) in self.done:
            return self.done[(start, end)]
        found: dict[str, sources.Steps] = {}
        unknown = set()
        for name, ids in self.meters[0].items():
            found[name] = []
            for entity in dict.fromkeys(ids):
                steps, known = await self._meter(entity, start, end, min(now, end + LATE_S))
                found[name] += steps
                if not known:
                    unknown.add(name)
        row = sources.run(found, start, end, first=self.meters[1], unknown=unknown)
        if not live and now - end >= (LATE_S if unknown else SETTLE_S):
            self.done[(start, end)] = row
        return row

    async def async_update(self, now: float, day_start: float) -> bool:
        """True when there is something new to show."""
        if now < self.next:
            return False
        self.next = now + EVERY_S
        coordinator = self.usage.coordinator
        meters = solar_tracker.meters(self.usage.hass, coordinator)
        used = ({name: list(ids) for name, ids in meters.items()}, solar_tracker.mode_of(coordinator) == "hp_first" or not meters["import"])
        if used != self.meters:                     # another meter or another way to share: count again
            self.meters, self.done = used, {}
        runs = await self._runs(now) if solar_tracker.reason(meters) is None else []
        shown = [{**row, **facts} for start, end, facts in runs
                 if end > day_start and (row := await self._row(start, end, facts["live"], now))]
        today = bool(shown)
        if not today:
            for start, end, facts in [r for r in runs if r[1] <= day_start][:-OLDER - 1:-1]:
                if row := await self._row(start, end, facts["live"], now):
                    shown = [{**row, **facts}]
                    break
        self.done = {key: row for key, row in self.done.items() if key in {r[:2] for r in runs}}
        before, self.result = self.result, ({"runs": shown, "today": today} if shown else None)
        return self.result != before
