"""Read-only Options review using HA registries and each supported adapter."""
from __future__ import annotations

import pytest
from homeassistant.helpers import entity_registry as er

from custom_components.daikin_cycle_ml.config_flow import DaikinCycleMLOptionsFlow
from custom_components.daikin_cycle_ml.native_pairing import _preview_reason, review_candidates
from tests.test_1334_adapter_isolation import _role
from tests.test_1338_native_pairing import _esp, _onecta, _setup
from tests.test_1461_p1p2_review import site


def options(hass, entry):
    flow = DaikinCycleMLOptionsFlow()
    flow.hass, flow.handler, flow.flow_id = hass, entry.entry_id, "options"
    return flow


@pytest.mark.parametrize("language", ["en", "nl", "fr", "it", "de"])
async def test_offset_review(hass, freezer, language):
    entry, _, _ = _setup(hass)
    flow = options(hass, entry)
    hass.config.language = language
    route = "onecta-heating_offset"
    initial = await flow.async_step_native_pairing()
    assert "target" not in initial["data_schema"].schema
    none = await flow.async_step_native_pairing({"route": route})
    assert none["description_placeholders"]["preview"] and not none["data_schema"].schema
    cloud, mode, pick = _onecta(hass)
    target, sensor = pick["target"], pick["feedback"]
    _role(hass, cloud, "number", "unrelated", "unrelated")
    show = flow.async_step_native_pairing_target
    ready = await show({})
    assert ready["data_schema"].schema["target"].config["include_entities"] == [target]
    assert "ESPAltherma" in ready["description_placeholders"]["operation"]
    confirm = await show({"target": target})
    assert "P1/P2" not in confirm["description_placeholders"]["note"]
    assert "Onecta" in confirm["description_placeholders"]["note"]
    assert (await show({"target": "number.unrelated"}))["errors"]["base"] == "pair_changed"

    async def blocked(code):
        failed = await show({"target": target})
        assert failed["errors"]["base"] == "pair_" + code
        assert not failed["data_schema"].schema and flow._pairing_request is None
        return failed["description_placeholders"]["preview"]

    hass.states.async_set(mode, "fixed")
    await blocked("zone")
    freezer.tick(121)
    hass.states.async_set(mode, "weather_dependent", force_update=True)
    assert "121.0 s" in await blocked("stale")
    hass.states.async_set(sensor, "2", {"unit_of_measurement": "K"})
    await blocked("mismatch")
    hass.states.async_set(sensor, "1", {"unit_of_measurement": "°C"})
    await blocked("mismatch")
    hass.states.async_set(sensor, "1", {"unit_of_measurement": "K", "assumed_state": True})
    await blocked("untrusted")
    hass.states.async_remove(sensor)
    await blocked("unavailable")
    er.async_get(hass).async_remove(sensor)
    await blocked("missing")
    for name in ("left", "right"):
        _role(hass, cloud, "sensor", name, "leaving_water_offset_feedback")
    await blocked("ambiguous")


async def test_other_adapters(hass, freezer):
    entry, _, _ = _setup(hass)
    flow = options(hass, entry)
    _, esp = _esp(hass)
    confirm = await flow.async_step_native_pairing({"route": "espaltherma_v2-hot_water_target", "target": esp["target"]})
    assert "RAM" in confirm["description_placeholders"]["note"]
    assert not review_candidates(hass, entry, "espaltherma_v2-heating_target")
    assert not review_candidates(hass, entry, "onecta-hot_water_boost")
    bridge = site(hass)
    flow = options(hass, bridge.entry)
    freezer.tick(121)
    result = await flow.async_step_native_pairing({"route": "p1p2-heating_offset", "target": bridge.target})
    assert "121.0" in result["description_placeholders"]["note"]
    assert "P1/P2" in result["description_placeholders"]["note"]
    assert _preview_reason("competing_owner", None, None) == "owner"
    assert _preview_reason("invalid_write_budget", None, None) == "budget"


async def test_offset_without_a_registered_device_cannot_claim_a_sensor(hass):
    """A matching name on an unbound number must not borrow a pump's feedback."""
    entry, _, _ = _setup(hass)
    _, _, pick = _onecta(hass)
    er.async_get(hass).async_update_entity(pick["target"], device_id=None)
    route = "onecta-heating_offset"
    candidate, = review_candidates(hass, entry, route)
    assert not candidate["feedback"] and not candidate["selectable"]
    flow = options(hass, entry)
    result = await flow.async_step_native_pairing({"route": route, "target": pick["target"]})
    assert result["errors"]["base"] == "pair_missing"
    assert not result["data_schema"].schema and flow._pairing_request is None
