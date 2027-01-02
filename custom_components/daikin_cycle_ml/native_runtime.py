"""One HA entry's native lifecycle. Discovery never enrolls hardware."""
from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any
from uuid import uuid4

from homeassistant.components.automation import EVENT_AUTOMATION_RELOADED
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_state_report_event,
)
from homeassistant.helpers.start import async_at_started

from . import (
    native_action_log,
    native_autoconnect,
    native_background,
    native_decisions,
    native_enrollment,
    native_notice,
    native_observation,
    native_room_night,
    native_schedule,
    native_self_check,
    native_standalone,
    native_trim_self,
    native_witness,
)
from . import native_profiles as profiles
from .engine import trim_advice_cooldown
from .engine.native_feature_advice import Opportunity, comparison, learning_changes
from .engine.native_feature_inventory import FeatureCopy, inventory
from .engine.native_heat_plan import Frame, Horizon, review_horizon, room_advice
from .native_autonomy import Autonomous, drive
from .native_coordination import water_pair, water_priority, water_turn
from .native_execution import FEATURE
from .native_feedback import SensorCommission
from .native_field import Report
from .native_fleet import PREFIX, Port, obligations, sweep
from .native_journal import Journal, Record, encode
from .native_live import Live, Qualification
from .native_managed import ConfigurationOwner
from .native_migration import Editor, Transfer
from .native_notification_center import NotificationCenter
from .native_planning import horizon, opportunities
from .native_provider import Blocked, Provider, require
from .native_quiet import local_minute
from .native_room_plan import comparison as room_comparison
from .native_room_plan import room_planned
from .native_room_plan import shown as room_plan_shown
from .native_routes import room_learned, room_setpoint
from .native_trim_discovery import InstalledTrim
from .storage.migration import _per_entry_db_path

_LOGGER = logging.getLogger(__name__)
LOCK_RETRY_S = 2.0
ROOM_NIGHT_PROOF_SIGNAL = "daikin_cycle_ml_room_night_proof_{}"


def _night_disabled(archive: dict[str, Any], rows: dict[str, Any], night: Any, status: dict[str, Any]) -> bool:
    """Only an explicitly disabled schedule under current room authority qualifies."""
    key = profiles.ROOM
    room = rows[key]
    current = (archive.get(key) or {}).get("current") or {}
    return (
        night is None and room.get("enrolled") is True and not room.get("reason")
        and room.get("effective") in ("advise", "act") and not room.get("stopping")
        and current.get("mode") == "act" and status["function_modes"].get(key) == "act"
        and key not in status["paused_functions"] and key not in status["stopping_functions"]
        and status.get("recovery_pending") is False
        and (current.get("values") or {}).get("night_hours") == "off"
        and room["values"].get("night_hours") == "off"
    )


def locked(error: BaseException) -> bool:
    """Another connection is writing the DCM database. That passes in moments."""
    return isinstance(error, sqlite3.OperationalError) and (getattr(error, "sqlite_errorcode", 0) or 0) & 0xFF in (
        sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)


def _feedback(sample: Any, binding: str) -> dict[str, int]:
    if sample and sample.report.authority.binding == binding:
        return dict(sample_age=int(time.time()-sample.report.measured), report_budget=sample.report.reserve)
    return {}


def _installed(root: Path, entry: str, sensor: str, instances: dict[str, dict[str, Any]]) -> tuple[FeatureCopy, ...]:
    """Read only fixed official paths. Never render templates from a capture."""
    result = []
    guards: list[FeatureCopy] = []
    for name, info in instances.items():
        path = f"daikin_cycle_ml/{info['blueprint']}.yaml"
        file = root / info["domain"] / path
        if file.resolve() != file or not file.is_file():
            continue
        with file.open("rb") as stream:
            raw = stream.read(262145)
        item = inventory(entry, name, path, raw, info["enabled"], json.loads(encode(info["inputs"])))
        if item is not None:
            info["pinned_artifact"] = raw
            if item.feature == "learning_phase_guard":
                guards.append(item)
                continue
            refs = frozenset((key, ref) for key, ref in item.references if
                             (key == "dcm_sensor" and ref == sensor) or
                             info.get("confirmed_refs", {}).get(key) == ref or
                             (key in ("offset_entity", "esp_target_entity", "control_entity", "climate_entity")
                              and ref == info["target"] and info["target_unique_entry"] == entry))
            associated = item.associate(entry, "main", refs)
            if associated is not None:
                result.append(associated)
    # Resolve guard membership only against verified local automations.
    local = {item.instance for item in result}
    for guard in guards:
        refs = frozenset((key, ref) for key, ref in guard.references if
                         (key == "dcm_sensor" and ref == sensor) or (key == "automations" and ref in local))
        associated = guard.associate(entry, "main", refs)
        if associated is not None:
            result.append(associated)
    return tuple(result)


def _advice(frame: Frame, items: tuple[FeatureCopy, ...], now: float, blocked: frozenset[str],
            signals: dict[str, Opportunity], horizon: Horizon | None) -> dict[str, Any]:
    selected = tuple(i for i in items if i.instance not in blocked)
    result: dict[str, Any] = {"room": room_advice(frame, selected, now)}
    for item in selected:
        if item.feature == "learning_phase_guard":
            running = frozenset(i.instance for i in selected if i.enabled)
            result["learning_pause_count"] = len(learning_changes(
                frame, item, now, running=running, paused_here=frozenset(), settled=False))
        slot = signals.get(item.instance)
        if slot and sum(i.enabled and i.feature == item.feature for i in items) == 1:
            value = comparison(frame, item, slot, now)
            if value is not None:
                result[item.feature] = value
    if horizon is not None and horizon.frame == frame and horizon.copies == items:
        live = replace(horizon, blocked_instances=horizon.blocked_instances | blocked)
        review = review_horizon(live, now)
        action = review.current(live, now)
        if action is not None:
            result["next"] = {"kind": action.kind, "start": action.start, "end": action.end}
        result["joint"] = review.reason
    return result


class NativeRuntime:
    """A load generation owns its own callbacks. Recovered records grant no permission."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, tracker: Any) -> None:
        self.hass, self.entry, self.tracker = hass, entry, tracker
        # Only installation adapters with independent role evidence may register.
        # No HA setting, blueprint input or dashboard request can populate this map.
        self.function_reviews: dict[str, dict[str, Any]] = {}
        self.guard_pause = False
        self.reserve_clock: dict[str, dict[str, float]] = {}
        self.reserve_offers: dict[str, dict[str, Any]] = {}
        self.rest_proposals: dict[str, str] = {}
        self.supervised = dict.fromkeys(native_self_check.FUNCTIONS, time.time())
        self.reserved = False
        self.water_binding = self.water_sensor = self.water_target = ""
        self.water_first = False
        self.trim_checked = time.time()
        self.enrolled: set[str] = set()
        self.native_water_candidate: dict[str, Any] | None = None
        self.clear_since: float | None = None
        self.anchor = ""
        self.native_gate: dict[str, Any] = {}
        self.trim_backend = ""
        self.offset_requested: bool | None = None     # unknown until the saved functions are read
        self.live = Live()
        self.function_ports: dict[str, Port] = {}
        self.generation = uuid4().hex
        self.offer = ("", "", 0.0)
        self.journal = Journal(hass, _per_entry_db_path(hass, entry.entry_id), entry.entry_id)
        self.lock: asyncio.Lock = hass.data.setdefault("daikin_cycle_ml.native_lock", asyncio.Lock())
        self.provider: Provider | None = None
        self.transfer: Transfer | None = None
        self.status: dict[str, Any] = {"mode": "off", "phase": "starting"}
        self.task: asyncio.Task[None] | None = None
        self.unsubscribe: Callable[[], None] | None = None
        self.migration: str | None = None
        self.ownership = "unclaimed"
        self.stopped = self.dirty = self.inhibit = False
        self._night_revision = 0
        self.notifications = NotificationCenter(self)
        # The advice log lacks a durable profile binding. Do not recover a hold
        # from a previous HA load or another installation/clock generation.
        self._trim_advice: trim_advice_cooldown.Advice | None = None
        self._trim_advice_pending: trim_advice_cooldown.Advice | None = None

    @callback
    def field_report(self, name: str, report: Report, owner: ConfigurationOwner | None = None) -> None:
        """Trusted installation input. Never accept device attestations through HA state or a card."""
        if name in self.live.routes:
            self.live.proofs.pop(self.live.routes[name].binding, None)
        try:
            self.live.field.receive(self, name, report, owner)
        finally:
            self.schedule()

    @callback
    def field_evidence(self, generation: str, proof: Qualification) -> None:
        """Receive a reviewed role from the installation backend for this load only."""
        if not self.current() or generation != self.generation:
            raise Blocked("installation_changed")
        self.live.certify(proof)
        self.schedule()

    @callback
    def detach(self) -> None:
        self.provider = self.transfer = None
        if self.unsubscribe:
            self.unsubscribe()
            self.unsubscribe = None

    @callback
    def commission(self, site: SensorCommission, editor: Editor | None = None) -> None:
        """Attach independently verified evidence for this load only."""
        def attached() -> bool:
            from .control import discover_instances

            selected = site.selection()
            inventory = discover_instances(self.hass)
            original = inventory.get(selected.automation_id, {})
            aliases = original.get("targets", {selected.target})
            return (self.current() and self.transfer is transfer
                    and selected.automation_id not in self.tracker.blocked()
                    and (not original or (original["target_unique_entry"] == self.entry.entry_id
                                          and original["target"] == selected.target))
                    and not any(i["enabled"] and name != selected.automation_id and i["targets"] & aliases
                                for name, i in inventory.items()))

        if self.stopped or site.hass is not self.hass:
            raise ValueError("Invalid native entry")
        if self.unsubscribe:
            self.unsubscribe()
        if isinstance(site.authority, Autonomous):
            changed = async_track_state_change_event(self.hass, [site.sensor], site.authority.changed)
            writer = self.hass.bus.async_listen(EVENT_CALL_SERVICE, site.authority.writer)

            def unsubscribe() -> None:
                changed()
                writer()

            self.unsubscribe = unsubscribe
        else:
            self.unsubscribe = async_track_state_change_event(self.hass, [site.sensor], self.schedule)
        if isinstance(site.authority, Provider):
            previous = self.unsubscribe
            reported = async_track_state_report_event(self.hass, [site.sensor], site.authority.reported)

            def remove_all() -> None:
                previous()
                reported()

            self.unsubscribe = remove_all
        transfer = Transfer(self.hass, self.journal, attached, site, editor)
        self.transfer = transfer
        self.schedule()

    def current(self) -> bool:
        return (not self.stopped and self.hass.is_running and self.entry.state is ConfigEntryState.LOADED
                and self.tracker is getattr(self.entry.runtime_data, "control", None))

    @callback
    def _publish_night_proof(self) -> None:
        """Update only this entry's existing Control sensor on proof transitions."""
        async_dispatcher_send(self.hass, ROOM_NIGHT_PROOF_SIGNAL.format(self.entry.entry_id))

    @callback
    def invalidate_night_disabled(self, *, publish: bool = True) -> None:
        """A changed authority cannot retain the previous scan's confirmation."""
        self._night_revision += 1
        if self.status.get("room_night_disabled") is True:
            self.status = {**self.status, "room_night_disabled": False, "room_night_confirmed_at": None}
            if publish:
                self._publish_night_proof()

    @callback
    def stop(self) -> None:
        self.invalidate_night_disabled()
        self.stopped = True
        self.native_water_candidate = None
        from .native_p1p2_receipts import close

        close(self)
        self.notifications.close()
        for name in tuple(self.live.field.listeners):
            self.live.field.detach(name)
        self.live = Live()
        self.function_ports.clear()
        self.detach()

    @callback
    def schedule(self, event: Any = None) -> None:
        if self.current():
            data = getattr(event, "data", None)
            if data is not None:
                before, after = data.get("old_state"), data.get("new_state")
                if (before is None or after is None or after.state in ("unknown", "unavailable")
                        or any(before.attributes.get(k) != after.attributes.get(k)
                               for k in ("configured_entry_id", "entity_map", "controls"))):
                    self.invalidate_night_disabled()
            if profiles.ROOM in self.notifications.pauses.active(time.time()) or self.inhibit:
                self.invalidate_night_disabled()
            self.dirty = True
            if self.task is None or self.task.done():
                self.task = self.entry.async_create_background_task(self.hass, self.refresh(), "Native control review")

    async def refresh(self) -> None:
        retry = True
        async with self.lock:
            while self.dirty and self.current():
                self.dirty = False
                error_name, busy = None, False
                night_revision = self._night_revision
                try:
                    await self.notifications.load()         # a pause must hold in the first scan after a restart
                    status = await self.scan()
                except Exception as error:
                    self.invalidate_night_disabled()
                    busy = locked(error)
                    # DB loss, cancellation of a device call or ambiguous ownership
                    # must never enable a second writer or leak private configuration.
                    error_name = type(error).__name__
                    if isinstance(error, sqlite3.Error):
                        error_name += f" code={getattr(error, 'sqlite_errorcode', None)}"
                    status = {"mode": "off", "phase": "recovery_required"}

                # The config entry starts unloading before HA cancels its tasks.
                # A completed scan from that old generation owns no publication.
                if not self.current():
                    return
                if busy and retry:
                    # Another part of DCM was writing. Every command is stored before it is sent,
                    # so one new scan after a moment is as safe as the next scheduled one.
                    retry, self.dirty = False, True
                    self.live.finish({})
                    self.function_reviews.clear()
                    await asyncio.sleep(LOCK_RETRY_S)
                    continue
                lost = "functions" not in status
                if await native_trim_self.rescue(self):
                    self.dirty = True
                if not self.current():
                    return
                for name in (*native_self_check.FUNCTIONS, profiles.HOT):
                    if await native_self_check.rescue(self, "lost" if lost else str(status["functions"].get(name)), name):
                        self.dirty = True
                    if not self.current():
                        return
                if lost or status.get("settings_status") == "recovery":
                    self.native_water_candidate = None
                    # An interrupted scan cannot carry approval into another pass.
                    # Preserve declines and durable obligations for reconciliation.
                    self.live.finish({})
                    self.function_reviews.clear()
                    # Do not advertise a revoked offer as pending. Keep
                    # durable command/readback and handback states visible.
                    for name, result in status.get("functions", {}).items():
                        if result == "ask_pending":
                            status["functions"][name] = "readiness_required"
                            status.get("function_modes", {}).pop(name, None)
                if error_name is not None and self.status["phase"] != "recovery_required":
                    _LOGGER.warning("Native control paused for recovery (%s)", error_name)
                if not lost and status.get("settings_status") != "recovery":
                    self._trim_advice = self._trim_advice_pending
                if status.get("room_night_disabled") is True and (
                        night_revision != self._night_revision or status.get("settings_status") != "ready"):
                    status.update(room_night_disabled=False, room_night_confirmed_at=None)
                night_changed = ((self.status.get("room_night_disabled") is True)
                                 != (status.get("room_night_disabled") is True))
                self.status = status
                if night_changed:
                    self._publish_night_proof()
                self.ownership = native_notice.report(self.hass, self.entry.entry_id, self.ownership, status)
                # The logbook keeps every action. The settings only decide what is delivered.
                day = getattr(self.tracker.coordinator, "day_plan", None) or {}
                await self.notifications.refresh(status, day)

    async def inventory(self, cycle: Any) -> tuple[tuple[FeatureCopy, ...], dict[str, Any]]:
        from .control import discover_instances

        discovered = discover_instances(self.hass)
        instances = {name: info for name, info in discovered.items()
                     if info["source_entry_id"] == self.entry.entry_id
                     and info["inputs"].get("dcm_sensor") == cycle.entity_id
                     and getattr(self.hass.data[info["domain"]].get_entity(name), "referenced_blueprint", None)
                     == f"daikin_cycle_ml/{info['blueprint']}.yaml"}
        confirmed = profiles.references(self.hass, self.entry, cycle)
        for key, instance in instances.items():
            instance["confirmed_refs"] = confirmed
            instance["competing"] = profiles.competing(key, discovered)
        items = await self.hass.async_add_executor_job(
            _installed, Path(self.hass.config.path("blueprints")), self.entry.entry_id, cycle.entity_id, instances)
        return items, instances

    async def preferences(self, request: dict[str, Any]) -> dict[str, Any]:
        from .planner_automation import _cycle_states

        if request.get("action") != "read_profiles":
            self.invalidate_night_disabled()
        cycles = _cycle_states(self.hass)
        cycle = cycles.get(self.entry.entry_id)
        if not cycle or not self.current():
            raise Blocked("no_verified_source")
        items, instances = await self.inventory(cycle)
        require(self.current(), "no_verified_source")
        if request.get("feature") == FEATURE:
            row = await self.journal.read()
            require(self.current(), "no_verified_source")
            if row and row.native and (row.autonomy or row.command):
                raise Blocked("stop_unattended_first")
            self.anchor = ""
        view, enabled = await profiles.update(self.journal, cycle, items, instances, request, active=self.current)
        self.schedule()
        profile = view["profiles"][FEATURE]
        if profile["mode"] in ("ask", "act") and self.status.get("mode") == profile["mode"] and self.anchor:
            profile["effective"] = profile["mode"]
        profiles.trim_device(profile, self.anchor)
        for key, info in self.function_reviews.items():
            current = view["profiles"][key]
            if current["enrolled"] and request.get("action") in ("save_profile", "undo_profile"):
                info["revision"] = view["revision"]     # the same permission goes on with the new values (#1915)
            if info["revision"] == view["revision"]:
                current["function"] = dict(info, state=self.status.get("functions", {}).get(key))
                current["effective"] = native_enrollment.mode(current, current["function"]["state"])
                route = self.live.routes.get(key)
                if route:
                    current["function"].update(backend=route.backend, targets=route.targets, sensors=route.sensors,
                                               operation=route.role)
                    current["function"].update(_feedback(self.live.field.samples.get(key), route.binding))
                current["function"]["preferred_backend"] = current["values"].get("backend", "auto")
                current["function"]["preferred_operation"] = current["values"].get("method",
                                                                            current["values"].get("control_mode", "auto"))
        # Private, request-scoped inventory. Never put registry IDs or readings in public history.
        from .native_pairing import CHOICES, review_candidates

        if request.get("action") == "read_profiles":
            view["adjustments"] = {}
            view["phases"] = await self.hass.async_add_executor_job(obligations, self.journal, view["adjustments"])
        view["connections"] = {route: review_candidates(self.hass, self.entry, route) for route in CHOICES}
        view["controls"] = cycle.attributes.get("controls") or {}
        view["versions"] = {item.feature: item.version for item in items}
        view["functionAct"] = 1
        view["ownership"] = native_notice.ownership(self.status)
        view["review"] = self.evaluate(cycles, cycle, enabled, native=True,
                                       trim_scope=trim_advice_cooldown.advice_scope(profile))["advisory"] if enabled else {}
        return view

    async def scan(self) -> dict[str, Any]:
        self._trim_advice_pending = self._trim_advice
        from .native_pairing import display_connections, load_reviews
        from .planner_automation import _cycle_states, async_trim_inventory

        await load_reviews(self.hass)
        from .native_p1p2_receipts import synchronize

        await synchronize(self)
        self.live.configure_notification_ask(True)   # the logbook has every request; the settings decide what is delivered
        if self.live.field.pins:
            from .native_device import refresh
            await refresh(self)
        row = await self.journal.read()
        status: dict[str, Any] = {"mode": "off", "phase": "recovery_required" if row else "no_source"}
        cycles = _cycle_states(self.hass)
        cycle = cycles.get(self.entry.entry_id)
        from .const import MODEL_CHOICES, VERSION
        model = self.entry.data.get("model")
        status["catalog_model"] = str(model).upper() if model in MODEL_CHOICES else None
        status["integration_version"] = VERSION
        status["planner_api"] = 1
        status["field_api"] = 1
        status["commissioning"] = {"state": "blocked", "reason": "unverified_source"}
        if cycle is None:
            return status
        night_source = profiles.installation(self.hass, self.entry, cycle)
        await native_schedule.prepare(self)
        await native_autoconnect.connect(self)
        items, instances = await self.inventory(cycle)
        status["features"] = sorted(i.feature for i in items)
        status["unverified"] = len(instances) - len(items)
        transfer = self.transfer
        self.water_binding = self.water_sensor = self.water_target = ""
        self.water_first = False
        if row and row.native:
            stored: dict[str, Any] = {}
            snapshot, _ = await profiles.update(self.journal, cycle, items, instances, {}, archive=stored)
            self.reserved = any(key != profiles.GUARD and data.get("permit") for key, data in stored.items())
            self.water_binding = water_pair(stored, cycle.attributes.get("controls") or {})
            if self.water_binding:
                self.water_target = stored[profiles.HOT]["permit"].get("tank_target", "")
                self.water_sensor = stored[profiles.HOT]["permit"]["feedback"]
                phases = await self.hass.async_add_executor_job(obligations, self.journal)
                from .dhw_one_off import DhwOneOff
                queue = getattr(getattr(self.tracker.coordinator, "dhw_tank", None), "one_off", None)
                manual_water = queue.native_signal(time.time()) if isinstance(queue, DhwOneOff) else None
                self.water_first = water_priority(phases.get(profiles.HOT, ""), cycle.attributes["automation"], manual_water)
            if stored.get(profiles.GUARD, {}).get("permit"):
                native_enrollment.review_guard(self, cycle, stored[profiles.GUARD])
            profile = snapshot["profiles"][FEATURE]
            try:
                row = await native_standalone.prepare(self, cycle, profile, row, status)
            except Blocked as error:
                status.update(reason=str(error))
            if row and native_standalone.retired(row, profile):
                # The native profile no longer asks for Act and nothing is
                # outstanding: an installed legacy trim may take the slot.
                capture = await async_trim_inventory(self.hass, cycles, cycle, None)
                if isinstance(capture, InstalledTrim) and self.current():
                    original = encode(dict(entity=capture.source.automation_id, enabled=capture.source.enabled,
                                           config=capture.original, artifact=capture.source.blueprint.decode()))
                    row = await self.journal.advance(row, "shadow", original=original, route="", mode="off")
        elif (row is None and any(i.feature == FEATURE for i in items)) or (
                row and not row.removed and row.phase != "deleting"):
            capture = await async_trim_inventory(self.hass, cycles, cycle, None)
            if isinstance(capture, InstalledTrim) and self.current():
                original = encode(dict(entity=capture.source.automation_id, enabled=capture.source.enabled,
                                       config=capture.original, artifact=capture.source.blueprint.decode()))
                if row is None:
                    row = await self.journal.advance(Record(self.entry.entry_id, original), "shadow")
                elif row.original != encode(dict(json.loads(original), enabled=json.loads(row.original)["enabled"])):
                    return status
            elif row:
                return status
        if not self.current():
            return status
        if self.hass.states.get(cycle.entity_id) is not cycle:
            # A routine sensor update during this scan proves nothing about
            # ownership. Keep the published status and scan the newer state.
            self.dirty = True
            self.invalidate_night_disabled()
            return dict(self.status)
        status["phase"] = "monitoring"
        if row:
            previous = row
            if row.autonomy:
                before = row.phase
                try:
                    row = await drive(self, row, status)
                except Blocked as error:
                    status.update(reason=str(error), autonomous="blocked")
                if row.phase != before:
                    self.dirty = True
            elif transfer and transfer is self.transfer:
                before = row.phase
                row = await transfer.advance(row)
                # Re-read storage, inventory and authority between transitions. A
                # pending observation without progress must yield to the event loop.
                if row.phase != before:
                    self.dirty = True
                if transfer.owns(row):
                    status["mode"] = row.mode
            if previous.phase == "returning" and row.phase == "active" and FEATURE in self.live.field.pins:
                from .native_acceptance import completed
                await completed(self, previous)
            status["phase"] = row.phase
            status["commissioning"] = native_background.report(self, row, status)
            status["recovery_pending"] = bool(row.command or (row.phase == "active" and status["mode"] == "off") or row.phase not in ("shadow", "restored", "active"))
            status["qualification"] = "unverified" if not self.transfer else "requires_current_evidence"
            if row.autonomy:
                status["qualification"] = "background" if json.loads(row.autonomy).get("automatic") else "commissioned_act"
        if items:
            status.update(self.evaluate(cycles, cycle, items))
        # Run the advisory pass after equipment obligations. It cannot grant or revoke a handoff.
        night_revision = self._night_revision
        status.update(room_night_disabled=False, room_night_confirmed_at=None)
        try:
            archive: dict[str, Any] = {}
            view, enabled = await profiles.update(self.journal, cycle, items, instances, {}, archive=archive)
            rows = view["profiles"]
            self.offset_requested = profiles.offset_requested(rows)
            if not row and rows[FEATURE]["source"] == "native" and rows[FEATURE]["effective"] == "advise":
                try:
                    if await native_standalone.prepare(self, cycle, rows[FEATURE], None, status):
                        self.dirty = True
                except Blocked as error:
                    status["commissioning"] = native_background.blocked_check(error)
            manual = self.function_ports.copy()
            ports = manual.copy()
            self.live.follow.waiting = await self.hass.async_add_executor_job(native_witness.load, self.journal, PREFIX)
            errors = self.live.review(self, cycle, archive, rows, {i.instance for i in items}, ports)
            self.guard_pause = bool(archive.get(profiles.GUARD, {}).get("permit"))
            if row and row.native and not row.autonomy and not row.command and row.phase == "restored":
                self.inhibit = False
            self.reserved = any(key != profiles.GUARD and data.get("permit") for key, data in archive.items())
            paired = water_turn(row, self.water_binding, manual, ports)
            busy = bool(self.transfer or (row and row.autonomy) or manual)
            await native_enrollment.prepare(self, cycle, archive, view, ports, errors, busy and not paired)
            async def run_fleet() -> dict[str, str]:
                return await sweep(self.journal, rows, ports, time.time(),
                                   lambda: self.current() and self.function_ports == manual and not self.inhibit
                                   and ((not self.transfer and not (row and row.autonomy)) or (paired and set(ports) <= {profiles.HOT})))

            from .dhw_one_off import DhwOneOff
            queue = getattr(getattr(self.tracker.coordinator, "dhw_tank", None), "one_off", None)
            if isinstance(queue, DhwOneOff) and (queue.row.get("source") == "native" or (
                    profiles.HOT in ports and rows[profiles.HOT]["source"] == "native")):
                outcomes = await queue.native_sweep(self.journal, run_fleet)
            else:
                outcomes = await run_fleet()
            outcomes.update(errors)
            native_schedule.after(self, outcomes.get(profiles.HOT, ""))
            if any(rows[k]["stopping"] and value == "confirmed" for k, value in outcomes.items()):
                self.dirty = True
            self.live.finish(outcomes)
            self.live.notify(self.hass, self.entry.entry_id, outcomes)
            status["cleanup_pending"] = self.live.cleanup.copy()
            changes: dict[str, Any] = {}
            status["migration_phases"] = await self.hass.async_add_executor_job(obligations, self.journal, changes)
            status["function_feedback"] = native_self_check.feedback(self.hass, self.live.routes, changes)
            status["functions"] = {k: "ask_pending" if v.startswith("ask:") else v for k, v in outcomes.items()}
            status["function_modes"] = {k: native_enrollment.mode(row_info, outcomes.get(k))
                                        for k, row_info in rows.items() if k != FEATURE and
                                        (k in self.function_reviews or row_info["effective"] == "advise")}
            night = native_room_night.update(self, rows, status["function_modes"], cycle.attributes["automation"])
            auto = native_room_night.lowered_auto(cycle.attributes["automation"], self.tracker.coordinator)
            status["trim_advice"] = rows[FEATURE]["effective"] == "advise"
            status["function_backends"] = profiles.display_backends(
                rows, self.function_reviews, self.live.routes, self.anchor)
            status["function_connections"] = display_connections(self.hass, self.entry, rows)
            self.notifications.actions = native_action_log.actions(
                changes, status["function_feedback"], status["function_backends"], auto, self.tracker.coordinator)
            self.notifications.auto = auto
            if self.trim_backend and rows[FEATURE]["effective"] == "advise":     # the route Comfort Trim would use
                status["function_backends"].setdefault(FEATURE, self.trim_backend)
            status["unsuitable_functions"] = {k: v["unsuitable"] for k, v in rows.items() if v.get("unsuitable")}
            status["requested_modes"] = {k: v["mode"] for k, v in rows.items() if v["source"] == "native"}
            # No target, sensor, binding, enrollment ticket or user identifiers.
            status["function_progress"] = {
                k: {field: review[field] for field in ("advise_days", "need_days", "progress")}
                for k, review in self.function_reviews.items() if "progress" in review
            }
            status["paused_functions"] = {k: until for k, until in self.notifications.pauses.active(time.time()).items()
                                          if k in outcomes}
            status["stopping_functions"] = [k for k, value in rows.items() if value.get("stopping")]
            deferred = {k: v["reason"] for k, v in rows.items() if v["reason"]}
            imported = sum(v["source"] == "imported" for v in rows.values())
            state = "deferred" if deferred else "imported" if imported else "ready"
            status["preferences"] = {"revision": view["revision"], "imported": imported, "deferred": deferred}
            trim_scope = trim_advice_cooldown.advice_scope(rows[FEATURE])
            if not trim_scope:
                self._trim_advice_pending = None
            self.rest_proposals = {}
            if enabled:
                status["native_advice"] = self.evaluate(
                    cycles, cycle, enabled, native=True, trim_scope=trim_scope,
                    capture_trim=True)["advisory"]["coordination"]
                status["native_advice"]["room_night"] = night
                if rows[profiles.PRICE]["effective"] == "advise":
                    result = status["native_advice"]
                    scope = rows[profiles.PRICE]["scope"] + str(view["revision"])
                    snap = self.tracker.coordinator.data
                    result["observations"] = await self.hass.async_add_executor_job(
                        profiles.score, self.journal, scope, time.time(), snap.last_sample_ts,
                        cycle.attributes["automation"].get("room_c"), result.get("forecast"),
                        result["decisions"][profiles.PRICE] in ("review_price_window", "no_opportunity")
                        and result["priority"] in ("keep_native", profiles.PRICE))
            await native_observation.record(self, cycle, rows, status)
            # The flag is evidence from the entire successful current pass,
            # never from a partial/reused scan or an unrelated sensor report.
            if (self.hass.states.get(cycle.entity_id) is not cycle
                    or profiles.installation(self.hass, self.entry, cycle) != night_source):
                self.dirty = True
                self.invalidate_night_disabled()
            elif (state == "ready" and self.current() and night_revision == self._night_revision
                    and _night_disabled(archive, rows, night, status)):
                status.update(room_night_disabled=True, room_night_confirmed_at=time.time())
        except (ValueError, KeyError, TypeError, AttributeError, OSError, sqlite3.Error) as error:
            if locked(error):
                raise                           # refresh() tries once more
            state = "recovery"
            self.invalidate_night_disabled()
            if state != self.migration:
                _LOGGER.warning("Native settings paused for recovery (%s)", type(error).__name__)
        profiles.notice(self.hass, self.entry.entry_id, self.migration, state)
        self.migration = status["settings_status"] = state
        return status

    def evaluate(self, cycles: dict[str, Any], cycle: Any, items: tuple[FeatureCopy, ...], *,
                 native: bool = False, trim_scope: str | None = None, capture_trim: bool = False) -> dict[str, Any]:
        from .plan_builder import _joint_heat_reason

        now = time.time()
        coordinator = self.tracker.coordinator
        auto = cycle.attributes["automation"]
        snap = coordinator.data
        day = getattr(coordinator, "day_plan", None) or {}
        manual = any(now - change["ts"] <= 1800 for change in self.tracker.state["changes"])
        frame = Frame(self.entry.entry_id, "main", int(cycle.last_updated.timestamp()*1000),
                      int(day.get("now") or cycle.last_updated.timestamp()), snap.last_sample_ts,
                      auto.get("room_c"), auto.get("outdoor_c"), auto.get("running"), auto.get("run_min"),
                      auto.get("defrost"), auto.get("curve_learning"), manual,
                      auto.get("safe_to_adjust") is True and not self.tracker.state.get("held"), room_setpoint(auto),
                      room_learned(coordinator), local_minute(now), planned=room_planned(coordinator, items, now))
        room = next((dict(item.inputs) for item in items if item.feature == profiles.ROOM and item.enabled), None)
        if room is not None:
            lead = native_room_night.frame_lead(self.tracker, room, frame, now)
            frame = replace(frame, night_cold=native_room_night.cold_latched(self.tracker, room, frame.outdoor_c, now),
                            night_lead=lead, night_active=native_room_night.active_at(self.tracker, room, now, lead))
        blocked = frozenset(self.tracker.blocked())
        reason = _joint_heat_reason(coordinator, now)
        forecast = None
        if reason == "joint_model_unverified":
            model = self.transfer.site.delivery(frame, now) if self.transfer else None
            forecast = horizon(self.hass, coordinator, frame, items, now, model)
        lines = (getattr(coordinator, "energy_setup", None) or {}).get("lines") or {}
        signals = opportunities(self.hass, cycles, cycle, items, battery_clear=not lines.get("battery"),
                                solar_clear=native_decisions.fits_limit(day, usage := getattr(coordinator, "solar_plan", None)),
                                price_clear=native_decisions.fits_limit(day, usage, measured=True))
        result = _advice(frame, items, now, blocked, signals, forecast)
        result.setdefault("joint", reason)
        if native:
            water = (getattr(coordinator, "dhw_usage", None) or {}).get("comfort_plan") or {}
            hybrid = getattr(coordinator, "hybrid_cost_now", None) or {}
            curve = profiles.curve_values(self.hass, cycle, cycles, now)
            result["coordination"] = native_decisions.review(
                frame, now, items, blocked, result, auto, day, water, hybrid, curve, reason,
                bool(self.tracker.state.get("held")), trim_scope=trim_scope, previous_trim=self._trim_advice)
            coordinated = result["coordination"]
            seen = native_observation.at_rest(frame, auto, bool(self.tracker.state.get("held")))
            # Evidence for permission only: never shown as advice, never sent.
            self.rest_proposals = {} if seen is frame else {k: v for k, v in native_decisions.review(
                seen, now, items, blocked, _advice(seen, items, now, blocked, signals, forecast), auto, day, water,
                hybrid, curve, reason)["decisions"].items() if k != profiles.HOT}
            coordinated["room_stop"] = stop = native_decisions.room_stop(frame, items, auto)
            if stop and coordinator.room_targets and (compared := room_comparison(coordinator, now)):
                stop["compared"] = compared
            if stop and room and stop.get("planned"):
                stop.update(room_plan_shown(coordinator, now, room["min_on_minutes"] * 60, room["min_off_minutes"] * 60))
            if profiles.ROOM in coordinated["decisions"] and not blocked:
                known = {**auto, "mode": "idle"} if auto.get("mode") == "unknown" else auto     # as in frame_for
                demand = native_decisions.idle_room(frame, now, items, known, snap, bool(self.tracker.state.get("held")))
                if demand is not None:
                    coordinated["decisions"][profiles.ROOM] = demand
                    if demand == "consider_start":
                        coordinated["priority"] = profiles.ROOM
            if capture_trim:
                self._trim_advice_pending = trim_advice_cooldown.remember(
                    self._trim_advice, trim_scope, now, frame.observed, coordinated, auto)
        return {"advisory": result, "blocked": sum(i.instance in blocked for i in items)}


def watch(hass: HomeAssistant, entry: ConfigEntry, tracker: Any) -> None:
    from . import native_retirement
    runtime = NativeRuntime(hass, entry, tracker)
    tracker.native = runtime
    native_retirement.watch(runtime)
    entry.async_on_unload(runtime.stop)
    entry.async_on_unload(async_at_started(hass, runtime.schedule))
    entry.async_on_unload(hass.bus.async_listen(EVENT_AUTOMATION_RELOADED, runtime.schedule))
