"""#1957: the tank target follows the learned advice, one temperature per hot-water run.

Off until the user turns it on. DCM sets the temperature of the next run in the hour before it starts, at most
once per run, through the same control and with the same confirmation as a change from the Planner. A run without
a learned temperature gets the temperature that the tank had when the user turned this on. With Solar boost on
Automatic, solar power to spare heats a run further, up to what the heat pump reaches by itself. Another temperature,
set by the user, ends all this. DCM then keeps that one: when the unit goes back to its own curve, DCM sets it again.
"""
from __future__ import annotations

import logging
import math
import time
from collections.abc import Mapping
from datetime import timedelta
from typing import Any

import voluptuous as vol

from homeassistant.auth.permissions.const import POLICY_CONTROL
from homeassistant.components.websocket_api.connection import ActiveConnection
from homeassistant.components.websocket_api.decorators import async_response, websocket_command
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from .const import ATTR_BUH_STEP1, DOMAIN
from .dhw_best_inputs import spare_kwh
from .dhw_target import hygiene_schedule
from .dhw_target_set import NEAR_K, _number, _sources, _trusted, _value
from .engine import dhw_comfort as comfort
from .engine import dhw_fixed
from .engine.dhw_advice import MIN_TANK_C, kwh_per_k
from .engine.dhw_tank import HEATER

_LOGGER = logging.getLogger(__name__)
COMMAND = f"{DOMAIN}/tank_follow"
KEY = "dhw_follow"
LEAD_S = 3600.0           # not earlier: a higher target can start a run at once
LATEST_S = 60.0           # a run that starts now keeps what it has
LOG_S = 400 * 86400.0     # #1964: as long as the savings look back
KEEP_S = 12 * 3600.0      # a run that moved to the sun keeps the temperature learned for that day
SUN_S = 2 * 3600.0        # the extra heat goes into the tank within about two hours
SUN_COP = 2.0             # on the low side: the last degrees are the least efficient, and the sun has to cover them
PROBE_K = 1.0             # #1959: on spare sun one step above what the heat pump was seen to reach
PROBE_REST_S = 14 * 86400.0      # the electric heater came on: this long no further than that
CHANGED_S = 600.0         # a control that restarts can report another value for a moment


def _day(ts: float) -> str:
    return dt_util.as_local(dt_util.utc_from_timestamp(ts)).date().isoformat()


class Follow:
    """The switch, what was learned per day and the last temperature DCM asked for. One per DhwUsage."""

    def __init__(self, usage: Any) -> None:
        self.usage = usage
        self.state: dict[str, Any] = {}
        self.days: dict[str, tuple[float, list[dict[str, Any]]]] = {}    # local day -> (learned at, its runs)
        self._odd_since: float | None = None
        self._tried = 0.0

    async def async_load(self) -> None:
        saved = await self.usage.coordinator.db.async_get_model_state(KEY)
        self.state = dict(saved) if isinstance(saved, dict) else {}

    async def _save(self, **changes: Any) -> None:
        self.state = {**self.state, **changes}
        await self.usage.coordinator.db.async_set_model_state(KEY, self.state)

    def _log(self, ts: float, c: float | None, base: float | None = None, sun_k: float = 0.0) -> list[dict[str, Any]]:
        """#1964: what DCM chose from this run on, next to the fixed temperature of the user."""
        litres = _number((getattr(self.usage.coordinator, "dhw_usage", None) or {}).get("litres")) or 0.0
        row = {"ts": ts, "c": c, "base": base, "sun_kwh": round(sun_k * kwh_per_k(litres) / SUN_COP, 2)}
        return [r for r in self.state.get("log") or () if ts - LOG_S < r["ts"] < ts] + [row]

    def spans(self, now: float) -> list[tuple[float, float]]:
        return dhw_fixed.spans(self.state.get("log") or [], now)

    async def _close_days(self, now: float) -> None:
        """#1964: once per finished day, the heat that the tank lost less than at the fixed temperature."""
        log, days = self.state.get("log") or [], dict(self.state.get("days") or {})
        if not log:
            return
        usage = self.usage.coordinator.dhw_usage or {}
        litres, loss, tank_c = (_number(usage.get(k)) for k in ("litres", "standing_loss_k_per_h", "standing_loss_tank_c"))
        if not litres or loss is None or tank_c is None:
            return
        day = dt_util.as_local(dt_util.utc_from_timestamp(max(log[0]["ts"], now - LOG_S))).date()
        today = dt_util.as_local(dt_util.utc_from_timestamp(now)).date()
        kept = {d: v for d, v in days.items() if d >= day.isoformat()}
        while day < today:
            after = day + timedelta(days=1)
            if day.isoformat() not in kept:
                kept[day.isoformat()] = dhw_fixed.less_loss_kwh(
                    log, dt_util.start_of_local_day(day).timestamp(), dt_util.start_of_local_day(after).timestamp(),
                    kwh_k=kwh_per_k(litres), loss_kph=loss, tank_c=tank_c)
            day = after
        if kept != days:
            await self._save(days=kept)

    def learn(self, week: list[dict[str, Any]], now: float) -> None:
        """Keep the last known temperatures: a schedule that DCM moved can leave its own day without one."""
        by_day: dict[str, list[dict[str, Any]]] = {}
        for row in week:
            by_day.setdefault(_day(row["reheat_ts"]), []).append({"ts": row["reheat_ts"], "c": row["target_c"]})
        self.days.update({day: (now, rows) for day, rows in by_day.items() if all(r["c"] is not None for r in rows)})
        self.days = {day: kept for day, kept in self.days.items() if now - kept[0] <= KEEP_S and day >= _day(now)}

    def runs(self) -> list[dict[str, Any]]:
        return sorted((row for _, rows in self.days.values() for row in rows), key=lambda row: row["ts"])

    def _next(self, now: float) -> tuple[float, float | None] | None:
        """The next run in the schedule and its learned temperature."""
        plan = (getattr(self.usage.coordinator, "dhw_usage", None) or {}).get("comfort_plan") or {}
        start = _number((plan.get("scheduled_reheat") or {}).get("start_ts"))
        if start is None or start <= now:
            return None
        rows = self.days.get(_day(start), (0.0, []))[1]
        found = [row for row in rows if row["ts"] == start] or (rows if len(rows) == 1 else [])
        return start, found[0]["c"] if found else None

    @staticmethod
    def _goal(found: Mapping[str, Any], learned: float | None, base: float) -> float:
        """On the steps of the control, never below what is learned."""
        low, high, step = found["min"], found["max"], found["step"]
        wanted = base if learned is None else max(MIN_TANK_C, learned)
        return float(min(high, low + math.ceil(round((max(low, wanted) - low) / step, 6)) * step))

    def _probe_k(self, now: float) -> float:
        """#1959: the measured limit only shows what was asked for. Find the real one, where the electric heater can be seen."""
        attrs = getattr(getattr(self.usage.coordinator, "data", None), "attrs", None) or {}
        seen = any(str(attrs.get(key)).strip().lower() in ("on", "off", "1", "0", "true", "false") for key in (ATTR_BUH_STEP1, "BSH"))
        return PROBE_K if seen and now - (self.state.get("heater") or 0.0) >= PROBE_REST_S else 0.0

    def _solar_authority(self) -> str:
        """One resolved gate shared by the action and the card's status."""
        coordinator = self.usage.coordinator
        native = getattr(getattr(coordinator, "control", None), "native", None)
        status = getattr(native, "status", None) or {}
        requested = status.get("requested_modes") or {}
        effective = status.get("function_modes") or {}
        if requested.get("solar_boost") != "act":
            return "not_automatic"
        if ("solar_boost" in (status.get("paused_functions") or {})
                or "solar_boost" in (status.get("stopping_functions") or [])):
            return "paused"
        return "ready" if effective.get("solar_boost") == "act" else "not_automatic"

    def _sun(self, found: Mapping[str, Any], goal: float, start: float, now: float, probe_k: float) -> float:
        """The goal, higher when Solar boost is on Automatic and the sun covers the extra heat."""
        coordinator = self.usage.coordinator
        usage = coordinator.dhw_usage
        reach, litres = _number(usage.get("hp_max_tank_c")), _number(usage.get("litres"))
        # Tank follow authorizes its learned target, not extra solar heating.
        if self._solar_authority() != "ready" or reach is None or not litres:
            return goal
        extra = spare_kwh(coordinator, now, start, start + SUN_S) * SUN_COP / kwh_per_k(litres)
        low, step = found["min"], found["step"]
        top = min(found["max"], reach + probe_k, goal + extra)
        return float(max(goal, low + math.floor(round((top - low) / step, 6)) * step))

    def _hygiene(self, now: float, start: float) -> str:
        """clear; wait: a disinfection is near; due: not hot enough for too long, so DCM may not keep the tank cooler."""
        schedule = hygiene_schedule(self.usage.hass, self.usage.coordinator, now, self.usage.tank_entity())
        if comfort.hygiene_clear(schedule, now, start + 2 * 3600, dt_util.get_default_time_zone()):
            return "clear"
        info = schedule.get("legionella") or {}
        if info.get("status") in ("ok", "unknown"):
            return "wait"
        recurring = info.get("scheduled") or {}
        if recurring.get("enabled") == 1:
            # Assess the timer independently of heat-evidence age. Overdue
            # heat evidence may never clear an overlapping disinfection.
            timer_only = {**schedule, "legionella": {**info, "status": "ok"}}
            if not comfort.hygiene_clear(timer_only, now, start + 2 * 3600, dt_util.get_default_time_zone()):
                return "wait"
        return "due"

    def _held(self, found: Mapping[str, Any]) -> float | None:
        """What the control holds now."""
        state = self.usage.hass.states.get(found["entity"])
        if state is None:
            return None
        return _number(state.state if found["route"] == "espaltherma" else state.attributes.get("temperature"))

    @staticmethod
    def blocked(found: Mapping[str, Any] | None) -> str | None:
        if not found or found["entity"] is None or found["reason"] is not None:
            return (found or {}).get("reason") or "no_control"
        # Without this ESPAltherma writes every change to the unit's permanent memory.
        return "memory" if found["route"] == "espaltherma" and found.get("saved") is not False else None

    def public(self, found: Mapping[str, Any] | None, now: float) -> dict[str, Any]:
        after = self._next(now)
        out: dict[str, Any] = {"on": self.state.get("on") is True, "blocked": self.blocked(found),
                               "ended": self.state.get("ended"), "runs": self.runs(), "next": None}
        sun = [r["sun_kwh"] for r in self.state.get("log") or () if now - 30 * 86400 < r["ts"] <= now and r["sun_kwh"] > 0]
        out["sun"] = {"runs": len(sun), "solar_kwh": round(sum(sun), 1)}
        out["solar_status"] = ("manual" if not out["on"] else "blocked" if out["blocked"] is not None
                               else self._solar_authority())
        if found and out["blocked"] is None and after:
            learned = after[1] if self._hygiene(now, after[0]) != "due" else None
            base = self.state["base"] if out["on"] else found["target_c"]
            if base is not None:
                goal = self._goal(found, learned, base)
                best = self._sun(found, goal, after[0], now, self._probe_k(now)) if out["on"] else goal
                out["next"] = {"ts": after[0], "c": best, "learned": learned is not None, "sun_k": round(best - goal, 1)}
        return out

    async def choose(self, mine: float | None) -> None:
        """The user decides: this temperature, or None for the unit's own curve."""
        self._odd_since, self._tried = None, time.time()
        if self.state.get("on") is True:
            await self._save(log=self._log(self._tried, None))
        await self._save(on=False, ended=None, mine=mine, pending=None)

    async def turn(self, on: bool, found: Mapping[str, Any] | None) -> bool:
        held = self._held(found) if found and self.blocked(found) is None else None
        if not on:
            await self.choose(held if found and found["by"] == "set" else None)
            return True
        if found is None or held is None:
            return False
        self._odd_since = None
        if self.state.get("on") is True:
            return True
        base = found["target_c"] or held
        await self._save(on=True, ended=None, mine=None, base=base, last=held, asked=None, run=None, pending=None,
                         log=self._log(time.time(), base, base))
        return True

    async def _set_elsewhere(self, found: Mapping[str, Any], held: float, known: list[float | None], now: float) -> bool:
        """True while the control holds a temperature that was not asked for here. The newest choice of the user counts."""
        if found["by"] == "curve" or any(value is not None and abs(held - value) <= NEAR_K for value in known):
            self._odd_since = None
            return False
        self._odd_since = self._odd_since or now
        if now - self._odd_since >= CHANGED_S:
            ended = "changed" if self.state.get("on") is True else None
            await self.choose(held)
            await self._save(ended=ended)
        return True

    async def _send(self, found: Mapping[str, Any], goal: float, *, run: float | None = None, now: float | None = None, manual: bool = False) -> bool:
        usage, change = self.usage, self.usage.target_change
        async with change.lock:
            if run is not None and now is not None:
                gate = self._hygiene(now, run)
                base = _number(self.state.get("base"))
                if gate == "wait" or (gate == "due" and not manual
                                      and (base is None or goal != self._goal(found, None, base))):
                    return False
            change.begin(found, goal, usage.tank_entity(), time.time())
            try:
                domain = found["entity"].split(".")[0]
                service, data = ("set_value", {"value": goal}) if domain == "number" else ("set_temperature", {"temperature": goal})
                await usage.hass.services.async_call(domain, service, {**data, "entity_id": found["entity"]}, blocking=True)
            except (HomeAssistantError, ValueError, OSError) as err:
                _LOGGER.warning("Tank target: the control reported an error (%s)", type(err).__name__)
                return False
        return True

    async def async_tick(self, now: float) -> None:
        """Every minute, after the tank sample."""
        await self._close_days(now)
        on, mine = self.state.get("on") is True, self.state.get("mine")
        if not on and mine is None or self.usage.target_change.lock.locked():
            return
        found = self.usage.target()
        held = self._held(found) if found and self.blocked(found) is None else None
        known = [self.state.get("asked"), self.state.get("last")] if on else [mine]
        if found is None or held is None or await self._set_elsewhere(found, held, known, now):
            return
        if on:
            await self._confirm_pending(found, held, now)
            safe = self.state.get("safe")
            if safe is not None and self.usage.cache and self.usage.cache[-1][2] & HEATER:
                hygiene = self._hygiene(now, now)
                base = _number(self.state.get("base"))
                if hygiene == "wait" or (hygiene == "due" and (base is None or safe != self._goal(found, None, base))):
                    return
                await self._save(safe=None, heater=now, asked=safe, pending=None)
                await self._send(found, safe, run=now, now=now)
                return
            await self._next_run(found, held, now)
        elif mine is not None and found["by"] == "curve" and now - self._tried >= CHANGED_S:
            plan = (getattr(self.usage.coordinator, "dhw_usage", None) or {}).get("comfort_plan") or {}
            if plan.get("heating") is not False or self._hygiene(now, now) == "wait":
                return
            self._tried = now
            await self._send(found, float(mine), run=now, now=now, manual=True)

    async def _confirm_pending(self, found: Mapping[str, Any], held: float, now: float) -> None:
        """A command receipt is not a measured gain. Only a fresh held target can establish its estimate."""
        pending = self.state.get("pending")
        if not pending:
            return
        start = pending["run"]
        if (not pending["sent"] or now < pending["at"] or now > start + SUN_S
                or _day(now) > _day(start)
                or (found["route"], found["entity"]) != (pending["route"], pending["entity"])):
            await self._save(pending=None)
            return
        state = self.usage.hass.states.get(found["entity"])
        if state is not None and state.last_reported.timestamp() > now:
            await self._save(pending=None)
            return
        if (found["by"] != "set" or abs(held - pending["goal"]) > NEAR_K
                or not _trusted(state) or state is None
                or state.last_reported.timestamp() <= pending["before"]):
            return
        # Reuse the Planner's independent unit confirmation. A trusted control
        # echo alone does not establish a changed target, especially after restart.
        receipt = pending.get("receipt")
        tank = self.usage.tank_entity()
        if not receipt or not receipt["at"] < state.last_reported.timestamp():
            return
        sources = _sources(self.usage.hass, found["entity"], tank)
        if not sources or sources.keys() != receipt["before"].keys():
            return
        if any((reading := self.usage.hass.states.get(entity)) is not None
               and reading.last_reported.timestamp() > now for entity in sources):
            await self._save(pending=None)
            return
        if not self.usage.target_change._confirmed(receipt, dict(found), tank):
            return
        # Never backdate a late observation or rewrite a finalized day.
        ts = max(start, now)
        await self._save(pending=None, log=self._log(ts, pending["goal"], pending["base"], pending["sun_k"]))

    def _equal_observed(self, found: Mapping[str, Any], goal: float, now: float) -> bool:
        """No write is needed; a configured unit reading must not contradict its held target."""
        hass = self.usage.hass
        control = hass.states.get(found["entity"])
        if not _trusted(control) or control is None or control.last_reported.timestamp() > now:
            return False
        for entity, attribute in _sources(hass, found["entity"], self.usage.tank_entity()).items():
            state, value = hass.states.get(entity), _value(hass, entity, attribute)
            if state is None or state.last_reported.timestamp() > now or value is None or abs(value - goal) > NEAR_K:
                return False
        return True

    async def _next_run(self, found: Mapping[str, Any], held: float, now: float) -> None:
        asked = self.state.get("asked")
        if asked is not None and abs(held - asked) <= NEAR_K and self.state.get("last") != asked:
            await self._save(last=asked)
        after = self._next(now)
        if after is None or not LATEST_S <= after[0] - now <= LEAD_S or self.state.get("run") == after[0]:
            return
        hygiene = self._hygiene(now, after[0])
        if hygiene == "wait" or self.usage.coordinator.dhw_usage["comfort_plan"].get("heating") is not False:
            return                      # a run or a disinfection first
        need = self._goal(found, None if hygiene == "due" else after[1], self.state["base"])
        safe = need if hygiene == "due" else self._sun(found, need, after[0], now, 0.0)
        goal = need if hygiene == "due" else self._sun(found, need, after[0], now, self._probe_k(now))
        state = self.usage.hass.states.get(found["entity"])
        await self._save(run=after[0], safe=safe if goal > safe else None, pending=None)
        if found["by"] == "set" and abs(held - goal) <= NEAR_K:
            if self._equal_observed(found, goal, now):
                await self._save(log=self._log(after[0], goal, self.state["base"], goal - need))
            return
        pending = {"run": after[0], "goal": goal, "base": self.state["base"], "sun_k": goal - need,
                   "route": found["route"], "entity": found["entity"], "at": now,
                   "before": state.last_reported.timestamp() if state else 0.0, "sent": False}
        await self._save(asked=goal, pending=pending)
        sent = await self._send(found, goal, run=after[0], now=now)
        if self.state.get("pending") == pending:
            receipt = self.usage.target_change.request
            await self._save(pending={**pending, "sent": True, "receipt": dict(receipt)} if sent and receipt else None)


@websocket_command({
    vol.Required("type"): COMMAND,
    vol.Required("entry_id"): vol.All(str, vol.Length(min=1, max=128)),
    vol.Required("on"): bool,
})
@async_response
async def tank_follow(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Turn following on or off. Turning it off leaves the temperature as it is."""
    entry = hass.config_entries.async_get_entry(msg["entry_id"])
    usage = getattr(getattr(entry, "runtime_data", None), "dhw_tank", None) if entry and entry.domain == DOMAIN else None
    found = usage.target() if usage else None
    if usage is None or found is None:
        connection.send_error(msg["id"], "changed", "Look again first")
        return
    if not connection.user.permissions.check_entity(found["entity"] or "", POLICY_CONTROL):
        connection.send_error(msg["id"], "unauthorized", "Not allowed")
        return
    if not await usage.follow.turn(msg["on"], found):
        connection.send_error(msg["id"], "changed", "Look again first")
        return
    usage.publish_target()
    connection.send_result(msg["id"], {"on": msg["on"]})
