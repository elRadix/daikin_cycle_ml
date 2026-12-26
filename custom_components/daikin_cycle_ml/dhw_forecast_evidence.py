"""Persistence adapter for prospective hot-water learning evidence (#1704)."""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import sqlite3
from collections.abc import Mapping
from typing import Any

from .engine import dhw_forecast_evidence as evidence
from .engine import dhw_learning as learning
from .storage.db import DatabaseClosed

_LOGGER = logging.getLogger(__name__)


class ForecastEvidence:
    """Best-effort local journal, independent of all equipment decisions."""

    def __init__(self) -> None:
        self.state: dict[str, Any] | None = None
        self.dirty = False
        self.lock = asyncio.Lock()

    async def record(
        self, db: Any, source: str | None, now: float, zone: dt.tzinfo,
        report: Mapping[str, Any] | None = None, observations: learning.History | None = None,
    ) -> None:
        load = getattr(db, "async_get_model_state", None)
        persist = getattr(db, "async_set_model_state", None)
        if not callable(load) or not callable(persist):
            return
        async with self.lock:
            try:
                if self.state is None:
                    self.state = evidence.restore(await load(evidence.KEY))
                old = self.state
                self.state = (evidence.observe(old, source) if report is None or observations is None
                              else evidence.update(old, now=now, zone=zone, source=source,
                                                   report=report, observations=observations))
                self.dirty |= self.state != old
                if self.dirty:
                    await persist(evidence.KEY, self.state)
                    self.dirty = False
            except (DatabaseClosed, OSError, sqlite3.Error, ValueError, TypeError, KeyError) as err:
                _LOGGER.debug("Prospective DHW evidence not retained: %s", type(err).__name__)

    def summary(self) -> dict[str, Any]:
        return {} if self.state is None or self.dirty else evidence.summarize(self.state)
