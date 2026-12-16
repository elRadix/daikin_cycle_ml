"""Real offline registry discovery does not qualify NC0 pairing or ownership."""

from dataclasses import replace

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.blueprint_support import detect_controls
from custom_components.daikin_cycle_ml.engine.native_backend_contract import (
    BackendEvidence,
    Pairing,
    Readback,
    ReadbackOrigin,
    ReadbackVerdict,
    Writers,
    assess_mock_readback,
    matches_mock_backend,
)
from custom_components.daikin_cycle_ml.engine.native_control_observation import BindingSnapshot
from custom_components.daikin_cycle_ml.engine.native_control_shapes import (
    EndpointRef,
    Fence,
    MonotonicStamp,
    Quantity,
    QuantityLimits,
    ResourceKey,
    Role,
    Unit,
)


async def test_selected_registry_route_is_not_physical_alias_or_writer_proof(
    hass: HomeAssistant,
) -> None:
    """A missing role stays missing, and matching route data grants nothing."""
    entry_a = MockConfigEntry(domain="mqtt")
    entry_b = MockConfigEntry(domain="mqtt")
    entry_a.add_to_hass(hass)
    entry_b.add_to_hass(hass)
    devices = dr.async_get(hass)
    entities = er.async_get(hass)

    def registry_device(entry: MockConfigEntry, token: str) -> dr.DeviceEntry:
        return devices.async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={("mqtt", token)},
            manufacturer="Same manufacturer",
            model="Same model",
        )

    def route(
        entry: MockConfigEntry, device: dr.DeviceEntry, object_id: str
    ) -> er.RegistryEntry:
        return entities.async_get_or_create(
            "climate", "mqtt", object_id, config_entry=entry,
            suggested_object_id=object_id, device_id=device.id,
        )

    device_a = registry_device(entry_a, "nc0-bridge-a")
    device_b = registry_device(entry_b, "nc0-bridge-b")
    offset_a = route(entry_a, device_a, "nc0_a_lwt_deviation_heating")
    absolute_b = route(entry_b, device_b, "nc0_b_lwt_abs_heating")

    assert detect_controls(hass, "nc0_a_")["p1p2"] == {
        "lwt_offset": offset_a.entity_id,
    }
    assert detect_controls(hass, "nc0_b_")["p1p2"] == {
        "lwt_absolute": absolute_b.entity_id,
    }

    absolute_a = route(entry_a, device_a, "nc0_a_lwt_abs_heating")
    assert detect_controls(hass, "nc0_a_")["p1p2"] == {
        "lwt_offset": offset_a.entity_id,
        "lwt_absolute": absolute_a.entity_id,
    }
    assert detect_controls(hass, "nc0_b_")["p1p2"] == {
        "lwt_absolute": absolute_b.entity_id,
    }

    # The test deliberately alleges one resource key for both routes. Neither
    # discovery nor a matching scalar corroborates that assertion.
    selected = BindingSnapshot(
        ResourceKey("alleged-installation", "heat-pump", "lwt"),
        EndpointRef(
            "fake", "registry", entry_a.entry_id, device_a.id,
            absolute_a.entity_id, Role.LWT_ABSOLUTE,
        ),
        Fence("fixture", 1, 1),
        "a" * 64,
        1,
    )
    sibling = replace(
        selected,
        endpoint=EndpointRef(
            "fake", "registry", entry_b.entry_id, device_b.id,
            absolute_b.entity_id, Role.LWT_ABSOLUTE,
        ),
    )
    issued, observed, now = (
        MonotonicStamp("fixture", seconds) for seconds in (10, 11, 12)
    )
    desired = Quantity(35, Unit.CELSIUS)
    unknown = BackendEvidence(
        selected, QuantityLimits(Unit.CELSIUS, 25, 45, 1),
        observed, Pairing.UNKNOWN, Writers.UNKNOWN,
    )
    pairing_only = replace(unknown, pairing=Pairing.MOCK_CORROBORATED)
    writers_only = replace(unknown, writers=Writers.MOCK_EXCLUSIVE)
    for evidence in (unknown, pairing_only, writers_only):
        assert not matches_mock_backend(
            selected, evidence, desired, now=now, max_age_s=5,
        )

    # Positive test-only control makes the sibling refusal independently
    # meaningful; it does not assert HA/hardware pairing or writer exclusion.
    qualified_mock = replace(pairing_only, writers=Writers.MOCK_EXCLUSIVE)
    assert matches_mock_backend(
        selected, qualified_mock, desired, now=now, max_age_s=5,
    )
    exact = Readback(
        selected, "action", observed, desired, ReadbackOrigin.MOCK_INDEPENDENT, 2,
    )
    for reading, expected in (
        (exact, ReadbackVerdict.MOCK_CORROBORATED),
        (replace(exact, binding=sibling), ReadbackVerdict.UNKNOWN),
        (replace(exact, origin=ReadbackOrigin.SIBLING), ReadbackVerdict.UNKNOWN),
    ):
        assert assess_mock_readback(
            selected, qualified_mock, desired, "action", issued, 1,
            reading, now=now, max_age_s=5,
        ) is expected
