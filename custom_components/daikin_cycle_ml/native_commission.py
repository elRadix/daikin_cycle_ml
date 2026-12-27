"""HA administrator interface for one supervised native adjustment and verified return."""
from __future__ import annotations

import sqlite3
from dataclasses import replace
from typing import Any

import voluptuous as vol
from homeassistant.components.websocket_api.connection import ActiveConnection
from homeassistant.components.websocket_api.decorators import async_response, require_admin, websocket_command
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv

from . import native_pause
from .const import DOMAIN
from .native_execution import FEATURE, ReturnPermit
from .native_background import choose, details
from .native_device import discover_trim, enroll_trim
from .native_autonomy import scope, Mandate, disable, eligible, enable, reconcile_stopped
from .native_journal import CONSENT_S, digest
from .native_profiles import GUARD, HOT
from .native_provider import Blocked, Provider, require
from .native_runtime import NativeRuntime

COMMAND = f"{DOMAIN}/native_commission"
PROFILE_ACTIONS = ("authorize_function", "stop_function", "authorize_reserve", "stop_reserve", "read_profiles", "save_profile", "undo_profile", "reset_profile")
PLANNER = ("decline", "select_act", "select_ask", "ask_return")
FUNCTIONS = ("function_status", "function_approve", "function_decline")
ACTIONS = ("field_status", "resume_function", "pause_function", *FUNCTIONS, "planner_status", *PROFILE_ACTIONS, *PLANNER, "review", "approve_ask", "approve_act", "confirm_adjustment", "restore", "confirm_return", "cancel", "status", "enable_unattended", "stop_unattended", "reconcile_stopped")


async def administer(runtime: NativeRuntime, user: str, msg: dict[str, Any]) -> dict[str, Any]:
    action = msg["action"]
    if action == "stop_unattended":
        # Set the veto before waiting for a pending journal transaction.
        runtime.inhibit = True
    async with runtime.lock:
        if action == "field_status":
            from .native_acceptance import review
            return await review(runtime)
        if action in ("resume_function", "pause_function"):
            require(runtime.current(), "runtime_offline")
            (runtime.notifications.resume if action == "resume_function" else runtime.notifications.pause)(msg["feature"])
            return {"phase": "queued"}
        if action in FUNCTIONS:
            require(runtime.current(), "runtime_offline")
            result = runtime.live.answer(msg)
            runtime.schedule()
            return result
        if action in PROFILE_ACTIONS:
            if action == "authorize_function":
                from .native_enrollment import grant
                row = await runtime.journal.read()
                # Comfort Trim may have claimed the controller since the review.
                require(not (row and (row.autonomy or row.command)), "competing_owner")
                permit = grant(runtime, msg, user)
                route = runtime.live.routes.get(msg["feature"])
                if (msg["feature"] == HOT and route and route.binding == permit["binding"]
                        and route.backend == "espaltherma_v2" and route.role == "target"):
                    permit.update(ram_target=route.targets[0], feedback=route.sensors[0])
                if msg["feature"] == HOT and route and route.binding == permit["binding"] and route.reviewed:
                    permit.update(tank_backend=route.backend, tank_role=route.role,
                                  tank_target=route.targets[0], feedback=route.sensors[0])
                msg = dict(msg, _grant=permit)
                result = await runtime.preferences(msg)
                native_pause.chosen(runtime, msg["feature"])
                if msg["feature"] != GUARD:
                    # Hold the controller before the next scan: a parallel Comfort Trim
                    # start must not take it in the meantime.
                    runtime.reserved = True
                return result
            if action == "authorize_reserve":
                from .native_reserve import grant as second
                msg = dict(msg, _grant=second(runtime, msg))
            result = await runtime.preferences(msg)
            if action == "stop_function":
                native_pause.chosen(runtime, msg["feature"])
            return result
        row = await runtime.journal.read()
        if row is None or not runtime.current():
            if action == "stop_unattended":
                runtime.inhibit = False  # Nothing enrolled here to veto.
            raise Blocked("no_verified_original")
        if action == "planner_status":
            return details(runtime, row, user)
        if action in PLANNER:
            await choose(runtime, row, user, msg)
            runtime.notifications.answered(FEATURE, declined=action == "decline", returning=action == "ask_return")
            return {"phase": "queued"}
        if action == "stop_unattended":
            if not row.autonomy:
                runtime.inhibit = False  # Nothing enrolled here to veto.
            await disable(runtime, row)
            # The durable stopping mandate now holds the veto. A failed write
            # above keeps the in-memory veto until the next stop or reload.
            runtime.inhibit = False
            return {"phase": "queued"}
        if row.autonomy:
            if action == "reconcile_stopped":
                await reconcile_stopped(runtime, row, user, msg)
                return {"phase": "queued"}
            require(action == "status", "stop_unattended_first")
            mandate = Mandate.load(row)
            return {"phase": row.phase, "mode": runtime.status["mode"], "pending": bool(row.command),
                    "ticket": digest(row.bytestring())[:32], "baseline": mandate.baseline,
                    "feedback": mandate.sensor, "autonomous": "stopping" if mandate.stopping else
                    runtime.status.get("autonomous", "checking"), "reason": runtime.status.get("reason")}
        if row.native:
            raise Blocked("use_planner_control")
        if action == "review":
            require(row.phase in ("shadow", "restored") and not row.command and msg.get("feedback"),
                    "feedback_required_or_busy")
            previous = runtime.provider
            require(not (previous and previous.approval and row.phase == "shadow" and not previous.undo),
                    "approval_pending")
            candidate = Provider(runtime, row, user, msg["feedback"])
            discover_trim(candidate, scope(candidate))
            runtime.provider = candidate
            return {"phase": "review", "ticket": candidate.token, "backend": candidate.backend,
                    "mode": candidate.mode.value, "automation": candidate.selected.automation_id,
                    "target": candidate.target, "feedback": candidate.route.feedback.entity,
                    "original": candidate.before.offset.magnitude, "unit": candidate.route.limits.unit.value,
                    "requested": candidate.wanted.magnitude, "expires_in": int(CONSENT_S)}
        site = runtime.provider
        if action == "status" and site is None:
            return {"phase": row.phase, "mode": "off", "pending": bool(row.command), "autonomous": "off"}
        if not site or site.user != user or (action != "status" and msg.get("ticket") != site.token):
            raise Blocked("wrong_session")
        if action == "enable_unattended":
            await enable(runtime, site, row, msg)
            return {"phase": "queued"}
        if action == "status":
            return {"can_enable": eligible(site, row), "repeated": len(site.repeated),
                    "phase": row.phase, "mode": runtime.status["mode"], "pending": bool(row.command),
                    "ticket": site.token, "target": site.target, "feedback": site.route.feedback.entity,
                    "original": site.before.offset.magnitude, "requested": site.wanted.magnitude,
                    "backend": site.backend, "unit": site.route.limits.unit.value}
        if action.startswith("approve_"):
            require(action == "approve_" + site.mode.value and row.phase in ("shadow", "restored")
                    and site.original == row.original and msg.get("verified_pairing_and_limits") is True
                    and msg.get("measured") == site.before.offset.magnitude, "approval_mismatch")
            site.signed_trial = await enroll_trim(site, scope(site))
            evidence = site.approve()
            if row.phase == "restored":
                await runtime.journal.advance(row, "shadow", route="", mode="off")
            runtime.commission(evidence)
        elif action == "cancel":
            require(not row.command, "return_required")
            site.undo = True
        elif action == "restore":
            packet = site.reading()
            if not packet or row.phase != "held" or msg.get("measured") != packet.value.magnitude:
                raise Blocked("owned_value_required")
            site.check_return()
            # A renewed human observation still requires the exact same HA state.
            now = site.now()
            site.packet = replace(packet, observed=now)
            site.permit = ReturnPermit(site.binding, site.token, packet.sequence, now, 15, True)
        else:
            site.confirm(row, msg.get("measured"), action == "confirm_return")
        runtime.schedule()
        return {"phase": "queued"}


def _measured(value: Any) -> float:
    if type(value) not in (int, float) or not -100 <= value <= 100:
        raise vol.Invalid("A physical reading is required")
    return float(value)


@websocket_command({
    vol.Required("type"): COMMAND,
    vol.Required("entry_id"): vol.All(str, vol.Length(min=1, max=128)),
    vol.Required("action"): vol.In(ACTIONS),
    vol.Optional("revision"): vol.All(int, vol.Range(min=0)),
    vol.Optional("feature"): str,
    vol.Optional("scope"): str,
    vol.Optional("mode"): vol.In(("off", "advise", "ask", "act")),
    vol.Optional("values"): dict,
    vol.Optional("feedback"): cv.entity_id,
    vol.Optional("ticket"): vol.All(str, vol.Length(min=32, max=32)),
    vol.Optional("verified_pairing_and_limits"): bool,
    vol.Optional("authorize_unattended"): bool,
    vol.Optional("same_physical_pump"): bool,
    vol.Optional("verified_independent_reports"): bool,
    vol.Optional("verified_local_restore"): bool,
    vol.Optional("measured"): _measured,
})
@require_admin
@async_response
async def commission(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    try:
        entry = hass.config_entries.async_get_entry(msg["entry_id"])
        if not entry or entry.domain != DOMAIN or not connection.user.is_active:
            raise Blocked("unknown_installation")
        runtime = getattr(getattr(entry.runtime_data, "control", None), "native", None)
        if not isinstance(runtime, NativeRuntime):
            raise Blocked("runtime_offline")
        result = await administer(runtime, connection.user.id, msg)
    except Blocked as exc:
        connection.send_error(msg["id"], "commission_blocked", str(exc))
    except (ValueError, KeyError, TypeError, AttributeError, OSError, sqlite3.Error):
        connection.send_error(msg["id"], "commission_blocked", "incomplete_evidence")
    else:
        connection.send_result(msg["id"], result)
