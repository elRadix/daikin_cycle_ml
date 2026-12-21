"""Pre-submit feedback guidance uses registry identity, never display names."""
from homeassistant.helpers import entity_registry as er

from custom_components.daikin_cycle_ml.config_flow import DaikinCycleMLOptionsFlow
from tests.test_1334_adapter_isolation import _device, _role
from tests.test_1338_native_pairing import _onecta, _setup
from tests.test_1461_p1p2_review import site


async def test_onecta_options_before_submit(hass, freezer):
    entry, _, source = _setup(hass)
    flow = DaikinCycleMLOptionsFlow()
    flow.hass, flow.handler, flow.flow_id = hass, entry.entry_id, "options"

    async def preview():
        result = await flow.async_step_native_pairing()
        assert "feedback" not in result["data_schema"].schema
        return result["description_placeholders"]["offsets"]

    assert await preview() == "∅"
    cloud, mode, pick = _onecta(hass)
    sensor, target = pick["feedback"], pick["target"]
    data = {"target": target, "route": "onecta-heating_offset"}
    assert f"{sensor} (0.0 s) ✓" in await preview()
    assert (await flow.async_step_native_pairing(data))["step_id"] == "native_pairing_confirm"
    freezer.tick(121)
    hass.states.async_set(mode, "weather_dependent", force_update=True)
    assert f"{sensor} (121.0 s) ⚠" in await preview()
    assert (await flow.async_step_native_pairing(data))["errors"]
    assert (await flow.async_step_native_pairing_confirm())["reason"] == "native_pairing_expired"
    hass.states.async_remove(sensor)
    assert f"{sensor} (—) ⚠" in await preview()
    er.async_get(hass).async_remove(sensor)
    for platform in ("mqtt", "template", "daikin_onecta"):
        _role(hass, _device(hass, platform, platform), "sensor", platform + "_copy",
              "leaving_water_offset_feedback", unit_of_measurement="K")
    assert await preview() == f"- {target} → ∅"
    for wrong in (target, source, "number.missing"):
        assert (await flow.async_step_native_pairing({**data, "target": wrong}))["errors"]
    for name in ("one", "two"):
        _role(hass, cloud, "sensor", name, "leaving_water_offset_feedback", unit_of_measurement="K")
    assert await preview() == f"- {target} → ?"
    assert (await flow.async_step_native_pairing(data))["errors"]


async def test_p1p2_options_match_exact_deviation(hass):
    s = site(hass)
    flow = DaikinCycleMLOptionsFlow()
    flow.hass, flow.handler, flow.flow_id = hass, s.entry.entry_id, "options"
    result = await flow.async_step_native_pairing({"target": s.target, "route": "p1p2-heating_offset"})
    assert result["description_placeholders"]["feedback"] == s.readback
