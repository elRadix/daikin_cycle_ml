"""Recorded inputs, simulated devices. No service adapter or field authorization."""

import json
import math
from collections import Counter
from contextlib import closing
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from statistics import mean

import pytest

from custom_components.daikin_cycle_ml import blueprint_support as bs
from custom_components.daikin_cycle_ml.engine import dhw_schedule, heat_model, p1p2
from custom_components.daikin_cycle_ml.engine.attribute_compat import build_compat_view
from custom_components.daikin_cycle_ml.engine.native_backend_contract import (
    BackendEvidence, Pairing, Readback, ReadbackOrigin, ReadbackVerdict, RestoreVerdict,
    ScalarRestoreEvidence, Writers, assess_mock_readback, assess_mock_restore, matches_mock_backend,
)
from custom_components.daikin_cycle_ml.engine.native_control_observation import BindingSnapshot
from custom_components.daikin_cycle_ml.engine.native_control_shapes import (
    EndpointRef, Fence, MonotonicStamp, Quantity, QuantityLimits, ResourceKey, Role, Unit,
)
from custom_components.daikin_cycle_ml.native_trim_settings import async_settings
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import callback
from pytest_homeassistant_custom_component.common import MockConfigEntry
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_gateway import FakeReceipt, MockEnvelope
from tests.native_mock_journal import Action, Owner
from tests.test_512_p1p2_e2e import _load as load_bridge
from tests.test_629_unit_control import _load as load_onecta
from tests.test_661_onecta_detection import _load as load_with_ac
from tools.ingest_db import load

FIX = Path(__file__).parent / "fixtures"
DIAGNOSTICS = json.loads((FIX / "diagnostics/INDEX.json").read_text())


@pytest.fixture
async def silent_bus(hass):
    events = []

    @callback
    def track(event):
        events.append(event.data.get("service"))

    unsubscribe = hass.bus.async_listen(EVENT_CALL_SERVICE, track)
    bs._cache.clear()
    try:
        yield
        await hass.async_block_till_done()
        assert not events
    finally:
        unsubscribe()
        bs._cache.clear()


@pytest.mark.parametrize("record", DIAGNOSTICS, ids=lambda item: item["file"])
async def test_archive_cannot_create_a_live_route(hass, silent_bus, record):
    """Include reduced/synthetic schemas. Do not invent a registry from an export."""
    doc = json.loads((FIX / "diagnostics" / record["file"]).read_text())
    source = doc["source"]
    attrs = build_compat_view(source["attributes"])
    entry = MockConfigEntry(domain="daikin_cycle_ml", data=doc["entry"]["data"])
    entry.add_to_hass(hass)
    hass.states.async_set("sensor.fixture", str(source["state"]), attrs)
    assert bs.detect_controls(hass)["backends"] == []
    assert not await async_settings(hass, entry)
    for state in ("unknown", "unavailable"):
        hass.states.async_set("sensor.fixture", state, attrs)
        assert not await async_settings(hass, entry)


@pytest.mark.parametrize("name,prefix", [("epra12eav3_bridge0", "bridge0_"), ("evlq08cv3_hybrid_hc", "hc_")])
async def test_bridge_disconnect_does_not_borrow_other_pump(hass, silent_bus, name, prefix):
    states = load_bridge(hass, name)
    other = "hc_" if prefix == "bridge0_" else "bridge0_"
    second = load_bridge(hass, "epra12eav3_bridge0" if other == "bridge0_" else "evlq08cv3_hybrid_hc")
    first = p1p2.detect({**states, **second}, prefix).mapping
    sibling = p1p2.detect({**states, **second}, other).mapping
    assert first["lw_setpoint"] == f"sensor.{prefix}lwt_lwt_setpoint"
    assert first["lw_setpoint"] != sibling["lw_setpoint"]
    assert not set(first.values()).intersection(sibling.values())
    def telemetry(mapping):
        return p1p2.resolve(mapping, lambda entity: hass.states.get(entity).state)

    original, neighbour = telemetry(first), telemetry(sibling)
    assert "lw_setpoint" in original.values and "lw_setpoint" in neighbour.values
    for entity in states:
        hass.states.async_set(entity, "unavailable")
    assert hass.states.get(sibling["lw_setpoint"]).state != "unavailable"
    unavailable = telemetry(first)
    assert not unavailable.attrs and not unavailable.values
    assert unavailable.role_status == dict.fromkeys(first, "unavailable")
    assert telemetry(sibling) == neighbour
    assert not p1p2.detect(second, prefix).mapping
    for entity, state in states.items():
        hass.states.async_set(entity, state["state"])
    assert p1p2.detect({**second, **states}, prefix).mapping == first
    assert telemetry(first) == original and telemetry(sibling) == neighbour


def simulate_channel(name, entity, role, value, attrs, fault):
    """Drive the NC0 test endpoint, including lost receipts and foreign readback."""
    unit = Unit.KELVIN_DELTA if role is Role.LWT_OFFSET else Unit.CELSIUS
    limits = QuantityLimits(unit, attrs["min"], attrs["max"], attrs["step"])
    original = Quantity(float(value), unit)
    held = Quantity(float(value) + attrs["step"], unit)
    binding = BindingSnapshot(
        ResourceKey(name, "simulated-unit", "tank" if role is Role.DHW_TARGET else "lwt"),
        EndpointRef("fake", "fixture", "entry", "device", entity, role),
        Fence("sim", 1, 1), sha256(name.encode()).hexdigest(), 1,
    )
    at = MonotonicStamp("sim", 30)
    clock = {"now": at, "max_age_s": 5}
    unknown = BackendEvidence(binding, limits, at, Pairing.UNKNOWN, Writers.UNKNOWN)
    assert not matches_mock_backend(binding, unknown, held, **clock)
    # From here identity, time, command and feedback are synthetic.
    backend = replace(unknown, pairing=Pairing.MOCK_CORROBORATED, writers=Writers.MOCK_EXCLUSIVE)
    assert matches_mock_backend(binding, backend, held, **clock)
    tick = iter(MonotonicStamp("sim", t) for t in (28, 29, 30, 31))
    device = IndependentMockEndpoint(binding, "replay", lambda: next(tick), lose_transport_ack=fault == "lost")
    owner = Owner(binding.resource, "simulator", binding.fence)
    action = Action("step", "nonce", binding.capability_fingerprint, owner, original, held)
    envelope = MockEnvelope(action, binding, 1)
    receipt = device.invoke(envelope)
    assert receipt is (FakeReceipt.UNKNOWN if fault == "lost" else FakeReceipt.ACK)
    admission = device.select_admission(envelope)
    assert admission and device.invoke(envelope) is FakeReceipt.UNKNOWN and device.invocations == 1
    hold = ScalarRestoreEvidence(original, held, action.action_id, admission.observed, admission.sequence, binding)
    observation = device.observe(admission, original if fault == "manual" else held)
    assert observation
    reading = Readback(binding, action.action_id, observation.observed, observation.value,
                       observation.origin, observation.sequence)
    if fault == "optimistic":
        reading = replace(reading, origin=ReadbackOrigin.OPTIMISTIC)
    if fault == "alias":
        reading = replace(reading, binding=replace(binding, source_revision=2))
    if fault == "stale":
        clock["now"] = MonotonicStamp("sim", 60)
    if fault == "manual":
        backend = replace(backend, writers=Writers.EXTERNAL_OWNER)
    result = assess_mock_readback(binding, backend, held, action.action_id, admission.observed,
                                  admission.sequence, reading, **clock)
    restore = assess_mock_restore(binding, backend, hold, reading, **clock)
    if fault in ("normal", "lost"):
        assert result is ReadbackVerdict.MOCK_CORROBORATED
        assert restore is RestoreVerdict.MOCK_RESTORE_CANDIDATE
        undo = MockEnvelope(replace(action, action_id="undo", nonce="undo", original=held, wanted=original), binding, 2)
        device.invoke(undo)
        restored = device.observe(device.select_admission(undo), original)
        assert restored.value == original and device.invocations == 2
    else:
        assert result is ReadbackVerdict.UNKNOWN and device.invocations == 1
        assert restore is (RestoreVerdict.PRESERVE_EXTERNAL if fault == "manual" else RestoreVerdict.UNRESOLVED)


@pytest.mark.parametrize("name", ["lwt_weather_dependent", "room_thermostat_fixed",
                                  "room_thermostat_offset_with_ac", "espaltherma_v2_hot_water_target"])
@pytest.mark.parametrize("fault", ["normal", "lost", "alias", "stale", "optimistic", "manual"])
async def test_recorded_selectors_on_fake_device(hass, silent_bus, name, fault):
    if name.startswith("espaltherma"):
        data = json.loads((FIX / "states" / f"{name}.json").read_text())
        entity, role = data["entity_id"], Role.DHW_TARGET
        hass.states.async_set(entity, data["state"], data["attributes"])
        assert float(data["state"]) == data["attributes"]["saved"] != data["attributes"]["effective"]
    else:
        if name.endswith("_with_ac"):
            load_with_ac(hass, True)
        else:
            load_onecta(hass, name)
        role = Role.LWT_ABSOLUTE if name == "room_thermostat_fixed" else Role.LWT_OFFSET
        entity = bs.detect_controls(hass)["onecta"][role.value]
    state = hass.states.get(entity)
    assert entity.startswith("number.")
    simulate_channel(name, entity, role, state.state, state.attributes, fault)
    assert hass.states.get(entity) is state


def test_recorded_history_on_roadmap_models():
    """Chronological holdout for DHW COP only. No room, draw or savings inference."""
    with closing(load(FIX / "db/epra12eav3_20261206.sql.gz")) as db:
        samples = db.execute("SELECT mode,is_reconstructed,is_transition_artifact,lwt,outdoor,thermal_kw "
                             "FROM cop_samples ORDER BY ts,id").fetchall()
        cycles = db.execute("SELECT mode,is_reconstructed,outdoor_temp,cop_avg,dhw_tank_temp "
                            "FROM cycles ORDER BY start_ts,id").fetchall()
    assert len(samples) == 13237 and len(cycles) == 350
    counts = Counter()
    for mode, rebuilt, transition, water, outdoor, heat in samples:
        if rebuilt or transition or mode == "unknown":
            counts["excluded"] += 1
            continue
        counts[mode] += 1
        assert 1 <= heat_model.carnot_cop(water, outdoor) <= 8
        if mode == "heating" and heat is not None and heat > 0:
            # One independent hypothetical minute per point. No interpolation
            # over gaps, inferred room history or claim about the actual house.
            params = dict(outdoor_c=outdoor, ua_w_k=150, capacity_kwh_k=10, dt_h=1 / 60)
            off = heat_model.house_next(20, heat_kwh=0, **params)
            on = heat_model.house_next(20, heat_kwh=heat / 60, **params)
            assert on - off == pytest.approx(heat / 600)
            counts["steps"] += 1
    assert counts.pop("steps") == 3377
    assert counts == {"heating": 6555, "dhw": 623, "excluded": 6059}
    runs = [{"outdoor": outdoor, "cop": cop} for mode, rebuilt, outdoor, cop, _ in cycles
            if mode == "dhw" and not rebuilt and outdoor is not None and cop and 0.8 < cop < 8]
    training, holdout = runs[:len(runs) * 2 // 3], runs[len(runs) * 2 // 3:]
    model = dhw_schedule.cop_model(training)
    assert model["runs"] == len(training) and holdout
    reference = mean(r["cop"] for r in training)
    errors = [abs(dhw_schedule.cop_at(model, r["outdoor"]) - r["cop"]) for r in holdout]
    baseline = [abs(reference - r["cop"]) for r in holdout]
    assert all(math.isfinite(x) for x in errors + baseline)
    # Freeze this comparison on this archive, including the negative result.
    assert (len(training), len(holdout)) == (38, 20)
    assert mean(errors) == pytest.approx(0.7969, abs=0.00005)
    assert mean(baseline) == pytest.approx(0.6142, abs=0.00005)
    print(f"DHW COP | train {len(training)} | holdout {len(holdout)} | MAE {mean(errors):.4f} | mean baseline {mean(baseline):.4f}")
    # Deliberately hypothetical 200 litre store, no claims about recorded draws.
    readings = [temp for mode, rebuilt, _, _, temp in cycles if mode == "dhw" and not rebuilt and temp is not None]
    assert len(readings) == 32
    for temp in readings:
        stepped = heat_model.tank_next(temp, litres=200, draw_kwh=0.5)
        assert stepped < temp
        assert heat_model.tank_next(stepped, litres=200, heat_kwh=0.5) == pytest.approx(temp)


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("original_field", ["_blueprint_inputs", "raw_blueprint_inputs"])
async def test_expanded_room_blueprints_keep_two_bridges_separate(hass, silent_bus, reverse, original_field):
    """HA substitutes the YAML in raw_config. Only the original carries the chosen sensor."""
    from custom_components.daikin_cycle_ml.control import discover_instances
    from custom_components.daikin_cycle_ml.engine.control_tracker import arbitrate, to_turn_off
    from tests.test_574_blueprint_support import _reg
    from tests.test_574_control import _fake_component

    bridges = [("epra12eav3_bridge0", "bridge0_"), ("evlq08cv3_hybrid_hc", "hc_")]
    if reverse:
        bridges.reverse()
    path = "daikin_cycle_ml/room_temp_climate_start_stop.yaml"
    automations = {}
    for name, prefix in bridges:
        states = json.loads((FIX / "p1p2" / f"{name}.json").read_text())["states"]
        for entity in states:
            if entity.startswith("climate."):
                assert _reg(hass, "climate", "mqtt", entity.split(".")[1]) == entity
        load_bridge(hass, name)
        sensor = f"sensor.{prefix}cycles"
        controls = bs.detect_controls(hass, prefix)
        assert controls["p1p2"]["room_climate"] == f"climate.{prefix}room_room_heating"
        hass.states.async_set(sensor, "running", {"configured_entry_id": name, "entity_map": {},
                                                 "automation": {}, "controls": controls})
        automations[f"automation.{prefix}room"] = {"dcm_sensor": sensor, "house_settings": False}

    _fake_component(hass, "automation", dict.fromkeys(automations, path))
    for entity in hass.data["automation"].entities:
        entity.raw_config = {"actions": []}
        setattr(entity, original_field, {"use_blueprint": {"path": path, "input": automations[entity.entity_id]}})
        hass.states.async_set(entity.entity_id, "on")
    instances = discover_instances(hass)
    for name, prefix in bridges:
        auto = f"automation.{prefix}room"
        row = instances[auto]
        assert row["inputs"] == automations[auto]
        assert row["source_entry_id"] == row["target_unique_entry"] == name
        assert row["target"] == f"climate.{prefix}room_room_heating"
        assert not to_turn_off(instances, auto)
        assert arbitrate(instances, {})[auto]["allowed"]

    # Explicitly sharing a thermostat must still surface a conflict across entries.
    first, second = automations
    automations[second]["climate_entity"] = instances[first]["target"]
    assert to_turn_off(discover_instances(hass), second) == [first]
    del automations[second]["climate_entity"]
    hass.states.async_remove(automations[second]["dcm_sensor"])
    missing = discover_instances(hass)[second]
    assert missing["target"] is None and missing["source_entry_id"] is None


@pytest.mark.parametrize("original", [
    None, {"use_blueprint": {}}, {"use_blueprint": {"path": "unrelated.yaml"}},
    {"use_blueprint": {"path": "room_temp_climate_start_stop.yaml", "input": 1}},
    {"use_blueprint": {"path": "room_temp_climate_start_stop.yaml", "input": {"dcm_sensor": ["bad"]}}},
])
async def test_expanded_unverified_inputs_cannot_borrow_first_pump(hass, silent_bus, original):
    from custom_components.daikin_cycle_ml.control import discover_instances
    from tests.test_574_control import _fake_component

    hass.states.async_set("sensor.first", "running", {"configured_entry_id": "first", "entity_map": {},
                          "automation": {}, "controls": {"p1p2": {"room_climate": "climate.first"}}})
    auto = "automation.room"
    _fake_component(hass, "automation", {auto: "room_temp_climate_start_stop.yaml"})
    entity = hass.data["automation"].entities[0]
    entity.raw_config = {}
    entity._blueprint_inputs = original
    row = discover_instances(hass)[auto]
    assert row["source_entry_id"] is None and row["target"] is None


async def test_script_source_and_verified_default_survive_expansion(hass, silent_bus):
    from custom_components.daikin_cycle_ml.control import discover_instances
    from tests.test_574_control import _fake_component

    for name in ("first", "second"):
        hass.states.async_set(f"sensor.{name}", "running", {
            "configured_entry_id": name, "entity_map": {}, "automation": {}, "controls": {}})
    auto = "script.sync"
    path = "daikin_cycle_ml/p1p2_curve_sync.yaml"
    _fake_component(hass, "script", {auto: path})
    script = hass.data["script"].entities[0]
    script.raw_config = {"sequence": []}
    script._blueprint_inputs = {"use_blueprint": {"path": path, "input": {"dcm_sensor": "sensor.second"}}}
    assert discover_instances(hass)[auto]["source_entry_id"] == "second"
    script._blueprint_inputs = {"use_blueprint": {"path": path}}
    assert discover_instances(hass)[auto]["source_entry_id"] == "first"
    script.raw_config = {"use_blueprint": {"path": "wrong.yaml"}}
    assert discover_instances(hass)[auto]["source_entry_id"] is None


def test_present_public_blueprint_inputs_cannot_fall_back_to_private_snapshot():
    """Conflicting or malformed newer inputs cannot revive an older selection."""
    from types import SimpleNamespace

    from custom_components.daikin_cycle_ml.loaded_blueprint import original_inputs

    path = "daikin_cycle_ml/room_temp_climate_start_stop.yaml"
    private = {"use_blueprint": {"path": path, "input": {"dcm_sensor": "sensor.first"}}}
    public = {"use_blueprint": {"path": path, "input": {"dcm_sensor": "sensor.second"}}}
    entity = SimpleNamespace(raw_config={}, raw_blueprint_inputs=public, _blueprint_inputs=private)
    assert original_inputs(entity, path) == {"dcm_sensor": "sensor.second"}
    entity.raw_blueprint_inputs = {"use_blueprint": {"path": "unrelated.yaml"}}
    assert original_inputs(entity, path) is None
