"""Reusing an entity ID does not renew an offline absolute-LWT pairing."""

from dataclasses import replace

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import blueprint_support
from custom_components.daikin_cycle_ml.const import (
    CONF_P1P2_PREFIX,
    CONF_SOURCE_TYPE,
    DOMAIN,
    SOURCE_TYPE_P1P2,
)
from custom_components.daikin_cycle_ml.engine.native_backend_contract import Pairing
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from tests.native_mock_gateway import GatewayStatus
from tests.test_1087_native_mock_gateway_act import ACT_CONTEXT, ACT_EMPTY, _run, _scenario


async def test_same_absolute_lwt_entity_id_does_not_inherit_fixture_pairing(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(blueprint_support, "_cache", {})
    prefix = "nc0_rebind_"
    dcm = MockConfigEntry(domain=DOMAIN, data={CONF_SOURCE_TYPE: SOURCE_TYPE_P1P2, CONF_P1P2_PREFIX: prefix})
    dcm.add_to_hass(hass)
    entities = er.async_get(hass)
    devices = dr.async_get(hass)

    def register(token: str) -> er.RegistryEntry:
        mqtt = MockConfigEntry(domain="mqtt")
        mqtt.add_to_hass(hass)
        device = devices.async_get_or_create(
            config_entry_id=mqtt.entry_id, identifiers={("mqtt", token)},
            manufacturer="Same manufacturer", model="Same model",
        )
        if token == "nc0_original_absolute":
            source = entities.async_get_or_create("sensor", "mqtt", "nc0_pair_source", config_entry=mqtt,
                device_id=device.id, suggested_object_id=f"{prefix}lwt_lwt_setpoint")
            hass.config_entries.async_update_entry(dcm, data={**dcm.data, "p1p2_map": {"lw_setpoint": source.entity_id}})
        return entities.async_get_or_create(
            "climate", "mqtt", token, config_entry=mqtt, device_id=device.id,
            suggested_object_id=f"{prefix}lwt_abs_heating",
        )

    def identity(row: er.RegistryEntry | None) -> tuple[str | None, str | None, str] | None:
        if row is None:
            return None
        return row.config_entry_id, row.device_id, row.unique_id

    original = register("nc0_original_absolute")
    target = original.entity_id
    hass.states.async_set(target, "heat", {"temperature": 45})
    cached = blueprint_support.controls_cached(hass, dcm)
    assert cached["p1p2"]["lwt_absolute"] == target
    selected_identity = identity(original)
    assert selected_identity is not None

    def choose_backend():
        # This is the test authority, not a deployed registry observer.
        current = entities.async_get(target)
        if current is None or identity(current) != selected_identity:
            return replace(ACT_CONTEXT, backend=replace(ACT_CONTEXT.backend, pairing=Pairing.UNKNOWN))
        return ACT_CONTEXT

    assert choose_backend() is ACT_CONTEXT
    _, positive, _, original_journal = _scenario()
    assert _run(original_journal, positive) is GatewayStatus.MOCK_ADMISSION_RECORDED
    assert positive.endpoint.invocations == 1

    entities.async_remove(target)
    hass.states.async_remove(target)
    rebound = register("nc0_foreign_absolute")
    assert rebound.entity_id == target
    assert identity(rebound) != selected_identity
    assert rebound.device_id != original.device_id
    hass.states.async_set(target, "heat", {"temperature": 45})
    state = hass.states.get(target)
    assert state is not None and state.attributes["temperature"] == 45

    assert "lwt_absolute" not in blueprint_support.controls_cached(hass, dcm)["p1p2"]
    denied = choose_backend()
    assert denied.facts is ACT_CONTEXT.facts
    assert denied.grant is ACT_CONTEXT.grant
    assert denied.backend.pairing is Pairing.UNKNOWN
    _, endpoint, _, journal = _scenario()
    assert _run(journal, endpoint, contexts=(denied,)) is GatewayStatus.DENIED
    assert journal.snapshot == ACT_EMPTY
    assert endpoint.endpoint.invocations == 0
