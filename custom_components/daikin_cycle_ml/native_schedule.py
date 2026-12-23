"""Onecta confirms a moved hot-water schedule by itself.

Daikin Onecta has no sensor that shows the schedule. It has a service that reads
it, but that answers from a local copy, and that copy already shows a new schedule
before Daikin has accepted it. Only the "Refresh" button of the Onecta account
fetches the real one: it fails when nothing was fetched. So DCM presses it, reads
the schedule, and only then believes it. This happens just before a change, because
the user may have used the Onecta app, and after one, never in between: Daikin
limits the calls per day.
"""
from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass
from typing import Any

from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .engine import dhw_move
from .engine.control_budget import ACCOUNT_KEEP
from .engine.dhw_comfort import hygiene_clear
from .native_journal import Journal, digest
from .native_liveness import is_current
from .native_profiles import HOT
from .native_provider import Blocked, require

_LOGGER = logging.getLogger(__name__)
KEY = f"{DOMAIN}.onecta_schedule"
ONECTA = "daikin_onecta"
# Onecta itself waits 30 s after a change before it asks Daikin again.
SETTLE_S = 40
RETRY_S = 60
PROVEN_S = 120
OVERDUE_S = 7200
REFUSED_S = 3600          # Daikin did not take a change: leave it alone for an hour


@dataclass
class Cloud:
    """What DCM knows about the schedule of one tank."""
    tank: Any
    proven: float = 0        # the last time it really came from Daikin
    sent: float = 0          # a change that still waits for that proof
    held: bool = False       # DCM moved the schedule and has not put it back yet
    wanted: bool = False
    tries: int = 0
    next_try: float = 0
    quota: str = ""
    warned: bool = False
    refused: float = 0
    back: bool = False       # the change under way gives the schedule back


def _cloud(hass: HomeAssistant, target: str) -> Cloud:
    found = hass.data.get(KEY, {}).get(target)
    require(found, "schedule_unavailable")
    assert isinstance(found, Cloud)
    return found


def _button(hass: HomeAssistant, tank: er.RegistryEntry) -> str:
    """The refresh button of the same Onecta account."""
    rows = [row.entity_id for row in er.async_entries_for_config_entry(er.async_get(hass), tank.config_entry_id or "")
            if row.domain == "button" and row.platform == ONECTA and row.unique_id.endswith("_refresh")
            and not row.disabled_by]
    return rows[0] if len(rows) == 1 else ""


def readback(hass: HomeAssistant, tank: er.RegistryEntry | None) -> list[str]:
    """The schedule choice of this tank, when Onecta can also prove what is in that schedule."""
    if (tank is None or tank.platform != ONECTA or tank.domain != "water_heater" or not _button(hass, tank)
            or not all(hass.services.has_service(ONECTA, name) for name in ("get_schedule_data", "set_schedule_data"))):
        return []
    registry = er.async_get(hass)
    entity = registry.async_get_entity_id("select", ONECTA, tank.unique_id + "_schedule")
    row = registry.async_get(entity) if entity else None
    return [row.entity_id] if (row and not row.disabled_by and row.device_id == tank.device_id
                               and row.config_entry_id == tank.config_entry_id) else []


def observe(hass: HomeAssistant, target: str, select: str, now: float) -> tuple[tuple[Any, ...], float]:
    """The schedule as last read. It holds while Onecta keeps polling and no change waits for proof."""
    cloud = _cloud(hass, target)

    def live(state: State | None) -> bool:
        return bool(state and state.state not in ("unknown", "unavailable") and not state.attributes.get("restored")
                    and is_current(hass, state, now))

    require(live(hass.states.get(target)), "target_offline")
    require(live(hass.states.get(select)), "untrusted_feedback")
    found = dhw_move.entity_schedules(cloud.tank.schedule_raw)
    require(found and found[0] == target and found[1], "schedule_unavailable")
    assert found
    require(not cloud.sent or cloud.proven > cloud.sent, "waiting_readback")
    require(cloud.held or now >= cloud.refused, "readback_timeout")
    return (found[1],), now


def proven(hass: HomeAssistant, target: str, now: float) -> bool:
    return 0 <= now - _cloud(hass, target).proven <= PROVEN_S


def reserve(hass: HomeAssistant, target: str) -> int:
    """How many Onecta calls DCM may still use today. Unknown is not a reason to stop: Onecta guards itself."""
    state = hass.states.get(_cloud(hass, target).quota)
    try:
        return max(0, min(100, int(float(state.state)) - ACCOUNT_KEEP)) if state else 100
    except (ValueError, OverflowError):
        return 100


def hygiene(hass: HomeAssistant, target: str, coordinator: Any, now: float) -> bool:
    """A moved reheat stays away from the disinfection. The user's own schedule may always come back."""
    if _cloud(hass, target).held:
        return True
    schedule = getattr(coordinator, "dhw_schedule", None) or {}
    water = (getattr(coordinator, "dhw_usage", None) or {}).get("comfort_plan") or {}
    ends = [now]
    for plan in ((schedule.get("move_plan") or {}).get("boost"), (water.get("learned_window") or {}).get("later_block")):
        ends += [float(plan[key]) for key in ("start_ts", "reheat_ts") if key in plan] if plan else []
    return hygiene_clear(schedule, min(ends), max(ends) + 3600, dt_util.get_default_time_zone())


def _journal(journal: Journal, key: str) -> dict[str, Any]:
    with closing(sqlite3.connect(journal.path.as_uri() + "?mode=ro", uri=True)) as db:
        row = db.execute("SELECT value_json FROM model_state WHERE key=?", (key,)).fetchone()
    if not row:
        return {}
    checksum, raw = json.loads(row[0])
    require(checksum == digest(raw), "journal_changed")
    state: dict[str, Any] = json.loads(raw)
    moved = state["changes"] and state["changes"][0]["operation"] == f"{ONECTA}.set_schedule_data"
    return state if moved else {}


def _due(cloud: Cloud, answered: bool, now: float) -> bool:
    if now < cloud.next_try:
        return False
    if cloud.sent:
        return now - cloud.sent >= SETTLE_S
    return (cloud.wanted or answered) and now - cloud.proven > PROVEN_S / 2


async def prepare(runtime: Any, quota: str) -> None:
    """Runs before the scan reads its routes. Fetches the schedule only when a change needs it."""
    from .native_fleet import PREFIX

    hass, now = runtime.hass, time.time()
    coordinator = runtime.tracker.coordinator
    tank = getattr(coordinator, "dhw_tank", None)
    found = dhw_move.entity_schedules(getattr(tank, "schedule_raw", None))
    if tank is None or not found:
        return
    cloud = hass.data.setdefault(KEY, {}).setdefault(found[0], Cloud(tank))
    cloud.tank, cloud.quota = tank, quota
    try:
        state = await hass.async_add_executor_job(_journal, runtime.journal, PREFIX + HOT)
    except (Blocked, sqlite3.Error, OSError, ValueError, KeyError, TypeError, IndexError):
        return      # the scan itself reports a damaged journal
    sent = float(state["sent"]) if state.get("pending") and state["phase"] != "recovery" else 0
    if cloud.sent and not cloud.back and not state:
        cloud.refused = now + REFUSED_S         # the move was dropped: Daikin still had the old schedule
    cloud.back = int(state.get("pending", 0)) < 0
    if sent != cloud.sent:
        cloud.sent, cloud.tries, cloud.next_try = sent, 0, 0
    cloud.held = bool(state)
    _remind(runtime, cloud, state, now)
    if _due(cloud, HOT in runtime.live.answers, now):
        await _fetch(hass, cloud, found[0])


async def _fetch(hass: HomeAssistant, cloud: Cloud, target: str) -> None:
    from .dhw_usage import DB_ERRORS

    row = er.async_get(hass).async_get(target)
    button = _button(hass, row) if row else ""
    cloud.tries += 1
    try:
        require(button, "schedule_unconfirmed")
        async with asyncio.timeout(20):
            await hass.services.async_call("button", "press", {"entity_id": button}, blocking=True)
        await cloud.tank.async_judge_schedule()
        found = dhw_move.entity_schedules(cloud.tank.schedule_raw)
        require(found and found[0] == target, "schedule_unavailable")
    except (Blocked, HomeAssistantError, TimeoutError, *DB_ERRORS) as error:
        _LOGGER.debug("Onecta schedule not fetched (%s)", type(error).__name__)
    else:
        cloud.proven, cloud.wanted = time.time(), False
    # Each attempt is a call of the daily limit, so wait a little longer every time.
    cloud.next_try = time.time() + RETRY_S * min(cloud.tries, 10)


def after(runtime: Any, outcome: str) -> None:
    """The function wants to change the schedule but its last fetch is too old."""
    tank = getattr(runtime.tracker.coordinator, "dhw_tank", None)
    for cloud in runtime.hass.data.get(KEY, {}).values():
        if cloud.tank is not tank:
            continue
        if outcome == "cloud_check":
            if not cloud.wanted:
                cloud.wanted, cloud.tries = True, 0
            runtime.dirty = runtime.dirty or time.time() >= cloud.next_try
        elif outcome not in ("waiting_readback", "cycle_changed", "installation_changed"):
            cloud.wanted = False


def _remind(runtime: Any, cloud: Cloud, state: dict[str, Any], now: float) -> None:
    """The moved schedule repeats every week, so the user must know when it could not be put back."""
    note = f"dcm_native_{runtime.entry.entry_id}_schedule_moved"
    late = bool(state) and 0 < float(state["until"]) + OVERDUE_S < now
    if late and not cloud.warned:
        persistent_notification.async_create(
            runtime.hass, "DCM moved a hot-water time in your Onecta schedule and could not put your own time back "
            "yet. It keeps trying. Check the hot-water schedule in the Onecta app.",
            title="Daikin Cycle ML · Smart hot water", notification_id=note)
    elif cloud.warned and not late:
        persistent_notification.async_dismiss(runtime.hass, note)
    cloud.warned = late
