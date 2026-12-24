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
import time
from typing import Any

import voluptuous as vol

from homeassistant.auth.permissions.const import POLICY_CONTROL
from homeassistant.components.websocket_api.connection import ActiveConnection
from homeassistant.components.websocket_api.decorators import async_response, websocket_command
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)
COMMAND = f"{DOMAIN}/tank_target"
WAIT_S = 180.0          # the unit reports a new target within a few minutes
KEEP_S = 1800.0
NEAR_K = 0.6
_READING = "_dhw_setpoint"


def _number(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _reading(hass: HomeAssistant, entity: str | None) -> State | None:
    """The hot-water setpoint the unit itself reports, on the device of ``entity``."""
    registry = er.async_get(hass)
    row = registry.async_get(entity) if entity else None
    if row is None or not row.device_id or row.platform != "mqtt":
        return None
    found = [r.entity_id for r in er.async_entries_for_device(registry, row.device_id)
             if r.domain == "sensor" and r.platform == "mqtt" and r.unique_id.endswith(_READING)]
    return hass.states.get(found[0]) if len(found) == 1 else None


class TargetChange:
    """The last change made from the Planner and what the unit says about it. One per DhwUsage."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.lock = asyncio.Lock()
        self.request: dict[str, Any] | None = None

    def begin(self, seen: dict[str, Any], value: float | None, tank: str | None, now: float) -> None:
        unit = _reading(self.hass, tank)
        self.request = {"at": now, "value": value, "route": seen["route"], "entity": seen["entity"], "state": "wait",
                        "before": _number(unit.state) if unit else None}

    def _confirmed(self, asked: dict[str, Any], found: dict[str, Any], tank: str | None) -> bool:
        unit, control = _reading(self.hass, tank), self.hass.states.get(asked["entity"])
        value = _number(unit.state) if unit else None
        if (unit is None or value is None or control is None or found["reason"] is not None
                or unit.last_reported.timestamp() <= asked["at"]):
            return False
        near = asked["value"] is None or abs(value - asked["value"]) <= NEAR_K
        if asked["route"] == "espaltherma":
            # ESPAltherma tells whether it holds a target; the same report must come after the command.
            return bool(near and control.last_reported.timestamp() > asked["at"]
                        and found["by"] == ("curve" if asked["value"] is None else "set"))
        # These controls do not tell who set it: only a reading that moved to the new value does.
        return bool(near and asked["before"] is not None and abs(value - asked["before"]) > NEAR_K)

    def with_request(self, found: dict[str, Any] | None, tank: str | None) -> dict[str, Any] | None:
        asked = self.request
        if found is None or asked is None:
            return found
        now = time.time()
        if now - asked["at"] > KEEP_S:
            self.request = None
            return found
        if asked["state"] != "done":
            same = (found["route"], found["entity"]) == (asked["route"], asked["entity"])
            asked["state"] = ("done" if same and self._confirmed(asked, found, tank)
                              else "wait" if now - asked["at"] <= WAIT_S else "late")
        return {**found, "request": {"at": round(asked["at"], 3), "value": asked["value"], "state": asked["state"]}}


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
