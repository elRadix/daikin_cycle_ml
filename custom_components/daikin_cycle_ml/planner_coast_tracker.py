"""Automatic local room holdout for independently verified zero water heat."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from . import heat_arrival_tracker as arrival
from .const import CONF_HEATING_SYSTEM, DOMAIN
from .engine import planner_coast_evidence as evidence
from .engine.heat_arrival_evidence import HEAT_MAX_AGE_S

_LOGGER = logging.getLogger(__name__)
STATE_KEY = "planner_coast_evidence_v1"
ISSUE_EVERY_S = 3600
OUTCOME_MAX_AGE_S = 3 * 3600


@dataclass(frozen=True)
class Scope:
    pair: tuple[str, str]
    thermal: str
    emitter: str


@dataclass
class Session:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    pending: tuple[Scope, evidence.Probe] | None = None  # intentionally lost across restart
    last_issue: float | None = None
    rows: list[dict[str, Any]] | None = None


def _scope(hass: HomeAssistant, coord: Any) -> Scope | None:
    pair = arrival.paired_entities(coord)
    entry = getattr(getattr(coord, "entry", None), "entry_id", None)
    emitter = (getattr(coord, "options", None) or {}).get(CONF_HEATING_SYSTEM)
    if ("recorder" not in hass.config.components or pair is None or not entry
            or not isinstance(emitter, str) or emitter not in evidence.EMITTERS):
        return None
    thermal = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{DOMAIN}_{entry}_thermal_power_live")
    if not thermal or thermal in pair:
        return None
    return Scope(pair, thermal, emitter)


async def _settle(hass: HomeAssistant, conn: Any, scope: Scope | None,
                  prior: Scope, probe: evidence.Probe, now: float) -> dict[str, Any]:
    if scope != prior:
        return evidence.withheld(probe, "scope_changed")
    if now - probe.end > OUTCOME_MAX_AGE_S:
        return evidence.withheld(probe, "expired")
    room, _ = prior.pair
    stop = probe.end + HEAT_MAX_AGE_S + 1
    try:
        # Even a clean heating run makes this a different dispatch. Checking
        # through the right-hand sample also prevents crediting resumed heat.
        if await arrival._runs(conn, probe.at, stop):
            return evidence.withheld(probe, "overlapping_run")
        records = await arrival._history(hass, [room, prior.thermal], probe.at - HEAT_MAX_AGE_S, stop)
    except Exception:  # noqa: BLE001 - optional observations cannot block the Planner
        _LOGGER.debug("Coast outcome unavailable", exc_info=True)
        return evidence.withheld(probe, "history_unavailable")
    return evidence.score(probe, arrival._trace(records.get(room, ()), "temperature"),
                          arrival._trace(records.get(prior.thermal, ()), "thermal"))


async def _run(hass: HomeAssistant, coord: Any, conn: Any, tracker: Session, *, now: float,
               forecast_window: Callable[[float, float], float | None], weather: Mapping[str, Any],
               start: arrival.PlanStart | None, basis: Any) -> None:
    scope = _scope(hass, coord)
    if tracker.rows is None:
        tracker.rows = evidence.compact(await coord.db.async_get_model_state(STATE_KEY), now)
        if tracker.rows:
            tracker.last_issue = tracker.rows[-1]["at"]
    before = tracker.rows
    rows = evidence.compact(before, now)
    settled = False
    if tracker.pending is not None:
        prior, probe = tracker.pending
        if scope != prior or now > probe.end + HEAT_MAX_AGE_S:
            result = await _settle(hass, conn, scope, prior, probe, now)
            if _scope(hass, coord) != prior:
                result = evidence.withheld(probe, "scope_changed")
            rows = evidence.compact([*rows, result], now)
            settled = True
    if rows != before:
        await coord.db.async_set_model_state(STATE_KEY, rows)
        tracker.rows = rows
    if settled:
        tracker.pending = None
    if (tracker.pending is not None or scope is None or start is None
            or not isinstance(basis, tuple) or len(basis) != 7
            or scope != Scope(basis[0], basis[1], basis[6])
            or basis is not getattr(coord, "_heat_arrival_basis", None)
            or (tracker.last_issue is not None and now - tracker.last_issue < ISSUE_EVERY_S)):
        return
    fit = getattr(coord, "heat_loss", None) or {}
    cooldown = getattr(coord, "house_cooldown", None) or {}
    issued = evidence.project(now=now, emitter=scope.emitter, room_c=start.room_c,
                             delay_h=start.delay_h, pending_kw=start.pending_kw,
                             outside_c=forecast_window(now, now + evidence.HORIZON_S), weather_at=weather.get("ok_ts"),
                             fit=fit, cooldown=cooldown)
    # Persist only a tombstone. On restart we cannot prove continuity. While
    # running, the anonymous final score replaces this marker by origin time.
    marker = {"at": now, "emitter": scope.emitter,
              "status": "interrupted" if issued is not None else "forecast_unavailable"}
    saved = evidence.compact([*rows, marker], now)
    await coord.db.async_set_model_state(STATE_KEY, saved)
    tracker.rows, tracker.last_issue = saved, now
    if issued is not None:
        tracker.pending = (scope, issued)


async def async_update(hass: HomeAssistant, coord: Any, conn: Any, *, now: float,
                       forecast_window: Callable[[float, float], float | None], weather: Mapping[str, Any],
                       start: arrival.PlanStart | None, basis: Any) -> None:
    """Sidecar only; no prediction, actuator or readiness path reads it."""
    tracker = getattr(coord, "_planner_coast_session", None)
    if not isinstance(tracker, Session):
        tracker = Session()
        coord._planner_coast_session = tracker
    async with tracker.lock:
        try:
            await _run(hass, coord, conn, tracker, now=now, forecast_window=forecast_window, weather=weather, start=start, basis=basis)
        except Exception:  # noqa: BLE001 - keep primary passes good on optional storage errors
            _LOGGER.debug("Coast validation skipped", exc_info=True)


def diagnostics(coord: Any, now: float) -> dict[str, Any] | None:
    tracker = getattr(coord, "_planner_coast_session", None)
    if isinstance(tracker, Session) and tracker.rows:
        rows = evidence.compact(tracker.rows, now)
        if tracker.pending:
            rows = [r for r in rows if r["at"] != tracker.pending[1].at]
        return evidence.summary(rows)
    return None
