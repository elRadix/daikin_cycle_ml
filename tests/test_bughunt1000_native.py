"""New native-control reliability probes, pinned to #1908's beta baseline."""
from __future__ import annotations

import json
import time

import pytest

from custom_components.daikin_cycle_ml.native_provider import Blocked
from custom_components.daikin_cycle_ml.native_trim_self import Line
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from tests.test_1545_on_change_reports import house  # noqa: F401
from tests.test_1642_room_night import ROOM_VALUES, brussels  # noqa: F401
from tests.test_1642_room_night import Home as NightHome
from tests.test_1653_trim_self_checked import blueprint, home, real_reload  # noqa: F401


async def test_onecta_future_control_is_not_a_valid_confirmed_offset(hass, house):  # noqa: F811
    target = house.add("trim_target", "0", "cloud", "number", platform="daikin_onecta")
    feedback = house.add("trim_offset", "0")
    house.tick(100)
    house.say(target, "1")
    house.tick(-60)
    hass.states.async_set(feedback, "1", {"unit_of_measurement": "K"}, force_update=True)
    with pytest.raises(Blocked, match="feedback_disagrees_or_stale"):
        Line(target, feedback).offset(hass, time.time())


async def test_disabled_bus_peer_cannot_extend_feedback_age(hass, house):  # noqa: F811
    target = house.add("actual_heating_state", "off", domain="binary_sensor")
    peer = house.add("hydraulic_water_temperature", "30")
    house.tick(200)
    er.async_get(hass).async_update_entity(peer, disabled_by=er.RegistryEntryDisabler.USER)
    # While an entity unloads its last state can still be in the state machine.
    house.say(peer, "31")
    assert not house.ok(target)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("change", ["device", "entity", "disable"])
async def test_trim_pending_return_cannot_write_a_rebound_channel(hass, home, change):  # noqa: F811
    h = await home()
    await h.allow()
    await h.later(30, h.sent()[0])
    row = await h.row()
    assert row.phase == "held"
    reg = er.async_get(hass)
    old = reg.async_get(h.target)
    if change == "device":
        device = dr.async_get(hass).async_get_or_create(
            config_entry_id=old.config_entry_id, identifiers={("daikin_onecta", "another-unit")})
        reg.async_update_entity(h.target, device_id=device.id)
    elif change == "entity":
        reg.async_remove(h.target)
        hass.states.async_remove(h.target)
        replacement = reg.async_get_or_create(
            "number", "daikin_onecta", "different_control", config_entry=hass.config_entries.async_get_entry(old.config_entry_id),
            device_id=old.device_id, suggested_object_id=h.target.split(".")[1])
        assert replacement.entity_id == h.target and replacement.id != old.id
    else:
        reg.async_update_entity(h.target, disabled_by=er.RegistryEntryDisabler.USER)
    await h.do("stop_unattended")
    await h.later(30)
    assert len(h.writes) == 1
    assert (await h.row()).command


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("stage", ["sending", "returning"])
async def test_trim_feedback_rebound_cannot_confirm(hass, home, stage):  # noqa: F811
    """The device's similarly named replacement sensor is not the selected witness."""
    h = await home()
    before = h.offset
    await h.allow()
    if stage == "returning":
        await h.later(30, h.sent()[0])
        await h.do("stop_unattended")
        await h.scan()
        assert (await h.row()).phase == "returning"
    old = er.async_get(hass).async_get(h.sensor)
    registry = er.async_get(hass)
    registry.async_remove(h.sensor)
    hass.states.async_remove(h.sensor)
    replacement = registry.async_get_or_create("sensor", "mqtt", "another_offset",
                                 config_entry=hass.config_entries.async_get_entry(old.config_entry_id),
                                 device_id=old.device_id, suggested_object_id=h.sensor.split(".")[1])
    assert replacement.entity_id == h.sensor and replacement.id != old.id
    count = len(h.writes)
    # Use K on the replacement: native_routes' generic offset readback
    # accepts K, so an equal number must not become the proof of identity.
    h.offset = h.sent()[0] if stage == "sending" else before
    h.show()
    hass.states.async_set(h.sensor, str(h.offset), {"unit_of_measurement": "K"})
    await h.scan()
    assert (await h.row()).phase == stage
    assert len(h.writes) == count


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_trim_target_changes_during_durable_return(hass, home, monkeypatch):  # noqa: F811
    from custom_components.daikin_cycle_ml.native_journal import Journal

    h = await home()
    await h.allow()
    await h.later(30, h.sent()[0])
    advance = Journal.advance

    async def rebound(self, prior, phase, **changes):
        row = await advance(self, prior, phase, **changes)
        if phase == "returning" and self.entry == h.entry.entry_id:
            reg = er.async_get(hass)
            original = reg.async_get(h.target)
            new = dr.async_get(hass).async_get_or_create(
                config_entry_id=original.config_entry_id, identifiers={("daikin_onecta", "foreign-during-return")})
            reg.async_update_entity(h.target, device_id=new.id)
        return row

    monkeypatch.setattr(Journal, "advance", rebound)
    await h.do("stop_unattended")
    await h.scan()
    assert len(h.writes) == 1
    assert (await h.row()).command


@pytest.mark.parametrize("scenario,age,expected", [
    ("cloud-now", 0, True), ("cloud-last-minute", 59, True),
    ("cloud-last-supported-poll", 4500, True), ("cloud-poll-missed", 4501, False),
    ("target-future-second", -1, False), ("target-future-five-minutes", -300, False),
])
async def test_offset_target_clock_boundary(hass, house, scenario, age, expected):  # noqa: F811
    target = house.add("trim_clock_target", "0", "cloud", "number", platform="daikin_onecta")
    feedback = house.add("trim_clock_offset", "0")
    house.tick(500)
    house.say(target, "-1")
    house.tick(age)
    hass.states.async_set(feedback, "-1", {"unit_of_measurement": "K"}, force_update=True)
    if expected:
        assert Line(target, feedback).offset(hass, time.time()) == -1
    else:
        with pytest.raises(Blocked, match="feedback_disagrees_or_stale"):
            Line(target, feedback).offset(hass, time.time())


@pytest.mark.parametrize("group,mode,valid", [
    ("bridge0_LWT", "normal", True), ("bridge0_Mode", "normal", True),
    ("bridge0_DHW", "normal", True), ("bridge0_Sensors", "normal", True),
    ("bridge0_Bridge", "normal", False), ("bridge0_Status", "normal", False),
    ("bridge1_Sensors", "normal", False), ("bridge0_Sensors", "broker", False),
    ("bridge0_Sensors", "foreign-model", False), ("bridge0_Sensors", "assumed", False),
    ("bridge0_Mode", "retained", False), ("bridge0_DHW", "restored", False),
    ("bridge0_LWT", "user", False), ("bridge0_Sensors", "automation", False),
    ("bridge0_Mode", "unavailable", False), ("bridge0_LWT", "future", False),
    ("bridge0_Sensors", "disable", False), ("bridge0_LWT", "health", False),
    ("bridge0_LWT", "number", False),
])
async def test_unchanged_p1p2_feedback_requires_specific_live_peer(hass, house, group, mode, valid):  # noqa: F811
    from homeassistant.core import Context

    target = house.add("p1p2_space_heating", "off", "bridge0_Mode", "binary_sensor")
    peer = house.add("p1p2_uptime" if mode == "health" else "temperature_answer",
                     "30", group, "number" if mode == "number" else "sensor",
                     **({"entry": house.other} if mode == "broker" else {}),
                     model="unrelated" if mode == "foreign-model" else None)
    house.tick(200)
    if mode == "disable":
        er.async_get(hass).async_update_entity(peer, disabled_by=er.RegistryEntryDisabler.USER)
    if mode == "future":
        house.tick(60)
    attrs = {mode + "_state" if mode == "assumed" else mode: True} if mode in ("assumed", "retained", "restored") else {}
    context = Context(user_id="user") if mode == "user" else Context(parent_id="automation") if mode == "automation" else None
    hass.states.async_set(peer, "unavailable" if mode == "unavailable" else "31", attrs, context=context, force_update=True)
    if mode == "future":
        house.tick(-60)
    assert house.ok(target) is valid


@pytest.mark.parametrize("scenario,role,unit,low,high,step,value,valid", [
    ("offset-negative-aligned", "LWT_OFFSET", "KELVIN_DELTA", -10, 10, .5, -2.5, True),
    ("offset-negative-between-steps", "LWT_OFFSET", "KELVIN_DELTA", -10, 10, .5, -2.25, False),
    ("offset-zero-anchored-uneven-grid", "LWT_OFFSET", "KELVIN_DELTA", -2.5, 10, 1, 0, False),
    ("offset-high-bound-grid", "LWT_OFFSET", "KELVIN_DELTA", -2.5, 10, .5, 10, True),
    ("lwt-delta-as-absolute", "LWT_ABSOLUTE", "KELVIN_DELTA", 20, 50, 1, 30, False),
    ("lwt-noninteger-ram-grid", "LWT_ABSOLUTE", "CELSIUS", 20, 50, .1, 30.3, True),
    ("lwt-just-above-device-limit", "LWT_ABSOLUTE", "CELSIUS", 20, 50, .1, 50.0000001, False),
    ("tank-setpoint-watts", "DHW_TARGET", "WATT", 20, 60, 1, 49, False),
    ("tank-half-degree-grid", "DHW_TARGET", "CELSIUS", 25, 55, .5, 49.5, True),
    ("tank-zero-step", "DHW_TARGET", "CELSIUS", 25, 55, 0, 49.5, False),
    ("tank-inverted-range", "DHW_TARGET", "CELSIUS", 55, 25, .5, 49.5, False),
    ("cap-percent-maximum", "CAP_VALUE", "PERCENT", 20, 100, 5, 100, True),
    ("cap-percent-below-minimum", "CAP_VALUE", "PERCENT", 20, 100, 5, 15, False),
    ("cap-percent-between-ticks", "CAP_VALUE", "PERCENT", 20, 100, 5, 77, False),
    ("cap-watt-absolute", "CAP_VALUE", "WATT", 200, 3000, 100, 900, True),
    ("cap-watt-temperature", "CAP_VALUE", "CELSIUS", 200, 3000, 100, 900, False),
    ("cap-enable-not-numeric", "CAP_ENABLE", "PERCENT", 0, 100, 1, 1, False),
    ("dhw-boost-not-numeric", "DHW_BOOST", "CELSIUS", 0, 100, 1, 1, False),
    ("dhw-schedule-not-numeric", "DHW_SCHEDULE", "CELSIUS", 0, 100, 1, 1, False),
    ("room-climate-not-raw-offset", "HVAC_MODE", "KELVIN_DELTA", -10, 10, 1, 0, False),
])
def test_backend_quantity_obeys_exact_device_grid(scenario, role, unit, low, high, step, value, valid):
    from custom_components.daikin_cycle_ml.engine.native_control_shapes import (
        Quantity,
        QuantityLimits,
        Role,
        Unit,
        valid_quantity,
    )

    physical_unit = Unit[unit]
    assert valid_quantity(Role[role], Quantity(value, physical_unit), QuantityLimits(physical_unit, low, high, step)) is valid


@pytest.mark.parametrize("role,control,feedback,unit,trust,allowed", [
    ("offset", "-2", "-2", "K", "", True),
    ("offset", "-2", "-1", "K", "", False),
    ("offset", "-2", "-2", "°C", "", False),
    ("offset", "0", "nan", "K", "", False),
    ("offset", "0", "0", "K", "retained", False),
    ("offset", "0", "0", "K", "restored", False),
    ("offset", "0", "0", "K", "assumed_state", False),
    ("offset", "0", "0", "K", "user", False),
    ("offset", "0", "0", "K", "parent", False),
    ("offset", "unavailable", "0", "K", "", False),
    ("offset", "0", "unknown", "K", "", False),
    ("room", "21.5", "21.5", "°C", "", True),
    ("room", "21.5", "21.5", "K", "", False),
    ("room", "21.5", "20.5", "°C", "", False),
    ("target", "49.5", "49.5", "°C", "", True),
    ("target", "49.5", "50", "°C", "", False),
    ("target", "49.5", "49.5", "°F", "", False),
    ("target", "0", "inf", "°C", "", False),
    ("curve", "32", "32", "°C", "", True),
    ("curve", "32", "32", "K", "", False),
    ("curve", "32", "31.99", "°C", "", False),
    ("switch", "on", "on", "", "", True),
    ("switch", "off", "on", "", "", False),
    ("switch", "on", "unknown", "", "", False),
    ("switch", "off", "off", "", "restored", False),
    ("switch", "on", "on", "", "future", False),
])
async def test_backend_readback_requires_same_physical_value(hass, house, role, control, feedback, unit, trust, allowed):  # noqa: F811
    from custom_components.daikin_cycle_ml.native_routes import Route, observe
    from homeassistant.core import Context

    target = house.add("actuator", control, domain="switch" if role == "switch" else "number")
    readback = house.add("device_readback", feedback)
    attrs = {"unit_of_measurement": unit}
    if trust in ("retained", "restored", "assumed_state"):
        attrs[trust] = True
    context = Context(user_id="user") if trust == "user" else Context(parent_id="automation") if trust == "parent" else None
    if trust == "future":
        house.tick(60)
    hass.states.async_set(readback, feedback, attrs, context=context, force_update=True)
    if trust == "future":
        house.tick(-60)
    route = Route("onecta", role, (target,), (readback,), "", "verified")
    if allowed:
        values, seen = observe(hass, route, time.time())
        assert values == ((control,) if role == "switch" else (float(control),))
        assert seen <= time.time()
    else:
        with pytest.raises((Blocked, ValueError)):
            observe(hass, route, time.time())


@pytest.mark.parametrize("kind,value,water,tenths,size,age,expected", [
    ("offset", 0x0A, 0, 0, 19, 0, ("offset", 10)),
    ("offset", 0x1A, 0, 0, 24, 0, ("offset", -10)),
    ("offset", 0x0B, 0, 0, 19, 0, None),
    ("offset", 0x1B, 0, 0, 19, 0, None),
    ("offset", 0x01, 0, 0, 18, 0, None),
    ("offset", 0x01, 0, 0, 25, 0, None),
    ("offset", 0x01, 0, 0, 19, 30, ("offset", 1)),
    ("offset", 0x01, 0, 0, 19, 31, None),
    ("offset", 0x01, 0, 0, 19, -2, ("offset", 1)),
    ("offset", 0x01, 0, 0, 19, -3, None),
    ("answer", 0x01, 32, 3, 21, 0, ("answer", 1)),
    ("answer", 0x11, 5, 0, 24, 0, ("answer", -1)),
    ("answer", 0x02, 80, 9, 24, 0, ("answer", 2)),
    ("answer", 0x02, 81, 0, 24, 0, None),
    ("answer", 0x02, 4, 9, 24, 0, None),
    ("answer", 0x02, 0xf0, 9, 24, 0, None),
    ("answer", 0x02, 30, 10, 24, 0, None),
    ("answer", 0x0C, 30, 9, 24, 0, None),
    ("answer", 0x02, 30, 9, 20, 0, None),
    ("answer", 0x02, 30, 9, 25, 0, None),
    ("budget", 0, 0, 0, 24, 0, ("budget", 0)),
    ("budget", 100, 0, 0, 24, 0, ("budget", 100)),
    ("budget", 101, 0, 0, 24, 0, None),
    ("budget", 100, 0, 0, 23, 0, None),
    ("budget", 100, 0, 0, 25, 0, None),
])
def test_p1p2_crc_valid_wire_data_has_bounded_semantics(kind, value, water, tenths, size, age, expected):
    from datetime import UTC, datetime
    from zoneinfo import ZoneInfo

    from custom_components.daikin_cycle_ml.native_p1p2_receipts import decode
    from scripts.p1p2_preflight import crc8

    raw = bytearray(size - 1)
    raw[:3] = bytes.fromhex({"offset": "000014", "answer": "400014", "budget": "00000f"}[kind])
    if kind == "budget":
        raw[5] = value
    else:
        raw[11] = value
    if kind == "answer":
        if len(raw) > 18:
            raw[18] = water
        if len(raw) > 19:
            raw[19] = tenths
    wire = bytes(raw) + bytes([crc8(raw)])
    stamp = 1798500000
    wall = datetime.fromtimestamp(stamp, UTC).strftime("%Y-%m-%d %H:%M:%S")
    role = "P" if kind == "budget" else "T  0.041:"
    decoded = decode(f"R{wall} {role} {wire.hex()}", ZoneInfo("UTC"), stamp + age)
    if expected is None:
        assert decoded is None
    else:
        assert decoded is not None
        name, result = decoded
        assert (name, result.value) == expected
        assert result.measured == stamp
        if kind == "answer":
            assert result.water == water + tenths / 10


@pytest.mark.parametrize("scenario,before,after,expected", [
    ("one-before", [(0, 0, 32)], [(1, 1, 33), (2, 1, 33)], False),
    ("baseline-too-short", [(-59, 0, 32), (0, 0, 32)], [(1, 1, 33), (2, 1, 33)], False),
    ("up-one", [(-60, 0, 32), (0, 0, 32)], [(1, 1, 33), (2, 1, 33)], True),
    ("down-two", [(-70, 1, 33), (0, 1, 33)], [(1, -1, 31), (2, -1, 31)], True),
    ("weather-before-step", [(-70, 0, 30), (0, 0, 32)], [(1, 1, 33), (2, 1, 33)], False),
    ("offset-already-changing", [(-80, -1, 31), (-70, 0, 32), (0, 0, 32)], [(1, 1, 33), (2, 1, 33)], False),
    ("only-one-answer", [(-70, 0, 32), (0, 0, 32)], [(1, 1, 33)], False),
    ("water-target-never-moved", [(-70, 0, 32), (0, 0, 32)], [(1, 1, 32), (2, 1, 32)], False),
    ("water-half-step", [(-70, 0, 32), (0, 0, 32)], [(1, 1, 32.5), (2, 1, 32.5)], False),
    ("weather-after-step", [(-70, 0, 32), (0, 0, 32)], [(1, 1, 33), (2, 1, 33), (3, 1, 34)], False),
    ("delayed-but-in-window", [(-70, 0, 32), (0, 0, 32)], [(1, 1, 32), (29, 1, 33), (30, 1, 33)], True),
    ("delayed-past-window", [(-70, 0, 32), (0, 0, 32)], [(1, 1, 32), (30, 1, 33), (31, 1, 33)], False),
    ("opposite-water-step", [(-70, 0, 32), (0, 0, 32)], [(1, 1, 31), (2, 1, 31)], False),
    ("two-reversals-before-proof", [(-70, 0, 32), (0, 0, 32)], [(1, 1, 33), (2, 0, 32), (3, 0, 32)], False),
    ("tenths-preserved", [(-70, 0, 32.3), (0, 0, 32.3)], [(1, 1, 33.3), (2, 1, 33.3)], True),
    ("unchanged-offset", [(-70, 0, 32), (0, 0, 32)], [(1, 0, 32), (2, 0, 32)], False),
])
def test_bus_step_proof_requires_applied_water_and_continuity(scenario, before, after, expected):
    from custom_components.daikin_cycle_ml.native_p1p2_receipts import Answer, proven_step

    answers = [Answer(1000 + stamp, offset, target) for stamp, offset, target in before + after]
    result = proven_step(answers)
    assert (result is not None) is expected
    if result:
        assert (result.before, result.wanted, result.water) == (before[-1][1], after[-1][1], after[-1][2])


@pytest.mark.parametrize("scenario,feature,peer,status,shared,reason", [
    ("expired-review", "ROOM", None, "expired", False, "stale_proposal"),
    ("foreign-ticket", "ROOM", None, "ticket", False, "stale_proposal"),
    ("old-settings-revision", "ROOM", None, "revision", False, "stale_proposal"),
    ("unloaded-owner", "ROOM", None, "unloaded", False, "stale_proposal"),
    ("inflight-trim-transfer", "ROOM", None, "transfer", False, "competing_owner"),
    ("inflight-function-port", "ROOM", None, "port", False, "competing_owner"),
    ("already-enrolled-same", "ROOM", "ROOM", "adapter", True, "competing_owner"),
    ("room-versus-mild-active", "ROOM", "MILD", "adapter", False, "resource_in_use"),
    ("room-versus-quiet-enrolled", "ROOM", "SCHEDULE", "enrolled", False, "resource_in_use"),
    ("room-versus-idle-mild", "ROOM", "MILD", "ready", True, None),
    ("room-versus-water-shared-actuator", "ROOM", "HOT", "enrolled", True, "resource_in_use"),
    ("room-versus-water-distinct-actuator", "ROOM", "HOT", "enrolled", False, None),
    ("cheap-preheat-versus-solar", "PRICE", "SUN", "adapter", False, "resource_in_use"),
    ("cheap-preheat-versus-trim", "PRICE", "TRIM", "enrolled", False, "resource_in_use"),
    ("curve-versus-solar", "CURVE", "SUN", "enrolled", False, "resource_in_use"),
    ("curve-versus-price", "CURVE", "PRICE", "adapter", False, "resource_in_use"),
    ("curve-versus-room", "CURVE", "ROOM", "adapter", False, None),
    ("curve-versus-room-same-physical-target", "CURVE", "ROOM", "adapter", True, "resource_in_use"),
    ("tank-versus-trim-same-target", "HOT", "TRIM", "enrolled", True, "resource_in_use"),
    ("tank-versus-trim-separate", "HOT", "TRIM", "enrolled", False, None),
])
def test_enrollment_rechecks_current_authority_and_resource_claims(scenario, feature, peer, status, shared, reason, monkeypatch):
    from types import SimpleNamespace as NS

    from custom_components.daikin_cycle_ml import native_enrollment as ne
    from custom_components.daikin_cycle_ml import native_profiles as p

    feature = getattr(p, feature)
    peer = getattr(p, peer) if peer else None
    monkeypatch.setattr(ne.time, "monotonic", lambda: 10.0)
    offer = dict(ticket="t", revision=2, until=10 if status == "expired" else 11,
                 targets=["number.native_target"], binding="qualified")
    runtime = NS(function_reviews={feature: offer}, current=lambda: status != "unloaded",
                 transfer=object() if status == "transfer" else None,
                 function_ports={"pending": object()} if status == "port" else {},
                 enrolled={peer: object()} if status == "enrolled" else {},
                 live=NS(routes={peer: NS(targets=("number.native_target" if shared else "number.peer_target",))}
                                if peer else {}, adapters={peer: object()} if status == "adapter" else {}))
    message = dict(feature=feature, ticket="wrong" if status == "ticket" else "t", revision=1 if status == "revision" else 2)
    if reason:
        with pytest.raises(Blocked, match=reason):
            ne.grant(runtime, message, "admin")
    else:
        assert ne.grant(runtime, message, "admin") == dict(binding="qualified", user="admin", stopping=False, basis="dynamic")


@pytest.mark.parametrize("scenario,patch,blocked", [
    ("same-controller-different-pump", {"pump_id": "B"}, False),
    ("physical-alias-uppercase", {"pump_id": " a "}, True),
    ("missing-pump-in-multi-installation", {"pump_id": ""}, True),
    ("nonstring-physical-identity", {"pump_id": 42}, True),
    ("second-target-is-first-sensor", {"targets": ["sensor.a"]}, True),
    ("second-sensor-is-first-target", {"sensors": ["number.a"]}, True),
    ("second-target-mixed-shared-and-new", {"targets": ["number.b", "number.a"]}, True),
    ("second-sensor-mixed-shared-and-new", {"sensors": ["sensor.b", "sensor.a"]}, True),
    ("nonstring-target-reference", {"targets": [True]}, True),
    ("empty-sensor-reference", {"sensors": [""]}, True),
    ("owner-blank", {"entry": ""}, True),
    ("backend-whitespace", {"backend": "   "}, True),
    ("same-entry-other-backend", {"entry": "one", "backend": "p1p2"}, True),
    ("same-entry-different-pump", {"entry": "one", "backend": "onecta"}, True),
    ("same-entry-same-pump-same-backend", {"entry": "one", "pump_id": "A", "backend": "onecta"}, False),
])
def test_owner_policy_isolation_rejects_cross_installation_aliases(scenario, patch, blocked):
    from custom_components.daikin_cycle_ml.native_ownership import isolate

    def pin(owner, physical, adapter, key):
        return dict(pump_id=physical, scope=dict(entry=owner, backend=adapter, targets=[f"number.{key}"], sensors=[f"sensor.{key}"]))

    a, b = pin("one", "A", "onecta", "a"), pin("two", "B", "mqtt", "b")
    for field, value in patch.items():
        (b if field == "pump_id" else b["scope"])[field] = value
    pins = {"a": a, "b": b}
    assert (isolate(pins, "one") == {"invalid": True}) is blocked


@pytest.mark.parametrize("raw,valid", [
    ('{"a":{"scope":{"entry":"one"}}}', True),
    ('{}', True),
    ('{"a":{},"a":{"scope":{}}}', False),
    ('{"a":{"scope":{"entry":"one","entry":"two"}}}', False),
    ('{"a":{"x":NaN}}', False),
    ('{"a":{"x":Infinity}}', False),
    ('{"a":{"x":-Infinity}}', False),
    ('["a"]', False),
    ('{"a":', False),
    pytest.param('{"a":"' + "x" * 65536 + '"}', False, id="oversized-policy-document"),
])
def test_gateway_policy_cannot_be_ambiguous_or_unbounded(tmp_path, raw, valid):
    import json

    from custom_components.daikin_cycle_ml.native_device import policy

    path = tmp_path / "policy.json"
    path.write_text(raw)
    result = policy(str(path))
    assert result == (json.loads(raw) if valid else {"invalid": True})


@pytest.mark.parametrize("scenario,transition,expected", [
    ("loaded-owned-running", {}, True),
    ("loading", {"state": "SETUP_IN_PROGRESS"}, False),
    ("unloading", {"state": "UNLOAD_IN_PROGRESS"}, False),
    ("failed-load", {"state": "SETUP_ERROR"}, False),
    ("not-loaded", {"state": "NOT_LOADED"}, False),
    ("stale-tracker-after-reload", {"tracker": "other"}, False),
    ("stopped-generation", {"stopped": True}, False),
    ("core-not-running", {"running": False}, False),
])
def test_generation_gate_fences_retired_callbacks(scenario, transition, expected):
    from types import SimpleNamespace as NS

    from custom_components.daikin_cycle_ml.native_runtime import NativeRuntime
    from homeassistant.config_entries import ConfigEntryState

    tracker = object()
    runtime = NS(stopped=transition.get("stopped", False), tracker=tracker,
                 hass=NS(is_running=transition.get("running", True)),
                 entry=NS(state=getattr(ConfigEntryState, transition.get("state", "LOADED")),
                          runtime_data=NS(control=object() if "tracker" in transition else tracker)))
    assert NativeRuntime.current(runtime) is expected


@pytest.mark.parametrize("scenario,status,mode,action,prior,now,answer", [
    ("undo-before-expiry", "confirmed", "act", "heating_off", False, 100, True),
    ("undo-at-expiry", "confirmed", "act", "heating_off", False, 86400, None),
    ("undo-after-expiry", "confirmed", "act", "heating_off", False, 86401, None),
    ("ask-command-can-be-undone", "confirmed", "ask", "heating_off", False, 100, True),
    ("advice-never-makes-undo", "confirmed", "advise", "heating_off", False, 100, None),
    ("pending-command-not-confirmed", "sending", "act", "heating_off", False, 100, None),
    ("unconfirmed-command-not-undone", "uncertain", "act", "heating_off", False, 100, None),
    ("failed-return-not-resumed", "return_failed", "act", "heating_off", True, 100, None),
    ("successful-return-resume", "return_confirmed", "act", "heating_off", True, 100, False),
    ("successful-return-after-4h", "return_confirmed", "act", "heating_off", True, 14400, None),
    ("active-pause-cannot-offer-second-undo", "confirmed", "act", "heating_off", True, 100, None),
    ("return-with-no-pause", "return_confirmed", "act", "heating_off", False, 100, None),
    ("no-action-no-button", "confirmed", "act", None, False, 100, None),
])
def test_pause_notification_never_grants_new_equipment_authority(scenario, status, mode, action, prior, now, answer):
    from types import SimpleNamespace as NS

    from custom_components.daikin_cycle_ml.native_pause import HOURS, Pauses
    from custom_components.daikin_cycle_ml.native_profiles import ROOM

    pause = Pauses()
    if prior:
        assert pause.start(ROOM, 0)
    pause.offer(NS(feature=ROOM, mode=mode, action=action, status=status, audit="this-change"), 0)
    actual = pause.press(ROOM, now)
    assert actual is answer
    assert pause.press(ROOM, now) is None
    if answer is True:
        assert pause.active(now) == {ROOM: now + HOURS[ROOM] * 3600}
    elif answer is False:
        assert pause.active(now) == {}





@pytest.mark.usefixtures("brussels")
@pytest.mark.parametrize("scenario,first,second,outdoor,settings,action,expected", [
    ("reload-at-exact-release-limit", "2026-12-25T02:00:00", "2026-12-25T02:10:00", 6.0, {}, "reload", "cold"),
    ("sensor-gap-while-heat-is-off", "2026-12-25T02:00:00", "2026-12-25T02:10:00", None, {}, "", "cold"),
    ("sensor-nan-after-known-cold", "2026-12-25T02:00:00", "2026-12-25T02:10:00", float("nan"), {}, "", "cold"),
    ("sensor-infinity-after-known-cold", "2026-12-25T02:00:00", "2026-12-25T02:10:00", float("inf"), {}, "", "cold"),
    ("fall-back-night-reload", "2026-10-25T01:45:00", "2026-10-25T03:30:00", 5.9, {}, "reload", "cold"),
    ("spring-forward-night-reload", "2027-03-28T01:45:00", "2027-03-28T03:30:00", 5.9, {}, "reload", "cold"),
    ("no-cold-latch-from-first-band-reading", "2026-12-25T02:00:00", "2026-12-25T02:10:00", 5.9, {}, "mild-first", "night"),
    ("new-night-without-intermediate-scan", "2026-12-25T02:00:00", "2026-12-26T02:10:00", 5.9, {}, "", "night"),
    ("turnover-gate-disabled-mid-night", "2026-12-25T02:00:00", "2026-12-25T02:10:00", 5.3, {}, "disable-gate", "night"),
    ("strictly-above-threshold-may-resume", "2026-12-25T02:00:00", "2026-12-25T02:10:00", 6.01, {}, "heat", "waiting"),
    ("fixed-room-target-restart", "2026-12-25T02:00:00", "2026-12-25T02:10:00", 5.9, {"follow_room_setpoint": False}, "reload", "cold"),
    ("feature-disabled-erases-cold-latch", "2026-12-25T02:00:00", "2026-12-25T02:10:00", 5.9, {}, "disable-feature", "night"),
    ("short-night-crosses-midnight-reload", "2026-12-24T23:00:00", "2026-12-25T00:10:00", 5.9, {"night_hours": "20:00-02:00"}, "reload", "cold"),
    ("same-day-night-window-reload", "2026-12-25T02:30:00", "2026-12-25T03:10:00", 5.9, {"night_hours": "02:00-06:00"}, "reload", "cold"),
])
def test_cold_night_signal_survives_only_its_current_scope(monkeypatch, scenario, first, second, outdoor, settings, action, expected):
    from types import SimpleNamespace as NS

    from custom_components.daikin_cycle_ml.native_profiles import ROOM

    gate = {**ROOM_VALUES, "only_above_turnover": True, "turnover_fallback": 6, **settings}
    h = NightHome(monkeypatch, gate)
    h.outdoor = 8.0 if action == "mild-first" else 5.5
    assert h.at(first, monkeypatch) == ("waiting" if action == "mild-first" else "cold")
    if action == "reload":
        h.restart()
        h.coordinator = NS(data=None, room_night=None)
    elif action == "disable-gate":
        h.rows[ROOM]["values"]["only_above_turnover"] = False
    elif action == "disable-feature":
        h.rows[ROOM]["effective"] = "off"
        assert h.at(first, monkeypatch) is None
        h.rows[ROOM]["effective"] = "act"
    h.outdoor = outdoor
    h.reading = ("heat",) if action == "heat" else ("off",)
    assert h.at(second, monkeypatch) == expected


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("legacy_state", ["same", "target-rebound", "source-gone", "corrupt-binding"])
async def test_existing_recovery_without_new_binding_proves_its_prior_scope(hass, home, monkeypatch, legacy_state):  # noqa: F811
    """Coverage and migration qualification: older journal rows remain safe."""
    import json

    from custom_components.daikin_cycle_ml.native_journal import encode

    h = await home()
    before = h.offset
    await h.allow()
    await h.later(30, h.sent()[0])
    row = await h.row()
    command = json.loads(row.command)
    assert "recovery_binding" in command
    if legacy_state == "corrupt-binding":
        command["recovery_binding"] = "invalid"
    else:
        command.pop("recovery_binding")
    await h.runtime.journal.advance(row, row.phase, command=encode(command))
    if legacy_state == "target-rebound":
        registry = er.async_get(hass)
        old = registry.async_get(h.target)
        other = dr.async_get(hass).async_get_or_create(
            config_entry_id=old.config_entry_id, identifiers={("daikin_onecta", "foreign-legacy")})
        registry.async_update_entity(h.target, device_id=other.id)
    elif legacy_state == "source-gone":
        from custom_components.daikin_cycle_ml import planner_automation

        monkeypatch.setattr(planner_automation, "_cycle_states", lambda hass: {})
        h.freezer.tick(1900)
        await h.scan()
    if legacy_state != "source-gone":
        await h.do("stop_unattended")
        await h.later(30)
    assert bool((await h.row()).command)
    assert h.sent()[1:] == ([before] if legacy_state == "same" else [])


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("flag", ["retained", "restored", "assumed_state", "future"])
async def test_trim_return_waits_for_a_trustworthy_control_value(hass, home, flag):  # noqa: F811
    h = await home()
    await h.allow()
    await h.later(30, h.sent()[0])
    state = hass.states.get(h.target)
    if flag == "future":
        h.freezer.tick(60)
        hass.states.async_set(h.target, state.state, state.attributes, force_update=True)
        h.freezer.tick(-60)
    else:
        hass.states.async_set(h.target, state.state, {**state.attributes, flag: True}, force_update=True)
    await h.do("stop_unattended")
    await h.scan()
    assert len(h.writes) == 1
    assert (await h.row()).command
    # Fresh actual control state restores the ability to return.
    await h.later(30)
    assert h.sent()[1:] == [json.loads((await h.row()).command)["before"]]


def test_joint_review_uses_same_cold_latch_as_room_target():
    from dataclasses import replace

    from custom_components.daikin_cycle_ml import native_decisions, native_profiles as p
    from tests.test_1535_room_stop import FRAME

    source = p.Source("one", "sensor.cycle", "scope", None)

    def feature(name, settings):
        defaults = p.defaults(name, source)
        return p.materialize(name, source, {"mode": "advise", "values": {**defaults["values"], **settings}})

    room = feature(p.ROOM, dict(night_hours="22:00-06:00", night_setpoint=20.5,
                                only_above_turnover=True, turnover_fallback=6, follow_room_setpoint=False))
    trim = feature(p.TRIM, dict(target_temp=21.5, follow_room_setpoint=False))
    frame = replace(FRAME, minute=150, outdoor_c=5.9, room_c=20.8, night_cold=True)

    def review(value):
        return native_decisions.review(value, 100, (room, trim), frozenset(), {"room": "keep_native"},
                                       {}, {}, {}, {}, (), "joint_model_unverified")

    assert review(frame)["trim"]["target_c"] == 21.5
    assert review(replace(frame, night_cold=False))["trim"]["target_c"] == 20.5
