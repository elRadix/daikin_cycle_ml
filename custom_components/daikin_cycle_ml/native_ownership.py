"""Reject ambiguous pump ownership. A policy label can veto but never grant access."""
from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from .blueprint_support import installation_source_identity
from .const import DOMAIN


def shared_device(hass: HomeAssistant, entry: str, device: str) -> bool:
    """Check all configured sources, including entries without an active runtime."""
    registry = dr.async_get(hass)
    local = registry.async_get(device)
    serial = (getattr(local, "serial_number", None) or "").strip().casefold()
    for other in hass.config_entries.async_entries(DOMAIN):
        if other.entry_id != entry:
            source = installation_source_identity(hass, other)
            if source:
                peer = registry.async_get(source[0])
                # Identical serials can veto writers across different bridges.
                # A serial number never establishes permission to use a device.
                if source[0] == device or (serial and serial == (getattr(peer, "serial_number", None) or "").strip().casefold()):
                    return True
    return False


def isolate(pins: dict[str, Any], entry: str) -> dict[str, Any]:
    """Evaluate the complete local policy, including temporarily offline routes."""
    if not pins or "invalid" in pins:
        return pins
    pumps: dict[str, set[str]] = {}
    backends: dict[str, set[str]] = {}
    claims: dict[str, set[str]] = {}
    for pin in pins.values():
        if not isinstance(pin, dict) or not isinstance(pin.get("scope"), dict):
            return {"invalid": True}
        scope = pin["scope"]
        owner, adapter = scope.get("entry"), scope.get("backend")
        key = pin.get("pump_id", "")
        if not all(isinstance(v, str) and v.strip() for v in (owner, adapter)) or not isinstance(key, str):
            return {"invalid": True}
        key = key.strip().casefold()
        pumps.setdefault(owner, set()).add(key)
        backends.setdefault(owner, set()).add(adapter)
        if key:
            claims.setdefault("pump:" + key, set()).add(owner)
        for group in ("targets", "sensors"):
            names = scope.get(group)
            if not isinstance(names, list) or not names or not all(isinstance(v, str) and v for v in names):
                return {"invalid": True}
            for entity in names:
                claims.setdefault("entity:" + entity, set()).add(owner)
    if entry in pumps and (
        len(pumps[entry]) != 1 or len(backends[entry]) != 1
        or (len(pumps) > 1 and any("" in ids for ids in pumps.values()))
        or any(entry in owners and len(owners) > 1 for owners in claims.values())
    ):
        return {"invalid": True}
    return pins
