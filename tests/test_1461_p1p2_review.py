"""An anonymized P1P2MQTT discovery layout: three devices on one broker."""
import time
from dataclasses import replace
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

import pytest
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.engine.native_feature_inventory import FeatureCopy
from custom_components.daikin_cycle_ml.native_background import feedback
from custom_components.daikin_cycle_ml.native_pairing import KEY, administer, load_reviews, reviewed_p1p2, readiness_controls
from custom_components.daikin_cycle_ml.native_p1p2 import celsius_delta, diagnostic, resolve
from custom_components.daikin_cycle_ml.native_profiles import PRICE, SUN
from custom_components.daikin_cycle_ml.native_provider import Blocked, ReviewedRoute, resolve as trim_resolve
from custom_components.daikin_cycle_ml.native_routes import bind, observe
from custom_components.daikin_cycle_ml.native_standalone import route as trim_route


def site(hass, mqtt=None):
    if mqtt is None:
        mqtt = MockConfigEntry(domain="mqtt")
        mqtt.add_to_hass(hass)
    devices = dr.async_get(hass)
    registry = er.async_get(hass)

    def device(name, model="P1P2MQTT_bridge"):
        return devices.async_get_or_create(config_entry_id=mqtt.entry_id, identifiers={("mqtt", name)}, model=model)

    def role(d, domain, uid, name, state, **attrs):
        entity = registry.async_get_or_create(domain, "mqtt", uid, config_entry=mqtt,
                                              device_id=d.id, suggested_object_id=name).entity_id
        hass.states.async_set(entity, state, attrs)
        return entity

    source = role(device("ESPAltherma", "ESP32"), "sensor", "espaltherma", "hp_telemetry", "online")
    lwt, bridge = device("fixture_LWT"), device("fixture_Bridge")
    target = role(lwt, "climate", "P1P2MQTT_fixture_LWT_Heating", "fixture_control", "heat",
                  temperature=0, temperature_unit="°C", min_temp=-10, max_temp=10, target_temp_step=1)
    readback = role(lwt, "sensor", "P1P2MQTT_fixture_S0_Deviation_Heating_0", "fixture_actual", "0", unit_of_measurement="°C")
    budget = role(bridge, "number", "P1P2MQTT_fixture_S8_Write_Budget_8", "fixture_budget", "100")
    entry = MockConfigEntry(domain=DOMAIN, data=dict(source_type="monolithic", source_sensor=source, model="epra12eav3"))
    entry.add_to_hass(hass)
    cycle_id = registry.async_get_or_create("sensor", DOMAIN, "cycle", config_entry=entry, suggested_object_id="cycle").entity_id
    hass.states.async_set(cycle_id, "idle", {"controls": {"p1p2": {}}, "configured_entry_id": entry.entry_id})
    return NS(entry=entry, source=source, target=target, readback=readback, budget=budget, device=device,
              role=role, cycle=hass.states.get(cycle_id), rt=NS(entry=entry, hass=hass, tracker=NS(state={}),
                                                                       live=NS(field=NS(pins={}, sources={}))),
              coordinator=NS(data=NS(source_entity_ids=(source,))), registry=registry,
              pick=dict(backend="p1p2", operation="heating_offset", target=target, feedback=readback))


async def confirm(hass, s):
    result = await administer(hass, s.entry, "admin", {"action": "review", **s.pick})
    assert result["can_write"] is False
    assert result["diagnostic"]["requires_independent_gateway"] is True
    result = await administer(hass, s.entry, "admin", {"action": "confirm", **s.pick,
                              "review_token": result["review_token"], "same_physical_pump": True})
    assert result["routes"][0]["can_write"] is False
    return reviewed_p1p2(hass, s.entry)


def attach_receipts(hass, s, monkeypatch, freezer):
    """Use actual synthetic bus frames, not artificially refreshed HA timestamps."""
    from custom_components.daikin_cycle_ml import native_p1p2_receipts as receipts
    from tests.test_1462_p1p2_gateway import mqtt_frame

    monkeypatch.setattr(receipts.mqtt, "is_connected", lambda _: True)
    pair = reviewed_p1p2(hass, s.entry)
    runtime = NS(hass=hass, entry=s.entry, current=lambda: True, schedule=lambda: None)
    receiver = receipts.Receiver(runtime, pair, "P1P2/R/P1P2MQTT/fixture", ZoneInfo("UTC"))
    hass.data.setdefault(receipts.KEY, {})[pair.binding] = receiver
    receiver.connection(True)

    def report(budget=100, offset=0):
        freezer.tick(2)
        for kwargs in ({"budget": budget}, {"offset": offset}):
            message = mqtt_frame(int(time.time()), topic=receiver.topic, **kwargs)
            message.qos, message.subscribed_topic, message.payload = 0, receiver.topic, message.payload.decode()
            receiver.receive(message)

    report()
    return report


@pytest.mark.parametrize("feature", [SUN, PRICE])
async def test_confirmed_route_separate_budget_and_renamed_feedback(hass, freezer, monkeypatch, feature):
    s = site(hass)
    assert reviewed_p1p2(hass, s.entry) is None
    await load_reviews(hass)
    assert readiness_controls(hass, s.entry, {}) == {}
    item = FeatureCopy(s.entry.entry_id, "native." + feature, feature, "1", "fixture", True, frozenset(),
                       (("dcm_sensor", s.cycle.entity_id), ("method", "auto")), (), zone="main")
    with pytest.raises(Blocked, match="ambiguous_target"):
        bind(hass, s.entry, s.cycle, item, "scope", s.coordinator, set())
    pair = await confirm(hass, s)
    assert len(pair.devices) == 3
    assert pair.budget == s.budget
    attach_receipts(hass, s, monkeypatch, freezer)
    route = bind(hass, s.entry, s.cycle, item, "scope", s.coordinator, set())
    assert route.reviewed and route.budget == s.budget and route.sensors == (s.readback,)
    assert observe(hass, route, time.time())[0] == (0.0,)
    assert feedback(s.rt, "p1p2", s.target, native=True) == s.readback
    # #1464: a review of one climate does not re-route another one; the foreign
    # entity gets the installation-scoped lookup, which resolve() then refuses.
    assert feedback(s.rt, "p1p2", "climate.foreign", native=True) == "sensor.foreign"
    with pytest.raises(Blocked):
        trim_resolve(s.rt, "p1p2", "climate.foreign", "sensor.foreign", s.cycle, native=True)
    trim = trim_resolve(s.rt, "p1p2", s.target, s.readback, s.cycle, native=True)
    assert isinstance(trim, ReviewedRoute) and trim.budget.entity == s.budget
    assert trim_route(s.rt, s.cycle)[:2] == ("p1p2", s.target)
    assert readiness_controls(hass, s.entry, {})["p1p2"]["lwt_offset"] == s.target
    assert s.cycle.attributes["controls"] == {"p1p2": {}}
    with pytest.raises(Blocked, match="ambiguous_target"):
        bind(hass, s.entry, s.cycle, replace(item, instance="automation.legacy"), "scope", s.coordinator, set())
    for key, value, reason in (("backend", "onecta", "ambiguous_target"), ("method", "room", "ambiguous_target"),
                               ("control_entity", "number.other", "ambiguous_target"), ("dcm_sensor", "sensor.other", "cycle_mismatch")):
        prefs = {**dict(item.inputs), key: value}
        with pytest.raises(Blocked, match=reason):
            bind(hass, s.entry, s.cycle, replace(item, inputs=tuple(prefs.items())), "scope", s.coordinator, set())
    with pytest.raises(Blocked, match="ambiguous_source"):
        bind(hass, s.entry, s.cycle, item, "scope", NS(data=NS(source_entity_ids=(s.readback,))), set())
    with pytest.raises(Blocked, match="unverified_reference"):
        bind(hass, s.entry, s.cycle, replace(item, references=(("room", "sensor.none"),)), "scope", s.coordinator, set())
    hass.data.pop(KEY)
    await load_reviews(hass)
    assert reviewed_p1p2(hass, s.entry) == pair
    await administer(hass, s.entry, "admin", {"action": "remove", **s.pick})
    assert reviewed_p1p2(hass, s.entry) is None


async def test_freshness_is_independent_of_review(hass, freezer):
    s = site(hass)
    freezer.tick(121)
    pair = await confirm(hass, s)
    current = diagnostic(hass, pair)
    assert current["feedback_age_s"] == current["budget_age_s"] == 121
    assert current["blockers"] == ["feedback_stale_or_untrusted", "budget_stale_or_untrusted"]
    saved = await administer(hass, s.entry, "admin", {"action": "list"})
    assert saved["routes"][0]["diagnostic"] == current
    with pytest.raises(Blocked, match="p1p2_receipt_unavailable"):
        trim_resolve(s.rt, "p1p2", s.target, s.readback, s.cycle, native=True)
    hass.states.async_set(s.readback, "0", {"unit_of_measurement": "°C"})
    assert diagnostic(hass, pair)["blockers"] == ["budget_stale_or_untrusted"]
    hass.states.async_set(s.budget, "100")
    assert diagnostic(hass, pair)["blockers"] == []
    for value in ("255", "100.5", "nan", "invalid", "-1"):
        hass.states.async_set(s.budget, value)
        assert diagnostic(hass, pair)["blockers"] == ["invalid_write_budget"]
    hass.states.async_set(s.budget, "100", {"retained": True})
    assert diagnostic(hass, pair)["blockers"] == ["budget_stale_or_untrusted"]
    hass.states.async_set(s.budget, "100")
    hass.states.async_set(s.readback, "1", {"unit_of_measurement": "°C"})
    assert diagnostic(hass, pair)["blockers"] == ["feedback_disagrees"]
    hass.states.async_set(s.readback, "0", {"unit_of_measurement": "F"})
    assert diagnostic(hass, pair)["blockers"] == ["feedback_disagrees"]
    hass.states.async_set(s.readback, "0", {"unit_of_measurement": "K", "assumed_state": True})
    assert diagnostic(hass, pair)["blockers"] == ["feedback_stale_or_untrusted"]
    hass.states.async_remove(s.readback)
    assert diagnostic(hass, pair)["feedback_age_s"] is None


async def test_review_blocks_wrong_identity_and_reconfigured_bridge(hass):
    s = site(hass)
    assert celsius_delta(hass, s.target, s.readback)
    other = s.role(s.device("other_LWT"), "sensor", "P1P2MQTT_other_S0_Deviation_Heating_0", "other", "0")
    assert not celsius_delta(hass, s.target, other)
    with pytest.raises(Blocked, match="p1p2_offset_identity"):
        resolve(hass, s.entry, s.target, other)
    wrong = s.role(s.device("fixture_LWT"), "sensor", "temperature", "temperature", "0")
    assert not celsius_delta(hass, s.target, wrong)
    with pytest.raises(Blocked, match="p1p2_offset_identity"):
        resolve(hass, s.entry, s.target, wrong)
    pair = await confirm(hass, s)
    # Same broker, different bridge and a misleadingly identical value.
    s.registry.async_update_entity(s.budget, device_id=s.device("other_Bridge").id)
    with pytest.raises(Blocked, match="bridge_budget_pairing"):
        reviewed_p1p2(hass, s.entry)
    saved = (await administer(hass, s.entry, "admin", {"action": "list"}))["routes"][0]
    assert saved["status"] == "review_required" and "diagnostic" not in saved
    s.registry.async_update_entity(s.budget, device_id=s.device("fixture_Bridge").id)
    assert reviewed_p1p2(hass, s.entry) == pair
    s.registry.async_update_entity(s.budget, disabled_by=er.RegistryEntryDisabler.USER)
    with pytest.raises(Blocked, match="missing_or_ambiguous_budget"):
        resolve(hass, s.entry, s.target, s.readback)
