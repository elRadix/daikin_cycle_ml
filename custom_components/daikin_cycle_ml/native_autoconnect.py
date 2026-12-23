"""DCM connects its controllers by itself when there is nothing to choose (#1561).

A connection says which control belongs to this heat pump and which reading
confirms it. With one heat pump, one control and one confirming reading, the
user has nothing to add. It is not permission: an administrator still allows
each function. A user's own choice always wins, and a removed connection stays
away until the user connects it again.
"""
from __future__ import annotations

import math
import time
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN
from .native_provider import Blocked
from .native_unit import setpoint

EVERY_S = 300
# The bridge shows whole degrees, and both controllers report at their own moment.
SAME_K = 1.5
OFF = "auto_off"


def _single(hass: HomeAssistant, entry: Any) -> bool:
    """With a second heat pump in Home Assistant, only the user knows what belongs together."""
    return [other.entry_id for other in hass.config_entries.async_entries(DOMAIN)
            if not other.disabled_by] == [entry.entry_id]


def _same_pump(hass: HomeAssistant, entry: Any, row: er.RegistryEntry, water: Any) -> bool:
    """Does this bridge read the same water setpoint as DCM's own source?"""
    from .blueprint_support import installation_source_identity
    from .native_profiles import identity
    from .native_unit import same_source

    origin = installation_source_identity(hass, entry)
    if origin and same_source(hass, identity(hass, row.entity_id), origin):
        return True
    bridge = row.unique_id.removeprefix("P1P2MQTT_").split("_S0_")[0].removesuffix("_LWT_Heating")
    deviation = er.async_get(hass).async_get_entity_id("sensor", "mqtt", f"P1P2MQTT_{bridge}_S0_Deviation_Heating_0")
    state = hass.states.get(setpoint(hass, deviation)) if deviation else None
    try:
        return state is not None and math.fabs(float(state.state) - float(water)) <= SAME_K
    except (TypeError, ValueError):
        return False


def _only(hass: HomeAssistant, entry: Any, route: str, water: Any) -> dict[str, str] | None:
    """The one control of this operation, or nothing when there is a choice to make."""
    from .native_pairing import review_candidates

    rows = review_candidates(hass, entry, route)
    registry = er.async_get(hass)
    found = [registry.async_get(row["target"]) for row in rows]
    usable = [row for row in rows if row["selectable"]]
    if len(usable) != 1 or len({row.device_id for row in found if row}) != 1:
        return None
    row = registry.async_get(usable[0]["target"])
    if route.startswith("p1p2-") and not (row and _same_pump(hass, entry, row, water)):
        return None
    backend, operation = route.split("-", 1)
    return dict(backend=backend, operation=operation, target=usable[0]["target"], feedback=usable[0]["feedback"])


async def connect(runtime: Any, water: Any) -> bool:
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
        added = False
        for route in CHOICES:
            key = route.replace("-", ":", 1)
            old = saved.get(key)
            if key in refused or (old and not old.get("auto")):
                continue
            pick = _only(hass, entry, route, water)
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
