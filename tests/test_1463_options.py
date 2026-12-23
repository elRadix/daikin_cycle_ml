"""Pre-submit feedback guidance uses registry identity, never display names."""
from homeassistant.helpers import entity_registry as er

from custom_components.daikin_cycle_ml.config_flow import DaikinCycleMLOptionsFlow
from custom_components.daikin_cycle_ml.native_pairing import review_candidates
from tests.test_1334_adapter_isolation import _device, _role
from tests.test_1338_native_pairing import _onecta, _setup
from tests.test_1461_p1p2_review import site


async def test_onecta_options_before_submit(hass, freezer):
    """#1527: the symbol legend is gone; the candidates carry the same evidence."""
    entry, _, source = _setup(hass)
    flow = DaikinCycleMLOptionsFlow()
    flow.hass, flow.handler, flow.flow_id = hass, entry.entry_id, "options"
    route = "onecta-heating_offset"

    def candidate():
        row, = review_candidates(hass, entry, route)
        return row["feedback"], row["age"], row["selectable"], row["reason"]

    assert not review_candidates(hass, entry, route)
    cloud, mode, pick = _onecta(hass)
    sensor, target = pick["feedback"], pick["target"]
    data = {"target": target, "route": route}
    first = await flow.async_step_native_pairing()
    assert first["data_schema"].schema["route"].config["options"] == [route]     # only what this home has
    assert candidate() == (sensor, 0.0, True, "review")
    assert (await flow.async_step_native_pairing(data))["step_id"] == "native_pairing_confirm"
    freezer.tick(121)
    assert candidate() == (sensor, 121.0, True, "review")        # #1545: polled every 10 to 60 minutes
    freezer.tick(4500)
    # An old report can be connected (#1527); control still needs a fresh one.
    assert candidate() == (sensor, 4621.0, True, "stale")
    assert (await flow.async_step_native_pairing(data))["step_id"] == "native_pairing_confirm"
    hass.states.async_remove(sensor)
    assert candidate() == (sensor, None, False, "unavailable")
    assert (await flow.async_step_native_pairing(data))["errors"]
    assert (await flow.async_step_native_pairing_confirm())["reason"] == "native_pairing_expired"
    er.async_get(hass).async_remove(sensor)
    for platform in ("mqtt", "template", "daikin_onecta"):
        _role(hass, _device(hass, platform, platform), "sensor", platform + "_copy",
              "leaving_water_offset_feedback", unit_of_measurement="K")
    assert candidate() == ("", None, False, "missing")
    for wrong in (target, source, "number.missing"):
        assert (await flow.async_step_native_pairing({**data, "target": wrong}))["errors"]
    for name in ("one", "two"):
        _role(hass, cloud, "sensor", name, "leaving_water_offset_feedback", unit_of_measurement="K")
    assert candidate() == ("", None, False, "ambiguous")
    assert (await flow.async_step_native_pairing(data))["errors"]
    assert mode


async def test_p1p2_options_match_exact_deviation(hass):
    s = site(hass)
    flow = DaikinCycleMLOptionsFlow()
    flow.hass, flow.handler, flow.flow_id = hass, s.entry.entry_id, "options"
    result = await flow.async_step_native_pairing({"target": s.target, "route": "p1p2-heating_offset"})
    assert result["description_placeholders"]["feedback"] == s.readback
