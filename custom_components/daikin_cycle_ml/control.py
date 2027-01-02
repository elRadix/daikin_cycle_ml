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

import asyncio
import logging
import time
from collections.abc import Callable, Mapping
from datetime import timedelta, tzinfo
from functools import partial
from typing import Any, cast

import voluptuous as vol

from homeassistant.const import EVENT_CALL_SERVICE, EVENT_HOMEASSISTANT_STOP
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
from homeassistant.exceptions import (
    HomeAssistantError,
    ServiceNotFound,
    ServiceValidationError,
    Unauthorized,
)
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.storage import Store

from . import advice_ask, backtest_runner
from . import dhw_actuator as da
from .access import require_admin_if_user, require_control_if_user
from .const import CONF_HEATING_SYSTEM, CONF_ROOM_SETPOINT_ENTITY, DOMAIN, MODE_DHW, MODE_HEATING
from .engine import advice as adv
from .engine import backtest as _replay
from .engine import blueprint_trial as _trial
from .engine import blueprint_tuning as bt
from .engine import control_budget as cb
from .engine import control_hold as ch
from .engine import control_tracker as ct
from .engine import readiness as rd
from .engine import trim_arrival_shadow as tas
from .engine import trim_response as tr
from .loaded_blueprint import original_inputs
from .native_runtime import NativeRuntime
from .native_retirement import registered

_LOGGER = logging.getLogger(__name__)

SERVICE_REPORT_ACTION = "report_action"
SERVICE_SET_ACTIVE = "set_blueprint_active"
SERVICE_RELEASE = "release_control"
SERVICE_DHW_WRITE = "write_dhw_control"
SERVICE_DISMISS_ADVICE = "dismiss_advice"
SERVICE_APPROVE_ADVICE = "approve_advice"   # #645 PR4: Ask mode, Apply
HOLD_CHECK_S = 60          # #646 §1: how often held values are checked
REMOVE_GRACE_S = 180.0     # an automation reload removes and re-adds it
RESTORE_TIMEOUT_S = 10.0   # per restore call (Onecta is a cloud call)
STORE_VERSION = 1
SAVE_DELAY_S = 10
CONTROL_DOMAINS = frozenset({"number", "climate", "select", "switch", "input_boolean", "water_heater"})
# roles of blueprint_support.detect_controls whose writes are watched
RESTART_GRACE_S = 300.0     # automations restored within this of our start came up with HA
WATCHED_ROLES = ("lwt_offset", "lwt_offset_climate", "lwt_absolute", "room_climate", "quiet_mode",
                 "heat_pump_switch", "lwt_target", "power_limit",
                 "curve_1_00", "curve_1_01", "curve_1_02", "curve_1_03",
                 "dhw", "dhw_boost", "dhw_setpoint", "dhw_target")      # #642 PR 2
_UNSET = ("unknown", "unavailable", "")

SCHEMA_DHW_WRITE = vol.Schema({
    vol.Required("entry_id"): cv.string,
    vol.Required("automation"): cv.entity_id,
    vol.Required("blueprint"): vol.In(da.BLUEPRINTS),
    vol.Required("entity"): cv.entity_id,
    vol.Required("method"): vol.In(da.METHODS),
    vol.Required("operation"): vol.In(da.KINDS),
    vol.Optional("old"): vol.Any(None, vol.Coerce(float), cv.string),
    vol.Optional("new"): vol.Any(None, vol.Coerce(float), cv.string),
    vol.Optional("version", default=""): cv.string,
    vol.Optional("request_id"): vol.Any(None, cv.string),
    vol.Optional("advice_id"): vol.Any(None, cv.string),
    vol.Optional("kind", default="hold"): vol.In(("hold", "start")),
    vol.Optional("max_hold_h", default=3.0): vol.All(vol.Coerce(float), vol.Range(min=0.01, max=48)),
    vol.Optional("reason", default=""): cv.string,
})

def _text(value: Any) -> str:
    """#1639: a longer text of a blueprint is cut, not refused: the change itself must be recorded."""
    return cv.string(value)[:1000]


_ID = vol.All(cv.string, vol.Length(max=255))
MAX_REPORTERS = 200        # automations that can report changes

SCHEMA_REPORT = vol.Schema({
    vol.Required("automation"): _ID,
    vol.Required("blueprint"): _ID,
    vol.Optional("version", default=""): _ID,
    vol.Optional("kind", default="step"): vol.In(ct.KINDS),
    vol.Optional("entity"): vol.Any(None, _ID),
    vol.Optional("old"): vol.Any(None, vol.Coerce(float), _text),
    vol.Optional("new"): vol.Any(None, vol.Coerce(float), _text),
    vol.Optional("reason", default=""): vol.Any(None, _text),
    vol.Optional("cooldown_h"): vol.Any(None, vol.Coerce(float)),
    vol.Optional("target"): vol.Any(None, vol.Coerce(float)),
    vol.Optional("at_limit", default=False): cv.boolean,
    vol.Optional("paused"): vol.Any(None, vol.All(cv.entity_ids, vol.Length(max=100))),
    vol.Optional("source"): vol.Any(None, vol.In(ct.STEP_SOURCES)),
    # #646 §1: the value to put back (default: the old value of the first write)
    vol.Optional("restore"): vol.Any(None, vol.Coerce(float), _text, dict),   # dict: a moved schedule
    vol.Optional("max_hold_h"): vol.Any(None, vol.All(vol.Coerce(float), vol.Range(min=0))),
    # #645: kind advice (what the blueprint would do); an empty action = no advice
    vol.Optional("action"): vol.Any(None, _text),
    vol.Optional("best_time"): vol.Any(None, _text),
    vol.Optional("why"): vol.Any(None, _text),
    vol.Optional("expected_kwh"): vol.Any(None, vol.Coerce(float)),
    vol.Optional("expected_cost"): vol.Any(None, vol.Coerce(float)),
    vol.Optional("lost_kwh"): vol.Any(None, vol.Coerce(float)),
    vol.Optional("lost_cost"): vol.Any(None, vol.Coerce(float)),
    vol.Optional("confidence"): vol.Any(None, vol.In(adv.CONFIDENCE)),
    vol.Optional("confidence_reason"): vol.Any(None, _text),
    vol.Optional("comfort"): vol.Any(None, _text),
    vol.Optional("comfort_k"): vol.Any(None, vol.Coerce(float)),
    vol.Optional("expires_h"): vol.Any(None, vol.All(vol.Coerce(float), vol.Range(min=0))),
    vol.Optional("no_advice_reason"): vol.Any(None, _text),
    # #642 PR 2: the boost slot and the reheat it replaces (scores the advice)
    vol.Optional("slot_ts"): vol.Any(None, vol.Coerce(float)),
    vol.Optional("check_ts"): vol.Any(None, vol.Coerce(float)),
    vol.Optional("ask"): cv.boolean,          # #645 PR4: Ask mode sends "Apply?"
    vol.Optional("entry_id"): _ID,
})

# #659: Configure -> Device, when the room input averages rooms and the target is one room's setpoint
ROOM_NOTE = {
    "en": "The indoor temperature sensor is an average of several rooms, but the room setpoint belongs to one room. "
          "The comfort trim compares the two: pick that room's temperature here, or a room setpoint that suits the average.",
    "pl": "Czujnik temperatury wewnętrznej podaje średnią z kilku pomieszczeń, a temperatura zadana dotyczy jednego. "
          "Korekta komfortu porównuje obie wartości: wybierz tu temperaturę tego pomieszczenia albo temperaturę zadaną pasującą do średniej.",
    "nl": "De binnentemperatuursensor is een gemiddelde van meerdere kamers, maar het kamersetpoint hoort bij één kamer. "
          "De comfortbijsturing vergelijkt die twee: kies hier de temperatuur van die kamer, of een kamersetpoint dat bij het gemiddelde past.",
    "fr": "Le capteur de température intérieure est une moyenne de plusieurs pièces, mais la consigne est celle d'une seule pièce. "
          "L'ajustement confort compare les deux : choisissez ici la température de cette pièce, ou une consigne qui convient à la moyenne.",
    "it": "Il sensore di temperatura interna è una media di più stanze, ma il setpoint ambiente appartiene a una sola stanza. "
          "La regolazione comfort confronta i due valori: scegli qui la temperatura di quella stanza, oppure un setpoint adatto alla media.",
    "de": "Der Innentemperatursensor ist ein Mittelwert mehrerer Räume, der Raumsollwert gehört aber zu einem einzelnen Raum. "
          "Die Komfortregelung vergleicht beide Werte: Wähle hier die Temperatur dieses Raums oder einen Sollwert, der zum Mittelwert passt.",
}

SCHEMA_RELEASE = vol.Schema({
    vol.Optional("automation"): cv.entity_id,
    vol.Optional("entity"): cv.entity_id,
    vol.Optional("entry_id"): cv.string,
})


SCHEMA_APPROVE_ADVICE = SCHEMA_DISMISS_ADVICE = vol.Schema({
    vol.Required("advice_id"): cv.string,
    vol.Optional("entry_id"): cv.string,
})

SCHEMA_SET_ACTIVE = vol.Schema({
    vol.Required("automation"): cv.entity_id,
    vol.Required("active"): cv.boolean,
    vol.Optional("turn_off_conflicting", default=True): cv.boolean,
    vol.Optional("confirmed_conflicts"): cv.entity_ids,
    vol.Optional("entry_id"): cv.string,
})



def _target(bp: str, inputs: Mapping[str, Any], controls: Mapping[str, Any], *, performance: bool = False) -> Any:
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
    if bp in ("smart_hot_water", "solar_boost", "cheap_hours_preheat"):
        return _beta_target(bp, inputs, controls, performance=performance)
    return None


def _beta_target(bp: str, inputs: Mapping[str, Any], controls: Mapping[str, Any], *, performance: bool = False) -> Any:
    """The same auto order as the beta blueprints' ``method`` / ``entity``
    (M7.5, with #683): hot water boost or target, the water offset, the
    room climate. Reserve the possible Extra performance endpoint for
    ownership checks. Execution also needs the live operation list."""
    if inputs.get("control_entity"):
        return inputs["control_entity"]
    p1p2, esp = controls.get("p1p2") or {}, controls.get("espaltherma_v2") or {}
    onecta = controls.get("onecta") or {}
    method = inputs.get("method", "auto")
    by_method = {"switch": p1p2.get("dhw_boost") or esp.get("dhw_boost"), "target": esp.get("dhw_target"),
                 "offset": p1p2.get("lwt_offset") or onecta.get("lwt_offset"), "room": onecta.get("room_climate")}
    # Smart Hot Water has no other fallback. Reserve its endpoint even
    # while offline. Solar Boost can fall back to a space heating channel.
    extra = bp == "smart_hot_water" and inputs.get("strategy") == "extra"
    by_method["performance"] = onecta.get("dhw") if extra or (bp == "solar_boost" and (performance or method == "performance")) else None
    if method != "auto":
        return by_method.get(method)
    order = {"smart_hot_water": ("switch", "target", "performance"), "solar_boost": ("switch", "target", "performance", "offset", "room"),
             "cheap_hours_preheat": ("offset", "room")}[bp]
    if bp != "cheap_hours_preheat" and not p1p2.get("dhw_boost"):
        order = ("target", "switch", *order[2:])      # the YAML: P1/P2 boost, then the ESP target, then the ESP boost
    return next((by_method[m] for m in order if by_method[m]), None)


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
            supplied = original_inputs(ent, path, allow_missing_raw_path=True)
            inputs = supplied or {}
            # Only a verified omission allows the same default as the YAML.
            sensor = (inputs.get("dcm_sensor") or default_sensor) if supplied is not None else ""
            attrs = sensors.get(sensor, {})
            controls = attrs.get("controls") or {}
            heater = (controls.get("onecta") or {}).get("dhw")
            live_heater = hass.states.get(heater) if heater else None
            modes = live_heater.attributes.get("operation_list") if live_heater else None
            target = _target(name, inputs, controls, performance=isinstance(modes, (tuple, list)) and "performance" in modes)
            physical_units = units.get(target) or set()
            entry_id = attrs.get("configured_entry_id")
            unit_id = next(iter(physical_units)) if len(physical_units) == 1 else (
                entry_id if entry_id in physical_units else None)
            # A duplicated mapping cannot prove that two config entries' bridge
            # entities alias the same actuator. Keep exact target matches, but
            # expand only aliases with one confirmed common owner.
            targets = {target} if target else set()
            if len(physical_units) == 1:
                targets.update(candidate for group in aliases if target in group
                               for candidate in group if units.get(candidate) == physical_units)
            live = hass.states.get(target) if target else None
            out[ent.entity_id] = {"blueprint": name, "domain": domain, "enabled": enabled,
                                  "since": st.last_changed.timestamp() if st is not None else None,
                                  "inputs": inputs, "entry_id": unit_id,
                                  "source_entry_id": entry_id,
                                  "control_sensor": ((attrs.get("entity_map") or {}).get("sensor") or {}).get("control"),
                                  "source_controls": attrs.get("controls") or {},
                                  "target": target, "targets": targets,
                                  "target_unique_entry": unit_id if len(physical_units) == 1 else None,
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


def _error_text(err: Exception, domain: str, service: str) -> str:
    """A readable reason for a failed restore. Older Home Assistant gives
    only the translation key for a missing action, and a timeout has no text."""
    if isinstance(err, ServiceNotFound):
        return f"Action {domain}.{service} not found"
    return str(err) or type(err).__name__


async def async_restore(hass: HomeAssistant, state: dict[str, Any], entities: list[str],
                        reason: str, backends: Mapping[str, str] | None = None) -> list[dict[str, Any]]:
    """#646 §1: put the held values of ``entities`` back. Each restore is
    logged as a release by the blueprint that held it, so its state change
    is not counted as a change from outside."""
    out = []
    for ent in entities:
        row = (state.get("held") or {}).get(ent) or {}
        if row.get("dhw_method"):
            scope = row.get("dhw_scope")
            async with da.claim_lock(hass, ent, scope):
                row = (state.get("held") or {}).get(ent)
                if row is None:
                    continue
                if "dhw_identity" in row and da.target_identity(hass, ent) != row["dhw_identity"]:
                    continue  # another device's reading cannot settle the original obligation
                method = row.get("dhw_method")
                current = da.value_of(hass.states.get(ent), method)
                if current is None:
                    continue  # preserve the obligation through bridge outages
                if not da.same(current, row.get("value")):
                    now = time.time()
                    if da.same(current, row.get("normal")):
                        # Old normal may still be read-back from a pending
                        # intent; only the expiry/next check can settle it.
                        if now < float(row.get("max_until") or now):
                            continue
                        label = "already back at the usual setting"
                    else:
                        label = "changed outside the blueprint"
                    rec = ch.release(state, ent, now=now, reason=label, ok=True)
                    assert rec is not None  # the row was checked under the lock, without an intervening await
                    out.append(rec)
                    continue
                if not da.can_return(hass, ent, row):
                    continue  # preserve the obligation, never write through a reassigned entity
                out.extend(await _restore_entities(hass, state, [ent], reason, backends))
                if not state["held"].get(ent):
                    until = time.time() + da.RELEASE_GRACE_S
                    da.cooldown(state, ent, until)
                    if scope:
                        da.cooldown(state, scope, until)
        else:
            out.extend(await _restore_entities(hass, state, [ent], reason, backends))
    return out


async def _restore_entities(hass: HomeAssistant, state: dict[str, Any], entities: list[str], reason: str,
                            backends: Mapping[str, str] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for ent in entities:
        row = (state.get("held") or {}).get(ent)
        if row is None:
            continue
        call = ch.restore_call(ent, row.get("normal"))
        now = time.time()
        if call is None:
            rec = ch.release(state, ent, now=now, reason=reason, ok=False,
                             error="no way to restore this entity", keep=False)
        else:
            domain, service, data = call
            try:
                async with asyncio.timeout(RESTORE_TIMEOUT_S):
                    await hass.services.async_call(domain, service, data, blocking=True)
            except (HomeAssistantError, TimeoutError, ValueError, vol.Invalid) as err:
                _LOGGER.warning("fail-safe release of %s (%s) failed: %s", ent, reason, err)
                rec = ch.release(state, ent, now=now, reason=reason, ok=False,
                                 error=_error_text(err, domain, service))
            else:
                ct.record_action(state, now=now, automation=str(row.get("automation") or ""),
                                 blueprint=str(row.get("blueprint") or ""), kind="release",
                                 entity=ent, old=row.get("value"), new=row.get("normal"),
                                 reason=f"fail-safe: {reason}")
                cb.note(state, now=now, backend=(backends or {}).get(ent), automation="fail-safe")
                rec = ch.release(state, ent, now=now, reason=reason, ok=True)
        out += [rec] if rec is not None else []
    return out


class ControlTracker:
    """One per config entry; set as coordinator.control."""

    native: NativeRuntime | None = None

    def __init__(self, hass: HomeAssistant, coordinator: Any, entry_id: str) -> None:
        self.hass = hass
        self.coordinator = coordinator
        self.entry_id = entry_id
        self.state: dict[str, Any] = ct.new_state()
        self._store: Store[dict[str, Any]] = Store(hass, STORE_VERSION, f"{DOMAIN}.control_{entry_id}")
        self._unsubs: list[Any] = []
        self._state_unsub: Any = None
        self._watched: frozenset[str] = frozenset()
        self._trim_observations: dict[str, tas.Observation] = {}  # read-only; never stored across restart
        self._missing: dict[str, float] = {}   # #646 §1: owner automation -> first seen missing
        self._stale_checks = 0
        self._stop_unsub: Any = None
        self._digest_day: str | None = None   # #645 PR4: the day the digest went out
        self._started = time.time()           # an automation that came up with HA is not "turned on" now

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
        self._unsubs.append(async_track_time_interval(
            self.hass, self._on_hold_check, timedelta(seconds=HOLD_CHECK_S),
            cancel_on_shutdown=True))
        # #645 PR4: Apply / Dismiss tapped in the mobile app; the daily advice digest
        self._unsubs.append(self.hass.bus.async_listen(
            advice_ask.EVENT_ACTION, partial(advice_ask.on_action, self)))
        self._unsubs.append(async_track_time_interval(
            self.hass, self._on_digest, timedelta(minutes=10), cancel_on_shutdown=True))
        self._stop_unsub = self.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, self._on_stop)
        self.refresh_watch()
        self._sample_blueprint_trial()

    async def async_unload(self) -> None:
        for unsub in self._unsubs:
            unsub()
        if self._stop_unsub is not None:
            self._stop_unsub()
            self._stop_unsub = None
        self._unsubs.clear()
        if self._state_unsub is not None:
            self._state_unsub()
            self._state_unsub = None
        await self._store.async_save(self.state)

    def _save(self) -> None:
        self._store.async_delay_save(lambda: self.state, SAVE_DELAY_S)

    def note(self, key: str, value: Any) -> None:
        """Keep one value over a restart."""
        self.state[key] = value
        self._save()

    def _backends(self) -> dict[str, str]:
        """#646 §2: control entity -> backend (Onecta, P1/P2, ESPAltherma)."""
        from .blueprint_support import controls_cached
        entry = getattr(self.coordinator, "entry", None)
        if entry is None:
            return {}
        tank = getattr(self.coordinator, "dhw_tank", None)
        schedule_pending = (any(key.endswith(ch.SCHEDULE_SUFFIX) for key in self.state.get("held", {}))
                            or any(key.endswith(ch.SCHEDULE_SUFFIX)
                                   for row in self.state.get("controllers", {}).values()
                                   for key in row.get("entities", [])))
        return cb.backend_map(controls_cached(self.hass, entry),
                              schedule_entity=tank._onecta_entity() if tank is not None and schedule_pending else None)

    def _live(self) -> dict[str, int]:
        """#646 §2: the Onecta account's calls left today, from its
        diagnostic sensor "Rate limit remaining day" when it is enabled."""
        from .blueprint_support import controls_cached
        entry = getattr(self.coordinator, "entry", None)
        ent = controls_cached(self.hass, entry).get("onecta_ratelimit") if entry is not None else None
        st = self.hass.states.get(ent) if ent else None
        try:
            return {"onecta": int(float(st.state))} if st is not None else {}
        except (ValueError, OverflowError):          # unavailable / unknown / inf
            return {}

    # ---------- what is watched ----------

    def watched_entities(self) -> frozenset[str]:
        from .blueprint_support import controls_cached
        ents = set(self.state.get("held") or {})
        ents.update(entity for ctrl in ct.active_controllers(self.state, time.time()).values()
                for entity in ctrl.get("entities") or ())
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
        for ent in _call_entities(event.data.get("service_data")):
            self._trim_observations.pop(ent, None)  # includes user/external same-value writes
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
                row = (self.state.get("held") or {}).get(ent) or {}
                if row.get("dhw_method"):
                    until = max(float(row.get("max_until") or 0), time.time() + da.RELEASE_GRACE_S)
                    da.cooldown(self.state, ent, until)
                    if row.get("dhw_scope"):
                        da.cooldown(self.state, row["dhw_scope"], until)
                ch.take_over(self.state, ent)   # #646 §1: the person owns it now
                self._save()

    @callback
    def own_call(self, service: str, payload: Mapping[str, Any]) -> None:
        """A DCM function is about to send this command."""
        value = next((v for k, v in payload.items() if k != "entity_id"), service.partition(".")[2])
        for ent in _call_entities(payload):
            ct.record_own(self.state, time.time(), ent, value)

    @callback
    def _on_state(self, event: Event[EventStateChangedData]) -> None:
        old_st, new_st = event.data["old_state"], event.data["new_state"]
        old, new = value_of(old_st), value_of(new_st)
        target = event.data["entity_id"]
        if (self.state.get("entity_roles") or {}).get(target) == "lwt_offset":
            tas.observe(self._trim_observations, at=time.time(), entity=target, old=old, new=new,
                        context=event.context.id, parent=event.context.parent_id,
                        user=event.context.user_id is not None)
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
        # #659: hot water / defrost: the comfort trim holds until the house's lag has passed
        if tr.note_pause(self.state, time.time(), bool(live.get("defrost")) or live.get("mode") == MODE_DHW):
            self._save()
        target = live.get("room_setpoint_c")
        for ctrl in ct.active_controllers(self.state, time.time()).values():
            if ctrl.get("target") is not None:
                target = ctrl["target"]
                break
        if ct.record_room(self.state, time.time(), live.get("room_c"), target, live.get("outdoor_c")):
            self._save()
        self._sample_blueprint_trial(snap, live)

    def _trial_zone(self) -> tzinfo:
        from .storage.reports import report_zone  # noqa: PLC0415
        from homeassistant.util import dt as dt_util  # noqa: PLC0415

        return report_zone(self.hass) or dt_util.DEFAULT_TIME_ZONE

    def _sample_blueprint_trial(self, snap: Any = None, live: Mapping[str, Any] | None = None) -> None:
        """Read only fresh, attributable evidence; never invoke a blueprint."""
        try:
            self._observe_blueprint_trial(snap, live)
        except (AttributeError, TypeError, ValueError, OverflowError):
            _LOGGER.debug("Blueprint preview observation unavailable", exc_info=True)

    def _observe_blueprint_trial(self, snap: Any, live: Mapping[str, Any] | None) -> None:
        from .blueprint_support import controls_cached, live_flags  # noqa: PLC0415
        from .engine.timer_health import latest_source_report  # noqa: PLC0415
        from .heat_arrival_tracker import SOURCE_MAX_AGE_S, sources_fresh  # noqa: PLC0415
        from .temperature_sensor import read_configured_temperature_c  # noqa: PLC0415

        c = self.coordinator
        entry = getattr(c, "entry", None)
        snap = snap if snap is not None else getattr(c, "data", None)
        now = time.time()
        if (entry is None or snap is None or getattr(snap, "missing_attrs", None)
                or not 0 <= now - getattr(snap, "last_sample_ts", 0.0) <= SOURCE_MAX_AGE_S
                or not sources_fresh(snap, self.hass)):
            return
        room = getattr(c, "indoor_temp_entity", None)
        if room and (
            not 0 <= now - latest_source_report(self.hass.states, (room,)) <= SOURCE_MAX_AGE_S
            or read_configured_temperature_c(self.hass, room) is None
        ):
            return
        live = live if live is not None else live_flags(snap, c)
        opts = getattr(c, "options", None) or {}
        target_entity = opts.get(CONF_ROOM_SETPOINT_ENTITY)
        if target_entity and (
            live.get("room_setpoint_source") != "entity"
            or not 0 <= now - latest_source_report(self.hass.states, (target_entity,)) <= SOURCE_MAX_AGE_S
        ):
            return
        hl = getattr(c, "_heat_loss", None) or {}
        controls = controls_cached(self.hass, entry)
        zone = self._trial_zone()
        context = {
            "entry": self.entry_id, "zone": str(zone), "model": entry.data.get("model"),
            "source_type": getattr(c, "source_type", None), "room": room,
            "source_binding": {k: entry.data.get(k) for k in (
                "source_sensor", "individual_prefix", "p1p2_map", "p1p2_prefix", "custom_attribute_map", "attribute_map",
            )},
            "target": live.get("room_setpoint_c"), "target_source": live.get("room_setpoint_source"),
            "options": opts, "settings": ct.suggestions(opts, hl.get("turnover_c")),
            "controls": {k: controls.get(k) for k in ("onecta", "p1p2", "espaltherma_v2", "unit_control")},
        }
        # Days saved before the sensors that happen to answer were left out of the key.
        old = {**context, "source": sorted(set(getattr(snap, "source_entity_ids", ())))}
        changed = False
        for blueprint in _replay.SAVING_ROLES:
            if _trial.usable(live, blueprint):
                role = {"role": blueprint, "version": bt.BLUEPRINT_VERSIONS[blueprint]}
                changed = _trial.observe(self.state, blueprint, _trial.fingerprint({**context, **role}), now, zone,
                                         _trial.fingerprint({**old, **role})) or changed
        if changed:
            self._save()

    # ---------- service + read side ----------

    def report(self, data: dict[str, Any], context: Context | None = None) -> dict[str, Any]:
        now = time.time()
        if data.get("kind") == "advice":
            return self._report_advice(now, data)
        kind = data.get("kind", "step")
        entity = data.get("entity")
        new = ch.reported_value(entity, data["blueprint"], kind, data.get("new"))
        action = ct.record_action(
            self.state, now=now, automation=data["automation"], blueprint=data["blueprint"],
            version=data.get("version", ""), kind=kind,
            entity=entity, old=data.get("old"), new=new,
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
        ch.register(self.state, now=now, automation=data["automation"], blueprint=data["blueprint"],
                    kind=action["kind"], entity=data.get("entity"), old=data.get("old"),
                    new=new, restore=data.get("restore"),
                    max_hold_h=data.get("max_hold_h"))
        schedule_drop = (isinstance(entity, str) and entity.endswith(ch.SCHEDULE_SUFFIX)
                         and action["kind"] == "release" and new is None)
        if action["kind"] in ct.WRITE_KINDS and not schedule_drop:
            adv.followed(self.state, data["automation"], now)      # #645
            cb.note(self.state, now=now, backend=self._backends().get(str(entity)),
                    automation=data["automation"])                  # #646 §2
        if data["blueprint"] == "damped_lwt_comfort_trim" and action["kind"] == "step":
            self._shadow_step(now, data)
        self._save()
        self.refresh_watch()
        return {"recorded": True, "kind": action["kind"],
                **ct.verdict(ctrl, list(self.state.get("rooms") or []), now)}

    def _known_dhw_targets(self) -> set[str]:
        from .blueprint_support import controls_cached
        entry = getattr(self.coordinator, "entry", None)
        controls = controls_cached(self.hass, entry) if entry is not None else {}
        return {entity for backend in ("p1p2", "onecta", "espaltherma_v2")
                for key, entity in (controls.get(backend) or {}).items()
                if key in ("dhw", "dhw_boost", "dhw_target", "dhw_setpoint") and entity}

    async def async_dhw_write(self, data: dict[str, Any], context: Context,
                              peers: list[ControlTracker],
                              authorized: Callable[[], bool] | None = None) -> dict[str, Any]:
        """Validate, persist and dispatch under one actuator lock."""
        entity, method = data["entity"], data["method"]
        operation, owner, bp = data["operation"], data["automation"], data["blueprint"]
        target = operation == "start" and method == "target"
        identity = da.target_identity(self.hass, entity) if target else None
        if operation == "start" and bp == "smart_hot_water":
            await asyncio.sleep(da.SOLAR_GRACE_S)
        known = self._known_dhw_targets()
        scope = ("tank:" + self.entry_id if entity in known
                 and not any(entity in peer._known_dhw_targets() for peer in peers) else None)
        async with da.claim_lock(self.hass, entity, scope):
            if authorized is not None and not authorized():
                return {"applied": False}
            row = (self.state.get("held") or {}).get(entity)
            current = da.value_of(self.hass.states.get(entity), method)
            if operation == "start":
                old, value = data.get("old"), data.get("new")
                if target and not da.ram_target(self.hass, entity, identity, -1):
                    return {"applied": False}
                contenders = [*peers, self]
                if (current is None or not da.same(current, old) or da.same(old, value)
                        or da.command(entity, method, old) is None or any(
                            t.state.get("held", {}).get(entity) or da.cooling(t.state, entity, time.time())
                            for t in contenders) or (scope and (
                                da.cooling(self.state, scope, time.time()) or any(
                                    key in known or other.get("dhw_scope") == scope
                                    for key, other in self.state.get("held", {}).items())))):
                    return {"applied": False}
                call = da.command(entity, method, value)
                if call is None:
                    return {"applied": False}
                # Persist the intended owner and restore value before an external
                # write. A restart can distinguish unchanged/owned/other values.
                ch.register(self.state, now=time.time(), automation=owner, blueprint=bp, kind=data["kind"],
                            entity=entity, old=old, new=value, restore=old, max_hold_h=data["max_hold_h"])
                row = self.state["held"][entity]
                row["dhw_method"] = method
                row["dhw_scope"] = scope
                if target:
                    row["dhw_identity"] = identity
                if data.get("request_id"):
                    row["dhw_request_id"] = data["request_id"]
                self.refresh_watch()
                await self._store.async_save(self.state)
                if self.state["held"].get(entity) is not row:
                    return {"applied": False}
                if authorized is not None and not authorized():
                    self.state["held"].pop(entity)
                    await self._store.async_save(self.state)
                    return {"applied": False}
                if request_id := data.get("request_id"):
                    queue = getattr(getattr(self.coordinator, "dhw_tank", None), "one_off", None)
                    if queue is None or not await queue.async_claim(request_id, owner, entity, time.time()):
                        if self.state["held"].get(entity) is row:
                            self.state["held"].pop(entity)
                            await self._store.async_save(self.state)
                        return {"applied": False}
                    if self.state["held"].get(entity) is not row:
                        return {"applied": False}
                    if ((authorized is not None and not authorized())
                            or not queue.permits_dispatch(request_id, method, value, time.time())):
                        self.state["held"].pop(entity)
                        await self._store.async_save(self.state)
                        return {"applied": False}
                # Saving and claiming may yield to MQTT updates, a manual takeover or hot water being switched off (#2032).
                unit = getattr(self.coordinator, "dhw_tank", None)
                if (unit is not None and unit.water_off(time.time())) or (
                        target and (not da.ram_target(self.hass, entity, identity, -1)
                                    or not da.same(da.value_of(self.hass.states.get(entity), method), old))):
                    self.state["held"].pop(entity)
                    await self._store.async_save(self.state)
                    return {"applied": False}
            elif (row is None or not da.owner_matches(row, owner, bp) or row.get("dhw_method", method) != method
                  or not da.can_return(self.hass, entity, row)):
                return {"applied": False}
            else:
                value = row.get("normal") if operation == "release" else row.get("value")
                if current is None or not (da.same(current, row.get("value")) or da.same(current, row.get("normal"))):
                    return {"applied": False}
                if operation == "release" and da.same(current, value):
                    # Read-back may lag the accepted start. Do not lose the
                    # restore obligation simply because the old value is still visible.
                    return {"applied": False}
                call = da.command(entity, method, value)
            if call is None:
                return {"applied": False}
            domain, service, payload = call
            command_context = Context(parent_id=context.id)
            async with asyncio.timeout(RESTORE_TIMEOUT_S):
                await self.hass.services.async_call(domain, service, payload, blocking=True, context=command_context)
            if self.state["held"].get(entity) is not row:
                return {"applied": False}  # a person took over while the write was in flight
            if operation == "start":
                row["dhw_dispatched"] = True
            if operation != "refresh":
                if operation == "release":
                    until = time.time() + da.RELEASE_GRACE_S
                    da.cooldown(self.state, entity, until)
                    if scope:
                        da.cooldown(self.state, scope, until)
                self.report({**data, "kind": "release" if operation == "release" else data["kind"],
                             "new": value, "restore": data.get("old")}, command_context)
                await self._store.async_save(self.state)
            return {"applied": True}

    def _report_advice(self, now: float, data: Mapping[str, Any]) -> dict[str, Any]:
        """#645: an advice is stored on its own; it is not an action and does
        not make the blueprint a controller of the heat pump."""
        bp = str(data["blueprint"])
        if bp == "cheap_hours_preheat":
            price_kind = (getattr(self.coordinator, "day_plan", None) or {}).get("price_kind")
            data = {**data, "price_kind": price_kind, "ask": price_kind == "dynamic" and data.get("ask")}
        rec = adv.record(self.state, now=now, automation=str(data["automation"]), blueprint=bp,
                         role=ct.BLUEPRINT_ROLES.get(bp, "other"), data=data,
                         room_err_k=adv.room_error(self.state, now))
        rd.note_advise(self.state, str(data["automation"]), bp, now)     # #653 act gate
        self._save()
        if rec.get("ask"):        # #645 PR4: one "Apply?" question per advice
            self.hass.async_create_task(advice_ask.async_ask(self.hass, self.coordinator, rec))
        return {"recorded": True, "kind": "advice", "advice_id": rec["id"], "status": rec["status"]}

    def approve_advice(self, advice_id: str) -> dict[str, Any] | None:
        """#645 PR4: Apply in Ask mode; the automation runs at once and
        applies that step (its next write marks the advice followed)."""
        pending = next((r for r in self.state.get("advice", ()) if r["id"] == advice_id
                        and r["status"] == "open"), None)
        if pending is None or not self._advice_bound(pending):
            return None
        rec = adv.approve(self.state, advice_id, time.time())
        if rec is None:
            return None
        self._save()
        if rec["automation"].startswith("automation.") and self.hass.services.has_service("automation", "trigger"):
            # Let the caller publish approval before the automation reads the control sensor.
            self.hass.async_create_task(self._trigger_approved(rec), eager_start=False)
        return rec

    def _advice_bound(self, rec: Mapping[str, Any]) -> bool:
        """HA's manual trigger can run disabled automations. Recheck the installed Ask binding."""
        if registered(self.hass, rec["automation"]):
            return False
        if rec["blueprint"] != "damped_lwt_comfort_trim":
            return True
        info = discover_instances(self.hass).get(rec["automation"]) or {}
        return bool(rec.get("ask") and info.get("enabled") and info["blueprint"] == rec["blueprint"]
                    and info["inputs"].get("run_mode") == "ask" and info["source_entry_id"] == self.entry_id
                    and info["entry_id"] in (None, self.entry_id))

    async def _trigger_approved(self, rec: Mapping[str, Any]) -> None:
        if rec["status"] == "approved" and time.time() <= rec["expires_ts"] and self._advice_bound(rec):
            await self.hass.services.async_call("automation", "trigger", {"entity_id": rec["automation"]},
                                                blocking=False)

    async def _on_digest(self, _now: Any) -> None:
        day = advice_ask.digest_due(self._digest_day)
        if day is not None:
            self._digest_day = day
            await advice_ask.async_digest(self.hass, self.coordinator, self.state)

    def dismiss_advice(self, advice_id: str) -> dict[str, Any] | None:
        """#645 PR2: the user dismissed an open advice (Control tab)."""
        rec = adv.dismiss(self.state, advice_id, time.time())
        if rec is not None:
            self._save()
        return rec

    def _room_target_mismatch(self) -> bool:
        """#659: the room input is an average of rooms (group / min_max)
        while the target is one room's setpoint (thermostat or entity)."""
        from homeassistant.helpers import entity_registry as er

        from .blueprint_support import live_flags
        ent = getattr(self.coordinator, "indoor_temp_entity", None)
        st = self.hass.states.get(ent) if ent else None
        snap = getattr(self.coordinator, "data", None)
        if st is None or snap is None:
            return False
        reg = er.async_get(self.hass).async_get(str(ent))
        avg = isinstance(st.attributes.get("entity_id"), list) or (
            reg is not None and reg.platform in ("min_max", "group"))
        return avg and live_flags(snap, self.coordinator).get("room_setpoint_source") in ("entity", "controller")

    def room_note(self, lang: str) -> str:
        """#659: the note under Configure -> Device when the room input is
        an average and the target one room's setpoint ("" otherwise)."""
        if not self._room_target_mismatch():
            return ""
        return "\u26a0\ufe0f " + ROOM_NOTE.get((lang or "en")[:2], ROOM_NOTE["en"])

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

    def _instances(self) -> dict[str, dict[str, Any]]:
        """The blueprint instances, with ``owned_since`` = when the automation
        was last turned on (``since`` stays for arbitration). A restart gives every automation a new
        ``last_changed``: that is not a fresh start, so writes made before it
        stay owned (prod-1 beta.1: no controlled entities after the update).
        Ownership starts again only after the automation was seen off."""
        inst = discover_instances(self.hass)
        now = time.time()
        off: dict[str, float] = self.state.setdefault("off_seen", {})
        for auto, row in inst.items():
            if not row.get("enabled"):
                off[auto] = now
            since = row.get("since")
            row["owned_since"] = (off.get(auto) if since is not None
                                  and float(since) <= self._started + RESTART_GRACE_S else since)
        return inst

    def _trim_arrival(self, now: float, instances: Mapping[str, Any], output: dict[str, Any]) -> None:
        """Attach evidence beside the trim; never feed it into a controller."""
        snap = getattr(self.coordinator, "_trim_arrival_snapshot", None)
        data = getattr(self.coordinator, "data", None)
        if (not self._trim_observations or not isinstance(snap, tas.Snapshot)
                or data is None or getattr(data, "mode", None) != MODE_HEATING):
            return
        basis = snap.basis
        if (not isinstance(basis, tuple) or len(basis) != 7
                or basis is not getattr(self.coordinator, "_heat_arrival_basis", None)):
            return
        from .blueprint_support import live_flags  # noqa: PLC0415
        from .heat_arrival_tracker import SINGLE_EMITTERS, paired_entities, sources_fresh  # noqa: PLC0415

        pair, _, _, _, _, _, emitter = cast(tuple[Any, ...], basis)
        opts = getattr(self.coordinator, "options", None) or {}
        if (emitter not in SINGLE_EMITTERS or emitter != opts.get(CONF_HEATING_SYSTEM)
                or paired_entities(self.coordinator) != pair or not sources_fresh(data, self.hass)
                or live_flags(data, self.coordinator).get("defrost")):
            return
        raw = self.state.get("controllers") or {}
        for auto, ctrl in output["controllers"].items():
            cfg = instances.get(auto) or {}
            ent = cfg.get("target")
            if (not cfg.get("enabled") or cfg.get("blueprint") != tas.TRIM
                    or cfg.get("target_unique_entry") != self.entry_id or not isinstance(ent, str)
                    or (obs := self._trim_observations.get(ent)) is None):
                continue
            acts = (raw.get(auto) or {}).get("actions") or []
            last: Mapping[str, Any] = next((a for a in reversed(acts) if a.get("kind") in ct.WRITE_KINDS), {})
            others = [a for k, row in raw.items() if k != auto for a in row.get("actions") or []]
            current = self.hass.states.get(ent)
            if (current is None or current.context.user_id is not None
                    or (current.context.id, current.context.parent_id) != (obs.context, obs.parent)):
                continue
            result = tas.evidence(now=now, obs=obs, current=value_of(current), snapshot=snap,
                                  last=last, other_reports=others, lag_h=(ctrl.get("response") or {}).get("lag_h"))
            if result is not None:
                ctrl["heat_arrival_shadow"] = result

    def summary(self) -> dict[str, Any]:
        hl = getattr(self.coordinator, "_heat_loss", None) or {}
        opts = getattr(self.coordinator, "options", None) or {}
        now = time.time()
        inst = self._instances()
        out = ct.summary(self.state, now, opts, hl.get("turnover_c"), inst, self._backends(), self._live())
        if self.native:
            native = self.native.status
            stamp = native.get("room_night_confirmed_at")
            # A wall-clock correction or restored/malformed proof must not
            # turn an older successful review into a new day-mode permission.
            if native.get("room_night_disabled") is True and (
                    not self.native.current() or type(stamp) not in (int, float)
                    or not 0 <= now - cast(float, stamp) < float("inf")):
                self.native.invalidate_night_disabled(publish=False)
                native = self.native.status
            out["native_control"] = native
            notifications = getattr(self.native, "notifications", None)
            if notifications and notifications.log:
                out["notification_log"] = notifications.view()
        self._trim_arrival(now, inst, out)
        out["season"] = self.state.get("season")      # #646 §8
        # #625: per automation the house settings (wider after hunting), whether
        # it reads them itself, and what differs; the blueprints this release ships
        versions = {a: c.get("version") for a, c in (self.state.get("controllers") or {}).items()}
        per = bt.per_automation(out["suggestions"], self.state.get("tuning") or {}, inst, versions)
        out["tuned"] = {a: p["values"] for a, p in per.items()}
        for auto, row in out["blueprints"].items():
            if auto in per:
                row.update(house=per[auto]["house"], level=per[auto]["level"], sync=per[auto]["sync"])
        out["blueprint_catalog"] = bt.catalog(bt.BLUEPRINT_REF)
        out["room_target_mismatch"] = self._room_target_mismatch()     # #659
        entry = getattr(self.coordinator, "entry", None)
        if entry is not None:
            from .blueprint_support import controls_cached
            # #629 / #666: room thermostat control (trim has less effect) / fixed setpoint (cannot work)
            controls = controls_cached(self.hass, entry)
            out["unit_control"] = controls.get("unit_control")
            # #646 §4 + §5: what each blueprint still needs, and its backtest
            out["readiness"] = backtest_runner.readiness(self.hass, self.coordinator, controls)
            out["backtest"] = getattr(self.coordinator, "backtest", None)
            out["blueprint_trial"] = _trial.summary(self.state, out["readiness"], now, self._trial_zone())
            # #653: Act / Ask only after readiness, backtest and 14 days in Advise with a score
            price_kind = (getattr(self.coordinator, "day_plan", None) or {}).get("price_kind")
            gate, changed = rd.gates(self.state, inst, out["readiness"], now,
                                     price_shift_dynamic=price_kind == "dynamic")
            out["act_gate"] = gate
            for auto, row in out["blueprints"].items():
                if auto in gate:
                    row["act"] = gate[auto]
            if changed:
                self._save()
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

    # ---------- #646 §1: fail-safe release ----------

    async def async_release(self, entities: list[str], reason: str) -> list[dict[str, Any]]:
        if not entities:
            return []
        out = await async_restore(self.hass, self.state, entities, reason, self._backends())
        await self._store.async_save(self.state)
        return out

    def _due(self, now: float) -> list[tuple[str, str]]:
        """Held values whose automation is off or gone (after a grace for a
        reload), past its maximum hold time or silent for a week."""
        held = self.state.get("held") or {}
        if not held:
            self._missing.clear()
            return []
        disabled: set[str] = set()
        removed: set[str] = set()
        if self.hass.is_running:
            inst = self._instances()
            for row in held.values():
                auto = str(row.get("automation") or "")
                info = inst.get(auto)
                if info is None:
                    first = self._missing.setdefault(auto, now)
                    if now - first >= REMOVE_GRACE_S:
                        removed.add(auto)
                else:
                    self._missing.pop(auto, None)
                    if info["domain"] == "automation" and not info["enabled"]:
                        disabled.add(auto)
        return ch.due(self.state, now, disabled=disabled, removed=removed)

    def _source_stale(self) -> bool:
        from .binary_sensor import _is_source_stale
        snap = getattr(self.coordinator, "data", None)
        return snap is not None and bool(_is_source_stale(snap, self.coordinator))

    def held_back(self, now: float) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
        """#646 §2 + §3: (instances, held back ones)."""
        inst = self._instances()
        return inst, cb.held_back(self.state, now, inst, self._backends(), self._live())

    def _advise_held_back(self, now: float) -> None:
        """#646 §3: a held-back blueprint gets an advice line once per cause,
        not a silent skip."""
        inst, back = self.held_back(now)
        seen: dict[str, str] = self.state.setdefault("held_back_seen", {})
        changed = False
        for auto, why in back.items():
            key = f"{why['reason']}:{','.join(why['by'])}"
            if seen.get(auto) == key:
                continue
            seen[auto] = key
            bp = str(inst[auto].get("blueprint"))
            adv.record(self.state, now=now, automation=auto, blueprint=bp,
                       role=ct.BLUEPRINT_ROLES.get(bp, "other"),
                       data={"action": "", "no_advice_reason": self._held_back_line(why)})
            changed = True
        for auto in [a for a in seen if a not in back]:
            del seen[auto]
            changed = True
        if changed:
            self._save()

    def _held_back_line(self, why: Mapping[str, Any]) -> str:
        """"held back by Solar boost until 15:30" / "write budget of P1/P2 used ..."."""
        from homeassistant.util import dt as dt_util
        names = []
        for who in why["by"]:
            st = self.hass.states.get(who)
            names.append(st.name if st is not None else cb.BACKEND_NAMES.get(who, who))
        until = why.get("until")
        tail = f" until {dt_util.as_local(dt_util.utc_from_timestamp(until)).strftime('%H:%M')}" \
            if until is not None else ""
        if why["reason"] == "season":
            return {"summer": "paused for the summer: hot water only",
                    "cooling": "paused while the heat pump cools"}.get(why["by"][0], "paused for the season")
        lead = {"priority": "held back by", "budget": "write budget used on",
                "account": "too few calls left today on the account of",
                "reserve": "write budget reserved for the fail-safe release on"}[why["reason"]]
        return f"{lead} {', '.join(names)}{tail}"

    def _update_season(self) -> None:
        """#646 §8: the season the budget and the release read (saved on a change)."""
        from .blueprint_support import season_of
        new = season_of(self.coordinator)
        old = self.state.get("season") or {}
        self.state["season"] = new
        if old.get("season") != new["season"]:
            _LOGGER.info("season: %s (%s)", new["season"], new["reason"])
            self._save()

    async def _on_hold_check(self, _now: Any = None) -> None:
        if self.native:
            self.native.schedule()
        if self.hass.is_running:
            self._update_season()
            self._advise_held_back(time.time())
        if not self.state.get("held"):
            self._stale_checks = 0
            return
        self._stale_checks = self._stale_checks + 1 if self._source_stale() else 0
        if self._stale_checks >= ch.STALE_CHECKS:
            self._stale_checks = 0
            await self.async_release(ch.select(self.state), "source_stale")
            return
        by_reason: dict[str, list[str]] = {}
        for ent, reason in self._due(time.time()):
            by_reason.setdefault(reason, []).append(ent)
        for reason, ents in by_reason.items():
            await self.async_release(ents, reason)

    async def _on_stop(self, _event: Any = None) -> None:
        self._stop_unsub = None     # a fired one-shot listener is gone
        await self.async_release(ch.select(self.state), "shutdown")

    def blocked(self) -> list[str]:
        """Blueprint instances that may not write now (another one has control)."""
        inst, back = self.held_back(time.time())
        arb = ct.arbitrate(inst, self.state.get("controllers") or {})
        return sorted({a for a, r in arb.items() if r["reason"] in ("exclusive", "deferred")} | set(back))

    async def async_set_active(self, automation: str, active: bool, turn_off_conflicting: bool,
                               confirmed_conflicts: list[str] | None = None) -> dict[str, Any]:
        """Turn a blueprint instance on or off; on: optionally turn off what conflicts."""
        inst = self._instances()
        if active and registered(self.hass, automation):
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="native_only")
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
        states, ctx = ct.alert_states(self.state, time.time(), self._instances())
        hunt = ctx.get("blueprint_hunting")
        if hunt:
            # #625: the settings it now gets (wider than before it hunted)
            bp = str(hunt.get("blueprint") or "")
            level = bt.level_for(bp, (self.state.get("tuning") or {}).get(hunt["automation"]))
            if level:
                hl = getattr(self.coordinator, "_heat_loss", None) or {}
                base = ct.suggestions(getattr(self.coordinator, "options", None) or {}, hl.get("turnover_c"))
                hunt["tuned_values"] = bt.describe(bp, bt.tuned(base, bp, level))
        return states, ctx


def tracker_of(coordinator: Any) -> ControlTracker | None:
    t = getattr(coordinator, "control", None)
    return t if isinstance(t, ControlTracker) else None


def dhw_changes(coordinator: Any) -> list[dict[str, Any]]:
    """beta.2: the hot-water writes of blueprints (7 days) for the Planner card."""
    tracker = tracker_of(coordinator)
    return ct.dhw_log(tracker.state, time.time()) if tracker is not None else []


def control_summary(coordinator: Any) -> dict[str, Any]:
    t = tracker_of(coordinator)
    summary = t.summary() if t is not None else {}
    # Only the public sensor feeds legacy templates. Native admission uses
    # the private evidence and still checks the real readiness verdict.
    if "act_gate" in summary:
        return {**summary, "act_gate": {
            name: dict(gate, allowed=False, reasons=["native_only"]) if registered(coordinator.hass, name) else gate
            for name, gate in summary["act_gate"].items()}}
    return summary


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


def _dhw_targets(hass: HomeAssistant, info: Mapping[str, Any]) -> set[tuple[str, str]]:
    """Mirror only the DHW branches of both official blueprint selectors."""
    inputs = info.get("inputs") or {}
    controls = info.get("source_controls") or {}
    p1p2, esp = controls.get("p1p2") or {}, controls.get("espaltherma_v2") or {}
    heater = (controls.get("onecta") or {}).get("dhw")
    st = hass.states.get(heater) if heater else None
    explicit = inputs.get("control_entity")
    method = inputs.get("method", "auto")
    primary = {"switch": p1p2.get("dhw_boost") or esp.get("dhw_boost"),
               "target": esp.get("dhw_target"), "performance": heater}
    if method == "auto":
        method = ("switch" if p1p2.get("dhw_boost") else "target" if esp.get("dhw_target")
                  else "switch" if esp.get("dhw_boost") else "performance"
                  if st is not None and "performance" in (st.attributes.get("operation_list") or ()) else "notify")
    result: set[tuple[str, str]] = set()
    if target := explicit or primary.get(method):
        if method in primary and (info["blueprint"] != "smart_hot_water" or inputs.get("strategy", "move") == "extra"):
            result.add((target, method))
    if info["blueprint"] == "smart_hot_water":
        heater_has_target = st is not None and st.state not in _UNSET and int(st.attributes.get("supported_features") or 0) & 1
        temp = inputs.get("temp_entity") or (heater if heater_has_target else esp.get("dhw_target"))
        if temp:
            result.add((temp, "target" if temp.startswith("number.") else "temperature"))
    return result


def _dhw_authorized(hass: HomeAssistant, tracker: ControlTracker, data: Mapping[str, Any]) -> bool:
    info = discover_instances(hass).get(data["automation"]) or {}
    if (not info.get("enabled") or info.get("blueprint") != data["blueprint"]
            or info.get("source_entry_id") != tracker.entry_id
            or info.get("entry_id") not in (None, tracker.entry_id)):
        return False
    if data["operation"] == "release":
        return True  # dispatcher still requires the existing owner and method
    if registered(hass, data["automation"]):
        return False
    entity, method = data["entity"], data["method"]
    if (entity, method) not in _dhw_targets(hass, info):
        return False
    # Explicit targets and old sensor attributes must pass the same live device
    # check as discovery, including after the dispatcher's persistence awaits.
    from .blueprint_support import paired_esp_controls
    bridge = (info.get("source_controls") or {}).get("p1p2") or {}
    if method == "target" or (method == "switch" and entity != bridge.get("dhw_boost")):
        entry = hass.config_entries.async_get_entry(tracker.entry_id)
        role = "dhw_target" if method == "target" else "dhw_boost"
        if paired_esp_controls(hass, entry).get(role) != entity:
            return False
    sensor = info.get("control_sensor")
    st = hass.states.get(sensor) if sensor else None
    gate = (st.attributes.get("act_gate") or {}).get(data["automation"]) if st and st.state not in _UNSET else None
    if not isinstance(gate, Mapping) or gate.get("allowed") is not True:
        return False
    mode = (info.get("inputs") or {}).get("run_mode", "advise")
    if mode == "ask":
        advice: Mapping[str, Any] = next((r for r in reversed(tracker.state.get("advice") or [])
                       if r["automation"] == data["automation"]), {})
        if (not data.get("advice_id") or advice.get("id") != data["advice_id"]
                or advice.get("blueprint") != data["blueprint"] or advice.get("status") not in ("approved", "followed")
                or float(advice.get("expires_ts") or 0) <= time.time()):
            return False
    elif mode != "act":
        return False
    return data["operation"] != "start" or da.valid_start(hass.states.get(entity), method, data.get("new"))


async def _handle_dhw_write(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    await require_admin_if_user(hass, call)
    from .services import _resolve_optional_coordinator
    tracker = tracker_of(_resolve_optional_coordinator(hass, call.data["entry_id"]))
    if tracker is None:
        return {"applied": False}
    peers = []
    for entry in hass.config_entries.async_entries(DOMAIN):
        peer = tracker_of(getattr(entry, "runtime_data", None))
        if peer is not None and peer is not tracker:
            peers.append(peer)
    data = dict(call.data)
    return await tracker.async_dhw_write(data, call.context, peers,
                                         lambda: _dhw_authorized(hass, tracker, data))


async def _handle_report(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    # DCM puts a reported entity back later and can run the automation of an advice.
    await require_control_if_user(hass, call, [
        str(e).removesuffix(ch.SCHEDULE_SUFFIX) for e in (call.data["automation"], call.data.get("entity")) if e])
    from .services import _resolve_optional_coordinator
    coord = _resolve_optional_coordinator(hass, call.data.get("entry_id"))
    tracker = tracker_of(coord)
    if tracker is None:
        return {"recorded": False}
    known = tracker.state.get("controllers") or {}
    if call.data["automation"] not in known and len(known) >= MAX_REPORTERS:
        _LOGGER.warning("Change not recorded: %d automations report already", len(known))
        return {"recorded": False}
    return tracker.report(dict(call.data), call.context)


async def _handle_set_active(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    await require_admin_if_user(hass, call)
    from .services import _resolve_optional_coordinator
    coord = _resolve_optional_coordinator(hass, call.data.get("entry_id"))
    tracker = tracker_of(coord)
    if tracker is None:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_entry")
    return await tracker.async_set_active(call.data["automation"], call.data["active"],
                                          call.data["turn_off_conflicting"], call.data.get("confirmed_conflicts"))


async def _handle_release(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    await require_admin_if_user(hass, call)
    from .services import _resolve_optional_coordinator
    coord = _resolve_optional_coordinator(hass, call.data.get("entry_id"))
    tracker = tracker_of(coord)
    if tracker is None:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_entry")
    ents = ch.select(tracker.state, automation=call.data.get("automation"),
                     entity=call.data.get("entity"))
    recs = await tracker.async_release(ents, "service")
    return {"released": [r["entity"] for r in recs if r["ok"]],
            "failed": [{"entity": r["entity"], "error": r.get("error")} for r in recs if not r["ok"]],
            "held": ch.select(tracker.state)}


async def _handle_dismiss(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    await require_admin_if_user(hass, call)
    from .services import _resolve_optional_coordinator
    coord = _resolve_optional_coordinator(hass, call.data.get("entry_id"))
    tracker = tracker_of(coord)
    if tracker is None:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_entry")
    rec = tracker.dismiss_advice(str(call.data["advice_id"]))
    if rec is None:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="advice_not_open",
                                     translation_placeholders={"id": str(call.data["advice_id"])})
    tracker.coordinator.async_update_listeners()
    return {"dismissed": rec["id"], "automation": rec["automation"]}


async def _handle_approve(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    await require_admin_if_user(hass, call)
    from .services import _resolve_optional_coordinator
    coord = _resolve_optional_coordinator(hass, call.data.get("entry_id"))
    tracker = tracker_of(coord)
    if tracker is None:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_entry")
    rec = tracker.approve_advice(str(call.data["advice_id"]))
    if rec is None:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="advice_not_open",
                                     translation_placeholders={"id": str(call.data["advice_id"])})
    tracker.coordinator.async_update_listeners()
    return {"approved": rec["id"], "automation": rec["automation"]}


async def async_release_removed_entry(hass: HomeAssistant, entry_id: str) -> list[dict[str, Any]]:
    """#646 §1: the integration is removed: put back what its blueprints held."""
    store: Store[dict[str, Any]] = Store(hass, STORE_VERSION, f"{DOMAIN}.control_{entry_id}")
    try:
        state = ct.normalize(await store.async_load())
    except (OSError, ValueError):
        _LOGGER.warning("control store unreadable on removal, nothing released", exc_info=True)
        return []
    out = await async_restore(hass, state, ch.select(state), "uninstall")
    if out:
        await store.async_save(state)
    return out


def async_register_control_service(hass: HomeAssistant) -> None:
    hass.services.async_register(DOMAIN, SERVICE_DHW_WRITE, partial(_handle_dhw_write, hass),
                                 schema=SCHEMA_DHW_WRITE, supports_response=SupportsResponse.ONLY)
    hass.services.async_register(DOMAIN, SERVICE_REPORT_ACTION, partial(_handle_report, hass),
                                 schema=SCHEMA_REPORT, supports_response=SupportsResponse.OPTIONAL)
    hass.services.async_register(DOMAIN, SERVICE_SET_ACTIVE, partial(_handle_set_active, hass),
                                 schema=SCHEMA_SET_ACTIVE, supports_response=SupportsResponse.OPTIONAL)
    hass.services.async_register(DOMAIN, SERVICE_RELEASE, partial(_handle_release, hass),
                                 schema=SCHEMA_RELEASE, supports_response=SupportsResponse.OPTIONAL)
    hass.services.async_register(DOMAIN, SERVICE_DISMISS_ADVICE, partial(_handle_dismiss, hass),
                                 schema=SCHEMA_DISMISS_ADVICE, supports_response=SupportsResponse.OPTIONAL)
    hass.services.async_register(DOMAIN, SERVICE_APPROVE_ADVICE, partial(_handle_approve, hass),
                                 schema=SCHEMA_APPROVE_ADVICE, supports_response=SupportsResponse.OPTIONAL)
