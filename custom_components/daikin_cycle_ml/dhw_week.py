"""The hot-water week: what each weekday needs, and the changes the user asks for.

DCM proposes; only a press in the Planner changes the Onecta schedule. The change is made
on the schedule Daikin has at that moment, and it is done when Daikin shows it, not when
Onecta's local copy does (see ``native_schedule``).
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

import voluptuous as vol

from homeassistant.auth.permissions.const import POLICY_CONTROL
from homeassistant.components.websocket_api.connection import ActiveConnection
from homeassistant.components.websocket_api.decorators import async_response, websocket_command
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from . import native_schedule as cloud_schedule
from .const import DOMAIN
from .dhw_history_prefill import _statistics
from .dhw_once import ExtraRun
from .dhw_probe_display import companion_entity, documented_layout
from .engine import dhw_comfort as comfort
from .engine import dhw_move, dhw_stock, dhw_week, dhw_week_edit
from .engine import dhw_tank as dt_
from .engine.dhw_schedule import WEEKDAYS, time_s
from .native_journal import digest
from .native_provider import Blocked
from .storage import dhw_samples as ds
from .unit_curve import async_field

if TYPE_CHECKING:
    from .dhw_usage import DhwUsage

_LOGGER = logging.getLogger(__name__)
COMMAND = f"{DOMAIN}/hot_water_week"
CALLS = 4                 # look, write, look again, and one spare
CHECKS = 3
KEEP_S = 1800.0
CLAIM_S = 150.0           # Smart hot water just looked at the schedule and may change it now


class HotWaterWeek:
    """One per DhwUsage."""

    def __init__(self, usage: DhwUsage) -> None:
        self.usage = usage
        self.lock = asyncio.Lock()
        self.learned: dict[str, Any] | None = None
        self.request: dict[str, Any] | None = None
        self.eco_c: float | None = None
        self.once = ExtraRun(self)

    async def async_learn(self, samples: Sequence[ds.Sample], draws: Sequence[dict[str, Any]], now: float) -> None:
        """What happened between the runs of the last weeks."""
        from .dhw_usage import known_tank_litres  # pylint: disable=import-outside-toplevel,cyclic-import

        usage = self.usage
        self.eco_c = await async_field(usage.hass, usage.coordinator, "6-0B", (30, 60))    # tank storage, Eco
        if not samples:
            self.learned = None
            return
        runs = await ds.dhw_cycles(usage._conn(), samples[0][0], all_runs=True, until=now)
        litres, loss = known_tank_litres(usage.coordinator), dt_.standing_loss(samples, draws)
        tank = usage.tank_entity()
        top = companion_entity(usage.hass, tank) if tank and documented_layout(usage.hass, tank) else None
        upper = [(row.start + 1800, row.low) for row in await _statistics(usage.hass, top, samples[0][0], now)] if top else []
        self.learned = await usage.hass.async_add_executor_job(
            dhw_week.learn, samples, draws, runs, upper, dhw_stock.of(litres, usage.stock) if litres else None,
            loss["k_per_h"] if loss else None, dt_util.get_default_time_zone())

    def _place(self) -> tuple[str | None, dict[str, Any], str | None, str | None, str | None]:
        """(tank, schedules, mode, schedule, why it cannot be changed here)."""
        usage = self.usage
        plan = getattr(usage.coordinator, "dhw_schedule", None) or {}
        found, now = dhw_move.entity_schedules(usage.schedule_raw), plan.get("current") or {}
        if not found or plan.get("source") != "schedule":
            return None, {}, None, None, "no_schedule"
        cloud = usage.hass.data.get(cloud_schedule.KEY, {}).get(found[0])
        why = ("smart" if usage._original_raw(usage.schedule_raw) is not usage.schedule_raw
               or (cloud is not None and (cloud.held or cloud.sent)) else
               "off" if now.get("enabled") is not True or not usage.schedule_current() else None)
        return found[0], found[1], now.get("mode"), now.get("id"), why

    def public(self) -> dict[str, Any] | None:
        usage = self.usage
        plan = getattr(usage.coordinator, "dhw_schedule", None) or {}
        if usage.hass is None or not plan:
            return None
        entity, schedules, mode, sched_id, why = self._place()
        rows = dhw_week.judge(self.learned, dhw_week_edit.runs(schedules, mode, sched_id), target_c=usage.setpoint()[0],
                              may_drop=(plan.get("legionella") or {}).get("status") == "ok")
        asked = self.request
        if asked and time.time() - asked["at"] > KEEP_S:
            asked = self.request = None
        return {"days": rows, "entity": entity, "reason": why, "target_c": usage.setpoint()[0],
                "eco": dhw_week_edit.has_levels(schedules, mode, sched_id), "eco_c": self.eco_c,
                "seen": _mark(entity, schedules, mode, sched_id) if entity else None,
                "request": {k: asked[k] for k in ("at", "change", "state")} if asked else None,
                "once": self.once.public(), "next_eco": self._next_eco(plan, rows, why)}

    def _next_eco(self, plan: Mapping[str, Any], rows: Sequence[Mapping[str, Any]], why: str | None) -> dict[str, Any] | None:
        """#2039: an Eco run is no full reheat for the advice, but the user must see that it comes."""
        if why in ("no_schedule", "off"):
            return None
        eco = [{"weekday": row["weekday"], "time_s": at} for row in rows for at in row["eco"]]
        start = comfort._schedule(time.time(), dt_util.get_default_time_zone(), {**plan, "reheats": eco})
        return {"start_ts": start, "target_c": self.eco_c, "as_of": plan["ts"]} if start is not None else None

    async def check(self) -> bool:
        """Ask Daikin for the schedule. True when it really came from there."""
        entity = self._place()[0]
        if entity is None:
            return False
        hass = self.usage.hass
        cloud = hass.data.setdefault(cloud_schedule.KEY, {}).setdefault(entity, cloud_schedule.Cloud(self.usage))
        cloud.tank = self.usage
        cloud_schedule._watch(hass)
        before = cloud.proven
        await cloud_schedule._fetch(hass, cloud, entity)
        return bool(cloud.proven > before)

    async def confirm(self, asked: dict[str, Any], wanted: Any, before: Any = None) -> None:
        """Daikin needs a moment. Look again until it shows the change.

        ``before`` is the schedule from before a change that Onecta reported an error on."""
        shown = None
        for _ in range(CHECKS):
            await asyncio.sleep(cloud_schedule.SETTLE_S)
            async with self.lock:
                if self.request is not asked:
                    return
                shown = None                    # what Daikin shows at the last look, not before
                if await self.check():
                    entity, schedules, mode, sched_id, _ = self._place()
                    # Only Daikin's own answer counts; it may still be the one from before the change.
                    shown = _mark(entity, schedules, mode, sched_id)
                    if shown == wanted:
                        asked["state"] = "done"
                        self.usage.refresh(time.time())
                        return
        asked["state"] = "refused" if before is not None and shown == before else "late"
        self.usage.refresh(time.time())


def _mark(entity: str | None, schedules: Mapping[str, Any], mode: str | None, sched_id: str | None) -> str:
    """Which tank, mode and active schedule, and what the schedules of this mode do.

    The same schedules with another one active are not what the user saw: a change would go into the wrong one."""
    body = schedules.get(mode or "") or {}
    days = {sid: {day: dhw_move.signature(body, sid, day) for day in WEEKDAYS} for sid in sorted(map(str, body))}
    return digest(json.dumps([entity, mode, sched_id, days], sort_keys=True))


def claimed(week: HotWaterWeek, entity: str) -> bool:
    """Smart hot water can claim the schedule while an asynchronous read is in flight."""
    cloud = week.usage.hass.data.get(cloud_schedule.KEY, {}).get(entity)
    return bool(cloud is not None and 0 <= time.time() - cloud.claimed < CLAIM_S and cloud.wanted)


def current_request(week: HotWaterWeek, msg: dict[str, Any]) -> str | None:
    """Revalidate the selected tank, schedule and ownership against the user request."""
    entity, schedules, mode, sched_id, why = week._place()
    if entity is None or why or msg["entity"] != entity or _mark(entity, schedules, mode, sched_id) != msg["seen"]:
        return why or "changed"
    return "smart" if claimed(week, entity) else dhw_week_edit.edit_reason(schedules, mode, sched_id)


async def fresh(week: HotWaterWeek, msg: dict[str, Any]) -> str | None:
    """Why the schedule the user saw cannot be changed now; None right after Daikin showed that very one."""
    hass = week.usage.hass
    if why := current_request(week, msg):
        return why
    entity = msg["entity"]
    free = cloud_schedule.left(hass, entity, time.time())
    if free is not None and free < CALLS:
        return "quota"
    if not await week.check():
        return "offline"
    return current_request(week, msg)  # app or Smart may have changed while awaiting Daikin



async def _change(week: HotWaterWeek, msg: dict[str, Any], connection: ActiveConnection) -> str | None:
    """Make the change; the reason when nothing was sent or that is not certain."""
    if why := await fresh(week, msg):
        return why
    _, schedules, mode, sched_id, _ = week._place()
    at, to = time_s(msg["time"]), time_s(msg.get("to"))
    payload, refused = dhw_week_edit.change(schedules, mode=str(mode), sched_id=str(sched_id), kind=msg["change"],
                                            weekdays=msg["weekdays"], at_s=-1 if at is None else at, to_s=to,
                                            level=msg.get("level"))
    if payload is None:
        return refused
    await send(week, msg, payload, connection.context(msg))
    return None


async def send(week: HotWaterWeek, msg: dict[str, Any], payload: dict[str, Any], context: Context) -> None:
    """Send it and look, in the background, whether Daikin took it."""
    usage, hass = week.usage, week.usage.hass
    entity, _, mode, sched_id, _ = week._place()
    asked = {"at": time.time(), "change": msg["change"], "state": "wait"}
    week.request, before = asked, None
    try:
        await hass.services.async_call(cloud_schedule.ONECTA, "set_schedule_data", {"entity_id": entity, "schedules": payload},
                                       blocking=True, context=context)
    except (HomeAssistantError, ValueError, OSError) as err:
        # It can have left before it failed: Daikin's own schedule tells.
        _LOGGER.warning("Hot-water week: Onecta reported an error (%s)", type(err).__name__)
        before = msg["seen"]
    hass.async_create_background_task(week.confirm(asked, _mark(entity, payload, mode, sched_id), before), "daikin_cycle_ml hot-water week")
    usage.refresh(time.time())


async def answer(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any],
                 change: Callable[[HotWaterWeek, dict[str, Any], ActiveConnection], Awaitable[str | None]]) -> None:
    """One change at a time, by someone who may use this tank."""
    from .dhw_usage import DB_ERRORS  # pylint: disable=import-outside-toplevel,cyclic-import

    entry = hass.config_entries.async_get_entry(msg["entry_id"])
    usage = getattr(getattr(entry, "runtime_data", None), "dhw_tank", None) if entry and entry.domain == DOMAIN else None
    week: HotWaterWeek | None = getattr(usage, "week", None)
    if week is None:
        connection.send_error(msg["id"], "changed", "Look again first")
        return
    if not connection.user.permissions.check_entity(msg["entity"], POLICY_CONTROL):
        connection.send_error(msg["id"], "unauthorized", "Not allowed")
        return
    if week.lock.locked() or (week.request or {}).get("state") == "wait":
        connection.send_error(msg["id"], "busy", "A change is under way")
        return
    async with week.lock:
        try:
            why = await change(week, msg, connection)
        except (Blocked, *DB_ERRORS) as err:
            _LOGGER.warning("Hot-water week: not changed (%s)", type(err).__name__)
            why = "offline"
    if why:
        connection.send_error(msg["id"], why, "Nothing was sent")
        return
    assert week.request is not None
    connection.send_result(msg["id"], {"at": week.request["at"]})


@websocket_command({
    vol.Required("type"): COMMAND,
    vol.Required("entry_id"): vol.All(str, vol.Length(min=1, max=128)),
    vol.Required("entity"): vol.All(str, vol.Length(min=1, max=255)),
    vol.Required("seen"): vol.All(str, vol.Length(min=1, max=128)),
    vol.Required("change"): vol.In(("add", "remove", "move")),
    vol.Required("weekdays"): vol.All([vol.In(WEEKDAYS)], vol.Length(min=1, max=7), vol.Unique()),
    vol.Required("time"): vol.All(str, vol.Match(r"^\d{2}:\d{2}$")),
    vol.Optional("level"): vol.In(("comfort", "eco")),
    vol.Optional("to"): vol.All(str, vol.Match(r"^\d{2}:\d{2}$")),
})
@async_response
async def hot_water_week(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Add, remove or move a run on the chosen weekdays, in the schedule the user saw."""
    await answer(hass, connection, msg, _change)
