"""Capability selection is only a pre-enrollment operation; pins are never transferred."""
from dataclasses import replace

import pytest
from homeassistant.components.water_heater import WaterHeaterEntityFeature

from custom_components.daikin_cycle_ml.engine.native_feature_inventory import FeatureCopy
from custom_components.daikin_cycle_ml.native_pairing import administer
from custom_components.daikin_cycle_ml.native_profiles import HOT, PRICE, SUN
from custom_components.daikin_cycle_ml.native_provider import Blocked
from custom_components.daikin_cycle_ml.native_routes import bind, route_options, route_reason
from tests.test_1334_adapter_isolation import _device, _role
from tests.test_1338_native_pairing import _choose, _onecta, _esp
from tests.test_1461_p1p2_review import site, confirm, attach_receipts


def item(s, feature=SUN, **prefs):
    return FeatureCopy(s.entry.entry_id, "native." + feature, feature, "1.1.5", "fixture", True,
                       frozenset(), tuple({"dcm_sensor": s.cycle.entity_id, "method": "auto", **prefs}.items()),
                       (), zone="main")


def select(hass, s, copy, **kwargs):
    return bind(hass, s.entry, s.cycle, copy, "scope", s.coordinator, set(), **kwargs)


async def review(hass, s, pick):
    await administer(hass, s.entry, "owner", await _choose(hass, s.entry, pick))


@pytest.mark.parametrize("feature", [SUN, PRICE])
async def test_offset_fallback_before_enrollment_only(hass, freezer, monkeypatch, feature):
    s = site(hass)
    await confirm(hass, s)
    report = attach_receipts(hass, s, monkeypatch, freezer)
    _, mode, cloud = _onecta(hass)
    await review(hass, s, cloud)
    assert select(hass, s, item(s, feature)).backend == "onecta"     # automatic: P1/P2 can read what Onecta sent (#1651)
    copy = item(s, feature, backend_order="p1p2,onecta")
    primary = select(hass, s, copy)
    assert primary.backend == "p1p2"
    # Budget exhaustion occurs before a command: Onecta is a candidate, not a permit.
    hass.states.async_set(s.budget, "1")
    report(1)
    alternative = select(hass, s, copy)
    assert alternative.backend == "onecta" and alternative.targets == (cloud["target"],)
    assert alternative.binding != primary.binding
    assert select(hass, s, item(s, feature, offset_entity=s.target)) == primary
    assert select(hass, s, item(s, feature, offset_entity=cloud["target"])) == alternative
    with pytest.raises(Blocked, match="ambiguous_target"):
        select(hass, s, item(s, feature, offset_entity="number.other_pump"))
    with pytest.raises(Blocked, match="cycle_mismatch"):
        select(hass, s, replace(copy, zone="additional"))
    options = route_options(hass, s.entry, s.cycle, copy, "scope", s.coordinator, set(), pinned=False)
    assert options == [dict(backend="p1p2", operation="offset", reason="not_ready"),
                       dict(backend="onecta", operation="offset", reason="")]
    pinned_options = route_options(hass, s.entry, s.cycle, copy, "scope", s.coordinator, set(), pinned=True)
    assert pinned_options[-1]["reason"] == "binding_pinned"
    assert all("binding" not in option and "target" not in option for option in options)
    # A previous mandate retains the original resource even when unavailable.
    assert select(hass, s, copy, pinned=primary.binding) == primary
    assert select(hass, s, copy, allow_alternate=False) == primary
    assert select(hass, s, item(s, feature, backend="p1p2")) == primary
    # Recovery of preferred adapter cannot transfer a signed alternate mandate.
    hass.states.async_set(s.budget, "100")
    report(100)
    assert select(hass, s, copy, pinned=alternative.binding) == alternative
    assert select(hass, s, copy) == primary
    # Stale alternate feedback fails closed, not back to primary under that mandate.
    # #1464: the mandate keeps its unchanged route; the stale readback blocks it.
    # #1545: Onecta is polled every 10 to 60 minutes, so two minutes is not stale.
    freezer.tick(121)
    assert route_reason(hass, alternative, copy) == ""
    freezer.tick(4500)
    assert select(hass, s, copy, pinned=alternative.binding) == alternative
    assert route_reason(hass, alternative, copy) == "untrusted_feedback"
    hass.states.async_set(mode, "weather_dependent")
    hass.states.async_set(cloud["feedback"], "1", {"unit_of_measurement": "K"})
    assert select(hass, s, copy).backend == "onecta"
    # A legacy source never gets a route inferred from a native pairing review.
    with pytest.raises(Blocked):
        select(hass, s, replace(copy, instance="automation.old"))


async def test_hot_water_only_uses_reviewed_equivalent_and_ram_mode(hass):
    s = site(hass)
    _, esp = _esp(hass)
    hass.states.async_set(esp["target"], "47", {"ram_only": False})
    await review(hass, s, esp)
    cloud = _device(hass, "daikin_onecta", "hotcloud")
    target = _role(hass, cloud, "water_heater", "hotwater", state="heat_pump",
                   operation_list=["heat_pump", "performance"], supported_features=WaterHeaterEntityFeature.OPERATION_MODE)
    sensor = _role(hass, cloud, "sensor", "hotwater_feedback", state="heat_pump")
    boost = dict(backend="onecta", operation="hot_water_boost", target=target, feedback=sensor)
    await review(hass, s, boost)
    copy = item(s, HOT, strategy="extra")
    assert select(hass, s, copy).role == "performance"
    # A target-only request cannot silently become a powerful boost.
    with pytest.raises(Blocked, match="ambiguous_target"):
        select(hass, s, item(s, HOT, strategy="extra", method="target"))
    hass.states.async_set(esp["target"], "47", {"ram_only": True})
    assert select(hass, s, copy).backend == "espaltherma_v2"      # automatic: a temperature before a boost (#1653)
    assert select(hass, s, item(s, HOT, strategy="extra", backend_order="p1p2,onecta")).backend == "onecta"
    preferred = item(s, HOT, strategy="extra", backend_order="espaltherma_v2,p1p2,onecta")
    selected = select(hass, s, preferred)
    assert selected.backend == "espaltherma_v2" and selected.role == "target"
    assert select(hass, s, item(s, HOT, strategy="extra", method="performance")).targets == (target,)
    hass.states.async_set(esp["target"], "47", {"ram_only": False})
    # Pinned primary is still the exact old route, not a changed actuator.
    assert select(hass, s, copy, pinned=selected.binding) == selected


async def test_trim_uses_verified_alternate_without_moving_old_binding(hass, freezer, monkeypatch):
    from custom_components.daikin_cycle_ml.native_standalone import route

    s = site(hass)
    await confirm(hass, s)
    report = attach_receipts(hass, s, monkeypatch, freezer)
    _, mode, cloud = _onecta(hass)
    hass.states.async_set(cloud["target"], "1", {"device_class": "temperature_delta", "min": -10, "max": 10, "step": 1})
    await review(hass, s, cloud)
    esp = _device(hass, "mqtt", "heating-esp")
    target = _role(hass, esp, "number", "espaltherma_lwt_target", state="31", ram_only=True,
                   unit_of_measurement="°C", min=25, max=40, step=1)
    actual = _role(hass, esp, "sensor", "espaltherma_lwt_target_feedback", state="31", unit_of_measurement="°C")
    await review(hass, s, dict(backend="espaltherma_v2", operation="heating_target", target=target, feedback=actual))
    original = route(s.rt, s.cycle)
    assert original[:2] == ("p1p2", s.target)
    # A full budget and unchanged HA states cannot refresh a 30-second raw receipt.
    # An idle review can offer the fresh alternative. A mandate stays pinned.
    freezer.tick(31)
    assert route(s.rt, s.cycle)[:2] == ("onecta", cloud["target"])
    with pytest.raises(Blocked, match="p1p2_receipt_stale"):
        route(s.rt, s.cycle, pinned=original[:2])
    report(100)
    assert route(s.rt, s.cycle) == original
    hass.states.async_set(s.budget, "20")
    report(20)
    alternate = route(s.rt, s.cycle)
    assert alternate[:2] == ("onecta", cloud["target"])
    assert route(s.rt, s.cycle, pinned=original[:2]) == original
    hass.states.async_set(s.budget, "100")
    report(100)
    assert route(s.rt, s.cycle, pinned=alternate[:2]) == alternate
    hass.states.async_set(s.budget, "10")
    report(10)
    hass.states.async_set(mode, "fixed")
    # A fixed RAM target cannot preserve a weather-dependent deviation when
    # the curve moves. Even a reviewed RAM-only route is not an equivalent
    # automatic fallback; the blocked original remains visible instead.
    assert route(s.rt, s.cycle) == original
    hass.states.async_set(s.cycle.entity_id, "idle", {**s.cycle.attributes,
                          "automation": {"lw_setpoint_c": 35, "outdoor_c": 2}})
    s.cycle = hass.states.get(s.cycle.entity_id)
    assert route(s.rt, s.cycle) == original
    # An existing pinned absolute route can still be resolved for recovery.
    assert route(s.rt, s.cycle, pinned=("espaltherma_v2", target))[:2] == ("espaltherma_v2", target)
    hass.states.async_set(target, "31", {"ram_only": False, "unit_of_measurement": "°C", "min": 25, "max": 40, "step": 1})
    with pytest.raises(Blocked, match="unsupported_route"):
        route(s.rt, s.cycle, pinned=("espaltherma_v2", target))
    assert route(s.rt, s.cycle) == original  # diagnostic only, fails its actual reserve gate


async def test_trim_preserves_available_direct_p1p2_over_reviewed_onecta(hass):
    from types import SimpleNamespace as NS
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    from custom_components.daikin_cycle_ml.const import DOMAIN
    from custom_components.daikin_cycle_ml.native_standalone import route

    bridge = _device(hass, "mqtt", "direct_bridge")
    source = _role(hass, bridge, "sensor", "bridge0_lwt_lwt_setpoint", state="31")
    target = _role(hass, bridge, "climate", "bridge0_lwt_deviation_heating", state="heat", temperature=0,
                   temperature_unit="°C", min_temp=-10, max_temp=10, target_temp_step=1)
    _role(hass, bridge, "sensor", "bridge0_lwt_deviation_heating", state="0", unit_of_measurement="K")
    budget = _role(hass, bridge, "number", "bridge0_bridge_write_budget", state="100")
    entry = MockConfigEntry(domain=DOMAIN, data=dict(source_type="p1p2", p1p2_prefix="bridge0_",
                            p1p2_map={"lw_setpoint": source}, model="epra12eav3"))
    entry.add_to_hass(hass)
    hass.states.async_set("sensor.direct_cycle", "idle", {"controls": {"p1p2": {"lwt_offset": target,
                           "write_budget": budget}, "p1p2_writes": {"lwt_offset": "yes"}}})
    rt = NS(hass=hass, entry=entry, tracker=NS(state={}), live=NS(field=NS(pins={}, sources={})))
    cycle = hass.states.get("sensor.direct_cycle")
    _, _, cloud = _onecta(hass)
    hass.states.async_set(cloud["target"], "1", {"device_class": "temperature_delta", "min": -10, "max": 10, "step": 1})
    await review(hass, NS(entry=entry), cloud)
    assert route(rt, cycle)[:2] == ("p1p2", target)
    hass.states.async_set(budget, "1")
    assert route(rt, cycle)[:2] == ("onecta", cloud["target"])


async def test_route_checklist_does_not_invent_authority_or_offer_imported_alternates(hass, monkeypatch):
    from custom_components.daikin_cycle_ml import native_routes

    s = site(hass)
    copy = item(s)
    args = (hass, s.entry, s.cycle, copy, "scope", s.coordinator, set())
    # No review: a replaceable discovery failure remains explicit, not an eligible actuator.
    def missing(*_args, **_kwargs):
        raise Blocked("ambiguous_target")

    monkeypatch.setattr(native_routes, "_bind", missing)
    options = route_options(*args, pinned=False)
    assert options[-1] == dict(backend="onecta", operation="offset", reason="review_required")
    assert options[0]["reason"]
    assert route_options(hass, s.entry, s.cycle, replace(copy, instance="automation.old"),
                         "scope", s.coordinator, set(), pinned=False) == []
    # A missing or unrecognized tank strategy must not inherit boost or schedule alternatives.
    assert native_routes.alternate_choices(item(s, HOT)) == ()
    assert native_routes.alternate_choices(item(s, HOT, strategy="unknown")) == ()
    assert native_routes.alternate_choices(item(s, HOT, strategy="move", backend="p1p2")) == ()
    assert native_routes.alternate_choices(item(s, HOT, strategy="move")) == (("onecta", "hot_water_schedule", "schedule"),)
    assert native_routes.alternate_choices(item(s, HOT, strategy="extra", method="target")) == (
        ("p1p2", "hot_water_target", "target"), ("espaltherma_v2", "hot_water_target", "target"),)

    def reject(*_args, **_kwargs):
        raise Blocked("feedback_disagrees")

    monkeypatch.setattr(native_routes, "_alternate", reject)
    options = route_options(*args, pinned=False)
    assert options[-1]["reason"] == "feedback_disagrees"

    def ownership(*_args, **_kwargs):
        raise Blocked("competing_owner")

    monkeypatch.setattr(native_routes, "_bind", ownership)
    assert route_options(*args, pinned=False) == [dict(backend="auto", operation="primary", reason="competing_owner")]

    def malformed(*_args, **_kwargs):
        raise TypeError("bad report")

    monkeypatch.setattr(native_routes, "observe", malformed)
    candidate = native_routes.Route("onecta", "offset", ("number.offset",), ("sensor.offset",), "", "")
    assert native_routes.route_reason(hass, candidate, copy) == "incomplete_evidence"
    assert not native_routes.available(hass, candidate, copy)


@pytest.mark.parametrize("explicit", [True, False])
async def test_global_power_is_never_room_control(hass, explicit):
    from custom_components.daikin_cycle_ml.native_profiles import ROOM

    s = site(hass)
    target = "switch.mode_altherma_on"
    hass.states.async_set(s.cycle.entity_id, "idle", {
        "configured_entry_id": s.entry.entry_id, "controls": {
            "p1p2": {"heat_pump_switch": target, "write_budget": s.budget}}})
    s.cycle = hass.states.get(s.cycle.entity_id)
    copy = item(s, ROOM, control_mode="switch", switch_entity=target if explicit else "")
    with pytest.raises(Blocked, match="missing_target"):     # #1535: says there is no control
        select(hass, s, copy)


@pytest.mark.parametrize("role", ["room_climate", "dhw_boost"])
async def test_same_object_name_is_not_mode_evidence(hass, role):
    from custom_components.daikin_cycle_ml.native_profiles import ROOM

    s = site(hass)
    owner = _device(hass, "mqtt", "adapter")
    target = _role(hass, owner, "climate" if role == "room_climate" else "switch", "operation")
    source = _role(hass, owner, "sensor", "telemetry")
    budget = _role(hass, owner, "number", "budget", state="80")
    _role(hass, owner, "sensor", "operation")
    hass.config_entries.async_update_entry(s.entry, data=dict(s.entry.data, source_sensor=source))
    s.coordinator.data.source_entity_ids = (source,)
    hass.states.async_set(s.cycle.entity_id, "idle", {
        "configured_entry_id": s.entry.entry_id, "controls": {
            "p1p2": {role: target, "write_budget": budget}}})
    s.cycle = hass.states.get(s.cycle.entity_id)
    copy = (item(s, ROOM, control_mode="climate") if role == "room_climate"
            else item(s, HOT, strategy="extra", method="switch"))
    with pytest.raises(Blocked, match="missing_or_ambiguous_feedback"):
        select(hass, s, copy)
    independent = _role(hass, owner, "sensor", "operation_feedback")
    assert select(hass, s, copy).sensors == (independent,)
