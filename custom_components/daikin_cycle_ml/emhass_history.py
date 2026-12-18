"""Automatic local meter history. Approximate intervals never certify savings."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from statistics import median
from typing import Any
from zoneinfo import ZoneInfo

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN
from .engine.emhass_plan_compare import _finite


def history_store(hass: HomeAssistant, entry: str) -> Store[dict[str, Any]]:
    return Store(hass, 1, f"{DOMAIN}.emhass_history_{entry}", private=True)


class History:
    """Bounded samples scoped to one mapping. Restart never bridges two counters."""

    def __init__(self, hass: HomeAssistant, entry: str, revision: str, step: int) -> None:
        self.store = history_store(hass, entry)
        self.revision = revision
        self.step = step
        self.zone = ZoneInfo(hass.config.time_zone)
        self.rows: dict[int, tuple[float, bool]] = {}
        self.boundary: tuple[int, float, Any] | None = None
        self.last: tuple[float, float, Any] | None = None
        self.plans: list[list[float]] = []
        self.dirty = False
        self._retired = False
        self._write_lock = asyncio.Lock()

    async def load(self) -> None:
        data = await self.store.async_load() or {}
        if data.get("revision") == self.revision:
            self.plans=data.get("plans",[])
            self.rows = {int(k): (v[0], v[1]) for k, v in data["rows"].items()}

    async def flush(self) -> None:
        async with self._write_lock:
            if not self._retired and self.dirty:
                await self.store.async_save(
                    {"revision": self.revision, "plans": self.plans, "rows": {str(k): v for k, v in self.rows.items()}}
                )
                self.dirty = False

    async def retire(self) -> None:
        """Fence stale refreshes and wait only for a write already in progress."""
        self._retired = True
        async with self._write_lock:
            pass

    def add(self, start: float, kwh: float, exact: bool) -> None:
        if self.rows.get(int(start)) == (kwh, exact):
            return
        self.rows[int(start)] = (kwh, exact)
        newest = max(self.rows)
        self.rows = {k: v for k, v in self.rows.items() if newest - 15 * 86400 <= k}
        self.dirty = True

    def reset_sample(self) -> None:
        self.boundary = self.last = None

    def sample(self, stamp: float, value: float, reset: Any, now: float, phase: int = 0) -> None:
        """Use first fresh observation after each boundary, with a strict tolerance."""
        old = self.last
        if not (_finite(stamp) and 0 <= now - stamp <= 120 and 0 <= value < 1e12):
            self.reset_sample()
            return
        if old and (stamp < old[0] or stamp - old[0] > 150 or value < old[1] or reset != old[2]):
            self.boundary = None
        self.last = (stamp, value, reset)
        key = int((stamp - phase) // self.step) * self.step + phase
        if stamp - key > 90 or (self.boundary and key == self.boundary[0]):
            return
        previous = self.boundary
        self.boundary = (key, value, reset)
        if previous and key - previous[0] == self.step and 0 <= value - previous[1] <= 1000:
            self.add(previous[0], value - previous[1], False)

    def reference(self, start: float) -> float | None:
        """Median of previous local days, never including this day or future data."""
        target = datetime.fromtimestamp(start, self.zone)
        values = []
        for n in range(1, 15):
            when = (target - timedelta(days=n)).replace(tzinfo=None)
            # If a civil time repeats, count that day once. Never substitute
            # a different wall-clock minute after a DST gap.
            for fold in (0, 1):
                key = int(when.replace(tzinfo=self.zone, fold=fold).timestamp())
                if (key in self.rows
                    and datetime.fromtimestamp(key, self.zone).replace(tzinfo=None) == when):
                    values.append(self.rows[key][0])
                    break
        return median(values) if len(values) >= 3 else None
