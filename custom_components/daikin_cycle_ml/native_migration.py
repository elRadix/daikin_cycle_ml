"""Recoverable handoff of one verified Comfort Trim installation."""
from __future__ import annotations

import json
from collections.abc import Callable
from typing import Protocol

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .engine.native_trim_preferences import TrimPreview, TrimSelection, TrimSource, preview_trim, native_preview
from .loaded_blueprint import original_inputs
from .engine.native_heat_plan import Frame
from .native_planning import Delivery
from .emhass_shared import permits
from .native_execution import Evidence, Execution, Request, admitted, route_id
from .native_journal import Journal, Record, encode, digest


class Commission(Evidence, Protocol):
    """Independent field evidence and rollout authority. No default enrollment."""

    def delivery(self, frame: Frame, now: float) -> Delivery | None: ...
    def selection(self) -> TrimSelection: ...
    def authorized(self, row: Record) -> bool: ...
    def request(self) -> Request | None: ...
    def rollback(self) -> bool: ...


class Editor(Protocol):
    """A supported durable editor must compare the exact original on each effect."""

    def removable(self, row: Record) -> bool: ...
    def absent(self, row: Record) -> bool: ...
    async def remove_disabled(self, row: Record) -> None: ...
    async def recreate_disabled(self, row: Record) -> None: ...


class Transfer:
    """Advance one verified boundary at a time. Never replay a pending effect."""

    def __init__(self, hass: HomeAssistant, journal: Journal, current: Callable[[], bool],
                 site: Commission, editor: Editor | None = None) -> None:
        self.hass, self.journal, self.current = hass, journal, current
        self.site, self.editor = site, editor

    def _legacy(self, row: Record) -> str:
        data = json.loads(row.original)
        if row.native:
            return "native"
        name = data["entity"]
        state = self.hass.states.get(name)
        entity = self.hass.data["automation"].get_entity(name)
        if entity is None:
            return "absent" if self.editor and self.editor.absent(row) else "unknown"
        original = data["config"]
        use = original["use_blueprint"]
        if (state is None or state.attributes.get("id") != original["id"]
                or state.attributes.get("current") != 0
                or encode(original_inputs(entity, use["path"])) != encode(use.get("input", {}))):
            return "unknown"
        return state.state

    def _valid(self, row: Record, plan: TrimPreview) -> bool:
        selected = plan.selection
        target = er.async_get(self.hass).async_get(selected.target)
        endpoint = selected.binding.endpoint
        state = self.hass.states.get(selected.target)
        prefs = {p.spec.name: p.value for p in plan.preferences}
        return bool(not selected.verified_references and not any(prefs[k] for k in ("house_settings", "follow_advice"))
                    and (row.native or not prefs["follow_room_setpoint"])
                    and state and state.state not in ("unknown", "unavailable")
                    and (endpoint.backend, state.domain) in {("p1p2", "climate"), ("onecta", "number"),
                                                            ("espaltherma_v2", "number")}
                    and endpoint.device_id and endpoint.config_entry_id and self.current() and self.site.authorized(row) is True and self.site.selection() == selected
                    and target and target.disabled_by is None and target.id == endpoint.registry_id
                    and target.config_entry_id == endpoint.config_entry_id and target.device_id == endpoint.device_id
                    and endpoint.channel == target.entity_id)

    def _ready(self, plan: TrimPreview) -> bool:
        request = self.site.request()
        return (not self.site.rollback() and request is not None
                and admitted(plan, request, self.site.select(), self.site.now())
                and permits(self.hass, plan.selection.entry_id, request.proposal.requested.magnitude - request.proposal.prior.value.magnitude))

    async def _toggle(self, row: Record, plan: TrimPreview, *, enable: bool) -> Record:
        pending = await self.journal.advance(row, "enabling" if enable else "disabling", route=route_id(plan))
        if (enable or self._ready(plan)) and self._valid(pending, plan) and self._legacy(pending) == ("off" if enable else "on"):
            await self.hass.services.async_call("automation", "turn_on" if enable else "turn_off",
                                                {"entity_id": plan.selection.automation_id}, blocking=True)
        return pending

    def _plan(self, row: Record) -> TrimPreview | None:
        data = json.loads(row.original)
        if row.native:
            inputs = data["inputs"]
            plan = native_preview(inputs, self.site.selection(), data["entity"], digest(row.original))
        else:
            use = data["config"]["use_blueprint"]
            inputs = use.get("input", {})
            source = TrimSource(data["entity"], data["enabled"], use["path"], data["artifact"].encode(), inputs)
            plan = preview_trim((source,), self.site.selection())
        if (not isinstance(plan, TrimPreview) or not plan.previously_enabled or plan.version != "1.9.3"
                or plan.selection.entry_id != row.entry or not plan.requested_mode
                or plan.requested_mode.value not in ("ask", "act")
                or inputs.get("run_mode") != plan.requested_mode.value
                or (row.route and route_id(plan) != row.route) or not self._valid(row, plan)):
            return None
        return plan

    def owns(self, row: Record) -> bool:
        return (row.phase in ("active", "sending", "returning", "held") and self._plan(row) is not None
                and self._legacy(row) == ("native" if row.native else "absent" if row.removed else "off"))

    async def advance(self, row: Record) -> Record:
        plan = self._plan(row)
        if plan is None or plan.requested_mode is None:
            return row
        phase, legacy = row.phase, self._legacy(row)
        save = self.journal.advance
        back = self.site.rollback()
        if phase == "shadow" and legacy == "on" and not back:
            if not self._ready(plan):
                return row
            return await self._toggle(row, plan, enable=False)
        if phase == "disabling" and legacy == "off":
            return await save(row, "disabled")
        if phase == "enabling" and legacy == "on":
            return await save(row, "restored")
        if phase == "deleting" and legacy == "absent":
            return await save(row, "active", removed=True)
        if phase == "recreating" and legacy == "off":
            return await save(row, "fenced", removed=False)
        if row.native and phase == "shadow" and not back and self._ready(plan):
            return await save(row, "active", route=route_id(plan), mode=plan.requested_mode.value)
        expected = "native" if row.native else "absent" if row.removed else "off"
        if legacy != expected:
            return row
        if phase == "fenced":
            if row.native:
                return await save(row, "restored", mode="off")
            if row.removed and self.editor:
                pending = await save(row, "recreating")
                if self._valid(pending, plan) and self._legacy(pending) == "absent":
                    await self.editor.recreate_disabled(pending)
                return pending
            return await self._toggle(row, plan, enable=True)
        if back and phase in ("active", "disabled"):
            return await save(row, "fenced", mode="off")
        if phase == "disabled":
            return await save(row, "active", mode=plan.requested_mode.value)

        def owner() -> bool:
            return (self._valid(row, plan) and self._legacy(row) == expected
                    and (phase != "active" or not self.site.rollback()))

        execution = Execution(self.hass, self.journal, plan, self.site, owner)
        if phase in ("sending", "held", "returning"):
            return await execution.reconcile(row)
        if phase == "active":
            if not row.native and not row.removed and self.editor and self.editor.removable(row):
                pending = await save(row, "deleting")
                if owner() and self.editor.removable(pending) and not self.site.rollback():
                    await self.editor.remove_disabled(pending)
                return pending
            request = self.site.request()
            if request is not None:
                return await execution.start(row, request)
        return row
