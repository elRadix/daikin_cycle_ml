"""Offline selected-route evidence; registry identity is not physical proof."""

from dataclasses import dataclass

from custom_components.daikin_cycle_ml.engine.native_control_observation import (
    BindingSnapshot,
    binding_matches,
)
from custom_components.daikin_cycle_ml.engine.native_control_shapes import Role
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er


@dataclass(frozen=True, slots=True)
class RegistryAssociation:
    entry_id: str
    entity_id: str
    unique_id: str
    binding: BindingSnapshot


def select_registry_association(
    hass: HomeAssistant,
    *,
    entry_id: str,
    entity_id: str,
    role: Role,
    source_revision: int,
    associations: tuple[RegistryAssociation, ...] | None,
) -> BindingSnapshot | None:
    """Resolve an independently declared, selected mock alias at its current revision."""
    if type(source_revision) is not int or associations is None:
        return None
    selected = tuple(
        item for item in associations
        if item.entry_id == entry_id and item.entity_id == entity_id
    )
    if len(selected) != 1:
        return None
    (item,) = selected
    binding = item.binding
    endpoint = binding.endpoint
    if (
        not binding_matches(binding, binding)
        or endpoint.role is not role
        or binding.source_revision != source_revision
        or sum(other.binding.endpoint.registry_id == endpoint.registry_id for other in associations) != 1
    ):
        return None
    row = er.async_get(hass).async_get(entity_id)
    if (
        row is None
        or row.disabled_by is not None
        or (row.platform, row.id, row.config_entry_id, row.device_id, row.unique_id)
        != (endpoint.backend, endpoint.registry_id, endpoint.config_entry_id, endpoint.device_id, item.unique_id)
    ):
        return None
    return binding
