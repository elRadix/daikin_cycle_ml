"""One extra hot-water run, asked for in the Planner (#1903).

Daikin has no "run once": its schedule repeats every week. DCM adds the run to today, and puts the
day back when the run is over. What must be put back is stored before anything is sent, so a restart
does not leave the extra run in the schedule.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime
from typing import TYPE_CHECKING, Any

import voluptuous as vol

from homeassistant.auth.permissions.const import POLICY_CONTROL
from homeassistant.components import persistent_notification
from homeassistant.components.websocket_api.connection import ActiveConnection
from homeassistant.components.websocket_api.decorators import async_response, websocket_command
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from . import native_schedule as cloud_schedule
from .const import DOMAIN
from .engine import dhw_week_edit
from .engine.dhw_schedule import WEEKDAYS, civil_stamp

if TYPE_CHECKING:
    from .dhw_week import HotWaterWeek

_LOGGER = logging.getLogger(__name__)
COMMAND = f"{DOMAIN}/hot_water_once"
KEY = "dhw_week_once_v1"
LEAD_S = 900               # Daikin has to pass the schedule on to the unit first
TRIES = 9                  # ten minutes apart: around midnight the first start that fits is the next day
AFTER_S = 300
RETRY_S = 1800
LATE_S = 7200


class ExtraRun:
    """One per HotWaterWeek."""

    def __init__(self, week: HotWaterWeek) -> None:
        self.week = week
        self.row: dict[str, Any] = {}
        self.next_try = 0.0

    @property
    def _db(self) -> Any:
        return self.week.usage.coordinator.db

    async def async_load(self) -> None:
        self.row = await self._db.async_get_model_state(KEY) or {}

    def public(self) -> dict[str, Any] | None:
        return {k: self.row[k] for k in ("start_ts", "end_ts", "level")} if self.row else None

    async def _save(self, row: dict[str, Any]) -> None:
        await self._db.async_set_model_state(KEY, row)
        self.row = row

    def _plan(self, now: float, level: str | None) -> tuple[dict[str, Any] | None, dict[str, Any], str | None]:
        """The first start that fits: (schedules to send, what to remember, why not)."""
        entity, schedules, mode, sched_id, _ = self.week._place()
        zone = dt_util.get_default_time_zone()
        ready = int(now + LEAD_S)
        local = datetime.fromtimestamp(ready, zone)
        step = dhw_week_edit.STEP_S
        # The device uses civil ten-minute slots, not UTC-aligned ones.
        first = ready + step - (local.hour * 3600 + local.minute * 60 + local.second) % step
        why: str | None = "overlap"
        for start in range(first, first + TRIES * step, step):
            local = datetime.fromtimestamp(start, zone)
            at_s = local.hour * 3600 + local.minute * 60
            if civil_stamp(start, at_s, zone) != start:
                why = "overlap"
                continue  # never guess which instance of a repeated hour the unit uses
            weekday = WEEKDAYS[local.weekday()]
            payload, end, why = dhw_week_edit.once(schedules, mode=str(mode), sched_id=str(sched_id), weekday=weekday,
                                                   at_s=at_s, level=level)
            if payload is not None:
                end_ts = civil_stamp(start, end, zone)
                if end_ts is None or end_ts - start < dhw_week_edit.MIN_S:
                    why = "overlap"
                    continue  # nonexistent/ambiguous stop, or too little real heating time
                before, after = (dhw_week_edit.day_of(body, str(mode), str(sched_id), weekday) for body in (schedules, payload))
                return payload, {"entity": entity, "mode": mode, "sched_id": sched_id, "weekday": weekday, "level": level,
                                 "start_ts": float(start), "end_ts": end_ts, "before": before, "after": after}, None
            if why != "overlap":
                break
        return None, {}, why

    def reserve_ready(self, row: dict[str, Any], now: float) -> bool:
        """For an explicitly reserve-dependent request, recheck after all awaited work."""
        from . import dhw_reserve
        from .dhw_week import CALLS

        usage = self.week.usage
        current = getattr(usage.coordinator, "dhw_usage", None) or {}
        queue = usage.one_off
        left = cloud_schedule.left(usage.hass, row["entity"], now)
        return (left is not None and left >= 2 * CALLS and not current.get("pause_reason") and not usage.water_off(now)
                and queue._loaded and not queue.row and not queue._own_hold()
                and dhw_reserve.cold(current.get("comfort_plan") or {}, now)
                and dhw_reserve.cold(usage._comfort(now, current), now)
                and dhw_reserve.available(usage.hass, usage.coordinator, now, row["end_ts"]))

    async def start(self, week: HotWaterWeek, msg: dict[str, Any], connection: ActiveConnection) -> str | None:
        from .dhw_week import current_request, fresh, send  # pylint: disable=import-outside-toplevel,cyclic-import

        if self.row:
            return "busy"
        if why := await fresh(week, msg):
            return why
        payload, row, why = self._plan(time.time(), msg.get("level"))
        if payload is None:
            return why
        await self._save(row)
        why = current_request(week, msg)
        if why is None and not connection.user.permissions.check_entity(msg["entity"], POLICY_CONTROL):
            why = "unauthorized"
        if why is None and (time.time() + LEAD_S > row["start_ts"] or week.usage.water_off(time.time())):
            why = "changed"  # the durable write can stall until the planned time is too close, or hot water is off (#2032)
        if why is None and msg.get("require_empty"):
            now, hass, entity = time.time(), week.usage.hass, msg["entity"]
            if (not self.reserve_ready(row, now) or not cloud_schedule.proven(hass, entity, now)
                    or cloud_schedule.reserve(hass, entity, now) < 2):
                why = "reserve_unverified"
        if why is not None:
            await self._save({})
            return why
        self.next_try = 0.0
        await send(week, {**msg, "change": "once"}, payload, connection.context(msg))
        return None

    async def async_tick(self, now: float) -> None:
        """Put the day back once the run is over, or when Daikin did not take it."""
        row, week = self.row, self.week
        asked = week.request or {}
        refused = asked.get("change") == "once" and asked.get("state") == "refused"
        if not row or now < self.next_try or week.lock.locked() or asked.get("state") == "wait":
            return
        if now < row["end_ts"] + AFTER_S and not refused:
            return
        async with week.lock:
            self.next_try = now + RETRY_S
            done = await self._put_back(row)
        note = f"dcm_{DOMAIN}_{row['entity']}_extra_run"
        if done:
            await self._save({})
            persistent_notification.async_dismiss(week.usage.hass, note)
            week.usage.refresh(time.time())
        elif now > row["end_ts"] + LATE_S:
            persistent_notification.async_create(
                week.usage.hass, "DCM added one extra hot-water run to your Onecta schedule and could not put your own schedule "
                "back yet. It keeps trying. Check the hot-water schedule in the Onecta app.",
                title="Daikin Cycle ML · Extra hot water", notification_id=note)

    async def _put_back(self, row: dict[str, Any]) -> bool:
        """True when Daikin shows the day as it was. A change is only sent here; the next look confirms it."""
        from .dhw_week import claimed  # pylint: disable=import-outside-toplevel,cyclic-import

        week, hass = self.week, self.week.usage.hass
        entity, _, _, _, why = week._place()
        if entity is None or entity != row["entity"] or why == "smart" or claimed(week, entity) or not await week.check():
            return False
        entity, schedules, _, _, why = week._place()
        if entity is None or entity != row["entity"] or why == "smart" or claimed(week, entity):
            return False
        payload, confirmed = dhw_week_edit.put_back(schedules, **{k: row[k] for k in ("mode", "sched_id", "weekday", "before", "after")})
        if payload is None:
            return confirmed
        try:
            await hass.services.async_call(cloud_schedule.ONECTA, "set_schedule_data", {"entity_id": entity, "schedules": payload},
                                           blocking=True)
        except (HomeAssistantError, ValueError, OSError) as err:
            _LOGGER.warning("Extra hot water: schedule not put back yet (%s)", type(err).__name__)
        self.next_try = time.time() + 2 * cloud_schedule.SETTLE_S
        return False


@websocket_command({
    vol.Required("type"): COMMAND,
    vol.Required("entry_id"): vol.All(str, vol.Length(min=1, max=128)),
    vol.Required("entity"): vol.All(str, vol.Length(min=1, max=255)),
    vol.Required("seen"): vol.All(str, vol.Length(min=1, max=128)),
    vol.Optional("level"): vol.In(("comfort", "eco")),
    vol.Optional("require_empty"): bool,
})
@async_response
async def hot_water_once(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Start one extra run as soon as Daikin can."""
    from .dhw_week import answer  # pylint: disable=import-outside-toplevel,cyclic-import

    await answer(hass, connection, msg, lambda week, asked, conn: week.once.start(week, asked, conn))
