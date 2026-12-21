"""Issue short-lived role qualifications from independently supplied installation reports."""
from __future__ import annotations

import time
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
from typing import Any, TYPE_CHECKING

from homeassistant.helpers.event import async_track_state_change_event, async_track_state_report_event

from . import backtest_runner
from .engine import readiness
from .native_journal import encode
from .native_execution import FEATURE
from .native_managed import ConfigurationOwner, Managed
from .native_provider import require
from .native_routes import Route, observe, raw_observation

if TYPE_CHECKING:
    from .native_live import Adapter, Qualification


@dataclass(frozen=True)
class Authority:
    """Reviewed installation facts. Only a trusted backend may deliver these."""
    entry: str
    generation: str
    binding: str
    instance: str
    mode: str
    expires: float
    continuity: bool
    independent: bool
    local_restore: bool
    rollout: bool
    ram_only: bool = False
    split_hybrid: bool = False
    retirement: bool = False


@dataclass(frozen=True)
class Report:
    """An authenticated transport observation, never synthesized from a writable state."""
    authority: Authority
    sequence: int
    received: float
    sensors: tuple[str, ...]
    readings: tuple[Any, ...]
    exclusive: bool
    permitted: bool
    reserve: int
    disinfection_clear: bool = False
    settled: bool = False
    curve_request: str = ""
    last_sync: float = 0
    release: bool = False
    rollback: bool = False
    measured: float = 0
    drills: tuple[tuple[str, float], ...] = ()
    boost_limit_c: float | None = None
    meter_windows: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True)
class Sample:
    report: Report
    values: str
    repeated: bool
    owner: ConfigurationOwner | None


class FieldProvider:
    """Per-load packet history. New evidence replaces permission immediately."""
    def __init__(self) -> None:
        self.audit_failed = False
        self.trim: Route | None = None
        self.pins: dict[str, tuple[str, str]] = {}
        self.measured: dict[str, float] = {}
        self.roles: dict[str, tuple[str, str]] = {}
        self.owners: dict[str, ConfigurationOwner] = {}
        self.samples: dict[str, Sample] = {}
        self.high: dict[str, int] = {}
        self.sources: dict[str, tuple[Callable[[], Report | None], ConfigurationOwner | None]] = {}
        self.listeners: dict[str, tuple[Callable[[], None], Callable[[], None]]] = {}

    def attach(self, runtime: Any, name: str, reader: Callable[[], Report | None],
               owner: ConfigurationOwner | None = None) -> None:
        """Attach a private transport once. Poll its current packet on HA changes and native scans."""
        route = runtime.live.routes.get(name)
        require(runtime.current() and route, "unknown_route")
        assert route
        self.detach(name)
        runtime.live.proofs.pop(route.binding, None)
        self.sources[name] = reader, owner
        self.listeners[name] = (async_track_state_change_event(runtime.hass, list(route.sensors), runtime.schedule),
                                async_track_state_report_event(runtime.hass, list(route.sensors), runtime.schedule))
        runtime.schedule()

    def detach(self, name: str) -> None:
        self.pins.pop(name, None)
        self.samples.pop(name, None)
        self.sources.pop(name, None)
        for unsubscribe in self.listeners.pop(name, ()):
            unsubscribe()

    def refresh(self, runtime: Any, name: str) -> None:
        if name in self.sources:
            reader, owner = self.sources[name]
            report = reader()
            if report is None:
                self.samples.pop(name, None)
                require(False, "transport_unavailable")
            assert report is not None
            previous = self.samples.get(name)
            if not previous or previous.report != report:
                self.receive(runtime, name, report, owner)

    def receive(self, runtime: Any, name: str, report: Report, owner: ConfigurationOwner | None) -> None:
        prior = self.samples.pop(name, None)
        route = self.trim if name == FEATURE else runtime.live.routes.get(name)
        auth, now = report.authority, time.time()
        require(runtime.current() and auth.generation == runtime.generation and auth.entry == runtime.entry.entry_id
                and route and auth.binding == route.binding and auth.mode in ("ask", "act"), "field_binding_changed")
        assert route
        require(type(report.sequence) is int and report.sequence > self.high.get(name, 0), "replayed_report")
        self.high[name] = report.sequence
        require(all(v is True for v in (auth.continuity, auth.independent, auth.local_restore, auth.rollout,
                                        report.exclusive)) and now < auth.expires
                and type(report.reserve) is int and report.reserve >= 0
                and (report.permitted is True or report.rollback is True), "field_authority_missing")
        values, observed = observe(runtime.hass, route, now)
        if (raw := raw_observation(runtime.hass, route, now)) is not None:
            require(name in self.pins and report.measured == raw.offset.measured
                    and report.reserve <= raw.budget.value, "p1p2_signed_receipt_mismatch")
        require(0 <= now-report.received <= 120 and (route.role == "pause" or observed == report.received)
                and report.sensors == route.sensors and encode(report.readings) == encode(values),
                "packet_mismatch")
        repeated = bool(prior and prior.report.authority == auth and prior.owner is owner
                        and 0 < report.received-prior.report.received <= 120)
        self.samples[name] = Sample(report, encode(values), repeated, owner)

    def issue(self, adapter: Adapter, route: Route, observed: float, values: tuple[Any, ...],
              now: float) -> Qualification:
        from .native_live import Qualification

        runtime, item = adapter.runtime, adapter.item
        sample = self.samples[adapter.name]
        report, auth = sample.report, sample.report.authority
        # Relay registrations can be withdrawn independently of the signed policy.
        require(adapter.name not in self.pins or self.owners.get(route.binding) is sample.owner,
                "configuration_owner_changed")
        expires = min(auth.expires, report.received+120, (report.measured or report.received)+120)
        require(sample.repeated and 0 <= now-report.received and now < expires, "fresh_reports_required")
        require(runtime.current() and runtime.generation == auth.generation and auth.binding == route.binding
                and auth.instance == item.instance and auth.mode == dict(item.inputs)["run_mode"]
                and (route.role == "pause" or report.received == observed)
                and sample.values == encode(values), "field_observation_changed")
        # A standalone review needs the signed observation to score advice. Its own
        # readiness and administrator mandate are checked before exposing a port.
        if not adapter.standalone:
            tracker = runtime.tracker
            checks = backtest_runner.readiness(runtime.hass, tracker.coordinator, adapter.cycle.attributes["controls"])
            day = getattr(tracker.coordinator, "day_plan", None) or {}
            gates, _ = readiness.gates(deepcopy(tracker.state), {item.instance: {"blueprint": item.feature}},
                                       checks, now, price_shift_dynamic=day.get("price_kind") == "dynamic")
            require(gates[item.instance]["allowed"] is True or report.rollback is True, "readiness_required")
        editor = Managed(sample.owner, item.entry, item.instance, adapter.scope, encode(adapter.config),
                         item.digest) if sample.owner else None
        return Qualification(route.binding, expires, True, True, True, True, report.permitted,
                             boost_limit_c=report.boost_limit_c,
                             reserve=report.reserve, readiness=True, ram_only=auth.ram_only is True,
                             disinfection_clear=report.disinfection_clear is True, split_hybrid=auth.split_hybrid is True,
                             curve_request=report.curve_request, last_sync=report.last_sync,
                             settled=report.settled is True, release=report.release is True,
                             rollback=report.rollback is True, retire=auth.retirement is True, editor=editor)
