"""#1957: the tank target follows the learned advice, one temperature per hot-water run.

Off until the user turns it on. DCM sets the temperature of the next run in the hour before it starts, at most
once per run, through the same control and with the same confirmation as a change from the Planner. A run without
a learned temperature gets the temperature that the tank had when the user turned this on. With Solar boost on
Automatic, solar power to spare heats a run further, up to what the heat pump reaches by itself. Another temperature,
set by the user, ends all this. DCM then keeps that one: when the unit goes back to its own curve, DCM sets it again.
"""
from __future__ import annotations

import asyncio
import logging
import math
import time
from collections.abc import Mapping, Sequence
from datetime import timedelta
from typing import Any

import voluptuous as vol

from homeassistant.auth.permissions.const import POLICY_CONTROL
from homeassistant.components.websocket_api.connection import ActiveConnection
from homeassistant.components.websocket_api.decorators import async_response, websocket_command
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import Context, Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from .const import ATTR_BUH_STEP1, DOMAIN
from .dhw_best_inputs import spare_kwh
from . import dhw_follow_override as override
from . import native_tank_curve
from .native_liveness import current
from .native_provider import Blocked
from .dhw_target import hygiene_schedule
from .dhw_target_set import NEAR_K, _number, _sources, _trusted, _value
from .engine import dhw_comfort as comfort
from .engine import dhw_fixed
from .engine.dhw_advice import MIN_TANK_C, kwh_per_k
from .engine.dhw_learned import PROFILES, SAVER_MAX_C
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
RETURN_RETRY_S = 600.0
RETURN_TRIES = 2
START_C = {"saver": 47.0, "optimal": 50.0, "plenty": 55.0}      # #2043: while a day has no learned temperature
DAY_S = 86400.0


def _day(ts: float) -> str:
    return dt_util.as_local(dt_util.utc_from_timestamp(ts)).date().isoformat()


class Follow:
    """The switch, what was learned per day and the last temperature DCM asked for. One per DhwUsage."""

    def __init__(self, usage: Any) -> None:
        self.usage = usage
        self.state: dict[str, Any] = {}
        self.days: dict[str, tuple[float, list[dict[str, Any]]]] = {}    # local day -> (learned at, its runs)
        self.unlearned: list[float] = []        # runs without a learned temperature: the setting of the user stays
        self._odd_since: float | None = None
        self._tried = 0.0
        self._override_status: str | None = None
        self._resumed = False
        self._own_contexts: list[str] = []
        self._external = False
        self._acquiring: dict[str, Any] | None = None
        self._stop_external: Any = None
        self._state_lock = asyncio.Lock()
        self._state_uncertain = False

    @property
    def profile(self) -> str | None:
        """#2043: what the user chose under Automatic. None: never chosen, so the own setting stays while DCM learns."""
        chosen = self.state.get("profile")
        return chosen if self.state.get("on") is True and chosen in PROFILES else None

    async def choose_profile(self, chosen: str) -> bool:
        """A run that DCM already prepared gets its temperature again, unless a temporary hold is active."""
        # A new user choice invalidates pending heat authority even if a
        # subsequent choice changes back before the old command is sent.
        return await self._save(expect={"on": True}, profile=chosen, profile_epoch=Context().id, run=None)

    @staticmethod
    def _profile_authority(record: Mapping[str, Any]) -> dict[str, Any]:
        return {key: record.get(key) for key in ("profile", "profile_epoch")}

    def _profile_current(self, record: Mapping[str, Any]) -> bool:
        return self._profile_authority(record) == self._profile_authority(self.state)

    def _start_c(self, found: Mapping[str, Any], base: float) -> float:
        """For a run without a learned temperature. Never above what the heat pump was seen to reach by itself."""
        if self.profile is None:
            return self._goal(found, None, base)
        return self._goal(found, min(START_C[self.profile], math.floor(self._top(base))), base)

    def _top(self, base: float) -> float:
        """#2042: above the own setting only as far as the heat pump was proven to reach by itself."""
        proven = _number((getattr(self.usage.coordinator, "dhw_usage", None) or {}).get("hp_max_proven_tank_c"))
        return max(base, math.floor(proven or 0.0))

    async def async_load(self) -> None:
        async with self._state_lock:
            await self._reload_state()
        self._watch_external()

    async def _reload_state(self) -> None:
        saved = await self.usage.coordinator.db.async_get_model_state(KEY)
        self.state = dict(saved) if isinstance(saved, dict) else {}
        lease, pending = self.state.get("override"), self.state.get("pending")
        if ((lease is not None and not override.valid_lease(lease)) or
                (pending is not None and not isinstance(pending, dict)) or
                (isinstance(pending, dict) and pending.get("original") is not None
                 and not override.valid_original(pending["original"]))):
            self.state.update(on=False, mine=None, override=None, pending=None, attribution_route=None)
            self._override_status = "uncertain"
        elif not override.valid_original(self.state.get("attribution_route")):
            self.state.pop("attribution_route", None)
        self._resumed = bool(self.state.get("override") or self.state.get("pending"))
        self._state_uncertain = False


    def _watch_external(self) -> None:
        if self._stop_external is not None:
            return

        @callback
        def event(evt: Event[Any]) -> None:
            original = ((self.state.get("override") or {}).get("original") or (self.state.get("pending") or {}).get("original")
                        or self._acquiring or self.state.get("attribution_route"))
            if not original or evt.context.id in self._own_contexts:
                return
            data = evt.data
            if (data.get("domain"), data.get("service")) not in (("number", "set_value"), ("button", "press")):
                return
            service_data = data.get("service_data") or {}
            entities = service_data.get("entity_id", [])
            entities = [entities] if isinstance(entities, str) else entities
            if not isinstance(entities, (list, tuple)):
                return
            registry = er.async_get(self.usage.hass)
            row = registry.async_get(original["entity"])
            restore = registry.async_get_entity_id("button", row.platform, row.unique_id + "_restore") if row else None
            devices = service_data.get("device_id", [])
            devices = [devices] if isinstance(devices, str) else devices
            if (original["entity"] in entities or restore is not None and restore in entities
                    or row is not None and isinstance(devices, (list, tuple)) and row.device_id in devices):
                self._external = True

        self._stop_external = self.usage.hass.bus.async_listen(EVENT_CALL_SERVICE, event)

    def close(self) -> None:
        if self._stop_external is not None:
            self._stop_external()
            self._stop_external = None

    async def _yield_external(self, now: float) -> None:
        self._override_status = None
        found = self.usage.target()
        competing = bool(found and override.other_owner(self.usage, found, now))
        await self._save(on=self.state.get("on") is True and competing, mine=None,
                         ended=None if competing else "changed", pending=None, override=None, cancelled=False,
                         attribution_route=None,
                         log=self._log(now, None), **self._policy(now, "confounded", self.state.get("override")))

        self._external = False

    def _policy(self, now: float, outcome: str, lease: dict[str, Any] | None = None) -> dict[str, Any]:
        """Only new, directly witnessed control outcomes can qualify a future policy."""
        run = (lease or {}).get("run")
        day, today = _day(run if run is not None else now), _day(now)
        cutoff = _day(now - 60 * DAY_S)
        days = {key: value for key, value in (self.state.get("policy_outcomes") or {}).items() if key >= cutoff}
        if outcome == "confounded":
            days[day] = days[today] = outcome
        elif outcome == "clean" and day == today and days.get(day) != "confounded":
            days[day] = outcome
        marks = [m for m in self.state.get("policy_marks") or [] if m.get("at", 0) >= now - 60 * DAY_S]
        row = {"at": now, "run": run, "outcome": outcome, "heat_start": (lease or {}).get("heat_start")}
        if not marks or any(marks[-1].get(key) != row[key] for key in ("run", "outcome", "heat_start")):
            marks.append(row)
        return {"policy_outcomes": days, "policy_marks": marks[-256:]}

    async def _confound(self, now: float, lease: dict[str, Any] | None = None) -> None:
        update = self._policy(now, "confounded", lease)
        if (update["policy_outcomes"] != (self.state.get("policy_outcomes") or {})
                or update["policy_marks"] != (self.state.get("policy_marks") or [])):
            await self._save(**update)

    def policy_outcomes(self, reheats: Sequence[Mapping[str, Any]] | None = None) -> dict[str, str]:
        days = self.state.get("policy_outcomes") or {}
        marks = self.state.get("policy_marks") or []
        if not isinstance(days, dict) or not isinstance(marks, list):
            return {}
        witnessed = {_day(m["run"]) for m in marks if isinstance(m, dict) and m.get("outcome") == "clean"
                     and all(type(m.get(key)) in (int, float) and math.isfinite(m[key]) and m[key] > 0
                             for key in ("run", "at", "heat_start"))
                     and m["at"] >= m["heat_start"]}
        outcomes = {day: outcome for day, outcome in days.items()
                    if isinstance(day, str) and (outcome == "confounded" or outcome == "clean" and day in witnessed)}
        if reheats is None:
            return outcomes
        # A receipt for one run cannot certify a whole day that contains another
        # unattributed run. Treat cross-midnight activity as ambiguous on both days.
        seen: set[str] = set()
        ambiguous: set[str] = set()
        for row in self.label_reheats(reheats):
            first, last = _day(row["first_ts"]), _day(row["last_ts"])
            if first != last:
                ambiguous.update(day for day in outcomes if first <= day <= last)
            elif row["control_outcome"] == "confirmed_automatic":
                seen.add(first)
            else:
                ambiguous.add(first)
        return {day: ("unattributed" if outcome == "clean" and (day not in seen or day in ambiguous) else outcome)
                for day, outcome in outcomes.items()}

    def label_reheats(self, rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        """A physical heating segment is never automatic control proof by itself."""
        marks = self.state.get("policy_marks") or []
        out = []
        for row in rows:
            start, end = row["first_ts"], row["last_ts"]
            matches = [m for m in marks if isinstance(m, dict) and m.get("outcome") in ("clean", "confounded")
                       and type(m.get("at")) in (float, int) and (
                       (type(m.get("heat_start")) in (float, int) and m["heat_start"] <= end and m["at"] >= start)
                       or start <= m["at"] <= end)]
            outcome = ("manual_or_unowned" if any(m["outcome"] == "confounded" for m in matches) else
                       "confirmed_automatic" if len(matches) == 1 and not row.get("auxiliary")
                       and matches[0].get("heat_start") is not None
                       and start <= matches[0]["heat_start"] <= end else "unattributed")
            out.append({**row, "control_outcome": outcome})
        return out

    async def _persist_state(self, changes: dict[str, Any]) -> None:
        candidate = {**self.state, **changes}
        # A failed/cancelled SQLite await may already have committed: no
        # subsequent equipment decision uses in-memory ownership until reloaded.
        self._state_uncertain = True
        await self.usage.coordinator.db.async_set_model_state(KEY, candidate)
        self.state = candidate
        self._state_uncertain = False

    async def _save(self, *, expect: Mapping[str, Any] | None = None, **changes: Any) -> bool:
        """Persist a state change; stale ownership must never survive a handoff."""
        async with self._state_lock:
            if self._state_uncertain:
                await self._reload_state()
            if expect is not None and any(self.state.get(key) != value for key, value in expect.items()):
                return False
            await self._persist_state(changes)
            return True

    async def _save_pending(self, expected: dict[str, Any], value: dict[str, Any] | None,
                            **changes: Any) -> bool:
        """A user handoff between a command and its receipt must win durably."""
        return await self._save(expect={"pending": expected}, pending=value, **changes)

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
            by_day.setdefault(_day(row["reheat_ts"]), []).append(
                {"ts": row["reheat_ts"], "c": row.get("best_c") if row.get("short") else row["target_c"], **({"short": True} if row.get("short") else {})})
        self.days.update({day: (now, rows) for day, rows in by_day.items() if all(r["c"] is not None for r in rows)})
        self.unlearned = [r["ts"] for day, rows in by_day.items() if day not in self.days for r in rows if r["c"] is None]
        self.days = {day: kept for day, kept in self.days.items() if 0 <= now - kept[0] <= KEEP_S and day >= _day(now)}

    def runs(self) -> list[dict[str, Any]]:
        return sorted(({**row, "c": self._c(row)} for _, rows in self.days.values() for row in rows), key=lambda row: row["ts"])

    def _c(self, row: Mapping[str, Any]) -> float:
        """A run that needs more than one tank holds is never cooler than the setting of the user."""
        base = _number(self.state.get("base")) if self.state.get("on") is True else None
        if base is None:
            return float(row["c"])
        c = min(row["c"], self._top(base))
        if self.profile == "saver":
            return float(min(SAVER_MAX_C, c))
        return float(max(c, base) if row.get("short") else c)

    def _next(self, now: float) -> tuple[float, float | None] | None:
        """The next run in the schedule and its learned temperature."""
        plan = (getattr(self.usage.coordinator, "dhw_usage", None) or {}).get("comfort_plan") or {}
        start = _number((plan.get("scheduled_reheat") or {}).get("start_ts"))
        if start is None or start <= now:
            return None
        learned_at, rows = self.days.get(_day(start), (0.0, []))
        if learned_at > now:
            return start, None
        found = [row for row in rows if row["ts"] == start] or (rows if len(rows) == 1 else [])
        return start, self._c(found[0]) if found else None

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
        reach, litres = _number(usage.get("hp_max_proven_tank_c")), _number(usage.get("litres"))
        # Tank follow authorizes its learned target, not extra solar heating.
        if self._solar_authority() != "ready" or reach is None or not litres:
            return goal
        extra = spare_kwh(coordinator, now, start, start + SUN_S) * SUN_COP / kwh_per_k(litres)
        low, step = found["min"], found["step"]
        top = min(found["max"], reach + probe_k, goal + extra)
        return float(max(goal, low + math.floor(round((top - low) / step, 6)) * step))

    def _automatic_target_allowed(self, found: Mapping[str, Any], goal: float, now: float, *, solar: bool) -> bool:
        """A new automatic target needs current limits; a manual return is separate."""
        if self.blocked(found) is not None or not override.allowed(dict(found), goal):
            return False
        if solar:
            reach = _number((self.usage.coordinator.dhw_usage or {}).get("hp_max_proven_tank_c"))
            if self._solar_authority() != "ready" or reach is None or goal > reach + self._probe_k(now):
                return False
        elif goal > self._top(self.state["base"]):
            return False
        if found["route"] == "espaltherma":
            try:
                state, _ = current(self.usage.hass, found["entity"], now)
                ceiling = native_tank_curve.ceiling_c(state)
            except Blocked:
                return False
            if not 0 < ceiling <= 90 or goal > ceiling:
                return False
        return True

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
                               "ended": self.state.get("ended"), "runs": self.runs(), "next": None,
                               "profile": self.profile,
                               "temporary": self._override_status or (self.state.get("override") or {}).get("phase")}
        sun = [r["sun_kwh"] for r in self.state.get("log") or () if now - 30 * 86400 < r["ts"] <= now and r["sun_kwh"] > 0]
        out["sun"] = {"runs": len(sun), "solar_kwh": round(sum(sun), 1)}
        out["solar_status"] = ("manual" if not out["on"] else "blocked" if out["blocked"] is not None
                               else "waiting" if out["temporary"] in ("waiting", "uncertain", "reverted") else self._solar_authority())
        base = None if not found or out["blocked"] is not None else self.state["base"] if out["on"] else found["target_c"]
        if found and base is not None:
            if out["runs"]:     # #2039: the week also shows the runs that keep the setting of the user
                own = [{"ts": ts, "c": self._start_c(found, base), "own": True} for ts in self.unlearned if ts > now]
                out["runs"] = sorted([*out["runs"], *own], key=lambda row: row["ts"])
            if after:
                due = self._hygiene(now, after[0]) == "due"
                learned = None if due else after[1]
                goal = self._start_c(found, base) if learned is None and not due else self._goal(found, learned, base)
                best = self._sun(found, goal, after[0], now, self._probe_k(now)) if out["on"] else goal
                short = learned is not None and any(r["ts"] == after[0] and r.get("short") for r in out["runs"])
                out["next"] = {"ts": after[0], "c": best, "learned": learned is not None, "sun_k": round(best - goal, 1),
                               **({"short": True} if short else {})}
        return out

    async def choose(self, mine: float | None) -> None:
        """The user decides: this temperature, or None for the unit's own curve."""
        self._odd_since, self._tried = None, time.time()
        if self.state.get("on") is True:
            await self._save(log=self._log(self._tried, None))
        self._override_status = None
        await self._save(on=False, ended=None, mine=mine, pending=None, override=None, cancelled=False,
                         attribution_route=None,
                         **self._policy(self._tried, "confounded", self.state.get("override")))

        self._external = False

    async def turn(self, on: bool, found: Mapping[str, Any] | None) -> bool:
        held = self._held(found) if found and self.blocked(found) is None else None
        self._watch_external()
        if not on:
            if self.state.get("override") or (self.state.get("pending") or {}).get("original"):
                # Disabling Automatic releases only our temporary ownership, not a new manual target.
                await self._save(on=False, mine=None, ended=None, cancelled=True,
                                 **self._policy(time.time(), "confounded", self.state.get("override")))
            else:
                await self.choose(held if found and found["by"] == "set" else None)
            return True
        if found is None or held is None:
            return False
        self._odd_since = None
        if self.state.get("on") is True:
            return True
        base = found["target_c"] or held
        if self.state.get("override") or self.state.get("pending"):
            return False
        await self._save(on=True, ended=None, mine=None, base=base, last=held, asked=None, run=None, pending=None, cancelled=False,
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

    async def _send(self, found: Mapping[str, Any], goal: float, *, run: float, now: float, manual: bool = False,
                    expected: dict[str, Any] | None = None, recovery: bool = False, fallback: dict[str, Any] | None = None,
                    heats: bool = False) -> bool:
        usage, change = self.usage, self.usage.target_change
        async with change.lock:
            if (self._external or self._state_uncertain or (manual and self.state.get("mine") != goal)
                    or (not manual and self.state.get("on") is not True)):
                return False
            if fallback is not None:
                now = time.time()
                latest = usage.target()
                check = override.snapshot(usage, found["entity"], now)
                if (self.state.get("override") != fallback or latest is None or check is None
                        or latest.get("entity") != found["entity"] or latest.get("route") != found["route"]
                        or not override.same_hold(fallback["original"], check, fallback["goal"])
                        or not override.allowed(latest, goal) or override.other_owner(usage, latest, now) or override.activity(usage, now) is not True):
                    return False
            if expected is not None:
                if self.state.get("on") is not True or self.state.get("cancelled"):
                    return False
                actual_now = time.time()
                if not 0 <= actual_now - now <= comfort.FRESH_S:
                    return False
                now = actual_now
                pending = self.state.get("pending") or {}
                active = override.plan(usage, pending.get("run", run), now, dt_util.get_default_time_zone())
                if not active or active != pending.get("plan") or pending.get("goal") != goal:
                    return False
                if recovery:
                    lease = self.state.get("override") or {}
                    schedule_current = getattr(usage, "schedule_current", None)
                    if (not callable(schedule_current) or not schedule_current() or lease.get("end") is None
                            or not lease["run"] - LEAD_S <= now < lease["end"]
                            or active != lease.get("plan")
                            or not override.safe_idle(usage, now)):
                        return False
                else:
                    upcoming = self._next(now)
                    if upcoming is None or upcoming[0] != run or not LATEST_S <= run - now <= LEAD_S:
                        return False
                observed = override.snapshot(usage, found["entity"], now)
                target = usage.target()
                if (observed is None or observed != expected or target is None or target.get("route") != found.get("route") or target.get("entity") != found["entity"]
                        or not override.allowed(target, goal) or override.other_owner(usage, target, now)):
                    return False
                if not manual and not override.safe_idle(usage, now):
                    return False
            gate = self._hygiene(now, run)
            base = _number(self.state.get("base"))
            if gate == "wait" or (gate == "due" and not manual
                                  and (base is None or goal != self._goal(found, None, base))):
                return False
            if heats:
                now = time.time()
                latest = usage.target()
                pending = self.state.get("pending") or {}
                solar = (_number(pending.get("sun_k")) or 0.0) > 0
                if (not self._profile_current(pending) or latest is None
                        or latest.get("route") != found.get("route") or latest.get("entity") != found["entity"]
                        or not self._automatic_target_allowed(latest, goal, now, solar=solar)):
                    self._override_status = "waiting"
                    return False
                if usage.water_off(now):
                    return False        # #2032: switched off while the command was being prepared and saved
            change.begin(found, goal, usage.tank_entity(), time.time())
            try:
                domain = found["entity"].split(".")[0]
                service, data = ("set_value", {"value": goal}) if domain == "number" else ("set_temperature", {"temperature": goal})
                context = Context()
                self._own_contexts = [*self._own_contexts[-7:], context.id]
                await usage.hass.services.async_call(domain, service, {**data, "entity_id": found["entity"]}, blocking=True, context=context)
            except (HomeAssistantError, ValueError, OSError) as err:
                _LOGGER.warning("Tank target: the control reported an error (%s)", type(err).__name__)
                return False
        return True

    async def async_tick(self, now: float) -> None:
        """Every minute, after the tank sample."""
        if self._state_uncertain:
            await self.async_load()
        await self._close_days(now)
        if self._external:
            await self._yield_external(now)
            return
        on, mine = self.state.get("on") is True, self.state.get("mine")
        if (not on and mine is None and not self.state.get("override") and not self.state.get("pending")) or self.usage.target_change.lock.locked():
            return
        found = self.usage.target()
        held = self._held(found) if found and self.blocked(found) is None else None
        known = [self.state.get("asked"), self.state.get("last")] if on else [mine]
        if found is None or held is None:
            if self.state.get("override"):
                self._override_status = "waiting"
                await self._confound(now, self.state.get("override"))
            return
        if override.other_owner(self.usage, found, now):
            if self.state.get("override"):
                self._override_status = "waiting"
                await self._confound(now, self.state.get("override"))
            return
        await self._confirm_pending(found, held, now)
        lease = self.state.get("override")
        if lease and await self._return_or_recover(found, now, lease):
            return
        # Observing the start may have durably advanced the same hold.
        lease = self.state.get("override")
        if await self._set_elsewhere(found, held, known, now):
            return
        if on:
            safe = self.state.get("safe")
            if safe is not None and self.usage.cache and self.usage.cache[-1][2] & HEATER:
                hygiene = self._hygiene(now, now)
                base = _number(self.state.get("base"))
                if hygiene == "wait" or (hygiene == "due" and (base is None or safe != self._goal(found, None, base))):
                    return
                if found["route"] == "espaltherma" and not lease:
                    return
                guard = {"override": lease, "on": True, "safe": safe}
                if not await self._save(expect=guard, safe=None, heater=now, asked=safe, pending=None):
                    return
                if lease:
                    state = self.usage.hass.states.get(found["entity"])
                    pending = {"run": lease["run"], "goal": safe, "base": self.state["base"], "sun_k": 0.0,
                               "route": found["route"], "entity": found["entity"], "at": now,
                               "before": state.last_reported.timestamp() if state else 0.0,
                               "sent": False, "original": lease["original"], "end": lease.get("end"), "plan": lease["plan"]}
                    if not await self._save(expect={"override": lease, "on": True, "pending": None}, pending=pending):
                        return
                    sent = await self._send(found, safe, run=now, now=now, fallback=lease)
                    receipt = self.usage.target_change.request
                    await self._save_pending(pending, {**pending, "sent": True, "receipt": dict(receipt)} if sent and receipt else (pending if pending.get("original") else None))
                else:
                    await self._send(found, safe, run=now, now=now)
                return
            if not self.state.get("override") and not self.state.get("pending"):
                await self._next_run(found, held, now)
        elif mine is not None and found["by"] == "curve" and now - self._tried >= CHANGED_S:
            plan = (getattr(self.usage.coordinator, "dhw_usage", None) or {}).get("comfort_plan") or {}
            if plan.get("heating") is not False or self._hygiene(now, now) == "wait":
                return
            self._tried = now
            await self._send(found, float(mine), run=now, now=now, manual=True)

    async def _clear_override(self, now: float, *, completed: bool = False,
                              expect: Mapping[str, Any] | None = None) -> None:
        lease = self.state.get("override") or {}
        outcome = "clean" if completed and lease.get("seen_heat") and not self.state.get("cancelled") and not lease.get("cancelled") else "confounded"
        if await self._save(expect=expect, override=None, cancelled=False, pending=None, safe=None, log=self._log(now, None),
                            **self._policy(now, outcome, lease)):
            self._override_status = None

    async def _return_or_recover(self, found: dict[str, Any], now: float, lease: dict[str, Any]) -> bool:
        """Handle only our confirmed temporary ESP hold, before any new scheduled write.

        True consumes this tick. A still-owned active hold permits the existing
        heater safety fallback, but never a second scheduled override.
        """
        usage = self.usage
        original = lease["original"]
        self._override_status = "waiting"
        if found.get("route") != "espaltherma" or found.get("entity") != original["entity"]:
            # A different selected source is not authority over the old device.
            await self._confound(now, lease)
            return True
        if override.other_owner(usage, found, now):
            await self._confound(now, lease)
            return True
        observed = override.snapshot(usage, found["entity"], now)
        if observed is None:
            await self._confound(now, lease)
            return True
        if not override.same_installation(original, observed):
            await self._clear_override(now, expect={"override": lease})
            return True
        run = lease["run"]
        end = lease["end"]
        activity = override.activity(usage, now)
        if activity is None:
            await self._confound(now, lease)
            return True
        current = override.plan(usage, run, now, dt_util.get_default_time_zone())
        trusted_schedule = bool(current and current == lease.get("plan"))
        if activity is True and (not trusted_schedule or not run <= now < end):
            await self._confound(now, lease)
            return True
        if activity is True and not lease["seen_heat"]:
            updated = {**lease, "seen_heat": True, "heat_start": now}
            if not await self._save(expect={"override": lease}, override=updated):
                return True
            lease = updated
        idle = activity is False
        next_run = self._next(now)
        cancelled = (self.state.get("cancelled") is True or lease.get("cancelled") is True
                     or current is not None and not trusted_schedule
                     or trusted_schedule and now < run and next_run is not None and next_run[0] != run)
        if cancelled and not lease.get("cancelled"):
            updated = {**lease, "cancelled": True}
            if not await self._save(expect={"override": lease}, override=updated, **self._policy(now, "confounded", updated)):
                return True
            lease = updated
        done = cancelled or (now >= run and lease["seen_heat"] and idle) or (
            end is not None and now >= end)
        original_here = override.same_hold(original, observed, original["held"])
        own_here = override.same_hold(original, observed, lease["goal"])
        if lease["phase"] == "uncertain":
            if original_here or not own_here:
                await self._clear_override(now, expect={"override": lease})
            else:
                self._override_status = "uncertain"
            return True
        if original_here:
            self._override_status = "reverted"
            if done or lease["phase"] == "returning":
                if lease["phase"] == "returning" and not override.reported_after(usage.hass, observed, lease["at"]):
                    return True
                await self._clear_override(now, completed=done or lease["phase"] == "returning", expect={"override": lease})
                return True
            await self._confound(now, lease)
            # A curve reversion does not create an override when the plan has
            # not been independently authorized or when another owner took over.
            receipt = found.get("request") or {}
            valid = (trusted_schedule and end is not None and now < end and run - LEAD_S <= now
                     and receipt.get("state") == "released" and receipt.get("value") == lease["goal"])
            if (self.state.get("on") is True and self._profile_current(lease)
                    and not self._resumed and original["held"] is None and valid and idle
                    and self._hygiene(now, max(now, run)) == "clear" and lease["recoveries"] < RETURN_TRIES
                    and now - lease["at"] >= RETURN_RETRY_S):
                updated = {**lease, "recoveries": lease["recoveries"] + 1, "at": now}
                if not await self._save(expect={"override": lease, "on": True}, override=updated):
                    return True
                lease = updated
                pending = {"run": run, "goal": lease["goal"], "base": self.state["base"], "sun_k": 0.0,
                           **self._profile_authority(lease), "route": found["route"], "entity": found["entity"], "at": now,
                           "before": usage.hass.states.get(found["entity"]).last_reported.timestamp(),
                           "sent": False, "original": original, "end": end, "plan": lease["plan"]}
                if not await self._save(expect={"override": lease, "on": True, "pending": None}, pending=pending):
                    return True
                sent = await self._send(found, lease["goal"], run=max(now, run), now=now, expected=observed, recovery=True, heats=True)
                receipt = usage.target_change.request
                await self._save_pending(pending, {**pending, "sent": True, "receipt": dict(receipt)} if sent and receipt else (pending if pending.get("original") else None))
            return True
        if not own_here:
            pending = self.state.get("pending") or {}
            if pending.get("original") == original and pending.get("sent") and override.same_hold(original, observed, pending.get("goal")):
                return True  # wait for the fresh independent confirmation of our latest command
            # A manual/external target wins even if Automatic is still selected.
            await self._clear_override(now, expect={"override": lease})
            return True
        if not done:
            self._override_status = "held"
            self._resumed = False
            return False
        if (not idle or self._hygiene(now, now) != "clear" or lease["tries"] >= RETURN_TRIES
                or (lease["phase"] == "returning" and now - lease["at"] < RETURN_RETRY_S)):
            return True
        change = usage.target_change
        async with change.lock:
            observed = override.snapshot(usage, found["entity"], now)
            if (observed is None or not override.same_hold(original, observed, lease["goal"])
                    or not override.safe_idle(usage, now) or self._hygiene(now, now) != "clear"
                    or (target := usage.target()) is None or target.get("route") != found.get("route") or target.get("entity") != found["entity"]
                    or override.other_owner(usage, target, now)):
                return True
            if original["held"] is None:
                try:
                    data = native_tank_curve.restore_call(usage.hass, found["entity"])
                except Blocked:
                    return True
                domain, service = "button", "press"
            else:
                domain, service = "number", "set_value"
                data = {"entity_id": found["entity"], "value": original["held"]}
            # Durable intent precedes the call; loss after dispatch cannot
            # immediately cause a duplicate return on restart.
            updated = {**lease, "tries": lease["tries"] + 1, "at": now, "phase": "returning"}
            if not await self._save(expect={"override": lease}, override=updated):
                return True
            lease = updated
            self._override_status = "returning"
            actual_now = time.time()
            if not 0 <= actual_now - now <= comfort.FRESH_S:
                return True
            now = actual_now
            # The storage await can race a user action, source change or new hygiene evidence.
            observed = override.snapshot(usage, found["entity"], now)
            if (self._external or self._state_uncertain or self.state.get("override") != lease or observed is None or
                    not override.same_hold(original, observed, lease["goal"]) or
                    not override.safe_idle(usage, now) or self._hygiene(now, now) != "clear" or
                    (target := usage.target()) is None or target.get("route") != found.get("route") or target.get("entity") != found["entity"] or
                    override.other_owner(usage, target, now)):
                return True
            if original["held"] is None:
                try:
                    if native_tank_curve.restore_call(usage.hass, found["entity"]) != data:
                        return True
                except Blocked:
                    return True
            elif not override.allowed(target, original["held"]):
                return True
            change.begin(found, original["held"], usage.tank_entity(), time.time())
            try:
                context = Context()
                self._own_contexts = [*self._own_contexts[-7:], context.id]
                await usage.hass.services.async_call(domain, service, data, blocking=True, context=context)
            except (HomeAssistantError, ValueError, OSError) as err:
                _LOGGER.warning("Tank target: the return reported an error (%s)", type(err).__name__)
        return True

    async def _unconfirmed(self, found: Mapping[str, Any], pending: dict[str, Any], now: float) -> None:
        """A missing receipt cannot be turned into permission to restore or retake."""
        original = pending.get("original")
        lease = self.state.get("override")
        if original is not None:
            observed = override.snapshot(self.usage, found["entity"], now)
            if (observed is not None and override.same_hold(original, observed, original["held"])):
                await self._clear_override(now, expect={"pending": pending})
                return
            if (lease is not None and observed is not None and
                    override.same_hold(original, observed, lease["goal"])):
                await self._save(expect={"pending": pending}, pending=None)
                return
            self._override_status = "uncertain"
            await self._confound(now, lease)
            lease = {"original": original, "run": pending["run"], "goal": pending["goal"],
                     "end": pending.get("end"), "plan": pending.get("plan"), "seen_heat": False, "tries": 0, "at": now,
                     "recoveries": 0, "phase": "uncertain"}
        await self._save(expect={"pending": pending}, pending=None, override=lease)

    async def _confirm_pending(self, found: Mapping[str, Any], held: float, now: float) -> None:
        """A command receipt is not a measured gain. Only a fresh held target can establish its estimate."""
        pending = self.state.get("pending")
        if not pending:
            return
        start = pending["run"]
        original = pending.get("original")
        late = now > start + SUN_S or _day(now) > _day(start)
        changed = (found["route"], found["entity"]) != (pending["route"], pending["entity"])
        if (not pending["sent"] or now < pending["at"] or changed
                or (late and (original is None or now - pending["at"] > DAY_S))):
            await self._unconfirmed(found, pending, now)
            return
        state = self.usage.hass.states.get(found["entity"])
        if state is not None and state.last_reported.timestamp() > now:
            await self._unconfirmed(found, pending, now)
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
            await self._unconfirmed(found, pending, now)
            return
        if not self.usage.target_change._confirmed(receipt, dict(found), tank):
            return
        # Never backdate a late observation or rewrite a finalized day.
        ts = max(start, now)
        lease = self.state.get("override")
        if original is not None:
            observed = override.snapshot(self.usage, found["entity"], now)
            if observed is None or not override.same_hold(original, observed, pending["goal"]):
                return
            lease = {"original": original, "run": start, "goal": pending["goal"], "end": pending.get("end"), "plan": pending.get("plan"),
                         **self._profile_authority(pending), "seen_heat": bool((lease or {}).get("seen_heat")), "heat_start": (lease or {}).get("heat_start"),
                         "tries": 0, "at": now,
                         "recoveries": int((lease or {}).get("recoveries", 0)), "phase": "held"}
        if await self._save_pending(pending, None, override=lease,
                                    attribution_route=original or self.state.get("attribution_route"),
                                    log=self.state.get("log") or [] if late else
                                    self._log(ts, pending["goal"], pending["base"], pending["sun_k"])):
            if original is not None:
                self._override_status = "held"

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
        if self.state.get("on") is not True:
            return
        asked = self.state.get("asked")
        if asked is not None and abs(held - asked) <= NEAR_K and self.state.get("last") != asked:
            await self._save(last=asked)
        after = self._next(now)
        if after is None or not LATEST_S <= after[0] - now <= LEAD_S or self.state.get("run") == after[0]:
            return
        hygiene = self._hygiene(now, after[0])
        if hygiene == "wait" or self.usage.coordinator.dhw_usage["comfort_plan"].get("heating") is not False:
            return                      # a run or a disinfection first
        if self.usage.water_off(now):
            return                      # #2030: no run comes, so there is nothing to set a temperature for
        base = self.state["base"]
        authority = self._profile_authority(self.state)
        need = (self._goal(found, None, base) if hygiene == "due" else
                self._start_c(found, base) if after[1] is None else self._goal(found, after[1], base))
        safe = need if hygiene == "due" else self._sun(found, need, after[0], now, 0.0)
        goal = need if hygiene == "due" else self._sun(found, need, after[0], now, self._probe_k(now))
        state = self.usage.hass.states.get(found["entity"])
        original = override.snapshot(self.usage, found["entity"], now) if found["route"] == "espaltherma" else None
        # No new temporary ESP hold if its exact original state cannot be returned.
        if found["route"] == "espaltherma" and original is None:
            self._override_status = "uncertain"
            return
        if original is not None and not override.safe_idle(self.usage, now):
            self._override_status = "waiting"
            return
        self._override_status = None
        # An independently matched existing manual hold needs no new equipment command.
        # Otherwise do not journal a target that cannot pass the current bounds.
        if (not (found["by"] == "set" and abs(held - goal) <= NEAR_K)
                and not self._automatic_target_allowed(found, goal, now, solar=goal > need)):
            self._override_status = "waiting"
            return
        plan = override.plan(self.usage, after[0], now, dt_util.get_default_time_zone()) if original else None
        if original is not None and not plan:
            self._override_status = "waiting"
            return
        end = plan["end"] if plan else None
        self._acquiring = original
        try:
            await self._acquire(found, now, held, after, safe, goal, need, state, original, plan, end, authority)
        finally:
            self._acquiring = None

    async def _acquire(self, found: Mapping[str, Any], now: float, held: float, after: tuple[float, float | None],
                       safe: float, goal: float, need: float, state: Any, original: dict[str, Any] | None,
                       plan: dict[str, Any] | None, end: float | None, authority: dict[str, Any]) -> None:
        if not await self._save(expect={"on": True, "override": None, "pending": None, **authority},
                                run=after[0], safe=safe if goal > safe else None, pending=None):
            return
        if found["by"] == "set" and abs(held - goal) <= NEAR_K:
            if self._equal_observed(found, goal, now):
                await self._save(log=self._log(after[0], goal, self.state["base"], goal - need))
            return
        pending = {"run": after[0], "goal": goal, "base": self.state["base"], "sun_k": goal - need,
                   **authority, "route": found["route"], "entity": found["entity"], "at": now,
                   "before": state.last_reported.timestamp() if state else 0.0, "sent": False, "original": original, "end": end, "plan": plan}
        if not await self._save(expect={"on": True, "override": None, "pending": None, "run": after[0], **authority},
                                asked=goal, pending=pending):
            return
        sent = await self._send(found, goal, run=after[0], now=now, expected=original, heats=True)
        if self.state.get("pending") == pending:
            receipt = self.usage.target_change.request
            await self._save_pending(pending, {**pending, "sent": True, "receipt": dict(receipt)} if sent and receipt else (pending if pending.get("original") else None))


@websocket_command({
    vol.Required("type"): COMMAND,
    vol.Required("entry_id"): vol.All(str, vol.Length(min=1, max=128)),
    vol.Required("on"): bool,
    vol.Optional("profile"): vol.In(PROFILES),
})
@async_response
async def tank_follow(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Turn following on or off, or choose its profile. Turning it off leaves the temperature as it is."""
    entry = hass.config_entries.async_get_entry(msg["entry_id"])
    usage = getattr(getattr(entry, "runtime_data", None), "dhw_tank", None) if entry and entry.domain == DOMAIN else None
    found = usage.target() if usage else None
    if usage is None or found is None:
        connection.send_error(msg["id"], "changed", "Look again first")
        return
    if not connection.user.permissions.check_entity(found["entity"] or "", POLICY_CONTROL):
        connection.send_error(msg["id"], "unauthorized", "Not allowed")
        return
    chosen = msg.get("profile")
    if not (await usage.follow.turn(msg["on"], found) if chosen is None else msg["on"] and await usage.follow.choose_profile(chosen)):
        connection.send_error(msg["id"], "changed", "Look again first")
        return
    if usage.follow.state.get("profile"):
        usage.relearn()
    usage.publish_target()
    connection.send_result(msg["id"], {"on": msg["on"]})
