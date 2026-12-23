"""DCM connects its controllers by itself when there is nothing to choose (#1561).

A connection says which control belongs to this heat pump and which reading
confirms it. DCM only knows that for its own data source and for a controller
the user confirmed once. From there it adds the other operations of the same
device, when there is one control and one confirming reading. It is not
permission: an administrator still allows each function. A user's own choice always wins, and a removed connection stays
away until the user connects it again.
"""
from __future__ import annotations

import time
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN
from .native_provider import Blocked
from .native_unit import bridge

EVERY_S = 300
OFF = "auto_off"


def _single(hass: HomeAssistant, entry: Any) -> bool:
    """With a second heat pump in Home Assistant, only the user knows what belongs together."""
    return [other.entry_id for other in hass.config_entries.async_entries(DOMAIN)
            if not other.disabled_by] == [entry.entry_id]


def _related(hass: HomeAssistant, device: str | None, known: set[str]) -> bool:
    """The same device, the same bridge, or a part of the same Onecta unit (its hot-water tank)."""
    if not device:
        return False
    if device in known or (name := bridge(hass, device)) and name in {bridge(hass, other) for other in known}:
        return True
    registry = dr.async_get(hass)
    row = registry.async_get(device)
    return getattr(row, "via_device_id", None) in known or any(
        getattr(registry.async_get(other), "via_device_id", None) == device for other in known)


def known_devices(hass: HomeAssistant, entry: Any, saved: dict[str, Any]) -> set[str]:
    """Devices that belong to this heat pump: DCM's own source, and what the user confirmed.

    An equal temperature is no proof. Two heat pumps can have the same setpoint."""
    from .blueprint_support import installation_source_identity

    origin = installation_source_identity(hass, entry)
    return {origin[0], *(device for link in saved.values() if not link.get("auto")
                         for device in (link["device"], *link.get("devices", ())))} if origin else set()


def _only(hass: HomeAssistant, entry: Any, route: str, known: set[str]) -> dict[str, str] | None:
    """The one control of this operation, or nothing when there is a choice to make."""
    from .native_pairing import review_candidates

    rows = review_candidates(hass, entry, route)
    registry = er.async_get(hass)
    found = [registry.async_get(row["target"]) for row in rows]
    usable = [row for row in rows if row["selectable"]]
    if len(usable) != 1 or len({row.device_id for row in found if row}) != 1:
        return None
    pick = usable[0]
    ends = [registry.async_get(pick[key]) for key in ("target", "feedback")]
    if not all(row and _related(hass, row.device_id, known) for row in ends):
        return None
    backend, operation = route.split("-", 1)
    return dict(backend=backend, operation=operation, target=pick["target"], feedback=pick["feedback"])


async def connect(runtime: Any) -> bool:
    """Save what is certain. Runs before the scan chooses its routes."""
    from .native_pairing import CHOICES, _check_owner, _in_use, _review, _snapshot

    hass, entry, now = runtime.hass, runtime.entry, time.monotonic()
    if now < getattr(runtime, "autoconnect_at", 0.0) or not _single(hass, entry):
        return False
    runtime.autoconnect_at = now + EVERY_S
    review = _review(hass)
    async with review.lock:
        data = await review.store.async_load() or {}
        review.saved = data
        saved, refused = dict(data.get(entry.entry_id, {})), data.get(OFF, {}).get(entry.entry_id, [])
        known = known_devices(hass, entry, saved)
        added = False
        for route in CHOICES:
            key = route.replace("-", ":", 1)
            old = saved.get(key)
            if key in refused or (old and not old.get("auto")):
                continue
            pick = _only(hass, entry, route, known)
            if pick is None:
                continue
            try:
                link = _snapshot(hass, entry, pick, aged=True)
                _check_owner(hass, entry, link, data)
                if old and (old["binding"] == link["binding"] or await _in_use(entry)):
                    continue
            except (Blocked, ValueError, KeyError, TypeError, OverflowError):
                continue
            link.pop("diagnostic", None)
            saved[key] = {**link, "status": "needs_commissioning", "auto": True}
            added = True
        if added:
            updated = {**data, entry.entry_id: saved}
            await review.store.async_save(updated)
            review.saved = updated
    return added
