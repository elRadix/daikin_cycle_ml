"""HA installation and reporter isolation, without real equipment."""
import json

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.native_ownership import isolate
from tests.test_1086_device_reports import reporter, tick
from tests.test_1086_live_routes import HOT, MILD, SUN, site
from tests.test_1334_adapter_isolation import _device, _role


def pin(entry, adapter, pump, endpoint):
    return dict(pump_id=pump, scope=dict(entry=entry, backend=adapter, targets=["number."+endpoint],
                                         sensors=["sensor."+endpoint]))


def test_policy_separation():
    blocked = {"invalid": True}
    a = pin("a", "onecta", "A", "cloud")
    b = pin("b", "p1p2", " a ", "bus")
    c = pin("c", "espaltherma_v2", "C", "ram")
    pins = dict(a=a, b=b, c=c)
    assert isolate(pins, "a") == isolate(pins, "b") == blocked
    assert isolate(pins, "c") == pins
    assert isolate({}, "a") == {}
    assert isolate(blocked, "a") == blocked
    assert isolate(dict(a=a, b=pin("a", "p1p2", "A", "bus")), "a") == blocked
    assert isolate(dict(a=a, b=pin("a", "onecta", "B", "other")), "a") == blocked
    for bad in (None, {}, dict(a, pump_id=1), dict(a, scope={}), dict(a, scope=dict(a["scope"], sensors=[]))):
        assert isolate(dict(a=bad), "a") == blocked
    b["pump_id"] = ""
    assert isolate(pins, "a") == blocked
    b["pump_id"] = "B"
    assert isolate(pins, "a") == pins
    b["scope"]["sensors"] = a["scope"]["sensors"]
    assert isolate(pins, "b") == blocked


@pytest.mark.parametrize("name", [HOT, MILD, SUN])
async def test_other_pump_and_duplicate_source(hass, tmp_path, freezer, name):
    s = await site(hass, tmp_path, freezer, name)
    other = _role(hass, _device(hass, "mqtt", "another-pump"), "sensor", "other")
    peer = MockConfigEntry(domain=DOMAIN, data=dict(source_type="monolithic", source_sensor=other))
    peer.add_to_hass(hass)
    s.certify()
    disable = async_mock_service(hass, "automation", "turn_off")
    hass.config_entries.async_update_entry(peer, data=dict(peer.data, source_sensor="sensor.origin"))
    assert await s.scan() == "competing_owner"
    assert not disable and not s.calls
    hass.config_entries.async_update_entry(peer, data=dict(peer.data, source_sensor=other))
    s.certify()
    assert await s.scan() == "disabling"
    assert len(disable) == 1


async def test_policy_change_revokes_verified_sample(hass, tmp_path, freezer):
    s = await reporter(hass, tmp_path, freezer, SUN)
    s.pin["pump_id"] = "first"
    peer = pin("two", "p1p2", "second", "bus")
    pins = {s.scope["binding"]: s.pin, "other":peer}
    s.path.write_text(json.dumps(pins))
    await s.call(await s.packet(1))
    tick(s, freezer)
    await s.call(await s.packet(2))
    assert s.owner.field.samples[SUN].repeated
    peer["pump_id"] = "first"
    s.path.write_text(json.dumps(pins))
    await s.call(await s.packet(3), "untrusted_route")
    assert not s.owner.field.samples and not s.owner.field.pins
    assert await s.scan() == "qualification_required"
    assert not s.calls
