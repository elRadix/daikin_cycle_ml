"""One supervised Comfort Trim commissioning cycle, scoped to a loaded HA entry."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from homeassistant.core import HomeAssistant, State, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from . import emhass_loop
from .blueprint_support import _num, _setpoint_of, installation_source_identity, paired_esp_controls
from .engine import control_budget as cb
from .engine import native_control_admission_policy as policy
from .engine import native_control_contracts as nc
from .engine.native_heat_plan import Frame
from .engine.native_trim_advice import TrimSample, offset_advice, room_target, with_target
from .engine.native_trim_preferences import (
    TrimPreview,
    TrimSelection,
    TrimSource,
    native_preview,
    preview_trim,
)
from .native_execution import FEATURE, Feedback, Request, ReturnPermit, Selection
from .native_feedback import SensorCommission
from .native_journal import CONSENT_S, Record, digest
from .native_planning import Delivery
from .native_trim_discovery import device_belongs_to
from .temperature_sensor import celsius_temperature_action

if TYPE_CHECKING:
    from .native_runtime import NativeRuntime


class Blocked(ValueError):
    """Public reason, without registry or device identifiers."""


def require(ok: Any, reason: str) -> None:
    if not ok:
        raise Blocked(reason)


def number(value: Any) -> float:
    v = _num(value)
    if v is None or isinstance(value, bool):
        raise Blocked("missing_measurement")
    return v


def live(hass: HomeAssistant, entity: str) -> State:
    state = hass.states.get(entity)
    if (state is None or state.state in ("unknown", "unavailable") or state.attributes.get("assumed_state")
            or state.attributes.get("restored")):
        raise Blocked("unavailable_or_optimistic")
    return state


@dataclass(frozen=True)
class Channel:
    entity: str
    registry: str
    device: str
    config: str
    unique: str


def channel(hass: HomeAssistant, entity: str, platform: str) -> Channel:
    row = er.async_get(hass).async_get(entity)
    if not row or not row.device_id or not row.config_entry_id or not row.unique_id or row.disabled_by or row.platform != platform:
        raise Blocked("unverified_channel")
    device = dr.async_get(hass).async_get(row.device_id)
    entry = hass.config_entries.async_get_entry(row.config_entry_id)
    require(device and not device.disabled_by and device_belongs_to(device, row.config_entry_id)
            and entry and entry.domain == platform and not entry.disabled_by, "unverified_device")
    return Channel(entity, row.id, row.device_id, row.config_entry_id, row.unique_id)


@dataclass(frozen=True)
class Route:
    target: Channel
    feedback: Channel
    limits: nc.QuantityLimits
    budget: Channel | None


@dataclass(frozen=True)
class ReviewedRoute(Route):
    review_binding: str


@dataclass(frozen=True)
class ReviewedAlternateRoute(Route):
    review_binding: str


def resolve(runtime: NativeRuntime, backend: str, target: str, sensor: str, cycle: State, *, native: bool = False) -> Route:
    """Match a registered actuator to independently selected installation controls."""
    hass = runtime.hass
    if native and backend == "p1p2":
        from .native_p1p2 import live_offset
        from .native_p1p2_receipts import observation, trusted_state
        from .native_pairing import reviewed_p1p2

        pair = reviewed_p1p2(hass, runtime.entry)
        # A review of another climate entity leaves an installation-scoped route alone (#1464).
        if pair is not None and target == pair.target:
            require(sensor == pair.feedback, "review_required")
            state = live_offset(hass, pair.target)
            require(observation(hass, pair.binding, pair.target, pair.feedback, pair.budget, time.time()),
                    "p1p2_receipt_unavailable")
            readback = trusted_state(hass, pair.feedback)
            require(readback.attributes.get("unit_of_measurement") in ("K", "°C"), "feedback_unit")
            attrs = state.attributes
            limits = nc.QuantityLimits(nc.Unit.KELVIN_DELTA, number(attrs.get("min_temp")),
                                       number(attrs.get("max_temp")), number(attrs.get("target_temp_step")))
            return ReviewedRoute(channel(hass, target, "mqtt"), channel(hass, sensor, "mqtt"), limits,
                                 channel(hass, pair.budget, "mqtt"), pair.binding)
    if native and backend in ("onecta", "espaltherma_v2"):
        from .native_pairing import reviewed_alternate

        absolute = backend == "espaltherma_v2"
        # Identity only: the readback age is checked on every read below (#1464).
        alternate = reviewed_alternate(hass, runtime.entry, backend, "heating_target" if absolute else "heating_offset",
                                       live=False)
        if alternate is not None and target == alternate["target"]:
            require(sensor == alternate["feedback"], "review_required")
            attrs = live(hass, target).attributes
            require((attrs.get("ram_only") is True and attrs.get("unit_of_measurement") == "°C") if absolute
                    else attrs.get("device_class") == "temperature_delta", "unsupported_route")
            platform = "mqtt" if absolute else "daikin_onecta"
            limits = nc.QuantityLimits(nc.Unit.CELSIUS if absolute else nc.Unit.KELVIN_DELTA,
                                       number(attrs.get("min")), number(attrs.get("max")), number(attrs.get("step")))
            # P1/P2 can confirm an Onecta offset: it reads the offset itself on the bus.
            from .native_trim_self import eligible

            source_platform = "mqtt" if eligible(runtime, backend, target, sensor) else platform
            return ReviewedAlternateRoute(channel(hass, target, platform), channel(hass, sensor, source_platform),
                                          limits, None, alternate["binding"])
    controls = cycle.attributes["controls"]
    roles = controls.get(backend) or {}
    absolute = backend == "espaltherma_v2"
    bridge = backend == "p1p2"
    require(backend in ("p1p2", "espaltherma_v2", "onecta")
            and roles.get("lwt_target" if absolute else "lwt_offset") == target
            and target.startswith("climate." if bridge else "number.")
            and sensor.startswith("sensor."), "unsupported_route")
    platform = "daikin_onecta" if backend == "onecta" else "mqtt"
    dest = channel(hass, target, platform)
    source = channel(hass, sensor, platform)
    require(dest.device == source.device and dest.config == source.config
            and source.registry != dest.registry, "feedback_pairing")
    origin = installation_source_identity(hass, runtime.entry)
    require(origin and (origin == (dest.device, dest.config) if bridge or absolute else origin[0] == dest.device),
            "unverified_installation_pair")
    from .native_ownership import shared_device
    require(not shared_device(hass, runtime.entry.entry_id, dest.device), "competing_owner")
    state = live(hass, target)
    feedback = live(hass, sensor)
    attrs = state.attributes
    budget = None
    if bridge:
        prefix = runtime.entry.data.get("p1p2_prefix", "").split(".", 1)[-1]
        require(runtime.entry.data.get("source_type") == "p1p2" and "p1p2_prefix" in runtime.entry.data
                and runtime.entry.data.get("p1p2_map", {}).get("lw_setpoint") == f"sensor.{prefix}lwt_lwt_setpoint"
                and state.state == "heat" and target == f"climate.{prefix}lwt_deviation_heating"
                and sensor == f"sensor.{prefix}lwt_deviation_heating"
                and roles.get("write_budget") == f"number.{prefix}bridge_write_budget"
                and (controls.get("p1p2_writes") or {}).get("lwt_offset") == "yes"
                and celsius_temperature_action(hass, state), "bridge_mapping")
        if roles.get("setpoint_mode"):
            mode_channel = channel(hass, roles["setpoint_mode"], platform)
            require((mode_channel.device, mode_channel.config) == (dest.device, dest.config),
                    "unverified_installation_pair")
            require(_setpoint_of(live(hass, roles["setpoint_mode"]).state) == "weather_dependent", "fixed_mode")
        budget = channel(hass, roles["write_budget"], platform)
        require((budget.device, budget.config) == (dest.device, dest.config), "bridge_budget_pairing")
    elif absolute:
        require(paired_esp_controls(hass, runtime.entry).get("lwt_target") == target
                and attrs.get("unit_of_measurement") == "°C", "ram_target_unverified")
    else:
        row = er.async_get(hass).async_get(target)
        offsets = [r for r in er.async_entries_for_device(er.async_get(hass), dest.device)
                   if r.domain == "number" and r.translation_key == "leaving_water_offset"]
        require(len(offsets) == 1 and row and row.translation_key == "leaving_water_offset"
                and attrs.get("device_class") == "temperature_delta"
                and (controls.get("unit_control") or {}).get("setpoint_mode") == "weather_dependent",
                "weather_dependent_offset_required")
    require(feedback.attributes.get("unit_of_measurement") == ("°C" if absolute else "K"),
            "feedback_unit")
    keys = ("min_temp", "max_temp", "target_temp_step") if bridge else ("min", "max", "step")
    limits = nc.QuantityLimits(nc.Unit.CELSIUS if absolute else nc.Unit.KELVIN_DELTA,
                               number(attrs.get(keys[0])), number(attrs.get(keys[1])), number(attrs.get(keys[2])))
    return Route(dest, source, limits, budget)


class Provider:
    """An authenticated operator witnesses a single independent device change and return."""

    def __init__(self, runtime: NativeRuntime, row: Record, user: str, sensor: str, *, standby: bool = False, passive: bool = False) -> None:
        self.runtime, self.hass = runtime, runtime.hass
        self.original, self.user = row.original, user
        self.epoch = uuid4().hex
        data = json.loads(row.original)
        self.native = row.native
        inputs = data["inputs"] if self.native else data["config"]["use_blueprint"]["input"]
        self.backend = inputs.get("backend")
        self.cycle_id = inputs["dcm_sensor"]
        self.target = inputs.get("esp_target_entity" if self.backend == "espaltherma_v2" else "offset_entity")
        require((self.native or data["enabled"]) and (inputs.get("run_mode") in ("ask", "act") or (passive and standby)) and self.target, "explicit_mode_and_target")
        self.mode = policy.ConfiguredMode(inputs["run_mode"])
        require(row.entry == runtime.entry.entry_id, "foreign_record")
        from .native_trim_self import eligible

        self.self_checked = self.native and eligible(runtime, self.backend, self.target, sensor)
        self.route = resolve(runtime, self.backend, self.target, sensor, self.cycle(), native=self.native)
        dest = self.route.target
        role = nc.Role.LWT_ABSOLUTE if self.backend == "espaltherma_v2" else nc.Role.LWT_OFFSET
        self.binding = nc.BindingSnapshot(
            nc.ResourceKey(runtime.entry.entry_id, dest.device, "lwt"),
            nc.EndpointRef(self.backend, dest.registry, dest.config, dest.device, dest.entity, role),
            nc.Fence(self.epoch, 1, row.revision), digest(repr(self.route)), row.revision)
        self.selected = TrimSelection(data["entity"], row.entry, "main", self.cycle_id, self.target,
                                      self.binding, frozenset())
        if self.native:
            plan = native_preview(inputs, self.selected, data["entity"], digest(row.original))
        else:
            source = TrimSource(data["entity"], data["enabled"], data["config"]["use_blueprint"]["path"],
                                data["artifact"].encode(), inputs)
            plan = preview_trim((source,), self.selected)
        if not isinstance(plan, TrimPreview):
            raise Blocked("unsupported_preferences")
        self.plan = plan
        self.minimum = int(inputs.get("min_write_budget", 20))
        self.demand = emhass_loop.current(self.hass, self.selected.entry_id)
        self.approval: Selection | None = None
        self.packet: Feedback | None = None
        self.witness: State | None = None
        self.permit: ReturnPermit | None = None
        self.signed_trial = False
        self.undo = False
        self.sent_at = 0.0
        self.confirmed_at = self.reported_at = 0.0
        self.context_id = ""
        self.repeated: set[bool] = set()
        if not standby:
            self.prepare()

    def prepare(self) -> None:
        self.token = uuid4().hex
        self.issued = self.now()
        self.demand = emhass_loop.current(self.hass, self.selected.entry_id)
        self.before = self.measure()
        self.initial = self.states()
        wanted = offset_advice(self.current_plan(), self.before, self.now())
        if wanted is None:
            raise Blocked("no_safe_step")
        self.wanted = wanted

    def room_target(self) -> float | None:
        """Own target or main room target (#1662). An older automation keeps its own meaning.

        The targets of the day of an active Room start/stop profile apply to
        Comfort Trim only when it follows the main room target (#1912)."""
        prefs = {p.spec.name: p.value for p in self.plan.preferences}
        # Always verify the live installation before using even a shared target.
        auto = self.cycle().attributes["automation"] if self.native else {}
        by_day = getattr(self.runtime.tracker.coordinator, "room_day_target", None) if self.native else None
        if by_day is not None and prefs.get("follow_room_setpoint"):
            return float(by_day)
        return room_target(prefs, auto)

    def current_plan(self) -> TrimPreview:
        target = self.room_target()
        require(target is not None, "settings_unresolved")
        assert target is not None
        return with_target(self.plan, target)

    def now(self) -> nc.MonotonicStamp:
        return nc.MonotonicStamp(self.epoch, time.monotonic())

    def cycle(self) -> State:
        from .planner_automation import _cycle_states
        current = _cycle_states(self.hass).get(self.runtime.entry.entry_id)
        if not current or current.entity_id != self.cycle_id or not self.runtime.current():
            raise Blocked("installation_changed")
        return current

    def states(self) -> tuple[State, State]:
        return live(self.hass, self.target), live(self.hass, self.route.feedback.entity)

    def verify(self) -> None:
        from .control import discover_instances
        if self.native:
            from .native_standalone import exclusive
            exclusive(self.runtime, self.cycle(), json.loads(self.original), self.route.feedback.entity)
            return
        inventory = discover_instances(self.hass)
        own = inventory.get(self.selected.automation_id, {})
        require(own.get("target_unique_entry") == self.selected.entry_id and own.get("target") == self.target
                and not any(name != self.selected.automation_id and i["enabled"] and i["targets"] & own["targets"]
                            for name, i in inventory.items()), "competing_or_unknown_owner")
        require(resolve(self.runtime, self.backend, self.target, self.route.feedback.entity, self.cycle())
                == self.route, "binding_changed")

    def budget(self, reserve: int) -> int | None:
        tracker = self.runtime.tracker
        used = sum(1 for ts, backend, _ in tracker.state.get("writes", [])
                   if backend == self.backend and time.time() - ts < cb.WINDOW_S)
        require(used + reserve + cb.RESERVE_MIN <= cb.LIMITS.get(self.backend, float("inf")), "daily_limit")
        if self.backend == "onecta":
            quota = self.cycle().attributes["controls"].get("onecta_ratelimit")
            if quota:
                from .native_liveness import current

                require(channel(self.hass, quota, "daikin_onecta").config == self.route.target.config,
                        "cloud_limit")
                try:
                    state, _ = current(self.hass, quota, time.time())
                    require(number(state.state) >= cb.ACCOUNT_KEEP + reserve * 2, "cloud_limit")
                except Blocked as error:
                    raise Blocked("cloud_limit") from error
        if self.route.budget is None:
            return None
        state = live(self.hass, self.route.budget.entity)
        raw = self.raw_reading()
        left = number(state.state)
        require(left.is_integer() and self.minimum + reserve <= left <= 100
                and (raw is not None or self.reporting(state)), "write_budget")
        return int(left)

    def reporting(self, state: State) -> bool:
        """A write waits for the next cloud poll: it may not replace a newer change in the app."""
        from .native_liveness import ALIVE_S, current

        now = time.time()
        try:
            # Age alone cannot prove a device report. A retained value or
            # one written by an operator/automation cannot authorize a write.
            _, seen = current(self.hass, state.entity_id, now)
        except Blocked:
            return False
        return 0 <= now - seen <= ALIVE_S

    def raw_reading(self) -> Any:
        if isinstance(self.route, ReviewedRoute):
            from .native_p1p2_receipts import observation

            assert self.route.budget
            raw = observation(self.hass, self.route.review_binding, self.target, self.route.feedback.entity,
                              self.route.budget.entity, time.time())
            require(raw is not None, "p1p2_receipt_unavailable")
            return raw
        return None

    def value(self) -> nc.Quantity:
        if self.self_checked:
            from .native_trim_self import Line

            link = Line(self.target, self.route.feedback.entity, self.backend)
            return nc.Quantity(link.offset(self.hass, time.time()), self.route.limits.unit)
        actuator, sensor = self.states()
        raw = self.raw_reading()
        if isinstance(self.route, ReviewedRoute):
            from .native_p1p2 import live_offset
            from .native_p1p2_receipts import trusted_state

            actuator = live_offset(self.hass, self.target)
            sensor = trusted_state(self.hass, self.route.feedback.entity)
            require(sensor.attributes.get("unit_of_measurement") in ("K", "°C"), "feedback_unit")
        v = number(sensor.state)
        target = actuator.attributes.get("temperature") if actuator.domain == "climate" else actuator.state
        require(number(target) == v and (raw is not None or self.reporting(sensor)),
                "feedback_disagrees_or_stale")
        return nc.Quantity(v, self.route.limits.unit)

    def protections(self) -> dict[str, Any]:
        auto = self.cycle().attributes["automation"]
        snap = self.runtime.tracker.coordinator.data
        require(all(0 <= time.time() - number(t) <= 120 for t in (snap.last_sample_ts, snap.last_success_ts))
                and auto.get("safe_to_adjust") is True and auto.get("heating") is True
                and auto.get("defrost") is False and auto.get("curve_learning") is False
                and auto.get("mode") == "heating" and not self.runtime.tracker.state.get("held"),
                "heating_protection")
        return dict(auto)

    def measure(self) -> TrimSample:
        self.verify()
        auto = self.protections()
        tracker = self.runtime.tracker
        require(not self.runtime.guard_pause, "heating_protection")
        gate = self.runtime.native_gate if self.native else tracker.summary().get("act_gate", {}).get(self.selected.automation_id, {})
        require(gate.get("allowed") is True and gate.get("gated") is True and not gate.get("grandfathered")
                and self.selected.automation_id not in tracker.blocked()
                and not any(time.time() - c["ts"] <= 1800 for c in tracker.state["changes"]), "readiness_or_override")
        actuator, feedback = self.states()
        # A climate actuator's last_updated also moves on attribute-only updates
        # (current_temperature, hvac_action). Its setpoint change shows in the
        # readback sensor; a number actuator's state is the setpoint itself.
        last = feedback.last_changed.timestamp()
        if actuator.domain != "climate":
            last = max(actuator.last_updated.timestamp(), last)
        stamp = self.now()
        changed = nc.MonotonicStamp(self.epoch, stamp.seconds - (time.time() - last))
        request = emhass_loop.current(self.hass, self.selected.entry_id)
        require(request == self.demand, "proposal_changed")
        return TrimSample(self.binding, stamp, changed, self.route.limits, self.value(),
                          number(auto.get("room_c")), number(auto.get("lw_setpoint_c")),
                          True, False, False, False, False, outdoor_c=_num(auto.get("outdoor_c")),
                          bridge_budget=self.budget(2), ram_only=self.backend == "espaltherma_v2",
                          power_step=request.step if request is not None else None,
                          room_peak_c=request.peak_c if request else None,
                          room_ceiling_c=request.ceiling_c if request else None)

    def approve(self) -> SensorCommission:
        require(self.approval is None and not self.undo and nc.within_window(self.issued, CONSENT_S, self.now()),
                "expired_or_used")
        sample = self.measure()
        now = self.now()
        wanted = offset_advice(self.current_plan(), sample, now)
        if (self.states() != self.initial or wanted is None or wanted != self.wanted
                or sample.offset != self.before.offset):
            raise Blocked("proposal_changed")
        binding = self.binding
        capability = nc.VersionedScalarCapability(1, nc.SelectedScalarCapability(
            binding, nc.ScalarSupport.EXPECTED, sample.limits))
        prior = nc.EndpointScalarObservation(nc.EndpointObservationHeader(binding, 1, sample.observed), sample.offset)
        selected = nc.SelectedEndpointScalarObservation(nc.SelectedEndpointObservation(
            binding, 1, sample.observed, 30), sample.offset, sample.limits)
        proposal = nc.VersionedScalarProposal(1, self.token, capability, prior, wanted,
                                             nc.RequestedProposalMode(self.mode.value), now, 30)
        # Pairing, exclusive ownership, readiness, heating protection, limits,
        # dwell and both write slots were checked above. select() rechecks
        # them on both sides of the durable claim before the HA call.
        guards = tuple(policy.SelectedGuard(kind, policy.GuardState.PASS, binding, 1, sample.observed, 30)
                       for kind in policy.GuardKind)
        facts = policy.SelectedDecisionFacts(capability, selected, self.mode, 1, FEATURE, self.user, guards)
        grant: policy.ScopedAskGrant | policy.ScopedActGrant
        replay = None
        if self.mode is policy.ConfiguredMode.ASK:
            consent = nc.ScalarAskConsent(1, uuid4().hex, proposal, self.user, now, 30)
            grant = policy.ScopedAskGrant(FEATURE, 1, consent)
            replay = nc.SelectedAskReplaySnapshot(consent.consent_id, self.token, binding, self.user,
                                                   nc.ConsentReplayState.UNCONSUMED)
        else:
            grant = policy.ScopedActGrant(FEATURE, 1, self.user, capability, policy.ActOptIn.EXPLICIT, now, 30)
        self.approval = Selection(Request(proposal, grant), facts, replay, sample, True)
        return self.sensor_commission()

    def sensor_commission(self) -> SensorCommission:
        s = self.route.feedback
        return SensorCommission(self.hass, self, s.entity, s.registry, s.device, s.config, self.attest, self.dispatching)

    def dispatching(self, context_id: str) -> None:
        if self.signed_trial:
            from .native_device import verify_trim
            verify_trim(self, self.sent_at)
        self.context_id = context_id
        self.reported_at = 0.0
        self.sent_at = time.time()
        tracker = self.runtime.tracker
        cb.note(tracker.state, now=self.sent_at, backend=self.backend, automation=self.selected.automation_id)
        tracker._save()
        self.packet = self.witness = None

    @callback
    def reported(self, event: Any) -> None:
        """A separate report must follow the transition on the commissioned channel."""
        state = event.data["new_state"]
        context = event.context
        if (self.sent_at and not context.user_id and not context.parent_id
                and context.id not in (self.context_id, state.context.id)):
            self.reported_at = event.data["last_reported"].timestamp()
            self.runtime.schedule()

    def repeated_reading(self, state: State) -> bool:
        if (raw := self.raw_reading()) is not None:
            return bool(raw.previous and raw.previous.value == raw.offset.value
                        and raw.previous.measured > state.last_changed.timestamp() > self.sent_at
                        and raw.offset.measured >= raw.previous.measured + 1
                        and not state.context.parent_id and state.context.id != self.context_id
                        and not state.attributes.get("retained") and not state.context.user_id)
        return (self.reported_at == state.last_reported.timestamp()
                and self.reported_at >= state.last_changed.timestamp() + 1
                and state.last_changed.timestamp() > self.sent_at
                and not state.context.parent_id and state.context.id != self.context_id
                and not state.attributes.get("retained") and not state.context.user_id)

    def report_time(self) -> float:
        raw = self.raw_reading()
        return float(raw.offset.measured) if raw is not None else self.reported_at

    def selection(self) -> TrimSelection:
        return self.selected

    def authorized(self, row: Record) -> bool:
        self.verify()
        return self.approval is not None and row.original == self.original and row.entry == self.selected.entry_id

    def select(self) -> Selection | None:
        sample = self.measure()
        if (self.states() != self.initial or self.undo or sample.offset != self.before.offset
                or offset_advice(self.current_plan(), sample, self.now()) != self.wanted):
            return None
        return self.approval

    def request(self) -> Request | None:
        return self.approval.request if self.approval and not self.sent_at else None

    def rollback(self) -> bool:
        return self.undo

    def delivery(self, frame: Frame, now: float) -> Delivery | None:
        return None

    def attest(self, state: State) -> Feedback | None:
        return self.packet if state is self.witness else None

    def reading(self) -> Feedback | None:
        return self.attest(self.states()[1])

    def check_return(self) -> None:
        self.verify()
        self.protections()
        self.budget(1)
        require(self.reading() and self.value() == self.wanted, "ownership_lost")
        require(not any(c["ts"] >= self.sent_at and c["entity"] == self.target
                        and (c["by"] == "user" or _num(str(c["new"]).removeprefix("heat/")) != self.wanted.magnitude)
                        for c in self.runtime.tracker.state["changes"]),
                "manual_takeover")

    def release(self) -> ReturnPermit | None:
        if self.permit is None:
            return None
        self.check_return()
        return self.permit

    def confirm(self, row: Record, observed: float | None, returning: bool) -> None:
        self.verify()
        state = self.states()[1]
        actual = self.value()
        raw = self.raw_reading()
        age = time.time() - (raw.offset.measured if raw is not None else state.last_reported.timestamp())
        require(row.phase == ("returning" if returning else "sending") and self.sent_at
                and state.last_changed.timestamp() > self.sent_at and 0 <= age < 30
                and not state.context.user_id and actual.magnitude == observed
                and actual == (self.before.offset if returning else self.wanted), "unconfirmed_device_change")
        signed_at = None
        if self.signed_trial:
            from .native_device import verify_trim
            signed_at = verify_trim(self, self.sent_at, confirmed_return=returning).measured
        if self.repeated_reading(state) and state.context.id != self.states()[0].context.id:
            self.repeated.add(returning)
        self.witness = state
        self.packet = Feedback(self.binding, self.token, row.sequence + 1, self.now(), actual, True, signed_at)
        self.undo = returning
        if returning:
            self.confirmed_at = time.monotonic()
