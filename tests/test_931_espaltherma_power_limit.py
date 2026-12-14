"""Read-only, same-device ESPAltherma firmware capability and Planner warning."""
from datetime import timedelta
import shutil

import pytest
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util import dt
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.espaltherma_power_limit import power_limit_observation
from tests.test_652_planner_card import _node
from tests.test_901_planner_input_freshness import _case, NOW


async def test_same_device_live_power_limit(hass):
    config = MockConfigEntry(domain="mqtt")
    config.add_to_hass(hass)
    reg = er.async_get(hass)
    devices = dr.async_get(hass)
    a = devices.async_get_or_create(config_entry_id=config.entry_id, identifiers={("mqtt", "a")})
    b = devices.async_get_or_create(config_entry_id=config.entry_id, identifiers={("mqtt", "b")})
    src = reg.async_get_or_create("sensor", "mqtt", "a_flow", device_id=a.id)
    foreign = reg.async_get_or_create("sensor", "mqtt", "b_flow", device_id=b.id)
    unbound = reg.async_get_or_create("sensor", "mqtt", "unbound")
    legacy = reg.async_get_or_create("sensor", "template", "other", device_id=a.id)
    reg.async_get_or_create("number", "mqtt", "b_power_limit", device_id=b.id)
    reg.async_get_or_create("number", "mqtt", "a_target", device_id=a.id)
    reg.async_get_or_create("number", "template", "x_power_limit", device_id=a.id)
    limit = reg.async_get_or_create("number", "mqtt", "a_power_limit", device_id=a.id, suggested_object_id="renamed_cap")
    now = dt.utcnow().timestamp()
    assert power_limit_observation(hass, ("sensor.none", unbound.entity_id, legacy.entity_id), now) == {}
    assert power_limit_observation(hass, (src.entity_id, foreign.entity_id), now) == {}
    assert power_limit_observation(hass, (src.entity_id,), now) == {}
    hass.states.async_set(src.entity_id, "unavailable")
    assert power_limit_observation(hass, (src.entity_id,), now) == {}
    hass.states.async_set(src.entity_id, "12")
    now = (dt.utcnow() + timedelta(seconds=1)).timestamp()
    assert power_limit_observation(hass, (src.entity_id,), now) == {}
    attrs = {"kind": "kW", "unit_of_measurement": "kW", "min": 1, "max": 20, "blocked": True}
    hass.states.async_set(limit.entity_id, "unavailable", attrs)
    assert power_limit_observation(hass, (src.entity_id,), now) == {}
    for patch in ({"min": False}, {"max": float("inf")}, {"kind": "W"}, {"min": None},
                  {"min": 21}, {"unit_of_measurement": "A"}, {"max": None}):
        hass.states.async_set(limit.entity_id, "8", {**attrs, **patch})
        assert power_limit_observation(hass, (src.entity_id,), now) == {}
    hass.states.async_set(limit.entity_id, "8", attrs)
    ready = power_limit_observation(hass, (src.entity_id,), now)
    assert ready == {"entity": limit.entity_id, "unit": "kW", "min": 1.0, "max": 20.0,
                     "blocked": True, "valid_until": hass.states.get(src.entity_id).last_reported.timestamp() + 300}
    from types import SimpleNamespace
    from custom_components.daikin_cycle_ml.sensor import _attrs_control

    snap = SimpleNamespace(source_entity_ids=(src.entity_id,))
    assert _attrs_control(snap, SimpleNamespace(hass=hass))["espaltherma_power_limit"] == ready
    assert _attrs_control(SimpleNamespace(source_entity_ids=(foreign.entity_id,)),
                          SimpleNamespace(hass=hass)) == {}
    assert power_limit_observation(hass, (src.entity_id,), now + 301) == {}
    assert power_limit_observation(hass, (src.entity_id,), now - 301) == {}
    hass.states.async_set(limit.entity_id, "8", {"kind": "A", "unit_of_measurement": "A",
                                                  "min": 4, "max": 50, "blocked": "true"})
    other = reg.async_get_or_create("number", "mqtt", "alt_power_limit", device_id=a.id,
                                    disabled_by=er.RegistryEntryDisabler.USER)
    current = power_limit_observation(hass, (src.entity_id,), now)
    assert current["unit"] == "A" and current["blocked"] is False
    reg.async_update_entity(other.entity_id, disabled_by=None)
    assert power_limit_observation(hass, (src.entity_id,), now) == {}
    reg.async_update_entity(src.entity_id, disabled_by=er.RegistryEntryDisabler.USER)
    assert power_limit_observation(hass, (src.entity_id,), now) == {}


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_planner_warns_only_for_live_boolean_blocked_status():
    def case(blocked, deadline, state="manual", cap_state="8"):
        data = _case(None)
        cid = "sensor.daikin_cycle_ml_control"
        cap = "number.renamed_limit"
        data["states"][cid] = {"state": state, "attributes": {"espaltherma_power_limit": {
            "entity": cap, "blocked": blocked, "valid_until": deadline,
        }}}
        data["states"][cap] = {"state": cap_state, "attributes": {"blocked": blocked}}
        data["entities"][cid] = {"platform": "daikin_cycle_ml", "translation_key": "control"}
        return data

    result = _node({"blocked": case(True, NOW + 100), "normal": case(False, NOW + 100),
                    "expired": case(True, NOW), "string": case("true", NOW + 100),
                    "offline": case(True, NOW + 100, "unavailable"),
                    "cap_offline": case(True, NOW + 100, cap_state="unavailable")})["cases"]
    for mode, value in result.items():
        for tab in ("today", "plan"):
            assert ("data-power-limit-warning" in value["html"][tab]) == (mode == "blocked")
