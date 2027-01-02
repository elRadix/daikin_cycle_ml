"""Discover candidate controllers and extend reviewed physical connections.

A unique Onecta or ESPAltherma device suggests a candidate, but a model match
does not establish the same physical pump. An administrator must review that
cross-device connection first. Same-source bridge groups and registry children
of an already reviewed controller may be connected automatically. Per-function
permission and qualification remain independent.
"""
from __future__ import annotations

import time
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN
from .native_provider import Blocked
from .native_trim_discovery import device_owners
from .native_unit import discovery_stem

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
    if device in known:
        return True
    registry = dr.async_get(hass)
    row = registry.async_get(device)
    if row and (name := discovery_stem(hass, device)) and any(
            discovery_stem(hass, other) == name and (peer := registry.async_get(other))
            and device_owners(row) & device_owners(peer) for other in known):
        return True
    return getattr(row, "via_device_id", None) in known or any(
        getattr(registry.async_get(other), "via_device_id", None) == device for other in known)


def onecta_unit(hass: HomeAssistant) -> str | None:
    """The Onecta unit when Home Assistant has exactly one Daikin heat pump in Onecta.

    With one DCM installation that unit is a suggested candidate: Onecta then comes
    first and ESPAltherma v2 is its backup, by the default order. With two
    units, or a control on a device outside the unit, the user chooses."""
    from .native_pairing import _matches

    rows = [row for row in er.async_get(hass).entities.values() if row.platform == "daikin_onecta"]
    devices = {operation: {row.device_id for row in rows if row.device_id and _matches(row, "onecta", operation)}
               for operation in ("space_heating", "heating_offset", "hot_water_schedule", "hot_water_boost")}
    units = devices["space_heating"] or devices["hot_water_schedule"] | devices["hot_water_boost"]
    if len(units) != 1:
        return None
    unit = next(iter(units))
    if not all(_related(hass, device, {unit}) for found in devices.values() for device in found):
        return None
    return unit


def is_espaltherma(row: er.RegistryEntry) -> bool:
    return (row.platform == "mqtt" and not row.disabled_by
            and f"{row.unique_id.lower()}_".startswith("espaltherma_"))


def esp_unit(hass: HomeAssistant) -> str | None:
    """The ESP32 when Home Assistant has exactly one ESPAltherma.

    With one DCM installation this is a candidate, also when DCM reads
    another source. ESPAltherma 2.0 names every entity "<prefix>_<key>", 1.x has one: "espaltherma"."""
    devices = {row.device_id for row in er.async_get(hass).entities.values()
               if row.device_id and is_espaltherma(row)}
    return next(iter(devices)) if len(devices) == 1 else None


def onecta_models(hass: HomeAssistant, unit: str) -> set[str]:
    """The models Onecta reports for a unit: gateway, indoor and outdoor unit (child devices)."""
    registry = dr.async_get(hass)
    device = registry.async_get(unit)
    if device is None:
        return set()
    rows = [device, *(row for owner in hass.config_entries.async_entries("daikin_onecta")
                      for row in dr.async_entries_for_config_entry(registry, owner.entry_id) if row.via_device_id == unit)]
    # A child device of HA 2026.9 may carry no model of its own.
    return {str(model).casefold() for row in rows if (model := getattr(row, "model", None))}


def esp_model(hass: HomeAssistant, device: str) -> str:
    """The indoor unit model ESPAltherma 2.0 reads from the hydro board ("Unit model"), or ""."""
    for row in er.async_entries_for_device(er.async_get(hass), device):
        if row.platform == "mqtt" and row.domain == "sensor" and row.unique_id.lower().endswith("_unit_model"):
            state = hass.states.get(row.entity_id)
            if state and state.state not in ("", "unknown", "unavailable"):
                return state.state.casefold()
    return ""


def model_differs(hass: HomeAssistant, entry: Any, unit: str) -> bool:
    """Onecta reports the outdoor and indoor model. When neither is the model chosen in DCM,
    the unit belongs to another heat pump. A model that is not reported proves nothing."""
    models = onecta_models(hass, unit)
    chosen = str((getattr(entry, "data", None) or {}).get("model") or "").casefold()
    return bool(models and chosen and chosen != "custom" and chosen not in models)


def indoor_differs(hass: HomeAssistant, unit: str, esp: str) -> bool:
    """ESPAltherma reads the indoor model from the hydro board; Onecta reports it too."""
    models, indoor = onecta_models(hass, unit), esp_model(hass, esp)
    return bool(models and indoor and indoor not in models)


def known_devices(hass: HomeAssistant, entry: Any, saved: dict[str, Any], *, candidates: bool = True) -> set[str]:
    """Known devices and, optionally, unconfirmed unique controller suggestions.

    An equal temperature is no proof. Two heat pumps can have the same setpoint."""
    from .blueprint_support import installation_source_identity

    origin = installation_source_identity(hass, entry)
    if not origin:
        return set()
    unit, esp = (onecta_unit(hass), esp_unit(hass)) if candidates else (None, None)
    if unit and model_differs(hass, entry, unit):
        unit = None             # another heat pump in Onecta: the user chooses
    if unit and indoor_differs(hass, unit, esp or origin[0]):
        # Onecta and ESPAltherma name different indoor units: DCM cannot tell which one is this heat pump.
        unit = None
        esp = None if esp != origin[0] else esp
    return {origin[0], *(device for device in (unit, esp) if device),
            *(device for link in saved.values() if not link.get("auto")
              for device in (link["device"], *link.get("devices", ())))}


def auto_confirmed(hass: HomeAssistant, entry: Any, link: dict[str, Any], saved: dict[str, Any]) -> bool:
    """An automatic cross-device suggestion is not proof of the same heat pump.

    Only DCM's source or a manually reviewed physical link (including its
    registry children and groups on the same bridge) may extend automatically.
    A model match and local uniqueness are useful for discovery, not authority.
    """
    if not link.get("auto"):
        return True
    known = known_devices(hass, entry, saved, candidates=False)
    registry = er.async_get(hass)
    return all((row := registry.async_get(link[key])) is not None
               and _related(hass, row.device_id, known) for key in ("target", "feedback"))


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
    """Save candidates or extend confirmed devices before the scan chooses its routes."""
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
            link["auto"] = True
            saved[key] = {**link, "status": "needs_commissioning" if auto_confirmed(hass, entry, link, saved)
                          else "needs_physical_confirmation"}
            added = True
        if added:
            updated = {**data, entry.entry_id: saved}
            await review.store.async_save(updated)
            review.saved = updated
    return added
