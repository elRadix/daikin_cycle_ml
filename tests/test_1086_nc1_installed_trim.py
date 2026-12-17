"""NC1 read-only Comfort Trim discovery against HA's actual automation integration."""


from types import SimpleNamespace

import pytest
import yaml
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import native_trim_discovery as discovery
from custom_components.daikin_cycle_ml import planner_automation as pa
from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.control import discover_instances
from custom_components.daikin_cycle_ml.engine.native_trim_preferences import TRIM_PATH, PreviewBlock
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from tests import test_574_blueprints as blueprint
from tests.test_1006_planner_automation import call
from tests.test_1087_nc0_legacy_trim_parity import _ARCHIVED_ROOT

AUTO = "automation.bp"
SENSOR = blueprint.DCM
INPUTS = {"dcm_sensor": SENSOR, "notify_steps": False, "min_offset": 0}
ROW = {"id": "bp", "alias": "bp", "use_blueprint": {"path": TRIM_PATH, "input": INPUTS}}


async def setup(hass, tmp_path, inputs=INPUTS):
    MockConfigEntry(domain=DOMAIN, entry_id="E1").add_to_hass(hass)
    er.async_get(hass).async_get_or_create("sensor", DOMAIN, f"{DOMAIN}_E1_cycle_state",
                                          suggested_object_id=SENSOR.split(".")[1])
    calls = await blueprint._setup(hass, tmp_path, blueprint.TRIM, dict(inputs), blueprint._automation_attrs())
    await hass.async_add_executor_job((tmp_path / "configuration.yaml").write_text,
                                      "automation: !include automations.yaml\n")
    await hass.async_add_executor_job((tmp_path / "automations.yaml").write_text,
                                      yaml.safe_dump([{**ROW, "use_blueprint": {"path": TRIM_PATH, "input": inputs}}]))
    return calls


async def discover(hass, inputs=INPUTS):
    return await discovery.async_discover_trim(hass, AUTO, SENSOR, frozenset(), inputs)


@blueprint.HASS
@pytest.mark.parametrize("archived", [True, False])
async def test_real_loaded_and_saved_inputs(hass, tmp_path, monkeypatch, archived):
    if archived:
        monkeypatch.setattr(blueprint, "BP_ROOT", _ARCHIVED_ROOT)
    hass.states.async_set("sensor.other_cycle", "running", blueprint._automation_attrs(
        configured_entry_id="E2", controls={"backends": ["onecta"], "onecta": {"lwt_offset": "number.other"}}))
    calls = await setup(hass, tmp_path)
    if archived:
        await blueprint._stop(hass)
    events = []

    @callback
    def track(event):
        events.append(event.data)

    unsubscribe = hass.bus.async_listen(EVENT_CALL_SERVICE, track)
    try:
        state = hass.states.get(AUTO)
        instance = discover_instances(hass)[AUTO]
        assert instance["inputs"] == INPUTS
        assert instance["source_entry_id"] == instance["target_unique_entry"] == "E1"
        assert instance["target"] == "number.hp_leaving_water_offset"
        result = await discover(hass)
        assert isinstance(result, discovery.InstalledTrim)
        assert result.source.inputs == INPUTS and result.source.enabled is not archived
        assert "notify_steps" not in repr(result)
        for _ in range(2):
            conn = await call(hass, "E1", SENSOR, automation=AUTO)
            assert not conn.send_error.called, conn.send_error.call_args
            status = conn.send_result.call_args.args[1]["trim_preview"]
            assert status == {"effective": "off", "reason": "binding_pending", "explicit": 3,
                              "total": 27 if archived else 28, "requested": None if archived else "act",
                              "version": "1.5.3" if archived else "1.9.3"}
        assert hass.states.get(AUTO) is state and not events and not any(calls.values())
    finally:
        unsubscribe()
        await blueprint._stop(hass)


def test_unrelated_rows_duplicate_ids_ambiguous_disabled_and_unloaded_instances():
    def select(*rows, others=()):
        return discovery._select({"automation kitchen": list(rows)}, "bp", SENSOR, frozenset(others))

    other = {"id": "other", "use_blueprint": {"path": TRIM_PATH, "input": {"dcm_sensor": "sensor.other"}}}
    unbound = {"id": "bp", "use_blueprint": {"path": TRIM_PATH}}
    assert select({"id": "other"}, unbound) == {}
    assert select(other, ROW, others=["sensor.other"]) == INPUTS
    assert select(ROW, other) is PreviewBlock.CONFLICT
    assert select(ROW, ROW) is PreviewBlock.CONFLICT
    assert select(ROW, {"id": "bp"}) is PreviewBlock.IDENTITY
    assert select(ROW, {"use_blueprint": {"path": "other/" + blueprint.TRIM}}) is PreviewBlock.CONFLICT
    assert select(ROW, {"use_blueprint": {"path": "other/light.yaml"}}) == INPUTS
    assert select(unbound, others=["sensor.other"]) is PreviewBlock.IDENTITY
    assert select({**other, "id": "bp"}) is PreviewBlock.IDENTITY
    assert select("malformed") is PreviewBlock.SOURCE
    assert select({**ROW, "actions": []}) is PreviewBlock.SOURCE
    assert select() is PreviewBlock.NO_MATCH
    for inputs in (False, None, [], {1: "int"}):
        assert select({"id": "bp", "use_blueprint": {"path": TRIM_PATH, "input": inputs}}) is PreviewBlock.INPUT
    assert select({"id": "bp", "use_blueprint": {"path": TRIM_PATH, "extra": True}}) is PreviewBlock.INPUT


def test_reject_missing_symlink_and_oversize(tmp_path):
    path = tmp_path / TRIM_PATH
    path.parent.mkdir()
    assert not discovery._read(tmp_path)
    other = tmp_path / "other"
    other.write_bytes(b"other")
    path.symlink_to(other)
    assert not discovery._read(tmp_path)
    path.unlink()
    path.write_bytes(b"x" * 300000)
    assert len(discovery._read(tmp_path)) == 262145


@blueprint.HASS
async def test_discovery_blocks_edits_and_inconsistent_cache(hass, tmp_path, monkeypatch):
    assert await discover(hass) is PreviewBlock.IDENTITY
    hass.states.async_set("automation.unknown", "on")
    assert await discovery.async_discover_trim(hass, "automation.unknown", SENSOR, frozenset(), {}) is PreviewBlock.IDENTITY
    await setup(hass, tmp_path)
    path = tmp_path / "blueprints" / "automation" / TRIM_PATH
    artifact = await hass.async_add_executor_job(path.read_bytes)
    try:
        # bool and int compare equal in Python. Never lose provenance.
        for inputs in ({**INPUTS, "notify_steps": 0}, {**INPUTS, "min_offset": -1}, {}, {"private": "secret"}):
            assert await discover(hass, inputs) is PreviewBlock.INPUT
        entity = hass.data[discovery.DATA_COMPONENT].get_entity(AUTO)
        for config in (None, {**entity.raw_config, "actions": []}):
            with monkeypatch.context() as temp:
                temp.setattr(entity, "raw_config", config)
                assert await discover(hass) is PreviewBlock.SOURCE
        manager = discovery.async_get_blueprints(hass)
        loaded = await manager.async_get_blueprint(TRIM_PATH)
        with monkeypatch.context() as temp:
            temp.setitem(loaded.data, "mode", "different")
            assert await discover(hass) is PreviewBlock.SOURCE
        with monkeypatch.context() as temp:
            reads = iter([artifact, artifact + b"\n"])
            temp.setattr(discovery, "_read", lambda _: next(reads))
            assert await discover(hass) is PreviewBlock.SOURCE
        await hass.async_add_executor_job(path.write_bytes, artifact + b"\n")
        conn = await call(hass, "E1", SENSOR, automation=AUTO)
        assert conn.send_result.call_args.args[1]["trim_preview"] == {"reason": "unrecognized_source", "effective": "off"}
        await hass.async_add_executor_job((tmp_path / "automations.yaml").write_text, "[]")
        assert await discover(hass) is PreviewBlock.NO_MATCH
        await hass.async_add_executor_job((tmp_path / "configuration.yaml").unlink)
        assert await discover(hass) is PreviewBlock.SOURCE
    finally:
        await blueprint._stop(hass)


@blueprint.HASS
async def test_recheck_live_identity_and_reject_duplicate_sources(hass, tmp_path, monkeypatch):
    await setup(hass, tmp_path)
    cycle = hass.states.get(SENSOR)
    cycles = {"E1": cycle}

    async def status():
        return (await pa._trim_status(hass, cycles, cycle, AUTO))["reason"]

    try:
        entity = hass.data[discovery.DATA_COMPONENT].get_entity(AUTO)
        with monkeypatch.context() as temp:
            temp.setattr(pa, "_entities", lambda _: [object(), entity, entity])
            assert await status() == "conflicting_instances"
        with monkeypatch.context() as temp:
            temp.setattr(pa, "_use", lambda _: None)
            assert await status() == "unrecognized_source"
        load = discovery.async_hass_config_yaml

        async def change_state(instance):
            saved = await load(instance)
            hass.states.async_set(AUTO, "off", {"id": "bp"})
            return saved

        monkeypatch.setattr(discovery, "async_hass_config_yaml", change_state)
        conn = await call(hass, "E1", SENSOR, automation=AUTO)
        assert conn.send_error.called and not conn.send_result.called
        MockConfigEntry(domain=DOMAIN, entry_id="E2").add_to_hass(hass)
        assert await status() == "unverified_identity"
    finally:
        await blueprint._stop(hass)


@blueprint.HASS
async def test_second_installation_requires_explicit_owner(hass, tmp_path, monkeypatch):
    from tests.test_1006_planner_automation import cycle

    await setup(hass, tmp_path)
    _, second = cycle(hass, "second")
    entity = hass.data[discovery.DATA_COMPONENT].get_entity(AUTO)
    other_inputs = {"dcm_sensor": second}
    other = SimpleNamespace(entity_id="automation.second", referenced_blueprint=TRIM_PATH,
                            raw_config={"use_blueprint": {"path": TRIM_PATH, "input": other_inputs}})
    monkeypatch.setattr(pa, "_entities", lambda _: [entity, other])
    try:
        conn = await call(hass, "E1", SENSOR, automation=AUTO)
        assert conn.send_result.call_args.args[1]["trim_preview"]["reason"] == "binding_pending"
        other_inputs.clear()
        conn = await call(hass, "E1", SENSOR, automation=AUTO)
        assert conn.send_result.call_args.args[1]["trim_preview"]["reason"] == "conflicting_instances"
    finally:
        await blueprint._stop(hass)


@blueprint.HASS
async def test_conflict_detected_during_configuration_read(hass, tmp_path, monkeypatch):
    await setup(hass, tmp_path)
    load = discovery.async_hass_config_yaml
    entity = hass.data[discovery.DATA_COMPONENT].get_entity(AUTO)

    async def add_other(instance):
        saved = await load(instance)
        second = SimpleNamespace(entity_id="automation.second", referenced_blueprint=TRIM_PATH, raw_config=ROW)
        monkeypatch.setattr(pa, "_entities", lambda _: [entity, second])
        return saved

    monkeypatch.setattr(discovery, "async_hass_config_yaml", add_other)
    try:
        conn = await call(hass, "E1", SENSOR, automation=AUTO)
        assert conn.send_result.call_args.args[1]["trim_preview"]["reason"] == "conflicting_instances"
    finally:
        await blueprint._stop(hass)


@blueprint.HASS
@pytest.mark.parametrize("archived", [True, False])
async def test_two_loaded_trim_automations_defer_shared_cooldown_helper(hass, tmp_path, monkeypatch, archived):
    """Two installations cannot independently use one writable cooldown helper."""
    if archived:
        monkeypatch.setattr(blueprint, "BP_ROOT", _ARCHIVED_ROOT)
    second = "sensor.second_cycle"
    helper = "input_datetime.shared_trim_step"
    inputs = {**INPUTS, "last_step_helper": helper, "room_sensor": "sensor.room"}
    calls = await setup(hass, tmp_path, inputs)
    original = {**ROW, "use_blueprint": {"path": TRIM_PATH, "input": inputs}}
    hass.states.async_set(second, "running", blueprint._automation_attrs(configured_entry_id="E2"))

    async def load(second_helper, *, reload=True):
        sibling = {"id": "second", "alias": "second", "use_blueprint": {"path": TRIM_PATH, "input": {
            "dcm_sensor": second, "last_step_helper": second_helper, "room_sensor": "sensor.room"}}}
        config = tmp_path / "automations.yaml"
        await hass.async_add_executor_job(config.write_text, yaml.safe_dump([original, sibling]))
        if reload:
            await hass.services.async_call("automation", "reload", blocking=True)
            await hass.async_block_till_done()
        assert discover_instances(hass)["automation.second"]["source_entry_id"] == "E2"

    try:
        await load(helper)
        result = await discovery.async_discover_trim(hass, AUTO, SENSOR, frozenset({second}), inputs)
        assert result is PreviewBlock.DEPENDENCIES
        separate = "input_datetime.separate_trim_step"
        await load(separate, reload=False)
        # Editing the sibling's YAML did not stop the running old writer.
        result = await discovery.async_discover_trim(hass, AUTO, SENSOR, frozenset({second}), inputs)
        assert result is PreviewBlock.DEPENDENCIES
        await load(separate)
        result = await discovery.async_discover_trim(hass, AUTO, SENSOR, frozenset({second}), inputs)
        assert isinstance(result, discovery.InstalledTrim)
        assert result.source.inputs == inputs
        assert not any(calls.values())
    finally:
        await hass.services.async_call("automation", "turn_off", {"entity_id": ["automation.second", AUTO]}, blocking=True)
        await hass.async_block_till_done()
