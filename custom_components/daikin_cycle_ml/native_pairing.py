"""Private, read-only review of explicitly selected alternate equipment routes."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any, cast
from uuid import uuid4

import voluptuous as vol

from homeassistant.components.websocket_api.connection import ActiveConnection
from homeassistant.components.websocket_api.decorators import (
    async_response,
    require_admin,
    websocket_command,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store

from .blueprint_support import (
    _ESP_DHW,
    _ESP_LWT,
    _setpoint_of,
    installation_entity_identity,
    installation_source_identity,
)
from .const import DOMAIN
from .native_journal import digest, encode
from .native_profiles import identity
from .native_provider import Blocked, require
from .native_routes import Route, fresh, observe

COMMAND = f"{DOMAIN}/native_pairing"
KEY = f"{DOMAIN}.native_pairing"
_OPERATIONS = {
    ("onecta", "heating_offset"): ("daikin_onecta", "number", "offset"),
    ("onecta", "hot_water_boost"): ("daikin_onecta", "water_heater", "performance"),
    ("espaltherma_v2", "heating_target"): ("mqtt", "number", "target"),
    ("espaltherma_v2", "hot_water_target"): ("mqtt", "number", "target"),
}
CHOICES = tuple(f"{backend}-{operation}" for backend, operation in _OPERATIONS)


@dataclass
class Review:
    """A saved link is an operator review, not commissioning or write authority."""

    store: Store[dict[str, Any]]
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    pending: dict[str, tuple[str, str, float, str]] = field(default_factory=dict)


def _review(hass: HomeAssistant) -> Review:
    if KEY not in hass.data:
        hass.data[KEY] = Review(Store(hass, 1, KEY, private=True, atomic_writes=True))
    return cast(Review, hass.data[KEY])


def _snapshot(hass: HomeAssistant, entry: Any, pick: dict[str, str]) -> dict[str, Any]:
    backend, operation = pick["backend"], pick["operation"]
    target, sensor = pick["target"], pick["feedback"]
    rule = _OPERATIONS.get((backend, operation))
    require(rule and target != sensor, "unsupported_operation")
    assert rule
    platform, domain, role = rule
    origin = installation_source_identity(hass, entry)
    destination = installation_entity_identity(hass, target, platform)
    require(origin and destination and origin != destination
            and installation_entity_identity(hass, sensor, platform) == destination, "inconsistent_registry")
    assert origin and destination
    other_sources = (installation_source_identity(hass, other)
                     for other in hass.config_entries.async_entries(DOMAIN) if other.entry_id != entry.entry_id)
    require(destination not in other_sources, "another_installation_uses_route")
    registry = er.async_get(hass)
    siblings = [row for row in er.async_entries_for_device(registry, destination[0])
                if installation_entity_identity(hass, row.entity_id, platform) == destination]
    row = registry.async_get(target)
    readback = registry.async_get(sensor)
    require(row and row.domain == domain and readback and readback.domain == "sensor", "unsupported_operation")
    assert row and readback
    refs = [identity(hass, target), identity(hass, sensor)]
    now = time.time()
    if backend == "onecta":
        zone_offsets = [r for r in siblings if r.domain == "number" and r.translation_key == "leaving_water_offset"]
        if role == "offset":
            modes = [r.entity_id for r in siblings if r.domain == "sensor" and r.translation_key == "setpointmode"]
            require(zone_offsets == [row] and len(modes) == 1
                    and _setpoint_of(fresh(hass, modes[0], now).state) == "weather_dependent", "unverified_main_zone")
            refs.append(identity(hass, modes[0]))
            feedback = [r for r in siblings if r.domain == "sensor" and
                        (r.unique_id == row.unique_id + "_feedback"
                         or r.translation_key == "leaving_water_offset_feedback")]
        else:
            require([r for r in siblings if r.domain == "water_heater"] == [row], "ambiguous_tank")
            feedback = [r for r in siblings if r.domain == "sensor" and r.unique_id == row.unique_id + "_feedback"]
    else:
        pattern = _ESP_LWT if operation == "heating_target" else _ESP_DHW
        candidates = [r for r in siblings if r.domain == "number" and pattern.search(r.entity_id)
                      and not any(word in (r.entity_id + " " + r.unique_id).lower()
                                  for word in ("additional", "zone_2", "zone2", "_add_"))]
        require(candidates == [row], "ambiguous_ram_target")
        feedback = [r for r in siblings if r.domain == "sensor" and r.unique_id == row.unique_id + "_feedback"]
    require(feedback == [readback], "independent_feedback_required")
    # This proves that the requested adapter exposes a distinct live readback, not
    # that the adapter is wired to the same pump or that a subsequent write is safe.
    observe(hass, Route(backend, role, (target,), (sensor,), "", ""), now)
    fingerprint = digest(encode([entry.entry_id, "main", origin, destination, operation, refs]))
    return {**pick, "zone": "main", "binding": fingerprint, "device": destination[0],
            "origin": list(origin), "status": "needs_physical_confirmation", "can_write": False}


async def administer(hass: HomeAssistant, entry: Any, user: str, request: dict[str, Any]) -> dict[str, Any]:
    review = _review(hass)
    action = request["action"]
    async with review.lock:
        data = await review.store.async_load() or {}
        saved = dict(data.get(entry.entry_id, {}))
        now = time.monotonic()
        review.pending = {actor: value for actor, value in review.pending.items() if value[2] >= now}
        if action == "list":
            routes = []
            for choice in saved.values():
                try:
                    current = _snapshot(hass, entry, choice)
                    good = current["binding"] == choice["binding"]
                except (ValueError, KeyError, TypeError, OverflowError):
                    good = False
                routes.append({**choice, "status": "needs_commissioning" if good else "review_required"})
            return {"routes": routes}
        key = request["backend"] + ":" + request["operation"]
        require((request["backend"], request["operation"]) in _OPERATIONS, "unsupported_operation")
        if action == "remove":
            saved.pop(key, None)
        else:
            pick = {field: request[field] for field in ("backend", "operation", "target", "feedback")}
            route = _snapshot(hass, entry, pick)
            # A removed DCM installation no longer owns a read-only review.
            # Keep disabled/reconfigured entries reserved until explicitly unlinked.
            installations = {other.entry_id for other in hass.config_entries.async_entries(DOMAIN)}
            require(not any(
                choice["device"] == route["device"]
                for other, choices in data.items() if other != entry.entry_id and other in installations
                for choice in choices.values()), "another_installation_uses_route")
            if action == "review":
                token = uuid4().hex
                review.pending[user] = (entry.entry_id, route["binding"], now + 300, token)
                return {**route, "review_token": token}
            expected = review.pending.pop(user, None)
            require(expected and expected[:2] == (entry.entry_id, route["binding"])
                    and expected[3] == request.get("review_token") and request.get("same_physical_pump") is True,
                    "review_required")
            saved[key] = {**route, "status": "needs_commissioning"}
        await review.store.async_save({**data, entry.entry_id: saved})
        # Another administrator may have removed or replaced the reviewed
        # destination while a confirmation dialog was still open.
        review.pending = {actor: value for actor, value in review.pending.items()
                          if value[0] != entry.entry_id}
        return {"routes": list(saved.values())}


@websocket_command({
    vol.Required("type"): COMMAND,
    vol.Required("entry_id"): vol.All(str, vol.Length(min=1, max=128)),
    vol.Required("action"): vol.In(("list", "review", "confirm", "remove")),
    vol.Optional("backend"): vol.In(("onecta", "espaltherma_v2")),
    vol.Optional("operation"): vol.In(tuple(operation for _, operation in _OPERATIONS)),
    vol.Optional("target"): cv.entity_id,
    vol.Optional("feedback"): cv.entity_id,
    vol.Optional("review_token"): vol.All(str, vol.Length(min=32, max=32)),
    vol.Optional("same_physical_pump"): bool,
})
@require_admin
@async_response
async def pairing(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    try:
        entry = hass.config_entries.async_get_entry(msg["entry_id"])
        require(entry and entry.domain == DOMAIN and not entry.disabled_by
                and connection.user.is_active, "unknown_installation")
        result = await administer(hass, entry, connection.user.id, msg)
    except Blocked as exc:
        connection.send_error(msg["id"], "pairing_blocked", str(exc))
    except (ValueError, KeyError, TypeError, OSError, OverflowError):
        connection.send_error(msg["id"], "pairing_blocked", "incomplete_evidence")
    else:
        connection.send_result(msg["id"], result)
