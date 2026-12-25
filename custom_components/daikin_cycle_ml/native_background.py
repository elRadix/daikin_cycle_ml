"""Passive discovery and scoped Planner commands for native Comfort Trim."""
from __future__ import annotations

import json
import time
from uuid import uuid4
from typing import Any, TYPE_CHECKING

from homeassistant.helpers import entity_registry as er

from .native_autonomy import Autonomous, Mandate, disable, scope
from .native_device import discover_trim, enroll_trim
from .native_execution import FEATURE
from .native_fleet import obligations
from .native_journal import CONSENT_S, Record, digest, encode
from .native_profiles import HOT
from . import emhass_loop
from .native_provider import Blocked, Provider, require

if TYPE_CHECKING:
    from .native_runtime import NativeRuntime


class _FeedbackGap(Blocked):
    """Preserve the stable reason code used by the fallback policy."""

    def __init__(self, *, ambiguous: bool, onecta: bool) -> None:
        super().__init__("missing_or_ambiguous_feedback")
        self.status = "ambiguous" if ambiguous else "missing"
        self.onecta = onecta


def blocked_check(error: Exception) -> dict[str, Any]:
    """Public explanation with no device, installation or registry identifiers."""
    result = {"state": "blocked", "reason": str(error) if isinstance(error, Blocked) else "incomplete_evidence"}
    if isinstance(error, _FeedbackGap):
        result["feedback_status"] = error.status
        if error.onecta:
            result["backend"] = "onecta"
    return result


def feedback(runtime: NativeRuntime, backend: str, target: str, *, native: bool = False) -> str:
    """Only explicit feedback roles on the actuator device. Never match by value or display name."""
    if backend == "p1p2":
        if native:
            from .native_pairing import reviewed_p1p2

            pair = reviewed_p1p2(runtime.hass, runtime.entry)
            # A review of another climate entity does not re-route an
            # existing installation-scoped P1/P2 mandate (#1464).
            if pair is not None and pair.target == target:
                return pair.feedback
        return "sensor." + target.split(".", 1)[-1]
    if native and backend in ("onecta", "espaltherma_v2"):
        from .native_pairing import reviewed_alternate

        operation = "heating_target" if backend == "espaltherma_v2" else "heating_offset"
        # Identity only: feedback freshness is checked where it is read (#1464).
        choice = reviewed_alternate(runtime.hass, runtime.entry, backend, operation, live=False)
        if choice is not None and choice["target"] == target:
            return str(choice["feedback"])
    registry = er.async_get(runtime.hass)
    dest = registry.async_get(target)
    require(dest and dest.device_id and backend in ("onecta", "espaltherma_v2"), "unsupported_route")
    assert dest and dest.device_id
    role = "leaving_water_offset" if backend == "onecta" else "lwt_target"
    candidates = [s.entity_id for s in er.async_entries_for_device(registry, dest.device_id)
                  if s.domain == "sensor" and s.config_entry_id == dest.config_entry_id
                  and s.platform == dest.platform and (s.translation_key in (role, role + "_feedback")
                  or s.unique_id == dest.unique_id + "_feedback")]
    if len(candidates) != 1:
        raise _FeedbackGap(ambiguous=bool(candidates), onecta=(
            backend == "onecta" and dest.platform == "daikin_onecta" and dest.domain == "number"
            and dest.translation_key == "leaving_water_offset"))
    return candidates[0]


def offer(runtime: NativeRuntime, key: str) -> str:
    """A declined action stays suppressed until the next window or a different proposal."""
    previous, ticket, until = runtime.offer
    now = time.monotonic()
    if previous != key or now >= until:
        ticket = uuid4().hex
        runtime.offer = (key, ticket, now + CONSENT_S)
    return ticket


def check(runtime: NativeRuntime, row: Record) -> tuple[Provider, dict[str, Any]]:
    data = json.loads(row.original)
    inputs = data["inputs"] if row.native else data["config"]["use_blueprint"].get("input", {})
    backend = inputs.get("backend")
    target = inputs.get("esp_target_entity" if backend == "espaltherma_v2" else "offset_entity")
    require(target and backend and (row.native or runtime.hass.states.is_state(data["entity"], "on")), "explicit_mode_and_target")
    sensor = feedback(runtime, backend, target, native=row.native)
    site = Provider(runtime, row, "", sensor, standby=True, passive=True)
    site.verify()
    prefs = {p.spec.name: p.value for p in site.plan.preferences}
    require(site.plan.version == "1.9.3" and not any(prefs[k] for k in ("house_settings", "follow_advice"))
            and (row.native or not prefs["follow_room_setpoint"]), "unsupported_preferences")
    require(site.selected.automation_id not in runtime.tracker.blocked(), "competing_or_unknown_owner")
    state = site.states()[1]
    require(not state.context.user_id and not state.context.parent_id and not state.attributes.get("retained"),
            "untrusted_feedback")
    value = site.value().magnitude
    mode = site.mode.value
    summary: dict[str, Any] = {"state": "ready", "configured": mode, "baseline": value,
                               "unit": site.route.limits.unit.value}
    if mode == "ask":
        site.prepare()
        summary["requested"] = site.wanted.magnitude
    # Public revision for stale-view protection. Only an authenticated admin
    # can grant authority, and the backend recomputes the entire offer.
    if mode in ("ask", "act"):
        discover_trim(site, scope(site))
        if row.native:
            require(runtime.native_gate.get("allowed"), "readiness_or_override")
            site.measure()
            from .native_device import verify_trim
            from .native_trim_self import unproven
            if not site.self_checked:
                require(backend != "p1p2" or not unproven(runtime, target), "p1p2_step_needed")
                verify_trim(site)
        summary["ticket"] = offer(runtime, digest(encode([row.revision, scope(site), summary,
            runtime.entry.options.get(emhass_loop.LOOP), emhass_loop.identity(site.demand)])))
        if not summary["ticket"]:
            summary.update(state="waiting", reason="declined")
    return site, summary


def report(runtime: NativeRuntime, row: Record, status: dict[str, Any]) -> dict[str, Any]:
    if row.autonomy:
        mandate = Mandate.load(row)
        reason = status.get("reason")
        result: dict[str, Any] = {"state": "monitoring", "configured": "ask" if mandate.ask is not None else "act",
                                  "enrolled": True}
        if reason and reason != "waiting_for_independent_report":
            result.update(state="blocked" if status["autonomous"] == "blocked" else "waiting", reason=reason)
        elif row.phase in ("sending", "returning") or reason == "waiting_for_independent_report":
            result.update(state="verifying")
        elif row.phase == "held":
            result.update(state="verified")
            if mandate.ask is not None and mandate.self_checked:
                result.update(ticket=offer(runtime, digest(row.bytestring())), baseline=mandate.baseline,
                              unit=json.loads(row.command)["unit"])
            elif mandate.ask is not None and isinstance(runtime.provider, Autonomous):
                result.update(ticket=offer(runtime, digest(row.bytestring())), baseline=mandate.baseline,
                              unit=runtime.provider.route.limits.unit.value)
        return result
    if row.phase not in ("shadow", "restored") or runtime.provider:
        return {"state": "supervised"}
    if row.native and (runtime.status.get("requested_modes") or {}).get(FEATURE) in ("off", "advise"):
        return {"state": "waiting", "reason": "advice_only"}    # nothing to connect or check yet
    try:
        return check(runtime, row)[1]
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        return blocked_check(error)


def report_age(runtime: NativeRuntime, route: dict[str, Any], *, native: bool) -> float | None:
    """Age for the admin view only. A gateway receipt can predate an HA state update."""
    sensor = route["feedback"]
    if native and route["backend"] == "p1p2":
        from .native_p1p2 import diagnostic
        from .native_pairing import reviewed_p1p2

        try:
            pair = reviewed_p1p2(runtime.hass, runtime.entry)
            if pair and pair.target == route["target"]:
                if pair.feedback != sensor:
                    return None
                age: float | None = diagnostic(runtime.hass, pair)["feedback_age_s"]
                return age
        except (ValueError, KeyError, TypeError, OverflowError):
            return None
    state = runtime.hass.states.get(sensor)
    if state is None or state.state in ("unknown", "unavailable"):
        return None
    return time.time() - state.last_reported.timestamp()


def details(runtime: NativeRuntime, row: Record, user: str) -> dict[str, Any]:
    """Admin-only identifiers stay out of public sensor history."""
    public = runtime.status
    require(public.get("commissioning", {}).get("reason") != "unverified_source", "unverified_source")
    result = report(runtime, row, public)
    saved = json.loads(row.original)
    inputs = saved["inputs"] if row.native else saved["config"]["use_blueprint"].get("input", {})
    result.update(entry=runtime.entry.entry_id, phase=row.phase, mode=public["mode"],
                  target=inputs.get("esp_target_entity") or inputs.get("offset_entity"),
                  automation=saved["entity"], backend=inputs.get("backend"), pending=bool(row.command))
    if row.command:
        # Only the held phase follows a successful, independently observed adjustment.
        command = json.loads(row.command)
        result["adjustment"] = {key: command.get(key) for key in ("before", "wanted", "unit", "applied_at")}
        result["adjustment"]["confirmed"] = row.phase == "held"
    if row.autonomy:
        mandate = Mandate.load(row)
        result.update(feedback=mandate.sensor, stopping=mandate.stopping, baseline=mandate.baseline,
                      # DCM puts a self-checked change back itself, so there is nothing to close by hand.
                      recovery=None if mandate.self_checked else digest(row.bytestring())[:32])
        if mandate.user != user:
            result.pop("ticket", None)
    elif runtime.provider:
        require(runtime.provider.user == user, "wrong_session")
        result["feedback"] = runtime.provider.route.feedback.entity
    elif result["state"] == "ready":
        site, _ = check(runtime, row)
        result["feedback"] = site.route.feedback.entity
        if result["configured"] == "ask":
            result.update(room=site.before.room_c, setpoint=site.room_target())
    elif result.get("reason") == "feedback_disagrees_or_stale":
        # The check failed after resolving a unique route. Keep its failure intact.
        try:
            result["feedback"] = feedback(runtime, result["backend"], result["target"], native=row.native)
        except Blocked:
            pass
    if result.get("ticket"):
        result["expires"] = time.time() + runtime.offer[2] - time.monotonic()
    if result.get("feedback"):
        result["feedback_age_s"] = report_age(runtime, result, native=row.native)
    return result


async def choose(runtime: NativeRuntime, row: Record, user: str, msg: dict[str, Any]) -> None:
    action = msg["action"]
    if action == "decline":
        proposal = details(runtime, row, user)
        require(proposal.get("configured") == "ask" and proposal.get("ticket")
                and proposal["ticket"] == msg.get("ticket"), "stale_proposal")
        runtime.offer = (runtime.offer[0], "", time.monotonic() + CONSENT_S)
    elif action == "ask_return" and row.autonomy and Mandate.load(row).self_checked:
        mandate = Mandate.load(row)
        require(mandate.ask is not None and mandate.user == user and row.phase == "held" and msg.get("ticket")
                and msg["ticket"] == offer(runtime, digest(row.bytestring())), "stale_proposal")
        runtime.offer = (runtime.offer[0], "", time.monotonic() + CONSENT_S)
        await disable(runtime, row)
    elif action == "ask_return":
        site = runtime.provider
        require(isinstance(site, Autonomous) and site.mandate.ask is not None and site.user == user
                and row.phase == "held" and msg.get("ticket") and msg["ticket"] == offer(runtime, digest(row.bytestring())), "stale_proposal")
        assert isinstance(site, Autonomous)
        site.observe(row)
        runtime.offer = (runtime.offer[0], "", time.monotonic() + CONSENT_S)
        site.allow_return_until = time.monotonic() + 30
    else:
        require(not row.autonomy and not runtime.provider and row.phase in ("shadow", "restored")
                and not row.command, "owner_busy")
        candidate, view = check(runtime, row)
        require(view.get("ticket") and view["ticket"] == msg.get("ticket")
                and action == "select_" + candidate.mode.value, "stale_proposal")
        binding = scope(candidate)
        revision = runtime.entry.options.get(emhass_loop.LOOP)
        signed = False if candidate.self_checked else await enroll_trim(candidate, binding)
        require(not row.native or signed or candidate.self_checked, "waiting_for_independent_report")
        if candidate.self_checked:
            phases = await runtime.hass.async_add_executor_job(obligations, runtime.journal)
            require(phases.get(HOT) not in ("readback_pending", "return_pending", "recovery"), "hot_water_pending")
        mandate = Mandate(user, candidate.route.feedback.entity, binding, view["baseline"], time.time(), signed=signed,
                          feedback_revision=revision, ask_demand=emhass_loop.identity(candidate.demand),
                          ask=view.get("requested"), automatic=True, generation=runtime.generation,
                          self_checked=candidate.self_checked)
        await runtime.journal.advance(row, "shadow", autonomy=mandate.dump(), route="", mode="off")
        runtime.inhibit = False
    runtime.schedule()
