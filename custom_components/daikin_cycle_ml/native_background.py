"""Passive discovery and scoped Planner commands for native Comfort Trim."""
from __future__ import annotations

import json
import time
from typing import Any, TYPE_CHECKING

from homeassistant.helpers import entity_registry as er

from .native_autonomy import Autonomous, Mandate, scope
from .native_journal import Record, digest, encode
from .native_provider import Blocked, Provider, require

if TYPE_CHECKING:
    from .native_runtime import NativeRuntime


def feedback(runtime: NativeRuntime, backend: str, target: str) -> str:
    """Only explicit feedback roles on the actuator device. Never match by value or display name."""
    if backend == "p1p2":
        return "sensor." + target.split(".", 1)[-1]
    registry = er.async_get(runtime.hass)
    dest = registry.async_get(target)
    require(dest and dest.device_id and backend in ("onecta", "espaltherma_v2"), "unsupported_route")
    assert dest and dest.device_id
    role = "leaving_water_offset" if backend == "onecta" else "lwt_target"
    candidates = [s.entity_id for s in er.async_entries_for_device(registry, dest.device_id)
                  if s.domain == "sensor" and s.config_entry_id == dest.config_entry_id
                  and s.platform == dest.platform and (s.translation_key in (role, role + "_feedback")
                  or s.unique_id == dest.unique_id + "_feedback")]
    require(len(candidates) == 1, "missing_or_ambiguous_feedback")
    return candidates[0]


def check(runtime: NativeRuntime, row: Record) -> tuple[Provider, dict[str, Any]]:
    data = json.loads(row.original)
    inputs = data["config"]["use_blueprint"].get("input", {})
    backend = inputs.get("backend")
    target = inputs.get("esp_target_entity" if backend == "espaltherma_v2" else "offset_entity")
    require(target and backend and runtime.hass.states.is_state(data["entity"], "on"), "explicit_mode_and_target")
    sensor = feedback(runtime, backend, target)
    site = Provider(runtime, row, "", sensor, standby=True, passive=True)
    site.verify()
    prefs = {p.spec.name: p.value for p in site.plan.preferences}
    require(site.plan.version == "1.9.3" and not any(prefs[k] for k in (
        "house_settings", "follow_advice", "follow_room_setpoint")), "unsupported_preferences")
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
        summary["ticket"] = digest(encode([row.revision, scope(site), summary, runtime.generation]))[:32]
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
            if mandate.ask is not None and isinstance(runtime.provider, Autonomous):
                result.update(ticket=digest(row.bytestring())[:32], baseline=mandate.baseline,
                              unit=runtime.provider.route.limits.unit.value)
        return result
    if row.phase not in ("shadow", "restored") or runtime.provider:
        return {"state": "supervised"}
    try:
        return check(runtime, row)[1]
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        return {"state": "blocked", "reason": str(error) if isinstance(error, Blocked) else "incomplete_evidence"}


async def choose(runtime: NativeRuntime, row: Record, user: str, msg: dict[str, Any]) -> None:
    action = msg["action"]
    if action == "ask_return":
        site = runtime.provider
        require(isinstance(site, Autonomous) and site.mandate.ask is not None and site.user == user
                and row.phase == "held" and msg.get("ticket") == digest(row.bytestring())[:32], "stale_proposal")
        assert isinstance(site, Autonomous)
        site.observe(row)
        site.allow_return_until = time.monotonic() + 30
    else:
        require(not row.autonomy and not runtime.provider and row.phase in ("shadow", "restored")
                and not row.command, "owner_busy")
        candidate, view = check(runtime, row)
        require(view.get("ticket") and view["ticket"] == msg.get("ticket")
                and action == "select_" + candidate.mode.value, "stale_proposal")
        mandate = Mandate(user, candidate.route.feedback.entity, scope(candidate), view["baseline"], time.time(),
                          ask=view.get("requested"), automatic=True, generation=runtime.generation)
        await runtime.journal.advance(row, "shadow", autonomy=mandate.dump(), route="", mode="off")
        runtime.inhibit = False
    runtime.schedule()
