"""Administrator enrollment for native functions, separate from preference saving."""
from __future__ import annotations

import sqlite3
import time
from dataclasses import replace
from typing import Any
from uuid import uuid4

from . import native_reserve, native_schedule
from .backtest_runner import readiness
from .blueprint_support import installation_source_identity
from .const import DOMAIN
from .engine.native_feature_inventory import FeatureCopy
from .engine.native_heat_plan import _fresh
from .engine.price_shift import tariff_basis
from .native_actions import ORDER, plan
from .native_coordination import coupled
from .native_decisions import finite, forecast
from .native_fleet import Evidence, Port, Services, announcer, holding
from .native_journal import CONSENT_S, digest, encode
from .native_live import Adapter, Editor
from .native_observation import gate as verdict
from .native_observation import at_rest, key_for, observe, settings, source, warm
from .native_profiles import CURVE, GUARD, HOT, MILD, PRICE, ROOM, SCHEDULE, Source, materialize
from .native_provider import Blocked, require
from .native_self_check import STOPS, confirms

# Modes an administrator enrolls separately. Ask needs no unattended mandate per change,
# but the route, reports and readiness are the same as for Act.
ENROLLED = ("act", "ask")

def build(entry: str, name: str, saved: dict[str, Any]) -> FeatureCopy:
    """Reconstruct only from locally validated settings, without accepting target IDs."""
    setting = saved["current"]
    run_mode = setting["mode"]
    require(run_mode in ENROLLED and name in ORDER and name != GUARD, "native_request_required")
    source = Source(entry, saved["sensor"], saved["scope"], None)
    item = materialize(name, source, setting)
    inputs = tuple((k, run_mode if k == "run_mode" else v) for k, v in item.inputs)
    return replace(item, inputs=inputs, instance="native."+name, zone=None)


def efficient_window(live: Evidence, item: FeatureCopy, now: float) -> bool:
    """A fixed rate cannot establish price savings. Require two agreeing heat plans."""
    c = live.conditions
    day = c.day
    house = day.get("house") or {}
    arrival = day.get("delayed_heat_advice") or {}
    active = forecast(day, now, dict(item.inputs))
    slot = c.slot
    return bool(active and slot and not c.veto and not slot.solar_active and slot.peak_clear
                and house.get("ok") is True and house.get("cop") == "measured"
                and arrival.get("measured_cop_only") is True and arrival["modeled_saving"] > 0
                and finite(house.get("saving_kwh")) and house["saving_kwh"] > 0
                and slot.start <= now < slot.end <= active["through"]
                and slot.kind in ("preheat", "coast") and (active["heat_kw"] > 0) == (slot.kind == "preheat")
                and any(a.get("kind") == slot.kind and a.get("start") == slot.start
                        and a.get("end") == slot.end for a in day.get("actions") or []))


class NativeAdapter(Adapter):
    standalone = True

    def __init__(self, runtime: Any, cycle: Any, name: str, saved: dict[str, Any]) -> None:
        self.runtime, self.hass, self.owner = runtime, runtime.hass, runtime.live
        self.cycle, self.name, self.scope = cycle, name, saved["scope"]
        self.item = replace(build(runtime.entry.entry_id, name, saved), zone="main")
        self.config = {}
        self.approval: Any = None
        self.local: set[str] = set()
        self.permit = saved.get("permit")
        self.route_scope = digest(encode([self.scope, self.item.digest, self.item.inputs]))
        self.admitted = False
        self.profile_revision: int | None = None
        # Set while the journal still owns a change: only the return path stays open.
        self.holding = False
        self.forced = False

    def legacy(self, editor: Editor | None) -> str:
        from .control import discover_instances
        route = self.owner.routes[self.name]
        entry = self.runtime.entry
        device = installation_source_identity(self.hass, entry)
        require(device and not any(other.entry_id != entry.entry_id and
                (installation_source_identity(self.hass, other) or (None,))[0] == device[0]
                for other in self.hass.config_entries.async_entries(DOMAIN)), "shared_installation")
        # A failed audit blocks new changes, never the return of one already made.
        require((self.name in self.owner.field.pins or confirms(self, route))
                and (not self.owner.field.audit_failed or self.holding),
                "waiting_for_independent_report")
        require(not editor and not any(info["enabled"] and (entry.entry_id in
                (info["entry_id"], info["source_entry_id"]) or set(route.targets).intersection(info["targets"]))
                for info in discover_instances(self.hass).values()), "competing_owner")
        return "standalone"

    def read(self) -> Evidence:
        """Recheck route, controller, permission and reports at each effect boundary."""
        live = super().read()
        require(self.admitted and (self.forced or (self.approval.is_admin and self.approval.is_active))
                and self.permit and self.permit["binding"] == live.device
                and self.runtime.current() and (not self.runtime.transfer or (
                    self.name == HOT and live.device == self.runtime.water_binding
                    and live.conditions.backend == self.permit.get("tank_backend", "espaltherma_v2")
                    and live.conditions.role == self.permit.get("tank_role", "target"))),
                "authority_changed")
        stopping = bool((self.permit or {})["stopping"])
        rollback = stopping or live.rollback or self.forced or (self.holding and self.owner.field.audit_failed)
        if self.name == PRICE:
            basis = tariff_basis(live.conditions.day)
            rollback = rollback or (self.permit or {}).get("basis", "dynamic") != basis or (
                basis == "fixed" and not efficient_window(live, self.item, time.time()))
        return replace(live, rollback=rollback, stopping=stopping, cleanup=False)


# In charge, with a reason not to change anything at this moment. It is not back on advice.
WAITS = frozenset({"protect_tank_reserve", "scheduled_reheat_overlap", "predicted_comfort_recovery", "hot_water_priority",
                   "heating_schedule", "defrost_rescheduled", "forecast_conflict", "unverified_prediction",
                   "dhw_reserve_required", "dhw_competing_plan", "dhw_absent", "peak_limit"})


def mode(row: dict[str, Any], state: str | None) -> str:
    if row["enrolled"] and not row["stopping"] and row["mode"] in ENROLLED and (state in (
            "monitoring", "learning_paused", "idle", "sending", "waiting_readback", "confirmed",
            "holding", "returning", "already_applied", "ask_pending") or state in WAITS or str(state).startswith("ask:")):
        return str(row["mode"])
    return str(row["effective"])


def grant(runtime: Any, msg: dict[str, Any], user: str) -> dict[str, Any]:
    name = msg["feature"]
    offer = runtime.function_reviews.get(name, {})
    require(offer.get("ticket") and msg.get("ticket") == offer["ticket"]
            and offer["revision"] == msg["revision"] and time.monotonic() < offer["until"]
            and runtime.current(), "stale_proposal")
    # The review is up to half an hour old. Recheck what may have claimed the route since.
    require(not runtime.transfer and not runtime.function_ports and name not in runtime.live.adapters,
            "competing_owner")
    targets = set(offer.get("targets") or ())
    routes = runtime.live.routes
    for other in set(routes) | set(runtime.enrolled):
        peer = routes.get(other)
        require(other == name or not (other in runtime.live.adapters or other in runtime.enrolled) or not (
            (peer and targets.intersection(peer.targets)) or coupled(name, other)), "resource_in_use")
    return dict(binding=offer["binding"], user=user, stopping=False, basis=offer.get("basis", "dynamic"))


def review_guard(runtime: Any, cycle: Any, saved: dict[str, Any]) -> str:
    """The native guard inhibits starts only. It never switches external automations."""
    stamp = runtime.tracker.coordinator.data.last_sample_ts
    learning = cycle.attributes["automation"].get("curve_learning")
    valid = type(stamp) in (float, int) and 0 <= time.time()-stamp <= 120 and type(learning) is bool
    if not valid or learning:
        runtime.clear_since = None
    elif runtime.clear_since is None:
        runtime.clear_since = stamp
    if not saved.get("permit"):
        require(valid, "waiting_for_learning_state")
        return "awaiting_consent"
    runtime.guard_pause = runtime.clear_since is None or stamp <= runtime.clear_since
    return "learning_paused" if runtime.guard_pause else "monitoring"


async def qualify(adapter: NativeAdapter, live: Evidence, info: dict[str, Any], values: dict[str, Any]) -> None:
    runtime, name = adapter.runtime, adapter.name
    c = live.conditions
    now = time.time()
    # Neither the evidence nor the permission needs a heating run. The change itself does (#1766).
    auto = adapter.cycle.attributes.get("automation") or {}
    seen = at_rest(c.frame, auto)
    permitted = live.permitted or (name != HOT and seen is not c.frame and _fresh(seen, now))
    if name != CURVE:
        controls = adapter.cycle.attributes["controls"]
        route = runtime.live.routes.get(name)
        if route and route.reviewed:
            key = {"offset": "lwt_offset", "target": "dhw_target", "performance": "dhw", "switch": "dhw_boost", "schedule": "dhw", "climate": "room_climate"}[route.role]
            if name in (ROOM, MILD):
                key = "room_climate"
            controls = {**controls, route.backend: {key: route.targets[0], "write_budget": route.budget}}
        check = readiness(runtime.hass, runtime.tracker.coordinator, controls)[MILD if name == SCHEDULE else name]
        basis = tariff_basis(c.day) if name == PRICE else "dynamic"
        info["basis"] = basis
        fixed = basis == "fixed"
        eligible = basis == "dynamic" or (fixed and efficient_window(live, adapter.item, now))
        steps = plan(adapter.item, replace(c, frame=seen), now)
        direction = 0
        if steps and eligible:
            first = steps[0]
            direction = -1 if (str(first.after) == "off" and name != MILD) or (
                isinstance(first.after, (int, float)) and first.after < first.before) else 1
        elif permitted and not live.permitted:
            direction = warm(name, auto, values)
        progress: dict[str, Any] = {"backtest": bool(check["backtest"]), "ready": bool(check["complete"])}
        days, scored = await runtime.hass.async_add_executor_job(
            observe, runtime.journal, source(runtime, adapter.cycle), now, c.frame.observed, direction, 0,
            permitted and (eligible or fixed) and not live.rollback, key_for(name, c.day), progress, settings(values))
        gate = verdict(runtime.tracker.coordinator, name, check, values, days, scored, progress, eligible=eligible,
                       setpoint=c.frame.target_c)
        info.update(gate, progress=progress)
        # Advice days and the shadow score are entry gates. Once enrolled, advice is no
        # longer recorded, so they cannot age out an administrator's mandate.
        latched = bool(adapter.permit) and set(gate["reasons"]) <= {"advise_days", "shadow_score"}
        same = not adapter.permit or adapter.permit.get("basis", "dynamic") == basis
        require((same and eligible and (gate["allowed"] or latched)) or live.rollback or (adapter.permit and adapter.permit["stopping"]),
                "peak_limit" if c.veto == "peak_limit" else "readiness_required")
    # Permission to stop heating may be given at any moment. The stop still waits for a safe one (#1671).
    require(((permitted or name in STOPS) and live.reserve >= 2*len(c.targets) + int(dict(adapter.item.inputs).get("min_write_budget", 0)))
            or adapter.permit, "not_ready" if not live.slow or c.role != "schedule"
            else "quota_unknown" if native_schedule.left(adapter.hass, c.targets[0], c.frame.observed) is None else "write_reserve")


async def prepare(runtime: Any, cycle: Any, archive: dict[str, Any], view: dict[str, Any],
                  ports: dict[str, Port], errors: dict[str, str], busy: bool) -> None:
    """Stage verified routes. Never expose a preference alone as an executable port."""
    previous = runtime.function_reviews.copy()
    runtime.function_reviews.clear()
    runtime.native_water_candidate = None
    rows = view["profiles"]
    runtime.enrolled = {name for name in ORDER if (archive.get(name) or {}).get("permit")}
    try:
        held = await runtime.hass.async_add_executor_job(holding, runtime.journal)
    except (Blocked, OSError, ValueError, KeyError, TypeError, sqlite3.Error):
        # Unknown ownership: keep every enrolled return path open, never a forward one.
        held = dict.fromkeys(ORDER, True)
    for name in ORDER:
        saved = archive.get(name)
        if not saved or saved["original"] or saved["current"]["mode"] not in ENROLLED:
            continue
        permit = saved.get("permit")
        # Stop and an open change keep the return path; ownership checks block new changes only.
        retain = bool(permit) and name != GUARD and (permit["stopping"] or held.get(name, False))
        info: dict[str, Any] = {"revision": view["revision"]}
        runtime.function_reviews[name] = info
        try:
            require(not rows[name]["reason"] and saved["scope"] == rows[name]["scope"], "binding_changed")
            if name == GUARD:
                errors[name] = review_guard(runtime, cycle, saved)
                info["binding"] = saved["scope"]
            else:
                require(not busy and name not in ports, "competing_owner")
                require(not held.get(name, False) or permit, "recovery_required")
                adapter = NativeAdapter(runtime, cycle, name, saved)
                adapter.profile_revision = view["revision"]
                adapter.holding = retain
                # This checklist is informational. A diagnostic failure cannot change admission.
                from .native_routes import route_options
                try:
                    info["route_options"] = route_options(runtime.hass, runtime.entry, cycle, adapter.item,
                            adapter.route_scope, runtime.tracker.coordinator, adapter.local,
                            pinned=bool(permit or name in runtime.live.field.sources))
                except (ValueError, KeyError, TypeError, AttributeError, IndexError, OverflowError):
                    info["route_options"] = []
                if permit and name in STOPS:
                    if reserve := native_reserve.offer(adapter, view["revision"]):
                        info["reserve"] = reserve
                    if await native_reserve.follow(adapter, view["revision"]):
                        errors[name], runtime.dirty = "monitoring", True
                        continue
                live = Adapter.read(adapter)
                route = runtime.live.routes[name]
                info.update(binding=live.device, targets=route.targets, sensors=route.sensors)
                try:
                    require(not any(other != name and (other in runtime.live.adapters or
                            (archive.get(other) or {}).get("permit")) and (set(route.targets).intersection(peer.targets)
                            or coupled(name, other)) for other, peer in runtime.live.routes.items()),
                            "resource_in_use")
                    await qualify(adapter, live, info, rows[name]["values"])
                    if permit:
                        admin = await runtime.hass.auth.async_get_user(permit["user"])
                        require(admin and admin.is_admin and admin.is_active, "owner_lost")
                        adapter.approval = admin
                except Blocked:
                    if not retain:
                        raise
                    adapter.forced = True
                if permit:
                    adapter.admitted = True
                    adapter.read()
                    port = Services(runtime.hass, adapter.read, adapter.edit, adapter.offer, adapter.notice_offer,
                                    announcer(runtime))
                    runtime.live.adapters[name] = port
                    ports[name] = port
                    if (name == HOT and not retain and not adapter.forced and not live.rollback
                            and route.role in ("target", "switch", "performance")
                            and dict(adapter.item.inputs).get("strategy") == "extra"
                            and not dict(adapter.item.inputs).get("learned_water")):
                        runtime.native_water_candidate = dict(source="native", automation=adapter.item.instance,
                            entity=route.targets[0], method=route.role, route_binding=route.binding,
                            scope=adapter.scope, profile_revision=view["revision"], mode=live.mode)
                        if route.role in ("switch", "performance"):
                            runtime.native_water_candidate["boost_limit_c"] = live.conditions.boost_limit_c
                    continue
                require(not live.rollback and not runtime.inhibit, "protected")
                errors[name] = "awaiting_consent"
            if not permit:
                old = previous.get(name, {})
                if old.get("basis") == info.get("basis") and old.get("binding") == info["binding"] and old.get("revision") == view["revision"] and time.monotonic() < old.get("until", 0):
                    info.update(ticket=old["ticket"], until=old["until"])
                else:
                    info.update(ticket=uuid4().hex, until=time.monotonic()+CONSENT_S)
        except Blocked as error:
            errors[name] = str(error)
        except (ValueError, KeyError, TypeError, AttributeError, IndexError):
            errors[name] = "incomplete_evidence"
