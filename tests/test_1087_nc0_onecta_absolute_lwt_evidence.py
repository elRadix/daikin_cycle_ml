"""An Onecta registry route is not physical LWT pairing or restore evidence."""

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
    RestoreVerdict,
    ScalarRestoreEvidence,
    Writers,
    assess_mock_readback,
    assess_mock_restore,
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


async def test_onecta_absolute_lwt_route_does_not_certify_an_alias_or_restore(
    hass: HomeAssistant,
) -> None:
    platform = "daikin_onecta"
    a = MockConfigEntry(domain=platform)
    b = MockConfigEntry(domain=platform)
    a.add_to_hass(hass)
    b.add_to_hass(hass)
    devices = dr.async_get(hass)
    entities = er.async_get(hass)

    def register(entry: MockConfigEntry, label: str, role: str) -> er.RegistryEntry:
        device = devices.async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={(platform, label)},
            manufacturer="Same manufacturer",
            model="Same model",
        )
        return entities.async_get_or_create(
            "number", platform, label, config_entry=entry,
            device_id=device.id, suggested_object_id=label, translation_key=role,
        )

    absolute = register(a, "nc0_onecta_a_lwt", "leaving_water_temperature")
    assert detect_controls(hass)["onecta"] == {"lwt_absolute": absolute.entity_id}

    offset = register(b, "nc0_onecta_b_offset", "leaving_water_offset")
    hass.states.async_set(absolute.entity_id, "35")
    hass.states.async_set(offset.entity_id, "35")
    assert absolute.config_entry_id == a.entry_id
    assert offset.config_entry_id == b.entry_id
    assert absolute.device_id and offset.device_id
    assert absolute.device_id != offset.device_id
    assert entities.async_get(absolute.entity_id) == absolute
    assert entities.async_get(offset.entity_id) == offset
    # The explicitly identifiable A route still exists, but auto discovery
    # cannot select a unique Onecta device with these two anchor devices.
    assert detect_controls(hass)["onecta"] == {}

    # This resource ID is intentionally opaque and supplied by the test. It
    # does not follow from device model, registry names, or matching values.
    selected = BindingSnapshot(
        ResourceKey("fixture-installation", "fixture-component", "lwt"),
        EndpointRef(
            "fake", absolute.unique_id, a.entry_id, absolute.device_id,
            absolute.entity_id, Role.LWT_ABSOLUTE,
        ),
        Fence("fixture", 1, 1),
        "a" * 64,
        1,
    )
    sibling = replace(selected, endpoint=EndpointRef(
        "fake", offset.unique_id, b.entry_id, offset.device_id,
        offset.entity_id, Role.LWT_OFFSET,
    ))
    issued = MonotonicStamp("fixture", 10)
    observed = MonotonicStamp("fixture", 11)
    now = MonotonicStamp("fixture", 12)
    kwargs = {"now": now, "max_age_s": 5}
    held = Quantity(35, Unit.CELSIUS)
    unknown = BackendEvidence(
        selected, QuantityLimits(Unit.CELSIUS, 25, 45, 1), observed,
        Pairing.UNKNOWN, Writers.UNKNOWN,
    )
    # Positive control in the pure fixture seam only, not a permission grant.
    mock_pair = replace(unknown, pairing=Pairing.MOCK_CORROBORATED)
    mock_exclusive = replace(mock_pair, writers=Writers.MOCK_EXCLUSIVE)
    assert matches_mock_backend(selected, mock_exclusive, held, **kwargs)
    assert not matches_mock_backend(
        selected, replace(mock_exclusive, binding=sibling), held, **kwargs,
    )

    hold = ScalarRestoreEvidence(
        Quantity(32, Unit.CELSIUS), held, "fixture-action", issued, 1, selected,
    )
    independent = Readback(
        selected, "fixture-action", observed, held, ReadbackOrigin.MOCK_INDEPENDENT, 2,
    )
    assert assess_mock_restore(selected, mock_exclusive, hold, independent, **kwargs) is (
        RestoreVerdict.MOCK_RESTORE_CANDIDATE
    )
    for evidence in (
        replace(unknown, writers=Writers.MOCK_EXCLUSIVE),
        mock_pair,
        replace(mock_pair, writers=Writers.LEGACY_ACTIVE),
        replace(mock_pair, writers=Writers.LEGACY_UNRESOLVED),
    ):
        assert not matches_mock_backend(selected, evidence, held, **kwargs)
        assert assess_mock_restore(selected, evidence, hold, independent, **kwargs) is (
            RestoreVerdict.UNRESOLVED
        )

    for uncorroborated in (
        replace(independent, binding=sibling),
        replace(independent, origin=ReadbackOrigin.SIBLING),
        replace(independent, origin=ReadbackOrigin.OPTIMISTIC),
    ):
        assert assess_mock_readback(
            selected, mock_exclusive, held, "fixture-action", issued, 1,
            uncorroborated, **kwargs,
        ) is ReadbackVerdict.UNKNOWN
        assert assess_mock_restore(selected, mock_exclusive, hold, uncorroborated, **kwargs) is (
            RestoreVerdict.UNRESOLVED
        )
