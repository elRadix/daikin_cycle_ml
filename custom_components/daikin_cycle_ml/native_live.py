"""Automatic Home Assistant ports. Discovery and field rollout have separate trust boundaries."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, replace
from typing import Any, Protocol
from uuid import uuid4

from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError

from . import emhass_loop, native_pause, native_schedule, native_tank_curve
from .engine.native_feature_inventory import validated
from .engine.native_heat_plan import _fresh
from .loaded_blueprint import original_inputs
from .native_actions import ORDER, Change, Conditions, supported
from .native_ask_intent import KEEPS, NoticeIntent, NoticeIntents, ask_until, starts
from .native_coordination import coupled
from .native_field import FieldProvider
from .native_fleet import Evidence, Port, Services, announcer
from .native_journal import CONSENT_S, encode
from .native_managed import Managed
from .native_profiles import GUARD, HOT, MILD, PRICE, ROOM, SUN, identity
from .native_provider import Blocked, require
from .native_routes import Route, bind, frame_for, observe, route_budget, window
from .native_self_check import confirms
from .native_self_check import proof as self_proof
from .native_unit import Follow


class Editor(Protocol):
    """Managed owner must attest the exact disabled script or removed source."""
    def state(self, instance: str, scope: str) -> str: ...
    async def edit(self, operation: str, archive: dict[str, Any]) -> None: ...


@dataclass(frozen=True)
class Qualification:
    """Short-lived field proof from a trusted backend, never from HA state or a dashboard."""
    binding: str
    expires: float
    independent: bool
    continuity: bool
    exclusive: bool
    rollout: bool
    permitted: bool
    reserve: int
    readiness: bool = False
    ram_only: bool = False
    disinfection_clear: bool = False
    split_hybrid: bool = False
    curve_request: str = ""
    last_sync: float = 0
    settled: bool = False
    release: bool = False
    rollback: bool = False
    retire: bool = False
    editor: Editor | None = None
    boost_limit_c: float | None = None


@dataclass(frozen=True)
class Offer:
    key: str
    ticket: str
    change: Change
    returning: bool
    expires: float
    starts: float
    created: float
    deadline: float

    def valid(self, now: float) -> bool:
        return self.created <= now < self.expires and time.monotonic() < self.deadline


class Live:
    def __init__(self) -> None:
        self.field = FieldProvider()
        self.cleanup: dict[str, str] = {}
        self.proofs: dict[str, Qualification] = {}
        self.adapters: dict[str, Services] = {}
        self.declined: dict[str, tuple[str, float]] = {}
        self.notified: dict[str, str] = {}
        self.offers: dict[str, Offer] = {}
        self.answers: dict[str, tuple[str, float]] = {}
        self.held: dict[str, Offer] = {}    # approved before the start: the exact request, valid until
        self.routes: dict[str, Route] = {}
        self.notice_asks = NoticeIntents()
        self.follow = Follow()

    def configure_notification_ask(self, enabled: bool) -> None:
        self.notice_asks.configure(enabled is True)

    def notification_intents(self) -> tuple[NoticeIntent, ...]:
        return self.notice_asks.pending()

    def notification_outcomes(self) -> tuple[NoticeIntent, ...]:
        return tuple(self.notice_asks.history.values())

    def notification_answer(self, feature: str, ticket: str, approve: bool) -> dict[str, str]:
        """Trusted bound caller only, with the current runtime's lock held."""
        route = self.routes.get(feature)
        result = self.notice_asks.decide(feature, ticket, approve, route.binding if route else "")
        if result["status"] in ("approved", "declined"):
            offer = self.offers.pop(feature, None)
            self.answers.pop(feature, None)
            if result["status"] == "approved" and offer is not None:
                self.hold(feature, offer)
            if result["status"] == "declined" and offer is not None:
                self.declined[feature] = offer.key, offer.expires
        return result

    def certify(self, proof: Qualification) -> None:
        """Trusted backend only. A deployment cannot authorize a different or undiscovered route."""
        require(any(route.binding == proof.binding for route in self.routes.values()), "unknown_route")
        self.proofs[proof.binding] = proof

    def notify(self, hass: HomeAssistant, entry: str, results: dict[str, str]) -> None:
        messages = {"native": "Handoff verified. The original is disabled.",
                    "removed": "Retirement verified. The original is archived.",
                    "restored": "Rollback verified. The original is enabled.",
                    "recovery": "Check feedback and ownership before intervening."}
        for name, result in results.items():
            phase = "recovery" if result in ("manual_takeover", "recovery_required", "readback_timeout") else result
            if phase in messages and self.notified.get(name) != phase:
                persistent_notification.async_create(hass, messages[phase], title="Daikin Cycle ML · "+name,
                                                     notification_id=f"dcm_native_{entry}_{name}")
                self.notified[name] = phase

    def offer(self, name: str, key: str, change: Change, returning: bool,
              until: float | None = None, begin: float = 0.0) -> None:
        old = self.offers.get(name)
        now = time.time()
        rejected, closed = self.declined.get(name, ("", 0.))
        require(rejected != key or now >= closed, "declined")
        expires = now + CONSENT_S if until is None else until
        require(now < expires, "idle")      # too little of the plan is left for the heat pump to use
        if not old or old.key != key or not old.valid(now):
            self.offers[name] = Offer(key, uuid4().hex, change, returning, expires, begin,
                                      now, time.monotonic() + (expires - now))

    def hold(self, name: str, offer: Offer) -> None:
        """An answer before the start waits for it. fleet still compares the exact request and checks everything again."""
        now = time.time()
        if not offer.returning and now < offer.starts and offer.valid(now):
            self.held[name] = offer

    def held_intent(self, name: str, now: float) -> str:
        """Only live consent can be consumed before finish() runs."""
        offer = self.held.get(name)
        return offer.key if offer is not None and offer.valid(now) else ""

    def answer(self, msg: dict[str, Any]) -> dict[str, Any]:
        name, now = msg["feature"], time.time()
        proposal = self.offers.get(name)
        require(proposal and proposal.valid(now), "no_current_proposal")
        assert proposal
        if msg["action"] == "function_status":
            service, payload = proposal.change.service(proposal.returning)
            return dict(ticket=proposal.ticket, service=service, payload=payload,
                        returning=proposal.returning, expires=proposal.expires, feature=name)
        require(msg["ticket"] == proposal.ticket, "stale_proposal")
        approve = msg["action"] == "function_approve"
        self.notice_asks.local_decision(name, approve)
        if approve:
            self.answers[name] = (proposal.key, now)
            self.hold(name, proposal)
        else:
            self.answers.pop(name, None)
            self.declined[name] = proposal.key, proposal.expires
        del self.offers[name]
        return {"decision_recorded": True}

    def review(self, runtime: Any, cycle: State, stored: dict[str, Any], rows: dict[str, Any],
               local: set[str], ports: dict[str, Port]) -> dict[str, str]:
        for name in self.routes:
            self.field.roles.pop(name, None)
        self.routes.clear()
        self.cleanup.clear()
        self.adapters.clear()
        errors = {}
        for name in ORDER:
            saved = stored.get(name)
            if not saved or not saved["original"] or name in ports:
                continue
            try:
                adapter = Adapter(self, runtime, cycle, name, saved, rows[name], local)
                self.adapters[name] = Services(runtime.hass, adapter.read, adapter.edit, adapter.offer, adapter.notice_offer,
                                                announcer(runtime))
                adapter.read()
                ports[name] = self.adapters[name]
            except Blocked as error:
                errors[name] = str(error)
            except (ValueError, KeyError, TypeError, AttributeError, IndexError, HomeAssistantError):
                errors[name] = "incomplete_evidence"
        # Include discovered but unqualified legacy writers in the collision check.
        for name, route in self.routes.items():
            if any(other != name and (set(route.targets).intersection(peer.targets)
                   or coupled(name, other)) for other, peer in self.routes.items()):
                ports.pop(name, None)
                errors[name] = "resource_in_use"
            if errors.get(name) in ("unsupported_operation", "feedback_disagrees", "untrusted_feedback", "competing_owner",
                                   "resource_in_use", "source_changed_or_busy", "loaded_source_changed"):
                self.proofs.pop(route.binding, None)
                self.field.samples.pop(name, None)
        for key in list(self.proofs):
            if self.proofs[key].expires <= time.time() or not any(r.binding == key for r in self.routes.values()):
                del self.proofs[key]
        return errors

    def finish(self, results: dict[str, str]) -> None:
        now = time.time()
        self.held = {name: row for name, row in self.held.items() if results.get(name) in KEEPS and row.valid(now)}
        self.notice_asks.finish(results, self.held)
        for name in list(self.offers):
            if not results.get(name, "").startswith("ask:"):
                del self.offers[name]
        self.answers.clear()


class Adapter:
    standalone = False
    asked: Conditions | None = None     # what the current request is about

    def __init__(self, owner: Live, runtime: Any, cycle: State, name: str, saved: dict[str, Any],
                 profile: dict[str, Any], local: set[str]) -> None:
        self.owner, self.runtime, self.cycle, self.local = owner, runtime, cycle, local
        self.hass: HomeAssistant = runtime.hass
        self.name, self.scope = name, saved["scope"]
        self.route_scope = self.scope
        original = saved["original"]
        self.config = json.loads(original["config"])
        use = self.config["use_blueprint"]
        item = validated(runtime.entry.entry_id, original["instance"], use["path"], original["digest"],
                         original["enabled"], use.get("input", {}))
        require(item and item.feature == name and item.enabled and saved["previous"] is None, "profile_changed")
        assert item
        self.item = replace(item, zone="main")
        self.profile = profile
        self.editor: Editor | None = None

    def legacy(self, editor: Editor | None) -> str:
        instance = self.item.instance
        state = self.hass.states.get(instance)
        # HA may keep an unavailable registry placeholder after an automation reload.
        # Only a persisted tombstone plus an unloaded instance can establish absence.
        if state is None or state.state == "unavailable":
            if isinstance(editor, Managed):
                domain = instance.split(".")[0]
                require(self.hass.data[domain].get_entity(instance) is None, "original_still_loaded")
            require(editor and editor.state(instance, self.scope) == "absent", "original_missing")
            return "absent"
        require(self.profile["scope"] == self.scope and self.profile["reason"] in ("", "original_disabled")
                and state.attributes.get("current") == 0, "source_changed_or_busy")
        entity = self.hass.data[state.domain].get_entity(instance)
        use = self.config["use_blueprint"]
        require(encode(original_inputs(entity, use["path"])) == encode(use.get("input", {})), "loaded_source_changed")
        if state.domain == "script":
            require(editor, "script_fence_required")
            assert editor
            return editor.state(instance, self.scope)
        require(state.attributes.get("id") == self.config["id"] and state.state in ("on", "off"), "owner_unknown")
        return "enabled" if state.state == "on" else "disabled"

    def read(self) -> Evidence:
        now = time.time()
        runtime, item, name = self.runtime, self.item, self.name
        tracker = runtime.tracker
        coordinator = tracker.coordinator
        require(self.hass.states.get(self.cycle.entity_id) is self.cycle, "cycle_changed")
        permit = getattr(self, "permit", None) or {}
        pinned = permit.get("binding") or self.owner.field.pins.get(name, ("", ""))[0]
        route = bind(self.hass, runtime.entry, self.cycle, item, self.route_scope, coordinator, self.local,
                     pinned=pinned if self.standalone else "", allow_alternate=name not in self.owner.field.sources)
        self.owner.routes[name] = route
        values, observed = observe(self.hass, route, now)
        slow = confirms(self, route)
        witness = None
        if slow and route.backend == "p1p2" and route.role == "offset":
            witness = self.owner.follow.check(self.hass, name, route.sensors[0], float(values[0]), now, route.receipt_binding)
        if slow:
            # Any report of the ESP32 renews the time. One scan keeps its first reading.
            seen = getattr(self, "seen", None)
            if seen and seen[0] == values and seen[1] <= observed <= seen[1] + 60:
                observed = seen[1]
            self.seen = values, observed
        mode = dict(item.inputs)["run_mode"]
        require(mode in ("act", "ask") and (self.standalone or "run_mode" in self.config["use_blueprint"]["input"]), "advisory_only")
        self.owner.field.roles[name] = item.instance, mode
        self.owner.field.refresh(runtime, name)
        sample = self.owner.field.samples.get(name)
        observed_device = sample.report.measured if sample and sample.report.measured else observed
        proof = (self.owner.field.issue(self, route, observed, values, now) if name in self.owner.field.samples
                 else self_proof(self, route, observed) if slow
                 else None if self.standalone else self.owner.proofs.get(route.binding))
        require(proof and proof.binding == route.binding and now < proof.expires <= now+300
                and all(v is True for v in (proof.independent, proof.continuity, proof.exclusive,
                                                proof.rollout, proof.readiness)) and type(proof.reserve) is int,
                "qualification_required")
        assert proof
        require(item.instance not in tracker.blocked() and not tracker.state.get("held"), "competing_owner")
        require(proof.permitted is True or proof.rollback is True, "protected")
        self.editor = proof.editor
        legacy = self.legacy(self.editor)
        revision = reason = ""
        if isinstance(self.editor, Managed):
            snap = self.editor.snapshot()
            require(snap.state == legacy, "editor_disagrees")
            if item.instance.startswith("script."):
                require({"disable", "enable"} <= snap.permissions, "script_recovery_unproven")
            revision = snap.revision
            if legacy == "disabled" and proof.retire:
                reason = self.editor.pending()
        elif proof.retire and self.editor is None and legacy == "disabled":
            reason = "managed_editor_unavailable"
        if reason:
            self.owner.cleanup[name] = reason
        reserve = proof.reserve
        if route.budget:
            budget = route_budget(self.hass, route, now)
            if route.reviewed:
                remaining = float(budget)
                require(remaining.is_integer() and 0 <= remaining <= 100, "invalid_write_budget")
                reserve = min(reserve, int(remaining))
            else:
                reserve = min(reserve, int(budget))
        frame = frame_for(tracker, self.cycle, item, now)
        if name == GUARD:
            observed = frame.observed
        frame = replace(frame, observed=min(frame.observed, observed, observed_device))
        if frame.paused and route.reviewed:
            frame = replace(frame, protections_clear=True)      # a pause without a mode, as in plan() (#1671)
        c = Conditions(frame, route.backend, route.role, route.targets, values,
                       boost_limit_c=proof.boost_limit_c, day=getattr(coordinator, "day_plan", None) or {}, settled=proof.settled,
                       disinfection_clear=proof.disinfection_clear, split_hybrid=proof.split_hybrid,
                       stop_only=name in (ROOM, MILD) and route.reviewed,
                       curve_request=proof.curve_request, days_since_sync=int((now-proof.last_sync)/86400))
        require(supported(item, c) and (route.role != "target" or proof.ram_only), "unsupported_mapping")
        target = self.hass.states.get(route.targets[0])
        assert target
        held = native_tank_curve.holds(self.hass, route)
        if held:
            c = replace(c, tank_own_c=native_tank_curve.own_c(target), tank_held_c=float(target.attributes["held"]))
        else:
            require(route.role != "target" or target.attributes.get("ram_only") is not False, "ram_target_unverified")
        options = getattr(runtime.entry, "options", {})
        dhw_revision = options.get(emhass_loop.DHW)
        if dhw_revision is not None and not (dhw_revision == options.get("emhass_link") == options.get("emhass_trim_revision")):
            dhw_revision = ""
        manual = None
        if self.standalone and name == HOT:
            from .dhw_one_off import DhwOneOff
            queue = getattr(getattr(coordinator, "dhw_tank", None), "one_off", None)
            if isinstance(queue, DhwOneOff):
                manual = queue.native_signal(now)
        c = window(item, c, self.cycle.attributes["automation"], target, now, reserve, coordinator, dhw_revision,
                   manual=manual, connection=(route.binding, self.scope, getattr(self, "profile_revision", None)))
        if slow and c.role == "schedule" and c.move and (
                why := native_schedule.refusal(self.hass, route.targets[0], coordinator, c.move, now)):
            c = replace(c, veto=why)
        if held and (why := native_tank_curve.reason(target)):
            c = replace(c, veto=why)        # no new target, and a held one can still go back
        if name != GUARD and getattr(runtime, "guard_pause", False) is True:
            # An enrolled learning guard pauses every writer, imported or native. Returns still run.
            c = replace(c, veto="learning_paused")
        self.asked = c
        key, approved = self.owner.answers.get(name, ("", 0.))
        intent, notice_approved = self.owner.notice_asks.answers.get(name, ("", 0.))
        if intent:
            approved = notice_approved
        ready = _fresh(replace(frame, learning=False) if name == GUARD else frame, now)
        if legacy == "enabled" and not proof.rollback:
            require(name != HOT or proof.disinfection_clear is True, "disinfection_unverified")
            require(ready and reserve >= 2*len(values)+int(dict(item.inputs).get("min_write_budget", 0)), "not_ready")
        cancelled = name in (SUN, PRICE, HOT) and route.role != "schedule" and (
            not c.slot or not c.slot.peak_clear or bool(c.veto) or (name == PRICE and c.slot.solar_active))
        protected = name == HOT and proof.disinfection_clear is not True
        return Evidence(item.entry, self.scope, route.binding, item.instance, dict(item.inputs)["run_mode"],
                        legacy, c, references=item.references, qualified=True, rollout=proof.rollout,
                        continuity=proof.continuity, exclusive=proof.exclusive, independent=proof.independent,
                        drained=True, permitted=proof.permitted is True and ready and not protected, reserve=reserve,
                        generation=int(observed*1000000), approved=key, approved_at=approved, approved_intent=intent,
                        held_intent=self.owner.held_intent(name, now),
                        return_due=proof.release or cancelled, rollback=proof.rollback,
                        paused=native_pause.paused(runtime, name, now),
                        editor_revision=revision, cleanup_reason=reason,
                        meter_pin=self.owner.field.pins.get(name, ("", ""))[1] if sample else "",
                        meter_at=observed_device, slow=slow, witness=witness,
                        recovery_targets=tuple(identity(self.hass, ref) for ref in route.targets),
                        proven=route.role != "schedule" or not slow or native_schedule.proven(self.hass, route.targets[0], now),
                        cleanup=proof.retire and self.editor is not None and not reason)

    def until(self, returning: bool) -> float | None:
        return ask_until(self.asked, returning, time.time()) if self.asked else None

    def offer(self, key: str, change: Change, returning: bool) -> None:
        self.owner.offer(self.name, key, change, returning, self.until(returning),
                         starts(self.asked, self.name) if self.asked else 0.0)

    def notice_offer(self, basis: str, change: Change, returning: bool) -> None:
        route = self.owner.routes.get(self.name)
        offer = self.owner.offers.get(self.name)
        if route is not None and change.entity in route.targets and offer is not None:
            if self.owner.notice_asks.declined(self.name, basis):
                self.owner.offers.pop(self.name, None)
                raise Blocked("declined")
            self.owner.notice_asks.offer(self.name, basis, route.binding, change, returning, time.time(), offer.expires)

    async def edit(self, operation: str, archive: dict[str, Any]) -> None:
        require(self.editor and archive["scope"] == self.scope, "managed_editor_required")
        assert self.editor
        await self.editor.edit(operation, archive)
