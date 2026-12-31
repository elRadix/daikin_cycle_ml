"""Persistence adapter for prospective hot-water learning evidence (#1704)."""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import sqlite3
import time
from collections.abc import Callable, Mapping
from typing import Any

from .engine import dhw_forecast_evidence as evidence
from .engine import dhw_learning as learning
from .storage.db import DatabaseClosed
from .storage.dhw_history_journal import OWNER_KEY
from .storage.dhw_samples import BACKFILL_MARKER

_LOGGER = logging.getLogger(__name__)


class ForecastEvidence:
    """Best-effort local journal, independent of all equipment decisions."""

    def __init__(self, clock: Callable[[], float] | None = None) -> None:
        self.clock = clock
        self.state: dict[str, Any] | None = None
        self.dirty = False
        self.startup_unresolved = False
        self._resolved = False
        self.lock = asyncio.Lock()

    async def record(
        self, db: Any, source: str | None, now: float, zone: dt.tzinfo,
        report: Mapping[str, Any] | None = None, observations: learning.History | None = None,
        *, expected_binding: tuple[str | None, int] | None = None,
        establish_training: bool = False, probe: str | None = None,
    ) -> bool:
        load = getattr(db, "async_get_model_state", None)
        persist = getattr(db, "async_set_model_state", None)
        if not callable(load) or not callable(persist):
            return False
        begun = time.monotonic()

        def current() -> float:
            # Include lock/IO waiting time; the production clock also rejects
            # a delayed caller-supplied sample timestamp or a clock advance.
            return max(now + time.monotonic() - begun, self.clock() if self.clock else now)

        async with self.lock:
            try:
                if self.state is None:
                    self.state = evidence.restore(await load(evidence.KEY))
                # No selected route during startup is not evidence that the
                # persisted route was replaced. Do not publish, score, or
                # mutate persisted evidence until a definite route resolves.
                if not self._resolved and source is None and self.state["source"] is not None:
                    self.startup_unresolved = True
                    return False
                if not self.state.get("training_source"):
                    owner = await load(OWNER_KEY)
                    owned_probe = owner.get("probe") if isinstance(owner, dict) else None
                    if not owned_probe:
                        marker = await load(BACKFILL_MARKER)
                        if isinstance(marker, dict):
                            bound = marker.get("binding")
                            entity = (bound.get("entity") if isinstance(bound, dict) else
                                      marker.get("entity") if marker.get("completed") else None)
                            if isinstance(entity, str) and entity:
                                owned_probe = evidence.probe_id(entity)
                    if isinstance(owned_probe, str) and len(owned_probe) == 64:
                        self.state = {**self.state, "training_source": owned_probe}
                        self.dirty = True
                old = self.state
                # The caller captured the learning source/epoch before awaiting
                # history. An intervening observation must win under this lock;
                # a queued obsolete report cannot roll the source back to A.
                if expected_binding is not None and (expected_binding != (old["source"], old["generation"])
                        or expected_binding[0] != source):
                    return False
                self.state = evidence.expire_drafts(old, current())
                if source is not None:
                    # Even an identical selected route cannot prove continuity
                    # if the configured training probe has changed since boot.
                    known = old.get("training_source")
                    if (not self._resolved and source == old["source"]
                            and known is not None and (probe or source) != known):
                        self.state = evidence.observe(self.state, None, now)
                    self._resolved = True
                    self.startup_unresolved = False
                self.state = (evidence.observe(self.state, source, now, establish_training=establish_training, probe=probe) if report is None or observations is None
                              else evidence.update(self.state, now=now, zone=zone, source=source,
                                                   report=report, observations=observations, probe=probe))
                # New forecasts are first written as drafts, so a failed or
                # cancelled write cannot masquerade as pre-day durable proof.
                days = {row["day"] for row in old["rows"]}
                self.state = {**self.state, "rows": [
                    {**row, "status": "draft"} if row["day"] not in days and row["status"] == "pending" else row
                    for row in self.state["rows"]]}
                self.state = evidence.expire_drafts(self.state, current())
                self.dirty |= self.state != old
                drafts = any(row["status"] == "draft" for row in self.state["rows"])
                if self.dirty or drafts:
                    self.dirty = True
                    await persist(evidence.KEY, self.state)
                    if drafts:
                        # Only a successful first commit observed before the
                        # forecast horizon allows promotion. A restart may
                        # retry a persisted draft before its start, not after.
                        self.state = evidence.confirm_drafts(self.state, current())
                        self.dirty = True
                        await persist(evidence.KEY, self.state)
                    self.dirty = False
                return True
            except (DatabaseClosed, OSError, sqlite3.Error, ValueError, TypeError, KeyError) as err:
                _LOGGER.debug("Prospective DHW evidence not retained: %s", type(err).__name__)
                return False

    def summary(self) -> dict[str, Any]:
        return {} if self.state is None or self.dirty or self.startup_unresolved else evidence.summarize(self.state)
