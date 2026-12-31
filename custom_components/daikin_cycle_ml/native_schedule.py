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
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import Event, HomeAssistant, State, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .engine import dhw_boost, dhw_move
from .engine.control_budget import ACCOUNT_KEEP
from .engine.dhw_comfort import hygiene_clear
from .engine.dhw_schedule import WEEKDAYS, civil_stamp
from .native_decisions import finite
from .native_journal import Journal, digest, encode
from .native_liveness import current, is_current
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
RECHECK_S = 3600          # a moved run is judged once more in the last hour before it starts
REFUSED_S = 3600          # Daikin did not take a change: leave it alone for an hour
SLOW_RETRY_S = 1800       # after ten tries Daikin is down: do not use up the daily calls
# Fetch, move, fetch, and the same for the way back, with two spare fetches.
ROUND_TRIP = 8
WAY_BACK = 5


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
    proof: str = ""          # exactly what Daikin showed then
    proof_edits: int = 0     # local edit generation when Daikin confirmed the bytes
    edits: int = 0           # schedule writes through Home Assistant, by DCM or anyone else
    edited: float = 0
    claimed: float = 0       # the last fetch: a move may follow it, so its calls are taken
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


def _account(hass: HomeAssistant, target: str) -> str:
    row = er.async_get(hass).async_get(target)
    return (row.config_entry_id or "") if row else ""


def _spent(hass: HomeAssistant, account: str) -> list[float]:
    """When DCM used a call of this account. Daikin counts per account, not per tank."""
    calls: list[float] = hass.data.setdefault(KEY + "_calls", {}).setdefault(account, [])
    calls[:] = calls[-50:]
    return calls


def left(hass: HomeAssistant, target: str, now: float) -> int | None:
    """The calls Daikin still allows today, minus those made since that was reported. None: not known."""
    account = _account(hass, target)
    rows = [row.entity_id for row in er.async_entries_for_config_entry(er.async_get(hass), account)
            if row.domain == "sensor" and row.platform == ONECTA and row.translation_key == "ratelimitremainingday"
            and not row.disabled_by] if account else []
    if len(rows) != 1:
        return None
    try:
        state, _ = current(hass, rows[0], now)
        value = int(float(state.state))
    except (ValueError, OverflowError):
        return None
    return max(0, value - sum(1 for at in _spent(hass, account) if at > state.last_reported.timestamp()))


def _mark(hass: HomeAssistant, target: str, schedules: Any) -> str:
    return digest(encode([target, _account(hass, target), schedules]))


def _watch(hass: HomeAssistant) -> None:
    """A schedule written through Home Assistant shows at once, also when Daikin never takes it."""
    if KEY + "_watch" in hass.data:
        return

    @callback
    def written(event: Event) -> None:
        if event.data.get("domain") != ONECTA or event.data.get("service") != "set_schedule_data":
            return
        named = (event.data.get("service_data") or {}).get("entity_id")
        targets = [named] if isinstance(named, str) else named
        for target, cloud in hass.data.get(KEY, {}).items():
            if not targets or target in targets:
                cloud.edits, cloud.edited = cloud.edits + 1, time.time()
        for target in targets or ():
            _spent(hass, _account(hass, target)).append(time.time())

    hass.data[KEY + "_watch"] = hass.bus.async_listen(EVENT_CALL_SERVICE, written)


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
        return bool(state and state.state not in ("unknown", "unavailable")
                    and not any(state.attributes.get(k) for k in ("retained", "assumed_state", "restored"))
                    and not state.context.user_id and not state.context.parent_id
                    and is_current(hass, state, now))

    require(live(hass.states.get(target)), "target_offline")
    require(live(hass.states.get(select)), "untrusted_feedback")
    found = dhw_move.entity_schedules(cloud.tank.schedule_raw)
    require(found and found[0] == target and found[1], "schedule_unavailable")
    assert found
    same = _same(hass, target, cloud)
    require(not cloud.sent or (cloud.proven > cloud.sent and same), "waiting_readback")
    # Someone changed the moved schedule, or DCM restarted. Ask Daikin before judging that.
    require(not cloud.held or same, "cloud_check")
    require(cloud.held or now >= cloud.refused, "readback_timeout")
    return (found[1],), now


def _same(hass: HomeAssistant, target: str, cloud: Cloud) -> bool:
    """Is the schedule at hand the very one Daikin showed? A time stamp alone proves nothing."""
    found = dhw_move.entity_schedules(cloud.tank.schedule_raw)
    return bool(cloud.proof and cloud.proof_edits == cloud.edits and found and found[0] == target
                and cloud.proof == _mark(hass, target, found[1]))


def proven(hass: HomeAssistant, target: str, now: float) -> bool:
    cloud = _cloud(hass, target)
    return 0 <= now - cloud.proven <= PROVEN_S and _same(hass, target, cloud)


def reserve(hass: HomeAssistant, target: str, now: float) -> int:
    """How many Onecta calls DCM may spend.

    A move is only allowed when the whole way back also fits, next to what Onecta needs
    itself and what other tanks of this account still have to put back. Not known is no.
    Putting the schedule back comes first: it may use every call that is left."""
    cloud, free = _cloud(hass, target), left(hass, target, now)
    if cloud.held:
        return 100 if free is None else min(100, free)
    if free is None:
        return 0
    account = _account(hass, target)
    owed = sum(WAY_BACK if row.held or row.sent or now - row.edited < PROVEN_S
               else ROUND_TRIP if now - row.claimed < PROVEN_S + 30 else 0
               for other, row in hass.data[KEY].items() if other != target and _account(hass, other) == account)
    # The common check asks for the two writes. Hold back the fetches here.
    return max(0, min(100, free - ACCOUNT_KEEP - owed - (ROUND_TRIP - 2)))


def hygiene(hass: HomeAssistant, target: str, coordinator: Any, now: float) -> bool:
    """A moved reheat stays away from the disinfection. The user's own schedule may always come back."""
    if _cloud(hass, target).held:
        return True
    from .dhw_target import hygiene_schedule  # noqa: PLC0415
    schedule = hygiene_schedule(hass, coordinator, now)
    water = (getattr(coordinator, "dhw_usage", None) or {}).get("comfort_plan") or {}
    ends = [now]
    for plan in ((schedule.get("move_plan") or {}).get("boost"), (water.get("learned_window") or {}).get("later_block")):
        ends += [float(plan[key]) for key in ("start_ts", "reheat_ts") if key in plan] if plan else []
    return hygiene_clear(schedule, min(ends), max(ends) + 3600, dt_util.get_default_time_zone())


def refusal(hass: HomeAssistant, target: str, coordinator: Any, move: dict[str, Any], now: float) -> str:
    """Why this move must not start. Both blocks count to their real end, not for one hour."""
    result = dhw_move.decide(now=now, **move)
    if result["want"] != "move":
        return ""
    if left(hass, target, now) is None:
        return "quota_unknown"
    if reserve(hass, target, now) < 2:
        return "write_reserve"
    plan = result["move"]
    from .dhw_target import hygiene_schedule  # noqa: PLC0415
    clear = hygiene_clear(hygiene_schedule(hass, coordinator, now), min(plan["start_ts"], plan["reheat_ts"]), plan["until_ts"],
                          dt_util.get_default_time_zone())
    return "" if clear else "disinfection_unverified"


def _moved(state: dict[str, Any]) -> tuple[float, float] | None:
    """The run DCM moved and that is confirmed: (its start now, its usual time)."""
    if not state or state["pending"] or state["returning"] or not state["count"]:
        return None
    zone = dt_util.get_default_time_zone()
    day = dt_util.start_of_local_day(dt_util.as_local(dt_util.utc_from_timestamp(state["until"])))
    step = state["changes"][0]
    found = dhw_move.shift(step["before"], step["after"], WEEKDAYS[day.weekday()])
    start, usual = (civil_stamp(day.timestamp(), s, zone) for s in (found[1], found[0])) if found else (None, None)
    return (start, usual) if start is not None and usual is not None else None


def regret(coordinator: Any, now: float) -> bool:
    """Shortly before a moved run: the sun or price it was moved for is gone and the usual time can still be kept (#1865)."""
    moved = getattr(getattr(coordinator, "dhw_tank", None), "moved", None)
    plan = getattr(coordinator, "dhw_schedule", None) or {}
    water = (getattr(coordinator, "dhw_usage", None) or {}).get("comfort_plan") or {}
    stamp: Any = plan.get("ts")
    sample: Any = water.get("tank_sample_ts")
    return bool(moved and (plan.get("move_plan") or {}).get("stay") is False and finite(stamp, sample)
                and 0 <= now - stamp <= RECHECK_S / 2 and 0 <= now - sample <= PROVEN_S
                and dhw_boost.MOVE_LEAD_S < min(moved) - now <= RECHECK_S and water.get("status") == "enough")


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


def _due(cloud: Cloud, answered: bool, now: float, free: int | None, spend: int) -> bool:
    if now < cloud.next_try:
        return False
    if (not cloud.held and spend < 2) or (free is not None and free < (1 if cloud.sent else 2)):
        return False        # no calls for a new move, or none left today for the way back
    if cloud.sent:
        return now - cloud.sent >= SETTLE_S
    return (cloud.wanted or answered) and now - cloud.proven > PROVEN_S / 2


async def prepare(runtime: Any) -> None:
    """Runs before the scan reads its routes. Fetches the schedule only when a change needs it."""
    from .native_fleet import PREFIX

    hass, now = runtime.hass, time.time()
    coordinator = runtime.tracker.coordinator
    try:
        state = await hass.async_add_executor_job(_journal, runtime.journal, PREFIX + HOT)
    except (Blocked, sqlite3.Error, OSError, ValueError, KeyError, TypeError, IndexError):
        return      # the scan itself reports a damaged journal
    _remind(runtime, state, now)        # also when Onecta, or the tank, is gone
    tank = getattr(coordinator, "dhw_tank", None)
    found = dhw_move.entity_schedules(getattr(tank, "schedule_raw", None))
    if tank is None or not found:
        return
    if state and state["changes"][0]["entity"] != found[0]:
        state = {}      # moved on another tank: it says nothing about this one
    cloud = hass.data.setdefault(KEY, {}).setdefault(found[0], Cloud(tank))
    cloud.tank = tank
    _watch(hass)
    sent = float(state["sent"]) if state.get("pending") and state["phase"] != "recovery" else 0
    if cloud.sent and not cloud.back and not state:
        cloud.refused = now + REFUSED_S         # the move was dropped: Daikin still had the old schedule
    cloud.back = int(state.get("pending", 0)) < 0
    if sent != cloud.sent:
        cloud.sent, cloud.tries, cloud.next_try = sent, 0, 0
    cloud.held = bool(state)
    tank.moved = _moved(state)
    if _due(cloud, HOT in runtime.live.answers, now, left(hass, found[0], now), reserve(hass, found[0], now)):
        await _fetch(hass, cloud, found[0])


async def _fetch(hass: HomeAssistant, cloud: Cloud, target: str) -> None:
    from .dhw_usage import DB_ERRORS

    row = er.async_get(hass).async_get(target)
    button = _button(hass, row) if row else ""
    cloud.tries += 1
    edits, cloud.claimed = cloud.edits, time.time()
    try:
        require(button, "schedule_unconfirmed")
        _spent(hass, _account(hass, target)).append(time.time())
        async with asyncio.timeout(20):
            await hass.services.async_call("button", "press", {"entity_id": button}, blocking=True)
        await cloud.tank.async_judge_schedule()
        found = dhw_move.entity_schedules(cloud.tank.schedule_raw)
        require(found and found[0] == target, "schedule_unavailable")
        assert found
        # Written in between: this may be what someone wants, not what Daikin has.
        require(cloud.edits == edits, "schedule_changed")
    except (Blocked, HomeAssistantError, TimeoutError, *DB_ERRORS) as error:
        _LOGGER.debug("Onecta schedule not fetched (%s)", type(error).__name__)
    else:
        cloud.proven, cloud.wanted, cloud.proof = time.time(), False, _mark(hass, target, found[1])
        cloud.proof_edits = edits
    # Each attempt is a call of the daily limit, so wait a little longer every time.
    cloud.next_try = time.time() + (RETRY_S * cloud.tries if cloud.tries <= 10 else SLOW_RETRY_S)


def after(runtime: Any, outcome: str) -> None:
    """The function wants to change the schedule but its last fetch is too old."""
    tank = getattr(runtime.tracker.coordinator, "dhw_tank", None)
    for target, cloud in runtime.hass.data.get(KEY, {}).items():
        if cloud.tank is not tank:
            continue
        if outcome == "cloud_check":
            if not cloud.wanted:
                cloud.wanted, cloud.tries = True, 0
            now = time.time()
            # Scan again at once only when that scan really fetches it.
            runtime.dirty = runtime.dirty or _due(cloud, False, now, left(runtime.hass, target, now),
                                                  reserve(runtime.hass, target, now))
        elif outcome not in ("waiting_readback", "cycle_changed", "installation_changed"):
            cloud.wanted = False


def _remind(runtime: Any, state: dict[str, Any], now: float) -> None:
    """The moved schedule repeats every week, so the user must know when it could not be put back."""
    note = f"dcm_native_{runtime.entry.entry_id}_schedule_moved"
    warned: set[str] = runtime.hass.data.setdefault(KEY + "_warned", set())
    late = bool(state) and 0 < float(state["until"]) + OVERDUE_S < now
    if late and note not in warned:
        persistent_notification.async_create(
            runtime.hass, "DCM moved a hot-water time in your Onecta schedule and could not put your own time back "
            "yet. It keeps trying. Check the hot-water schedule in the Onecta app.",
            title="Daikin Cycle ML · Smart hot water", notification_id=note)
        warned.add(note)
    elif note in warned and not late:
        persistent_notification.async_dismiss(runtime.hass, note)
        warned.discard(note)
