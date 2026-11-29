"""Base entity for Daikin Cycle ML."""
from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, NAME, VERSION, model_display
from .coordinator import DaikinCycleMLCoordinator


class DaikinCycleMLEntity(CoordinatorEntity[DaikinCycleMLCoordinator]):
    """Common base: device info + unique_id + has_entity_name."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: DaikinCycleMLCoordinator,
        key: str,
        name: str | None = None,  # deprecated, kept for backward compat
    ) -> None:
        super().__init__(coordinator)
        self._key = key
        self._attr_unique_id = f"{DOMAIN}_{coordinator.entry.entry_id}_{key}"
        # HA resolves name via translations/<lang>.json entity.<platform>.<key>.name
        # Keeping _attr_name unset lets the translation_key take precedence.
        self._attr_translation_key = key
        model = coordinator.entry.data.get("model", "unknown")
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.entry.entry_id)},
            name=NAME,
            manufacturer="Daikin",
            model=model_display(str(model)),
            sw_version=VERSION,
        )

    @callback
    def async_entity_id_changed(self, old_entity_id: str) -> None:
        """HA 2026.11+: a renamed entity_id is applied in place, without
        removing and adding the entity again. Nothing here is keyed on the
        entity_id, so implementing the hook opts in; the base class (from
        2026.11) keeps its own bookkeeping."""
        parent = getattr(super(), "async_entity_id_changed", None)
        if parent is not None:
            parent(old_entity_id)

    @property
    def available(self) -> bool:
        return self.coordinator.data is not None

    def snapshot(self) -> Any:
        return self.coordinator.data


def async_remove_stale_entities(
    hass: HomeAssistant, entry_id: str, keys: frozenset[str],
) -> None:
    """Remove registered entities whose unique_id belongs to ``keys``."""
    from homeassistant.helpers import entity_registry as er
    reg = er.async_get(hass)
    uids = {f"{DOMAIN}_{entry_id}_{k}" for k in keys}
    for ent in list(er.async_entries_for_config_entry(reg, entry_id)):
        if ent.unique_id in uids:
            reg.async_remove(ent.entity_id)
