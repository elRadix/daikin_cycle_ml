"""Offline number-only bridge abstention and independent synthetic paired evidence."""

from dataclasses import replace
from datetime import timedelta

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from tests.test_1087_native_control_compound_contracts import CAP_E, NOW

from custom_components.daikin_cycle_ml.engine.native_control_compound_contracts import (
    CompoundDisposition,
    CompoundEvidence,
    PowerCap,
    compound_evidence_matches,
)
from custom_components.daikin_cycle_ml.engine.native_control_observation import (
    BindingSnapshot,
    EndpointObservationHeader,
    SelectedEndpointObservation,
    observation_header_matches,
)
from custom_components.daikin_cycle_ml.engine.native_control_shapes import Quantity, Role, Unit
from custom_components.daikin_cycle_ml.espaltherma_power_limit import power_limit_observation
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt


@pytest.mark.parametrize("unit", ["kW", "A"])
async def test_live_mqtt_number_metadata_never_supplies_a_cap_enable_observation(hass: HomeAssistant, unit: str) -> None:
    config = MockConfigEntry(domain="mqtt")
    config.add_to_hass(hass)
    registry = er.async_get(hass)
    devices = dr.async_get(hass)
    selected = devices.async_get_or_create(config_entry_id=config.entry_id, identifiers={("mqtt", "selected")})
    foreign = devices.async_get_or_create(config_entry_id=config.entry_id, identifiers={("mqtt", "foreign")})
    live_source = registry.async_get_or_create("sensor", "mqtt", "selected_flow", device_id=selected.id)
    foreign_switch = registry.async_get_or_create("switch", "mqtt", "foreign_power_limit_on", device_id=foreign.id)
    number = registry.async_get_or_create("number", "mqtt", "selected_power_limit", device_id=selected.id)
    attrs = {"kind": unit, "unit_of_measurement": unit, "min": 1, "max": 20, "blocked": False}
    hass.states.async_set(live_source.entity_id, "12")
    hass.states.async_set(number.entity_id, "8", attrs)
    now = (dt.utcnow() + timedelta(seconds=1)).timestamp()

    def observed():
        return power_limit_observation(hass, (live_source.entity_id,), now)

    absent = observed()
    assert set(absent) == {"entity", "unit", "min", "max", "blocked", "valid_until"}
    assert absent["unit"] == unit and absent["entity"] == number.entity_id
    hass.states.async_set(foreign_switch.entity_id, "on")
    assert observed() == absent

    same_switch = registry.async_get_or_create("switch", "mqtt", "selected_power_limit_on", device_id=selected.id)
    for switch_state in ("off", "on", "unavailable"):
        hass.states.async_set(same_switch.entity_id, switch_state)
        hass.states.async_set(number.entity_id, "8", {**attrs, "enable": switch_state == "on", "active": True})
        assert observed() == absent

    # Legacy numeric zero is parseable here, but neither it nor the blocked
    # flag contributes a typed boolean capture. Do not construct a production pair.
    hass.states.async_set(number.entity_id, "0", {**attrs, "blocked": True})
    assert observed() == {**absent, "blocked": True}
    assert compound_evidence_matches(CAP_E, None, NOW) is CompoundDisposition.INCOMPLETE


@pytest.mark.parametrize(("unit", "requested"), [(Unit.WATT, 1000), (Unit.PERCENT, 40)])
def test_only_controlled_exact_two_leg_capture_matches_current_cap_evidence(unit: Unit, requested: int) -> None:
    controlled = replace(CAP_E, prior=PowerCap(Quantity(0, unit), False),
                         requested=PowerCap(Quantity(requested, unit), True))
    scope = controlled.binding
    roles = tuple(endpoint.role for endpoint in scope.ordered_role_endpoints)
    assert roles == (Role.CAP_VALUE, Role.CAP_ENABLE)
    magnitude, enable = (
        BindingSnapshot(scope.resource, endpoint, scope.fence, scope.capability_fingerprint, 5)
        for endpoint in scope.ordered_role_endpoints
    )
    selected_value = SelectedEndpointObservation(magnitude, 8, controlled.observed_at, controlled.max_age_s)
    selected_enable = SelectedEndpointObservation(enable, 13, controlled.observed_at, controlled.max_age_s)
    value = EndpointObservationHeader(magnitude, 8, controlled.observed_at)
    switch = EndpointObservationHeader(enable, 13, controlled.observed_at)

    def evaluate(
        declared: CompoundEvidence,
        magnitude_header: EndpointObservationHeader | None,
        enable_header: EndpointObservationHeader | None,
        captures: tuple[str, str] = ("selected-capture", "selected-capture"),
    ) -> CompoundDisposition:
        # This local fixture models an independently selected capture ID;
        # it is not inferred from timestamps or a bridge capability.
        if magnitude_header is None or enable_header is None:
            return CompoundDisposition.INCOMPLETE
        if (
            captures != ("selected-capture", "selected-capture")
            or not observation_header_matches(selected_value, magnitude_header, NOW)
            or not observation_header_matches(selected_enable, enable_header, NOW)
        ):
            return CompoundDisposition.INVALID
        return compound_evidence_matches(controlled, declared, NOW)

    assert evaluate(controlled, value, switch) is CompoundDisposition.EXACT_CONTEXT_MATCH
    assert evaluate(controlled, switch, value) is CompoundDisposition.INVALID
    assert evaluate(controlled, value, None) is CompoundDisposition.INCOMPLETE
    assert evaluate(controlled, value, switch, ("selected-capture", "other-capture")) is CompoundDisposition.INVALID
    stale = replace(switch, observed_at=replace(switch.observed_at, seconds=0))
    assert evaluate(controlled, value, stale) is CompoundDisposition.INVALID
    assert evaluate(controlled, value, replace(switch, sequence=12)) is CompoundDisposition.INVALID
    changed = replace(controlled, prior=PowerCap(Quantity(0, unit), True))
    assert evaluate(changed, value, switch) is CompoundDisposition.DIFFERENT
