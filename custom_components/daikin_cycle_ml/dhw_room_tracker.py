"""#1570: the room temperature around hot-water runs (see ``engine/dhw_room.py``).

The recorder gives the days before the start, once; after that every minute
adds the current reading. Nothing is stored: a restart reads it again.
"""
from __future__ import annotations

import logging
from collections.abc import Callable, Coroutine
from typing import Any

from sqlalchemy.exc import SQLAlchemyError

from homeassistant.core import HomeAssistant

from .const import MODE_DHW
from .engine import dhw_room, room_pause
from .storage import dhw_samples as ds
from .temperature_sensor import read_configured_temperature_c

_LOGGER = logging.getLogger(__name__)
DAYS = 14
HISTORY_S = DAYS * 86400.0
RETRY_S = 600.0
Reader = Callable[[HomeAssistant, str, bool, float], Coroutine[Any, Any, list[tuple[float, float | None]]]]


class DhwRoom:
    """One per DhwUsage."""

    def __init__(self, hass: HomeAssistant, coordinator: Any, reader: Reader) -> None:
        self.hass = hass
        self.coordinator = coordinator
        self._reader = reader
        self.entity: str | None = None
        self.points: list[dhw_room.Point] = []
        self.result: dict[str, Any] | None = None
        self.learned = room_pause.Learned()          # #1606: for Room start/stop
        self._retry_at = 0.0

    def _running_since(self) -> float | None:
        snap = getattr(self.coordinator, "data", None)
        start = getattr(snap, "cycle_start_ts", None)
        if getattr(snap, "state", None) != "running" or getattr(snap, "mode", None) != MODE_DHW:
            return None
        return float(start) if isinstance(start, (int, float)) and not isinstance(start, bool) and start > 0 else None

    async def _load(self, entity: str, now: float) -> None:
        """The room's history, read again when another sensor is chosen."""
        # The shared recorder reader already returned Celsius per historical state.
        rows = await self._reader(self.hass, entity, False, now - HISTORY_S)
        self.points = [(ts, value) for ts, value in rows if ts <= now]
        self.entity = entity

    async def async_update(self, conn: Any, now: float) -> None:
        """Every minute, after the tank sample."""
        entity = getattr(self.coordinator, "indoor_temp_entity", None)
        if not isinstance(entity, str) or not entity:
            self.entity, self.points, self.result, self.learned = None, [], None, room_pause.Learned()
            return
        room = read_configured_temperature_c(self.hass, entity)
        if entity != self.entity:
            # A different sensor must never inherit the old room's learned
            # pause/recovery evidence while its own history is unavailable.
            if self.entity is not None:
                self.entity, self.points, self.result, self.learned = None, [], None, room_pause.Learned()
                self._retry_at = 0.0
            if room is None or now < self._retry_at:
                return                          # not up yet: its unit is unknown too
            try:
                await self._load(entity, now)
            except SQLAlchemyError as err:
                self._retry_at = now + RETRY_S
                _LOGGER.warning("room temperature history not read, trying again later: %s", err)
                return
        if not self.points or self.points[-1][1] != room:
            self.points.append((now, room))
        self.points = [p for p in self.points if p[0] >= now - HISTORY_S] or self.points[-1:]
        water = await ds.dhw_runs(conn, now - HISTORY_S)
        runs: list[dhw_room.Run] = [(a, b) for a, b, _heater in water]
        self.learned = room_pause.learn(self.points, await ds.heating_runs(conn, now - HISTORY_S),
                                        [(a, b) for a, b, _heater in water], now)
        since = self._running_since()
        if since is not None:
            runs.append((since, None))
        self.result = dhw_room.summary(self.points, runs, now)
