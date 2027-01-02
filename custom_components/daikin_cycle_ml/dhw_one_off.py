"""One administrator request, one durable claim; the blueprint owns the write.

This state machine never calls an equipment service. The shared DHW dispatcher
must validate and atomically consume its request ID just before a start, and
its existing owner/restore rules remain responsible for the physical target.
"""
from __future__ import annotations

import asyncio
import logging
import sqlite3
from collections.abc import Awaitable, Callable, Mapping
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from homeassistant.core import HomeAssistant
from homeassistant.helpers.script_variables import ScriptVariables
from homeassistant.util import dt as dt_util

from . import native_dhw_queue
from .dhw_target import hygiene_schedule
from .const import (
    ATTR_BUH_STEP1,
    ATTR_BUH_STEP2,
    ATTR_DEFROST_OPERATION,
    DOMAIN,
    MODE_DHW,
    tolerant_on,
)
from .control import discover_instances
from .engine import dhw_comfort as comfort
from .engine import dhw_extra as extra

if TYPE_CHECKING:
    from .dhw_usage import DhwUsage

_LOGGER = logging.getLogger(__name__)
STORE_KEY = "dhw_one_off_v1"
PROTOCOL = 1
CONTROL_SERVICE = "write_dhw_control"
BACKEND_ERRORS = (OSError, ValueError, sqlite3.Error)
PENDING = frozenset({"scheduled", "dispatched", "active", "return_pending", "recovery"})
FINISHED = frozenset({"satisfied", "cancelled", "expired", "unavailable"})
ACK_WAIT_S = 6 * 60  # a sent command is not evidence that the tank is heating
PERMIT_S = 150  # re-check recent tank data and today's plan before a timed blueprint start
SLOT_TOLERANCE_S = 120
WATER_HEAT_MODES = frozenset({MODE_DHW})


def _compiled_inputs(hass: HomeAssistant) -> dict[str, Mapping[str, Any]]:
    """Inspect installed effective variables; the catalog is not proof of an upgrade.

    HA exposes the compiled Blueprint on its AutomationEntity, not in its
    state attributes. If this API changes, queuing fails closed.
    """
    out: dict[str, Mapping[str, Any]] = {}
    for entity in getattr(hass.data.get("automation"), "entities", ()) or ():
        variables = getattr(entity, "_variables", None)
        if isinstance(variables, ScriptVariables):
            out[entity.entity_id] = variables.as_dict()
    return out

def _safe_record(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        return {}
    if (raw.get("state") not in PENDING | FINISHED
            or not all(isinstance(raw.get(k), str) and raw[k] for k in ("request_id", "automation", "entity"))):
        return {}
    numbers = {k: comfort._num(raw.get(k)) for k in ("created_ts", "start_ts", "ready_by_ts", "target_c", "claimed_ts")}
    created, start, deadline, target = (numbers[k] for k in ("created_ts", "start_ts", "ready_by_ts", "target_c"))
    if (created is None or start is None or deadline is None or target is None
            or not 0 < created <= start <= deadline <= created + extra.MAX_WAIT_S
            or not comfort.MIN_USE_C <= target <= 60
            or (raw.get("state") in {"dispatched", "active", "return_pending", "recovery"} and numbers["claimed_ts"] is None)):
        return {}
    if raw.get("source") == "native":
        if (not all(isinstance(raw.get(k), str) and raw[k] for k in ("route_binding", "scope"))
                or raw.get("mode") not in ("ask", "act") or raw.get("method") not in ("target", "switch", "performance")
                or type(raw.get("profile_revision")) is not int):
            return {}
        try:
            native_dhw_queue.request_key(dict(raw))
        except (ValueError, KeyError, TypeError):
            return {}
    return {**raw, **numbers}


class DhwOneOff:
    """A per-entry request stored in that unit's SQLite database."""

    def __init__(self, usage: DhwUsage) -> None:
        self.usage = usage
        self.hass = usage.hass
        self.coordinator = usage.coordinator
        self.row: dict[str, Any] = {}
        self._lock = asyncio.Lock()
        self._loaded = False
        self._checked: float | None = None

    async def async_load(self) -> None:
        try:
            raw = await self.coordinator.db.async_get_model_state(STORE_KEY)
        except BACKEND_ERRORS:
            _LOGGER.warning("Extra hot water request could not be loaded", exc_info=True)
            return
        self.row = _safe_record(raw)
        # Corrupt non-empty state cannot prove that a command was not dispatched.
        self._loaded = not raw or bool(self.row)

    async def _save(self, row: dict[str, Any]) -> bool:
        try:
            await self.coordinator.db.async_set_model_state(STORE_KEY, row)
        except BACKEND_ERRORS:
            self._loaded = False
            self._checked = None
            _LOGGER.warning("Extra hot water request could not be saved", exc_info=True)
            return False
        self.row = row
        return True

    async def native_sweep(self, journal: Any, run: Callable[[], Awaitable[dict[str, str]]]) -> dict[str, str]:
        """The journal claims native requests in its own transaction before dispatch."""
        async with self._lock:
            try:
                return await run()
            finally:
                if self.row.get("source") == "native":
                    try:
                        current = await self.hass.async_add_executor_job(native_dhw_queue.persisted, journal)
                        self.row = _safe_record(current)
                        self._loaded = bool(self.row)
                    except BACKEND_ERRORS:
                        self._loaded = False
                    if not self._loaded:
                        self._checked = None

    def native_signal(self, now: float) -> dict[str, Any] | None:
        """Keep the old writer out. The native adapter rechecks all equipment facts."""
        row = self.row
        if row.get("source") != "native" or row.get("state") not in PENDING:
            return None
        state = row["state"]
        temp = self._tank(now)
        ready = bool(self._loaded and state == "scheduled" and self._checked is not None
                     and 0 <= now-self._checked <= 120 and row["start_ts"] <= now <= row["end_ts"]-60)
        holding = bool(self._loaded and not row.get("native_returned") and not row.get("native_recovery") and state in ("dispatched", "active") and now < row["end_ts"]
                       and temp is not None and temp < row["target_c"])
        return {**row, "want": ready or holding, "tank_c": temp}

    def _candidate(self) -> tuple[dict[str, Any] | None, str]:
        if not self._loaded:
            return None, "storage_unavailable"
        # The existing queue dispatcher belongs to the legacy automation. Never
        # acquire its ownership while native control has a profile in Ask/Act.
        native = getattr(getattr(self.coordinator, "control", None), "native", None)
        status = getattr(native, "status", None) or {}
        if ("smart_hot_water" in getattr(native, "enrolled", ())
                or "smart_hot_water" in (status.get("requested_modes") or {})):
            from .emhass_loop import DHW
            if DHW in (getattr(getattr(native, "entry", None), "options", None) or {}):
                return None, "native_queue_emhass"
            candidate = getattr(native, "native_water_candidate", None)
            if native is not None and isinstance(candidate, dict) and candidate.get("source") == "native" and native.current():
                return dict(candidate), ""
            return None, "native_queue_unavailable"
        if not self.hass.services.has_service(DOMAIN, CONTROL_SERVICE):
            return None, "ownership_unavailable"
        entry = getattr(self.coordinator, "entry", None)
        entry_id = getattr(entry, "entry_id", None)
        sensors = {
            s.entity_id: s for s in self.hass.states.async_all("sensor")
            if "entity_map" in s.attributes and "automation" in s.attributes
        }
        default = next(iter(sensors), "")
        eligible = []
        compiled = _compiled_inputs(self.hass)
        reason = "not_ready"
        for auto, instance in discover_instances(self.hass).items():
            inputs = compiled.get(auto) or {}
            dcm_id = inputs.get("dcm_in")
            if not isinstance(dcm_id, str):
                continue
            dcm = sensors.get(dcm_id or default)
            if (instance.get("blueprint") != "smart_hot_water" or not instance.get("enabled")
                    or inputs.get("strategy") != "extra" or inputs.get("run_mode_in") != "act"
                    or dcm is None or dcm.state in {"unavailable", "unknown"}
                    or not entry_id or dcm.attributes.get("configured_entry_id") != entry_id):
                continue
            if inputs.get("one_off_protocol") != PROTOCOL:
                reason = "blueprint_update"
                continue
            entity = instance.get("target")
            if not isinstance(entity, str) or instance.get("target_unique_entry") != entry_id:
                reason = "unsupported_actuator"
                continue
            controls = dcm.attributes.get("controls") or {}
            bridge, esp = controls.get("p1p2") or {}, controls.get("espaltherma_v2") or {}
            method = inputs.get("method_in")
            if inputs.get("entity_in") and inputs["entity_in"] != entity:
                reason = "unsupported_actuator"
                continue
            if entity.startswith("switch.") and entity == bridge.get("dhw_boost") and method in {"auto", "switch"}:
                kind = "switch"
            elif (entity.startswith("number.") and entity == esp.get("dhw_target")
                  and method in {"auto", "target"} and (method == "target" or not bridge.get("dhw_boost"))):
                kind = "target"
            else:
                reason = "unsupported_actuator"
                continue
            physical = self.hass.states.get(entity)
            if physical is None or physical.state in {"unavailable", "unknown"}:
                reason = "unsupported_actuator"
                continue
            ctrl_id = ((dcm.attributes.get("entity_map") or {}).get("sensor") or {}).get("control")
            ctrl = self.hass.states.get(ctrl_id) if ctrl_id else None
            gates = (ctrl.attributes.get("act_gate") or {}) if ctrl is not None and ctrl.state not in {"unavailable", "unknown"} else {}
            if (gates.get(auto) or {}).get("allowed") is not True:
                reason = "not_ready"
                continue
            eligible.append({"automation": auto, "entity": entity, "method": kind})
        if len(eligible) != 1:
            return None, "ambiguous_actuator" if eligible else reason
        return eligible[0], ""

    def _schedule_preview(self, now: float) -> dict[str, Any] | None:
        """A separate user request in the week editor. Never authorize the queue from it."""
        from .dhw_week import current_request

        usage = getattr(self.coordinator, "dhw_usage", None) or {}
        plan = usage.get("week_plan") or {}
        week = getattr(self.usage, "week", None)
        if (not week or not plan.get("entity") or not plan.get("seen") or plan.get("reason")
                or usage.get("pause_reason") or week.once.row or (plan.get("request") or {}).get("state") == "wait"
                or current_request(week, plan)):
            return None
        payload, row, _ = week.once._plan(now, "comfort" if plan.get("eco") else None)
        if payload is None or not week.once.reserve_ready(row, now):
            return None
        return {"mode": "preview", "requires_confirmation": True, "require_empty": True,
                **{k: row[k] for k in ("entity", "level", "start_ts", "end_ts")}}

    def public(self, now: float) -> dict[str, Any]:
        row = self.row
        live = row.get("state") in PENDING
        candidate, blocker = self._candidate()
        # A dispatched actuator becomes visibly active only with observed
        # operation and readback. A command/report alone isn't heating.
        state = ("waiting_readback" if row.get("source") == "native" else "scheduled") if row.get("state") == "dispatched" else row.get("state", "idle")
        native = getattr(getattr(self.coordinator, "control", None), "native", None)
        functions = (getattr(native, "status", None) or {}).get("functions", {})
        if row.get("source") == "native" and state == "scheduled" and functions.get("smart_hot_water") == "ask_pending":
            state = "ask_pending"
        allowed = candidate is not None and not live and not self._own_hold()
        status: dict[str, Any] = {"state": state, "can_preview": True, "can_request": allowed, "can_cancel": live and self._loaded}
        if blocker:
            status["act_blocked"] = blocker
            if blocker == "native_queue_unavailable" and not live and not self._own_hold():
                if preview := self._schedule_preview(now):
                    status["schedule_request"] = preview
        for key in ("request_id", "reason", "start_ts", "ready_by_ts", "target_c"):
            if key in row:
                status[key] = row[key]
        if row.get("method") in ("switch", "performance") and row.get("source") != "native" and "target_c" in status:
            status.pop("target_c")
            status["boost_mode"] = "switch"
        if live and now >= row["ready_by_ts"] and (row.get("source") != "native" or row.get("state") == "scheduled"):
            status.update(state="expired", reason="deadline_passed", can_request=False, can_cancel=False)
        return status

    def _publish(self, now: float) -> None:
        current = getattr(self.coordinator, "dhw_usage", None) or {}
        status = self.public(now)
        if current.get("extra_boost") != status:
            self.coordinator.dhw_usage = {**current, "extra_boost": status}
        # The cycle-state sensor also exposes the start/restoration flag.
        update = getattr(self.coordinator, "async_update_listeners", None)
        if update is not None:
            update()

    def _tank(self, now: float) -> float | None:
        tank, ts = self.usage._tank_measurement()
        return tank if tank is not None and 0 <= tank <= 90 and ts is not None and 0 <= now - ts <= comfort.FRESH_S else None

    def _may_start(self, now: float, row: Mapping[str, Any]) -> str | None:
        """Local guards in addition to the arbiter and the blueprint's limits."""
        if (getattr(self.coordinator, "dhw_usage", None) or {}).get("pause_reason") == "off":
            return "dhw_off"
        if self._tank(now) is None:
            return "tank_stale"
        snap = getattr(self.coordinator, "data", None)
        attrs = getattr(snap, "attrs", None) or {}
        ts = comfort._num(getattr(snap, "last_success_ts", None))
        if ts is None or not 0 <= now - ts <= comfort.FRESH_S:
            return "tank_stale"
        if tolerant_on(attrs.get(ATTR_DEFROST_OPERATION)):
            return "defrost"
        if tolerant_on(attrs.get(ATTR_BUH_STEP1)) or tolerant_on(attrs.get(ATTR_BUH_STEP2)):
            return "backup_heat"
        if getattr(snap, "state", None) == "running":
            return "equipment_busy"
        schedule = hygiene_schedule(self.hass, self.coordinator, now, self.usage.tank_entity())
        native = (comfort._schedule(now, dt_util.get_default_time_zone(), schedule)
                  if schedule.get("source") == "schedule" and (schedule.get("current") or {}).get("enabled") is not False
                  else None)
        if native is not None and native <= now + extra.RUN_S:
            return "native_reheat"
        legionella = schedule.get("legionella") or {}
        recurring = legionella.get("scheduled") or {}
        if legionella.get("status") == "unknown":
            return "disinfection_guard"
        if legionella.get("status") != "off":
            hour = comfort._num(recurring.get("start_hour"))
            length = comfort._num(recurring.get("duration_min"))
            if hour is None or not 0 <= hour < 24 or length is None or not 0 < length <= 360:
                return "disinfection_guard"
            wall = dt_util.as_local(dt_util.utc_from_timestamp(now))
            second = wall.hour * 3600 + wall.minute * 60 + wall.second
            # Reserve the programmed start every day when its cycle-day is
            # unknown, including a period that crosses midnight.
            before = (hour * 3600 - second) % 86400
            after = (second - hour * 3600) % 86400
            if before <= extra.RUN_S or after <= length * 60:
                return "disinfection_guard"
        live = self.hass.states.get(str(row.get("entity")))
        if live is None or live.state in {"unknown", "unavailable"}:
            return "unsupported_actuator"
        if row.get("method") in ("switch", "performance"):
            return None if live.state == ("off" if row["method"] == "switch" else "heat_pump") else "equipment_busy"
        try:
            original = float(live.state)
        except ValueError:
            return "unsupported_actuator"
        hi = comfort._num(live.attributes.get("max"))
        safe_setpoint, src = (self.usage.fresh_setpoint(now) if row.get("source") == "native" else self.usage.setpoint())
        target = row["target_c"]
        return (None if hi is not None and safe_setpoint is not None and src != "observed"
                and original < target <= min(hi, safe_setpoint, 60) else "unsupported_actuator")

    def _own_hold(self) -> Mapping[str, Any]:
        row = self.row
        if row.get("source") == "native":
            return row if row.get("native_request") and not row.get("native_returned") else {}
        control = getattr(self.coordinator, "control", None)
        held = ((getattr(control, "state", None) or {}).get("held") or {}).get(row.get("entity")) or {}
        return held if row.get("request_id") and held.get("dhw_request_id") == row["request_id"] else {}

    def _tank_running(self) -> bool:
        snap = getattr(self.coordinator, "data", None)
        return getattr(snap, "state", None) == "running" and getattr(snap, "mode", None) in WATER_HEAT_MODES

    def _readback(self) -> bool:
        held = self._own_hold()
        if self.row.get("source") == "native":
            return bool(held and held.get("native_applied") and not held.get("native_recovery"))
        if not held or held.get("dhw_dispatched") is not True:
            return False
        state = self.hass.states.get(self.row["entity"])
        if state is None:
            return False
        return str(held.get("value")) == state.state or (
            self.row["method"] == "target" and _same_number(held.get("value"), state.state))

    async def async_request(self, now: float) -> dict[str, Any]:
        async with self._lock:
            if self.row.get("state") in PENDING or self._own_hold():
                return self.public(now)
            candidate, blocker = self._candidate()
            if candidate is None:
                return {**self.public(now), "state": "unavailable", "reason": blocker}
            plan = self.usage.extra_boost_preview(now)
            if plan.get("state") != "preview":
                return {**plan, **{k: self.public(now)[k] for k in ("can_request", "can_cancel", "can_preview")}}
            if (candidate.get("source") == "native" and candidate.get("method") in ("switch", "performance")
                    and (comfort._num(candidate.get("boost_limit_c")) is None
                         or candidate["boost_limit_c"] != plan.get("target_c"))):
                return {**self.public(now), "state": "unavailable", "reason": "target_limit", "can_request": False}
            raw = {**candidate, "request_id": uuid4().hex, "state": "scheduled", "created_ts": now,
                   **{k: plan.get(k) for k in ("start_ts", "ready_by_ts", "target_c", "reason")}}
            if candidate.get("source") == "native":
                start = comfort._num(raw.get("start_ts"))
                deadline = comfort._num(raw.get("ready_by_ts"))
                if start is not None and deadline is not None:
                    raw["end_ts"] = min(start+extra.RUN_S, deadline)
            row = _safe_record(raw)
            if not row:
                return {**self.public(now), "state": "unavailable", "reason": "plan_unavailable"}
            if not await self._save(row):
                return {**self.public(now), "state": "unavailable", "reason": "storage_unavailable"}
            self._checked = None
            self._publish(now)
            return self.public(now)

    async def async_cancel(self, request_id: str, now: float) -> dict[str, Any]:
        async with self._lock:
            if self.row.get("request_id") != request_id or self.row.get("state") not in PENDING:
                return self.public(now)
            self._checked = None
            held = self.row.get("source") == "native" and bool(self._own_hold())
            cancelled = {**self.row, "state": "return_pending" if held else "cancelled", "reason": "cancelled"}
            if held:
                cancelled["finish_state"] = "cancelled"
            if not await self._save(cancelled):
                return {**self.public(now), "state": "unavailable", "reason": "storage_unavailable"}
            self._publish(now)
            return self.public(now)

    async def async_tick(self, now: float, *, allow_start: bool = True) -> None:
        """Advance requests; only refresh start eligibility with healthy storage."""
        async with self._lock:
            if not allow_start:
                self._checked = None
            row = self.row
            if not self._loaded or row.get("state") not in PENDING:
                return
            state = row["state"]
            tank = self._tank(now)
            if row.get("source") == "native" and state != "scheduled":
                await self._advance_native(now, tank, row)
                self._publish(now)
                return
            if row.get("source") == "native":
                candidate, _ = self._candidate()
                # A known different profile cannot claim this request. Keep
                # temporary missing route evidence distinct from a new identity,
                # and never let this unclaimed row shadow its successor's plan.
                if candidate is not None and any(candidate.get(k) != row.get(k) for k in candidate):
                    self._checked = None
                    await self._save({**row, "state": "expired", "reason": "profile_changed"})
                    self._publish(now)
                    return
            if tank is not None and tank >= row["target_c"]:
                await self._save({**row, "state": "satisfied", "reason": "enough_reserve"})
            elif now >= row["ready_by_ts"] or (state != "scheduled" and now >= row["start_ts"] + extra.RUN_S):
                await self._save({**row, "state": "expired", "reason": "deadline_passed"})
            elif state == "dispatched":
                snap = getattr(self.coordinator, "data", None)
                sample_ts = comfort._num(getattr(snap, "last_success_ts", None))
                if (self._readback() and tank is not None and self._tank_running()
                        and sample_ts is not None and row["claimed_ts"] <= sample_ts <= now):
                    await self._save({**row, "state": "active", "reason": "operating"})
                elif now - row["claimed_ts"] >= ACK_WAIT_S:
                    await self._save({**row, "state": "unavailable", "reason": "start_unconfirmed"})
            elif state == "active":
                if not self._own_hold():
                    await self._save({**row, "state": "unavailable", "reason": "manual_override"})
            elif allow_start and now >= row["start_ts"]:
                # Only this completed reevaluation may renew start eligibility.
                self._checked = None
                # An unconfirmed proposal is not permission. Re-evaluate the
                # same need in the original window; paused or busy means wait.
                candidate, _ = self._candidate()
                if not candidate or any(candidate.get(k) != row.get(k) for k in candidate) or self._may_start(now, row) is not None:
                    self._checked = None
                else:
                    plan = self.usage.extra_boost_preview(now, deadline=row["ready_by_ts"])
                    if plan.get("state") == "satisfied":
                        await self._save({**row, "state": "satisfied", "reason": "enough_reserve"})
                    elif plan.get("state") == "preview":
                        # Only one automatic deferral, and never extend the
                        # original ready-by time when clouds alter the forecast.
                        start = plan.get("start_ts")
                        target = plan.get("target_c")
                        if start is not None and target is not None and now <= start <= row["ready_by_ts"] - extra.RUN_S:
                            if start > now + SLOT_TOLERANCE_S:
                                self._checked = None
                                if not row.get("replanned"):
                                    revised = {**row, "start_ts": start, "target_c": target,
                                               "reason": plan.get("reason"), "replanned": True}
                                    if row.get("source") == "native":
                                        revised["end_ts"] = min(start+extra.RUN_S, row["ready_by_ts"])
                                    await self._save(revised)
                            else:
                                revised = {**row, "target_c": target, "reason": plan.get("reason")}
                                if row.get("source") == "native":
                                    revised["checked_ts"] = now
                                    if _safe_record(revised) == {}:
                                        self._checked = None
                                        self._publish(now)
                                        return
                                if self._may_start(now, revised) is None and (revised == row or await self._save(revised)):
                                    self._checked = now
            self._publish(now)

    async def _advance_native(self, now: float, tank: float | None, row: dict[str, Any]) -> None:
        """Status is derived from the durable native transaction, never a service echo."""
        if row.get("native_returned") is True:
            final = row.get("finish_state") or ("satisfied" if tank is not None and tank >= row["target_c"] else "unavailable")
            await self._save({**row, "state": final,
                              "reason": row.get("reason") if row.get("finish_state") else
                              "enough_reserve" if final == "satisfied" else "start_unconfirmed"})
            return
        if row.get("native_recovery") is True:
            if row["state"] != "recovery":
                await self._save({**row, "state": "recovery", "reason": "recovery_required"})
            return
        if row["state"] in ("return_pending", "recovery"):
            return
        if (tank is not None and tank >= row["target_c"]) or now >= row["end_ts"]:
            satisfied = tank is not None and tank >= row["target_c"]
            await self._save({**row, "state": "return_pending", "finish_state": "satisfied" if satisfied else "expired",
                              "reason": "enough_reserve" if satisfied else "deadline_passed"})
        elif self._readback() and tank is not None and self._tank_running():
            snap = getattr(self.coordinator, "data", None)
            stamp = comfort._num(getattr(snap, "last_success_ts", None))
            if (row["state"] != "active" and stamp is not None and row["claimed_ts"] <= stamp <= now
                    and now-stamp <= comfort.FRESH_S):
                await self._save({**row, "state": "active", "reason": "operating"})
        elif row["state"] == "dispatched" and now-row["claimed_ts"] >= ACK_WAIT_S:
            await self._save({**row, "state": "return_pending", "finish_state": "unavailable", "reason": "start_unconfirmed"})

    def _ready(self, now: float) -> bool:
        row = self.row
        candidate, _ = self._candidate()
        return (row.get("state") == "scheduled" and self._checked is not None
                and 0 <= now - self._checked <= PERMIT_S and row["start_ts"] <= now < row["ready_by_ts"]
                and now + extra.RUN_S <= row["ready_by_ts"] + SLOT_TOLERANCE_S
                and candidate is not None and (candidate["automation"], candidate["entity"], candidate["method"]) ==
                (row["automation"], row["entity"], row["method"]) and self._may_start(now, row) is None)

    async def async_claim(self, request_id: str, automation: str, entity: str, now: float) -> bool:
        """Consume once under the state mutex just before the arbiter starts."""
        async with self._lock:
            row = self.row
            if (row.get("source") == "native" or request_id != row.get("request_id") or automation != row.get("automation")
                    or entity != row.get("entity") or not self._ready(now)):
                return False
            self._checked = None
            return await self._save({**row, "state": "dispatched", "reason": "awaiting_readback", "claimed_ts": now})

    def permits_dispatch(self, request_id: str, method: str, value: Any, now: float) -> bool:
        """Recheck the claim after persistence and before entering the device service."""
        row = self.row
        return bool(row.get("source") != "native" and row.get("request_id") == request_id and row.get("state") == "dispatched"
                    and row.get("method") == method and now < row["ready_by_ts"]
                    and (method == "switch" or _same_number(value, str(row["target_c"])))
                    and self._may_start(now, row) is None)

    def signal(self, now: float) -> dict[str, Any] | None:
        """Requested plan, consumed only by the upgraded Smart Hot Water YAML."""
        row = self.row
        state = row.get("state")
        if row.get("source") == "native":
            return None
        held = self._own_hold()
        if state not in PENDING and not held:
            return None
        temp = self._tank(now)
        limit = min(row["start_ts"] + extra.RUN_S, row["ready_by_ts"])
        snap = getattr(self.coordinator, "data", None)
        attrs = getattr(snap, "attrs", None) or {}
        live_ts = comfort._num(getattr(snap, "last_success_ts", None))
        candidate, _ = self._candidate()
        running = (state in {"dispatched", "active"} and bool(held) and self._loaded
                   and candidate is not None and (candidate["automation"], candidate["entity"]) ==
                   (row["automation"], row["entity"])
                   and live_ts is not None and 0 <= now - live_ts <= comfort.FRESH_S
                   and not any(tolerant_on(attrs.get(k)) for k in (ATTR_DEFROST_OPERATION, ATTR_BUH_STEP1, ATTR_BUH_STEP2))
                   and temp is not None and temp < row["target_c"] and now < limit)
        return {"request_id": row["request_id"], "automation": row["automation"], "entity": row["entity"],
                "want": running or self._ready(now), "reason": row.get("reason"),
                "target_c": row["target_c"],
                "boost": {"start_ts": row["start_ts"], "reheat_ts": row["ready_by_ts"],
                          "minutes": max(1.0, (limit - now) / 60.0),
                          "text": "Requested extra hot water"}}


def _same_number(actual: Any, expected: str) -> bool:
    try:
        return abs(float(actual) - float(expected)) <= 1e-6
    except (TypeError, ValueError):
        return False
