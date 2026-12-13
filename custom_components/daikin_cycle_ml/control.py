"""#574: who controls the heat pump (Home Assistant side).

- ``daikin_cycle_ml.report_action``: an official blueprint reports every
  write (and every pause, refused write, ...) right after it makes it.
- A service-call listener records a write a person makes in Home Assistant
  to a control entity (``context.user_id`` is set).
- A state listener on the control entities records a change that no
  blueprint reported and no person made in Home Assistant: from outside
  Home Assistant (the Daikin app, the controller) or another automation.
- Every 30 min the room temperature and its target are sampled.

All of it lives in a Store per config entry (``engine/control_tracker``
holds the logic), so the blueprints need no helpers: the cooldown, the
last curve sync and what the learning guard paused survive a restart.
"""
from __future__ import annotations

import logging
import time
from collections.abc import Mapping
from datetime import timedelta
from functools import partial
from typing import Any

import voluptuous as vol

from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import (
    Context,
    Event,
    EventStateChangedData,
    HomeAssistant,
    ServiceCall,
    State,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.storage import Store

from .const import DOMAIN, VERSION
from .engine import blueprint_tuning as bt
from .engine import control_tracker as ct

_LOGGER = logging.getLogger(__name__)

SERVICE_REPORT_ACTION = "report_action"
SERVICE_SET_ACTIVE = "set_blueprint_active"
STORE_VERSION = 1
SAVE_DELAY_S = 10
CONTROL_DOMAINS = frozenset({"number", "climate", "select", "switch", "input_boolean", "water_heater"})
# roles of blueprint_support.detect_controls whose writes are watched
WATCHED_ROLES = ("lwt_offset", "lwt_offset_climate", "lwt_absolute", "room_climate", "quiet_mode",
                 "heat_pump_switch", "lwt_target", "power_limit",
                 "curve_1_00", "curve_1_01", "curve_1_02", "curve_1_03")
_UNSET = ("unknown", "unavailable", "")

SCHEMA_REPORT = vol.Schema({
    vol.Required("automation"): cv.string,
    vol.Required("blueprint"): cv.string,
    vol.Optional("version", default=""): cv.string,
    vol.Optional("kind", default="step"): vol.In(ct.KINDS),
    vol.Optional("entity"): vol.Any(None, cv.string),
    vol.Optional("old"): vol.Any(None, vol.Coerce(float), cv.string),
    vol.Optional("new"): vol.Any(None, vol.Coerce(float), cv.string),
    vol.Optional("reason", default=""): vol.Any(None, cv.string),
    vol.Optional("cooldown_h"): vol.Any(None, vol.Coerce(float)),
    vol.Optional("target"): vol.Any(None, vol.Coerce(float)),
    vol.Optional("at_limit", default=False): cv.boolean,
    vol.Optional("paused"): vol.Any(None, cv.entity_ids),
    vol.Optional("source"): vol.Any(None, vol.In(ct.STEP_SOURCES)),
    vol.Optional("entry_id"): cv.string,
})


SCHEMA_SET_ACTIVE = vol.Schema({
    vol.Required("automation"): cv.entity_id,
    vol.Required("active"): cv.boolean,
    vol.Optional("turn_off_conflicting", default=True): cv.boolean,
    vol.Optional("confirmed_conflicts"): cv.entity_ids,
    vol.Optional("entry_id"): cv.string,
})



def _target(bp: str, inputs: Mapping[str, Any], controls: Mapping[str, Any]) -> Any:
    """Resolve the same primary control target as the official writing blueprints."""
    p1p2 = controls.get("p1p2") or {}
    onecta = controls.get("onecta") or {}
    room = onecta.get("room_climate") or p1p2.get("room_climate")
    if bp == "damped_lwt_comfort_trim":
        backend = inputs.get("backend", "auto")
        if backend == "auto":
            backend = (controls.get("backends") or ["none"])[0]
        if backend == "espaltherma_v2":
            return inputs.get("esp_target_entity") or None
        return inputs.get("offset_entity") or (controls.get(backend) or {}).get("lwt_offset")
    if bp == "room_temp_climate_start_stop":
        if inputs.get("control_mode") == "switch":
            return inputs.get("switch_entity") or p1p2.get("heat_pump_switch")
        return inputs.get("climate_entity") or room
    if bp == "mild_weather_turnover_guard":
        method = inputs.get("method", "auto")
        if method == "auto":
            quiet_ok = ((controls.get("p1p2_writes") or {}).get("quiet_mode") or "yes") in ("yes", "maybe")
            method = "quiet_mode" if p1p2.get("quiet_mode") and quiet_ok else "climate" if room else "notify"
        if method == "notify":
            return None
        targets = {"quiet_mode": p1p2.get("quiet_mode"), "switch": p1p2.get("heat_pump_switch"),
                   "climate": room, "power_limit": (controls.get("espaltherma_v2") or {}).get("power_limit")}
        return inputs.get("control_entity") or targets.get(method)
    return None


def _offset_aliases(controls: Mapping[str, Any]) -> set[str]:
    """The known bridge climate and number surfaces for one water offset (#605)."""
    return {str(ent) for backend in ("p1p2", "onecta")
            for role, ent in (controls.get(backend) or {}).items() if ent
            and role in ("lwt_offset", "lwt_offset_climate")}


def discover_instances(hass: HomeAssistant) -> dict[str, dict[str, Any]]:
    """Resolve official blueprint instances to their entry and known actuator aliases."""
    out: dict[str, dict[str, Any]] = {}
    sensors: dict[str, Mapping[str, Any]] = {
        st.entity_id: st.attributes for st in hass.states.async_all("sensor")
        if "entity_map" in st.attributes and "automation" in st.attributes}
    # These are the same selectors the YAML templates use, including the first
    # matching sensor when no explicit input was supplied.
    default_sensor = next(iter(sensors), "")
    aliases: list[set[str]] = []
    units: dict[str, set[str]] = {}
    for attrs in sensors.values():
        controls = attrs.get("controls") or {}
        entry = attrs.get("configured_entry_id")
        if entry:
            aliases.append(_offset_aliases(controls))
            for backend in ("p1p2", "onecta", "espaltherma_v2"):
                for role, entity in (controls.get(backend) or {}).items():
                    if role in WATCHED_ROLES and entity:
                        units.setdefault(entity, set()).add(entry)
    for domain in ("automation", "script"):
        comp = hass.data.get(domain)
        for ent in list(getattr(comp, "entities", None) or ()):
            path = str(getattr(ent, "referenced_blueprint", None) or "")
            name = path.rsplit("/", 1)[-1].removesuffix(".yaml")
            if name not in ct.BLUEPRINT_ROLES:
                continue
            st = hass.states.get(ent.entity_id)
            enabled = st is not None and (domain == "script" or st.state == "on")
            raw = getattr(ent, "raw_config", None)
            use = raw.get("use_blueprint") if isinstance(raw, Mapping) else None
            raw_inputs = use.get("input") if isinstance(use, Mapping) else None
            inputs = dict(raw_inputs) if isinstance(raw_inputs, Mapping) else {}
            attrs = sensors.get(inputs.get("dcm_sensor") or default_sensor, {})
            target = _target(name, inputs, attrs.get("controls") or {})
            targets = {target}.union(*(a for a in aliases if target in a)) if target else set()
            physical_units = units.get(target) or set()
            entry_id = attrs.get("configured_entry_id")
            unit_id = next(iter(physical_units)) if len(physical_units) == 1 else (
                entry_id if entry_id in physical_units else None)
            live = hass.states.get(target) if target else None
            out[ent.entity_id] = {"blueprint": name, "domain": domain, "enabled": enabled,
                                  "since": st.last_changed.timestamp() if st is not None else None,
                                  "inputs": inputs, "entry_id": unit_id,
                                  "target": target, "targets": targets,
                                  "target_changed_ts": live.last_changed.timestamp() if live is not None and live.state not in _UNSET else None}
    return out

def value_of(st: State | None) -> str | None:
    """The value a blueprint writes: state, plus the target of a climate."""
    if st is None or st.state in _UNSET:
        return None
    if st.domain == "climate":
        return f"{st.state}/{st.attributes.get('temperature')}"
    return st.state


def target_appeared(old: State | None, new: State | None) -> bool:
    """#636: a climate whose target was not known (the P1/P2 bridge
    reconnecting: "heat/None") getting it back is not a change."""
    return (old is not None and new is not None and old.domain == "climate"
            and old.state == new.state and old.attributes.get("temperature") is None
            and new.attributes.get("temperature") is not None)


def old_value(st: State | None, key: str | None) -> Any:
    """#605: the old value of what a call sets: a climate's temperature for
    a set_temperature call, not "heat/-2.0" next to a plain -3."""
    if st is not None and key is not None and key in st.attributes:
        return st.attributes.get(key)
    return value_of(st)



def _confirm_hold(hold: dict[str, Any], st: State | None) -> None:
    """Bind a hold to the state transition caused by the reporting automation."""
    if st is None or hold["entity"] != st.entity_id or hold.get("changed_ts") is not None:
        return
    context_id = hold["context_id"]
    if context_id not in (st.context.id, st.context.parent_id) or st.context.user_id is not None:
        return
    expected = hold["value"]
    if st.state == str(expected) or (ct._num(expected) is not None and ct._num(st.state) == ct._num(expected)):
        hold["changed_ts"] = st.last_changed.timestamp()


def _call_entities(data: Any) -> list[str]:
    ids = (data or {}).get("entity_id")
    if isinstance(ids, str):
        return [i.strip() for i in ids.split(",") if i.strip()]
    return [str(i) for i in ids] if isinstance(ids, (list, tuple)) else []


class ControlTracker:
    """One per config entry; set as coordinator.control."""

    def __init__(self, hass: HomeAssistant, coordinator: Any, entry_id: str) -> None:
        self.hass = hass
        self.coordinator = coordinator
        self.entry_id = entry_id
        self.state: dict[str, Any] = ct.new_state()
        self._store: Store[dict[str, Any]] = Store(hass, STORE_VERSION, f"{DOMAIN}.control_{entry_id}")
        self._unsubs: list[Any] = []
        self._state_unsub: Any = None
        self._watched: frozenset[str] = frozenset()

    # ---------- lifecycle ----------

    async def async_setup(self) -> None:
        try:
            self.state = ct.normalize(await self._store.async_load())
        except (OSError, ValueError):   # a broken store must not stop the integration
            _LOGGER.warning("control store unreadable, starting empty", exc_info=True)
            self.state = ct.new_state()
        self._unsubs.append(self.hass.bus.async_listen(
            EVENT_CALL_SERVICE, self._on_call, event_filter=self._call_filter))
        self._unsubs.append(async_track_time_interval(
            self.hass, self._on_interval, timedelta(seconds=ct.ROOM_EVERY_S),
            cancel_on_shutdown=True))
        self.refresh_watch()

    async def async_unload(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self._state_unsub is not None:
            self._state_unsub()
            self._state_unsub = None
        await self._store.async_save(self.state)

    def _save(self) -> None:
        self._store.async_delay_save(lambda: self.state, SAVE_DELAY_S)

    # ---------- what is watched ----------

    def watched_entities(self) -> frozenset[str]:
        from .blueprint_support import controls_cached
        ents = {entity for ctrl in ct.active_controllers(self.state, time.time()).values()
                for entity in ctrl.get("entities") or ()}
        entry = getattr(self.coordinator, "entry", None)
        roles: dict[str, str] = {}
        if entry is not None:
            ctl = controls_cached(self.hass, entry)
            for backend in ("p1p2", "onecta", "espaltherma_v2"):
                for role, ent in (ctl.get(backend) or {}).items():
                    if role in WATCHED_ROLES:
                        ents.add(ent)
                        # #605: two entities of one role (bridge climate and
                        # number offset) report the same write
                        roles[ent] = "lwt_offset" if role == "lwt_offset_climate" else role
        if roles != self.state.get("entity_roles"):
            self.state["entity_roles"] = roles
        return frozenset(e for e in ents if e.split(".", 1)[0] in CONTROL_DOMAINS)

    def refresh_watch(self) -> None:
        ents = self.watched_entities()
        if ents == self._watched and (self._state_unsub is not None or not ents):
            return
        if self._state_unsub is not None:
            self._state_unsub()
            self._state_unsub = None
        self._watched = ents
        if ents:
            self._state_unsub = async_track_state_change_event(self.hass, sorted(ents), self._on_state)

    # ---------- listeners ----------

    @callback
    def _call_filter(self, event_data: Any) -> bool:
        return str(event_data.get("domain")) in CONTROL_DOMAINS

    @callback
    def _on_call(self, event: Event[Any]) -> None:
        user = event.context.user_id
        if not user:
            return
        for ent in _call_entities(event.data.get("service_data")):
            if ent in self._watched:
                st = self.hass.states.get(ent)
                data = dict(event.data.get("service_data") or {})
                data.pop("entity_id", None)
                key = next(iter(data), None)
                new = data[key] if key is not None else event.data.get("service")
                ct.record_change(self.state, now=time.time(), entity=ent,
                                 old=old_value(st, key), new=new, by="user", user_id=user,
                                 context_id=event.context.id)
                self._save()

    @callback
    def _on_state(self, event: Event[EventStateChangedData]) -> None:
        old_st, new_st = event.data["old_state"], event.data["new_state"]
        old, new = value_of(old_st), value_of(new_st)
        if old is None or new is None or old == new or target_appeared(old_st, new_st):
            return
        for ctrl in self.state["controllers"].values():
            if hold := ctrl.get("hold"):
                _confirm_hold(hold, new_st)
        user = event.context.user_id
        if user:      # the call listener has it (and its value)
            return
        ent = event.data["entity_id"]
        roles: Mapping[str, str] = self.state.get("entity_roles") or {}
        # #636: the second entity of a role catching up with the first one
        # (Onecta's number after the P1/P2 bridge, however late) is a readback
        siblings = {e: value_of(self.hass.states.get(e)) for e in roles if e != ent}
        by = "readback" if ct.matches_sibling(roles, ent, new, siblings) else "pending"
        ct.record_change(self.state, now=time.time(), entity=ent, old=old, new=new, by=by,
                         context_id=event.context.id, parent_id=event.context.parent_id)
        self._save()

    async def _on_interval(self, _now: Any = None) -> None:
        self.sample_room()
        self.refresh_watch()
        self.tune()

    def tune(self) -> None:
        """#625: widen the settings of an automation that keeps reversing
        itself, relax them after two quiet weeks."""
        now = time.time()
        rooms = list(self.state.get("rooms") or [])
        hunting: dict[str, str] = {}
        for auto, ctrl in ct.active_controllers(self.state, now).items():
            v = ct.verdict(ctrl, rooms, now)
            if v["verdict"] == "act" and v["reason"] in ("hunting", "flapping"):
                hunting[auto] = str(ctrl.get("blueprint") or "")
        if bt.tune(self.state, now, hunting):
            self._save()

    def sample_room(self) -> None:
        from .blueprint_support import live_flags
        snap = getattr(self.coordinator, "data", None)
        if snap is None:
            return
        live = live_flags(snap, self.coordinator)
        target = live.get("room_setpoint_c")
        for ctrl in ct.active_controllers(self.state, time.time()).values():
            if ctrl.get("target") is not None:
                target = ctrl["target"]
                break
        if ct.record_room(self.state, time.time(), live.get("room_c"), target):
            self._save()

    # ---------- service + read side ----------

    def report(self, data: dict[str, Any], context: Context | None = None) -> dict[str, Any]:
        now = time.time()
        action = ct.record_action(
            self.state, now=now, automation=data["automation"], blueprint=data["blueprint"],
            version=data.get("version", ""), kind=data.get("kind", "step"),
            entity=data.get("entity"), old=data.get("old"), new=data.get("new"),
            reason=data.get("reason") or "", cooldown_h=data.get("cooldown_h"),
            target=data.get("target"), at_limit=bool(data.get("at_limit")),
            paused=data.get("paused"), source=data.get("source"),
            context_id=context.id if context is not None else None)
        ctrl = self.state["controllers"][data["automation"]]
        if action["kind"] in ("hold", "stop"):
            ctrl.pop("hold", None)
            if context is not None and action["entity"] and action["new"] is not None:
                hold: dict[str, Any] = {"entity": action["entity"], "context_id": context.id,
                                        "value": action["new"]}
                _confirm_hold(hold, self.hass.states.get(action["entity"]))
                ctrl["hold"] = hold
        elif action["kind"] in ("release", "start"):
            ctrl.pop("hold", None)
        if data["blueprint"] == "damped_lwt_comfort_trim" and action["kind"] == "step":
            self._shadow_step(now, data)
        self._save()
        self.refresh_watch()
        return {"recorded": True, "kind": action["kind"],
                **ct.verdict(ctrl, list(self.state.get("rooms") or []), now)}

    def _advice(self) -> dict[str, Any]:
        """#596: the forecast trim advice (empty when it is off)."""
        adv = getattr(self.coordinator, "lwt_trim_advice", None)
        return dict(adv) if isinstance(adv, dict) and adv.get("enabled") else {}

    def _shadow_step(self, now: float, data: Mapping[str, Any]) -> None:
        """#596: log the advice next to the step the comfort trim took."""
        adv = self._advice()
        if not adv:
            return
        err = adv.get("room_error_k")
        if err is None:
            from .blueprint_support import live_flags
            snap = getattr(self.coordinator, "data", None)
            live = live_flags(snap, self.coordinator) if snap is not None else {}
            room, target = ct._num(live.get("room_c")), ct._num(data.get("target"))
            err = target - room if room is not None and target is not None else None
        ct.record_shadow(self.state, now=now, old=data.get("old"), new=data.get("new"),
                         advice=adv.get("state"), room_error_k=err, source=data.get("source"))

    def summary(self) -> dict[str, Any]:
        hl = getattr(self.coordinator, "_heat_loss", None) or {}
        opts = getattr(self.coordinator, "options", None) or {}
        now = time.time()
        inst = discover_instances(self.hass)
        out = ct.summary(self.state, now, opts, hl.get("turnover_c"), inst)
        # #625: per automation the house settings (wider after hunting), whether
        # it reads them itself, and what differs; the blueprints this release ships
        versions = {a: c.get("version") for a, c in (self.state.get("controllers") or {}).items()}
        per = bt.per_automation(out["suggestions"], self.state.get("tuning") or {}, inst, versions)
        out["tuned"] = {a: p["values"] for a, p in per.items()}
        for auto, row in out["blueprints"].items():
            if auto in per:
                row.update(house=per[auto]["house"], level=per[auto]["level"], sync=per[auto]["sync"])
        out["blueprint_catalog"] = bt.catalog(f"v{VERSION}")
        entry = getattr(self.coordinator, "entry", None)
        if entry is not None:
            from .blueprint_support import controls_cached
            # #629 / #666: room thermostat control (trim has less effect) / fixed setpoint (cannot work)
            out["unit_control"] = controls_cached(self.hass, entry).get("unit_control")
        adv = self._advice()
        if adv:
            # #596: the trim controller shows the shadow advice and its drivers
            brief = {k: adv.get(k) for k in ("state", "drivers", "reason_unknown", "held_by",
                                              "window_h", "confidence", "shadow", "mode")}
            for ctrl in out["controllers"].values():
                if ctrl.get("role") == "lwt_offset":
                    ctrl["advice"] = brief
            out["shadow"] = ct.shadow_summary(self.state, now)
        return out

    def blocked(self) -> list[str]:
        """Blueprint instances that may not write now (another one has control)."""
        arb = ct.arbitrate(discover_instances(self.hass), self.state.get("controllers") or {})
        return sorted(a for a, r in arb.items() if r["reason"] in ("exclusive", "deferred"))

    async def async_set_active(self, automation: str, active: bool, turn_off_conflicting: bool,
                               confirmed_conflicts: list[str] | None = None) -> dict[str, Any]:
        """Turn a blueprint instance on or off; on: optionally turn off what conflicts."""
        inst = discover_instances(self.hass)
        if automation not in inst:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="not_a_blueprint",
                                         translation_placeholders={"entity": automation})
        if inst[automation]["domain"] != "automation":
            return {"changed": [], "turned_off": [], "note": "scripts run on demand"}
        conflicts = ct.to_turn_off(inst, automation) if active else []
        off = [k for k in conflicts if turn_off_conflicting
               and (confirmed_conflicts is None or k in confirmed_conflicts)]
        if off:
            await self.hass.services.async_call("automation", "turn_off", {"entity_id": off},
                                                blocking=True)
        await self.hass.services.async_call("automation", "turn_on" if active else "turn_off",
                                            {"entity_id": automation}, blocking=True)
        return {"changed": [automation], "turned_off": off,
                "blocked_by": [k for k in conflicts if k not in off]}

    def alerts(self) -> tuple[dict[str, bool], dict[str, dict[str, Any]]]:
        states, ctx = ct.alert_states(self.state, time.time(), discover_instances(self.hass))
        hunt = ctx.get("blueprint_hunting")
        if hunt:
            # #625: the settings it now gets (wider than before it hunted)
            t = (self.state.get("tuning") or {}).get(hunt["automation"]) or {}
            if t.get("level"):
                hl = getattr(self.coordinator, "_heat_loss", None) or {}
                base = ct.suggestions(getattr(self.coordinator, "options", None) or {}, hl.get("turnover_c"))
                bp = str(hunt.get("blueprint") or "")
                hunt["tuned_values"] = bt.describe(bp, bt.tuned(base, bp, int(t["level"])))
        return states, ctx


def tracker_of(coordinator: Any) -> ControlTracker | None:
    t = getattr(coordinator, "control", None)
    return t if isinstance(t, ControlTracker) else None


def control_summary(coordinator: Any) -> dict[str, Any]:
    t = tracker_of(coordinator)
    return t.summary() if t is not None else {}


def control_alerts(coordinator: Any) -> tuple[dict[str, bool], dict[str, dict[str, Any]]]:
    t = tracker_of(coordinator)
    if t is None:
        return {"blueprint_manual_change": False, "blueprint_hunting": False}, {}
    return t.alerts()


async def async_setup_control(hass: HomeAssistant, coordinator: Any, entry_id: str) -> ControlTracker:
    tracker = ControlTracker(hass, coordinator, entry_id)
    await tracker.async_setup()
    coordinator.control = tracker
    return tracker


async def _handle_report(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    from .services import _resolve_optional_coordinator
    coord = _resolve_optional_coordinator(hass, call.data.get("entry_id"))
    tracker = tracker_of(coord)
    if tracker is None:
        return {"recorded": False}
    return tracker.report(dict(call.data), call.context)


async def _handle_set_active(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    from .services import _resolve_optional_coordinator
    coord = _resolve_optional_coordinator(hass, call.data.get("entry_id"))
    tracker = tracker_of(coord)
    if tracker is None:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_entry")
    return await tracker.async_set_active(call.data["automation"], call.data["active"],
                                          call.data["turn_off_conflicting"], call.data.get("confirmed_conflicts"))


def async_register_control_service(hass: HomeAssistant) -> None:
    hass.services.async_register(DOMAIN, SERVICE_REPORT_ACTION, partial(_handle_report, hass),
                                 schema=SCHEMA_REPORT, supports_response=SupportsResponse.OPTIONAL)
    hass.services.async_register(DOMAIN, SERVICE_SET_ACTIVE, partial(_handle_set_active, hass),
                                 schema=SCHEMA_SET_ACTIVE, supports_response=SupportsResponse.OPTIONAL)
