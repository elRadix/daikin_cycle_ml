"""#1614: the user changes the tank target in the Planner.

Only a press on the button gets here. The control is looked up again at that
moment: the command goes out when it is still the control, the owner and the way
back the user saw. The unit confirms it, not the control: a reading of the unit
made after the command, together with a target that is no longer (or again) the
unit's own curve. An equal number alone proves nothing.
"""
from __future__ import annotations

import asyncio
import logging
import math
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any

import voluptuous as vol

from homeassistant.auth.permissions.const import POLICY_CONTROL
from homeassistant.components.websocket_api.connection import ActiveConnection
from homeassistant.components.websocket_api.decorators import async_response, websocket_command
from homeassistant.core import Event, HomeAssistant, State, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_state_report_event,
)

from .blueprint_support import installation_entity_identity
from .const import DOMAIN
from .native_liveness import is_current

_LOGGER = logging.getLogger(__name__)
COMMAND = f"{DOMAIN}/tank_target"
WAIT_S = 180.0          # the unit reports a new target within a few minutes
KEEP_S = 1800.0
HELD_S = 86400.0         # #1623: after a confirmation, how long to notice that the unit went back to its curve
RELEASED_S = 43200.0    # and how long the card then says so
NEAR_K = 0.6
_READING = "_dhw_setpoint"
_ATTRIBUTE = "DHW setpoint"


def _number(value: Any) -> float | None:
    try:
        x = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return x if math.isfinite(x) else None      # #1637: "nan" / "inf" is no reading


def _sources(hass: HomeAssistant, control: str, tank: str | None) -> dict[str, str | None]:
    """Where the unit itself reports its hot-water setpoint: entity -> attribute (None: the state).

    ESPAltherma's own sensor, on the device of the control or else of the tank sensor: these can be two devices.
    And the tank sensor, when it holds every value as an attribute. Being registered does not make one of them report."""
    registry, out = er.async_get(hass), dict[str, str | None]()
    for entity in (control, tank):
        row = registry.async_get(entity) if entity else None
        scope = installation_entity_identity(hass, entity, "mqtt") if entity else None
        if row is None or not row.device_id or scope is None:
            continue
        found = [r.entity_id for r in er.async_entries_for_device(registry, row.device_id)
                 if r.domain == "sensor" and r.unique_id.endswith(_READING)
                 and installation_entity_identity(hass, r.entity_id, "mqtt") == scope]
        if found:
            if len(found) == 1:
                out[found[0]] = None
            break
    if tank and tank not in out and installation_entity_identity(hass, tank, "mqtt"):
        out[tank] = _ATTRIBUTE
    return out


def _trusted(state: State | None) -> bool:
    return bool(state and state.state not in ("unknown", "unavailable")
                and not any(state.attributes.get(k) for k in ("retained", "assumed_state", "restored"))
                and not state.context.user_id and not state.context.parent_id)


def _value(hass: HomeAssistant, entity: str, attribute: str | None) -> float | None:
    state = hass.states.get(entity)
    if not _trusted(state):
        return None
    assert state is not None
    return _number(state.attributes.get(attribute) if attribute else state.state)


class TargetChange:
    """The last change made from the Planner and what the unit says about it. One per DhwUsage."""

    def __init__(self, hass: HomeAssistant, publish: Callable[[], None] | None = None) -> None:
        self.hass = hass
        self.lock = asyncio.Lock()
        self.request: dict[str, Any] | None = None
        self._publish = publish
        self._stops: list[Callable[[], None]] = []

    def begin(self, seen: dict[str, Any], value: float | None, tank: str | None, now: float) -> None:
        # Every source keeps its own reading from before the command.
        before = {entity: _value(self.hass, entity, attribute)
                  for entity, attribute in _sources(self.hass, seen["entity"], tank).items()}
        self.request = {"at": now, "value": value, "route": seen["route"], "entity": seen["entity"], "state": "wait",
                        "tank": tank, "before": before, "there": self._there(seen, value, before)}
        self._watch([seen["entity"], *before])

    def _there(self, seen: dict[str, Any], value: float | None, readings: dict[str, float | None]) -> bool:
        """ESPAltherma already holds this target and the unit reads it: a repeat changes nothing and brings no new report (#2035)."""
        control = self.hass.states.get(seen["entity"])
        known = [v for v in readings.values() if v is not None]
        return bool(seen["route"] == "espaltherma" and value is not None and known and _trusted(control)
                    and control is not None and _number(control.attributes.get("held")) == value
                    and all(abs(v - value) <= NEAR_K for v in known))

    def _watch(self, entities: list[str]) -> None:
        """#1623: look at every report. A target can come and go between two updates of the sensor."""
        self.close()
        if self._publish is None:
            return
        publish = self._publish

        @callback
        def look(_event: Event[Any] | datetime) -> None:
            publish()

        self._stops = [async_track_state_change_event(self.hass, entities, look),
                       async_track_state_report_event(self.hass, entities, look),
                       async_call_later(self.hass, WAIT_S + 1, look)]

    def close(self) -> None:
        while self._stops:
            self._stops.pop()()

    def _forget(self) -> None:
        self.request = None
        self.close()

    def _confirmed(self, asked: dict[str, Any], found: dict[str, Any], tank: str | None) -> bool:
        control = self.hass.states.get(asked["entity"])
        if control is None or not _trusted(control) or found["reason"] is not None or tank != asked["tank"]:
            return False
        if asked.get("there") is True and found["by"] == "set":
            now = time.time()
            readings = {entity: _value(self.hass, entity, attribute)
                        for entity, attribute in _sources(self.hass, asked["entity"], tank).items()}
            live = [control, *(s for entity, v in readings.items() if v is not None and (s := self.hass.states.get(entity)))]
            if self._there(asked, asked["value"], readings) and all(is_current(self.hass, s, now) for s in live):
                return True
        if asked["route"] == "espaltherma" and (                  # it tells whether it holds a target
                control.last_reported.timestamp() <= asked["at"]
                or found["by"] != ("curve" if asked["value"] is None else "set")):
            return False
        proven, fresh = False, list[float]()
        for entity, attribute in _sources(self.hass, asked["entity"], tank).items():
            state, value = self.hass.states.get(entity), _value(self.hass, entity, attribute)
            if state is None or value is None or state.last_reported.timestamp() <= asked["at"]:
                continue                        # says nothing about this command
            fresh.append(value)
            if any(abs(value - other) > NEAR_K for other in (asked["value"], fresh[0]) if other is not None):
                return False                    # the unit is not there yet, or two sources disagree
            before = asked["before"].get(entity)
            # The other controls do not tell who set it: only a reading that moved to the new value does.
            proven = proven or (entity in asked["before"] and (
                asked["route"] == "espaltherma" or (before is not None and abs(value - before) > NEAR_K)))
        return proven

    def _follow(self, asked: dict[str, Any], found: dict[str, Any]) -> None:
        """A confirmed ESPAltherma target can end by itself: the unit is back on its own curve and nobody asked here."""
        control = self.hass.states.get(asked["entity"])
        if found["by"] == "smart":
            self._forget()                      # from here on Smart hot water decides
        elif control is None or not _trusted(control) or found["reason"] is not None or control.last_reported.timestamp() <= asked["confirmed"]:
            return
        elif found["by"] == "curve":
            asked.update(state="released", released=control.last_reported.timestamp())
            self.close()
        elif _number(control.state) != asked["value"]:
            self._forget()                      # another temperature was set elsewhere

    def with_request(self, found: dict[str, Any] | None, tank: str | None) -> dict[str, Any] | None:
        asked = self.request
        if found is None or asked is None:
            return found
        now = time.time()
        same = (found["route"], found["entity"]) == (asked["route"], asked["entity"])
        if asked["state"] in ("wait", "late") and now - asked["at"] <= KEEP_S:
            if same and self._confirmed(asked, found, tank):
                asked.update(state="done", confirmed=now)
            else:
                asked["state"] = "wait" if now - asked["at"] <= WAIT_S else "late"
        elif asked["state"] == "done" and same and asked["route"] == "espaltherma" and asked["value"] is not None:
            self._follow(asked, found)
        state = asked["state"]
        if state == "released":
            if now - asked["released"] > RELEASED_S:
                self._forget()
                return found
        elif now - asked["at"] > KEEP_S:
            if state != "done" or now - asked["at"] > HELD_S:
                self._forget()
            return found
        if self.request is None:
            return found
        return {**found, "request": {"at": round(asked["at"], 3), "value": asked["value"], "state": state,
                                     **{key: round(asked[key], 3) for key in ("confirmed", "released") if key in asked}}}


def _refused(found: dict[str, Any] | None, msg: dict[str, Any]) -> bool:
    """The user decided on what the card showed. Anything else now means: look again first."""
    if not found or found["entity"] is None or found["reason"] is not None:
        return True
    if any(found[key] != msg[key] for key in ("route", "entity", "by")):
        return True
    if "value" not in msg:
        return not found["restore"] or found["restore"] != msg.get("restore")
    steps = (msg["value"] - found["min"]) / found["step"]
    return not found["min"] <= msg["value"] <= found["max"] or abs(steps - round(steps)) > 1e-6


@websocket_command({
    vol.Required("type"): COMMAND,
    vol.Required("entry_id"): vol.All(str, vol.Length(min=1, max=128)),
    vol.Required("route"): vol.In(("espaltherma", "p1p2", "onecta")),
    vol.Required("entity"): cv.entity_id,
    vol.Required("by"): vol.In(("curve", "set")),
    vol.Exclusive("value", "change"): vol.All(vol.Coerce(float), vol.Range(min=20, max=80)),
    vol.Exclusive("restore", "change"): cv.entity_id,
})
@async_response
async def tank_target(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Set the target, or give the unit its own curve back."""
    entry = hass.config_entries.async_get_entry(msg["entry_id"])
    usage = getattr(getattr(entry, "runtime_data", None), "dhw_tank", None) if entry and entry.domain == DOMAIN else None
    target = msg.get("restore") or msg["entity"]
    if usage is None or ("value" in msg) == ("restore" in msg):
        connection.send_error(msg["id"], "changed", "Look again first")
        return
    if not connection.user.permissions.check_entity(target, POLICY_CONTROL):
        connection.send_error(msg["id"], "unauthorized", "Not allowed")
        return
    change: TargetChange = usage.target_change
    if change.lock.locked():
        connection.send_error(msg["id"], "changed", "A change is under way")
        return
    async with change.lock:
        found = usage.target()
        if _refused(found, msg):
            connection.send_error(msg["id"], "changed", "Look again first")
            return
        domain, service, data = (
            ("button", "press", {}) if "restore" in msg else
            ("number", "set_value", {"value": msg["value"]}) if msg["route"] == "espaltherma" else
            (target.split(".")[0], "set_temperature", {"temperature": msg["value"]}))
        if (follow := getattr(usage, "follow", None)) is not None:
            await follow.choose(msg.get("value"))     # #1957: the user decides, and DCM keeps it
        change.begin(found, msg.get("value"), usage.tank_entity(), time.time())
        try:
            await hass.services.async_call(domain, service, {**data, "entity_id": target}, blocking=True,
                                           context=connection.context(msg))
        except (HomeAssistantError, ValueError, OSError) as err:
            # It can have left before it failed: the request stays open until the unit answers.
            _LOGGER.warning("Tank target: the control reported an error (%s)", type(err).__name__)
            connection.send_error(msg["id"], "uncertain", "The control reported an error")
            return
    assert change.request is not None
    connection.send_result(msg["id"], {"at": round(change.request["at"], 3)})
