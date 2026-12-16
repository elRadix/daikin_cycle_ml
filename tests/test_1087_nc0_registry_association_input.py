"""Actual offline HA registry input for the detached test-only FINAL selector."""

from dataclasses import replace

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.engine.native_control_shapes import Role
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from tests.native_mock_registry_association import RegistryAssociation, select_registry_association
from tests.test_1087_native_mock_gateway_act import ACT_BINDING


async def test_selected_registry_aliases_share_only_the_declared_mock_resource(hass: HomeAssistant) -> None:
    entities = er.async_get(hass)
    devices = dr.async_get(hass)

    def register(owner: MockConfigEntry, token: str, alias: str) -> RegistryAssociation:
        mqtt = MockConfigEntry(domain="mqtt")
        mqtt.add_to_hass(hass)
        device = devices.async_get_or_create(
            config_entry_id=mqtt.entry_id, identifiers={("mqtt", token)},
            manufacturer="Same manufacturer", model="Same model", name="Same label",
        )
        row = entities.async_get_or_create(
            "climate", "mqtt", token, config_entry=mqtt, device_id=device.id,
            suggested_object_id=alias, original_name="Same label",
        )
        binding = replace(
            ACT_BINDING, endpoint=replace(
                ACT_BINDING.endpoint, backend="mqtt", registry_id=row.id,
                config_entry_id=mqtt.entry_id, device_id=device.id,
            ),
        )
        return RegistryAssociation(owner.entry_id, row.entity_id, token, binding)

    a, b = MockConfigEntry(domain=DOMAIN), MockConfigEntry(domain=DOMAIN)
    a.add_to_hass(hass)
    b.add_to_hass(hass)
    original = register(a, "nc0_alias_a", "shared_prefix_lwt")
    sibling = register(b, "nc0_alias_b", "shared_prefix_lwt_alias")
    both = (original, sibling)
    role = original.binding.endpoint.role
    revision = original.binding.source_revision

    def choose(
        entry: MockConfigEntry, item: RegistryAssociation, *,
        associations: tuple[RegistryAssociation, ...] | None = both,
        selected_role: Role = role, selected_revision: int = revision,
    ):
        return select_registry_association(
            hass, entry_id=entry.entry_id, entity_id=item.entity_id, role=selected_role,
            source_revision=selected_revision, associations=associations,
        )

    assert original.binding.endpoint != sibling.binding.endpoint
    assert choose(a, original) == original.binding
    assert choose(b, sibling) == sibling.binding
    assert original.binding.resource == sibling.binding.resource  # Independent fixture declaration.
    assert choose(a, sibling) is None
    assert choose(a, original, associations=(sibling,)) is None
    assert choose(a, original, associations=None) is None
    assert choose(a, original, selected_revision=revision + 1) is None
    assert choose(a, original, selected_role=Role.LWT_OFFSET) is None
    assert choose(a, original, associations=(*both, replace(original, entry_id=b.entry_id))) is None
    assert choose(a, original, associations=(*both, original)) is None

    entities.async_remove(original.entity_id)
    rebound = register(a, "nc0_alias_a_new", "shared_prefix_lwt")
    assert rebound.entity_id == original.entity_id
    assert rebound.binding.endpoint != original.binding.endpoint
    assert choose(a, original) is None
    assert choose(b, sibling) == sibling.binding
