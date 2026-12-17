"""Install every pinned source. Only temporary HA configurations are mutated."""
from hashlib import sha256
import json

import pytest
import yaml

from custom_components.daikin_cycle_ml.engine.native_feature_inventory import _ARTIFACTS, inventory
from custom_components.daikin_cycle_ml.loaded_blueprint import original_inputs
from homeassistant.setup import async_setup_component
from tests.native_backend_replay import P12, V2
from tests.native_mock_trim_migration import Interrupted, _json
from tests.test_574_blueprints import HASS
from tests.test_1086_nc3_inventory import ARTIFACTS
from tests.test_1086_nc5_upgrade import Upgrade

@pytest.fixture(autouse=True)
def between_triggers(freezer):
    """Keep live timer events out of configuration and restart observations."""
    freezer.move_to("2026-12-14T12:01:30+00:00")


INTERVALS = {
    "damped_lwt_comfort_trim": 10, "mild_weather_turnover_guard": 5, "room_temp_climate_start_stop": 5,
    "learning_phase_guard": 15, "solar_boost": 2, "cheap_hours_preheat": 2, "smart_hot_water": 2,
}


async def load_case(hass, folder, domain, name, artifact, config):
    hass.config.config_dir = str(folder)
    dest = folder / "blueprints" / domain / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    await hass.async_add_executor_job(dest.write_bytes, artifact)
    path = folder / "configuration.yaml"
    await hass.async_add_executor_job(path.write_text, yaml.safe_dump(config))
    assert await async_setup_component(hass, domain, config)
    await hass.async_block_till_done()
    return path


@HASS
@pytest.mark.parametrize("file", ARTIFACTS, ids=str)
async def test_live_inventory_and_unsupported_transfer(hass, tmp_path, file):
    raw = await hass.async_add_executor_job(file.read_bytes)
    domain, feature, version, specs = _ARTIFACTS[sha256(raw).hexdigest()]
    name = f"daikin_cycle_ml/{feature}.yaml"
    entity = f"{domain}.bp"
    inputs = {"dcm_sensor": "sensor.pump_two"}
    use = {"use_blueprint": {"path": name, "input": inputs}}
    is_auto = domain == "automation"
    config = {domain: [{"id": "bp", "alias": "bp", **use}] if is_auto else {"bp": use}}
    path = await load_case(hass, tmp_path, domain, name, raw, config)
    loaded = hass.data[domain].get_entity(entity)
    assert loaded is not None
    explicit = original_inputs(loaded, name)
    assert explicit == inputs
    current = hass.states.get(entity)
    record = inventory("two", entity, name, raw, current.state == "on", explicit)
    assert record.version == version and record.effective == "off"
    assert record.explicit == {"dcm_sensor"} and len(record.inputs) == len(specs)
    # A discovered sensor is insufficient to pair a target or move authority.
    assert record.associate("two", "main", frozenset()) is None
    assert inventory("two", entity, name, raw+b"\n", True, explicit) is None
    if is_auto:
        triggers = loaded.raw_config["triggers"]
        assert triggers[0]["minutes"] == f"/{INTERVALS[feature]}"
        assert [t.get("trigger", t.get("platform")) for t in triggers] == (
            ["time_pattern"] + (["homeassistant"] if INTERVALS[feature] in (2, 15) else [])
            + (["template"] if feature == "solar_boost" else []))
    saved = yaml.safe_load(await hass.async_add_executor_job(path.read_text))
    assert saved == config and hass.states.get(entity) == current


@HASS
@pytest.mark.parametrize("backend", ["onecta", P12, V2])
@pytest.mark.parametrize("mode", ["advise", "ask", "act"])
async def test_isolated_removal_then_restore(hass, tmp_path, backend, mode):
    """Emulate an external config editor via fixture files, never a production editor."""
    trial = Upgrade(tmp_path/"handoff.db", mode, backend=backend)
    configuration = {"automation": [trial.original]}
    path = await load_case(hass, tmp_path, "automation", trial.installed.path,
                           trial.installed.blueprint, configuration)
    owner = trial.world
    component = hass.data["automation"]
    entity = "automation.example"
    assert hass.states.is_state(entity, "on")
    assert original_inputs(component.get_entity(entity), trial.installed.path) == trial.installed.inputs
    trial.restart().prepare()

    async def reload_file(rows):
        await hass.async_add_executor_job(path.write_text, yaml.safe_dump({"automation": rows}))
        await hass.services.async_call("automation", "reload", blocking=True)
        await hass.async_block_till_done()
        return yaml.safe_load(await hass.async_add_executor_job(path.read_text))["automation"]

    with pytest.raises(Interrupted):
        trial.restart().advance(cut="before_disable")
    await hass.services.async_call("automation", "turn_off", {"entity_id": entity}, blocking=True)
    assert hass.states.is_state(entity, "off")
    owner.enabled = False
    assert trial.restart().advance() == "disabled"
    assert trial.restart().advance() == "pending_activate"
    assert trial.restart().advance() == "active" and owner.native == mode
    with pytest.raises(Interrupted):
        trial.restart().advance(cut="before_delete")
    assert not await reload_file([])
    assert component.get_entity(entity) is None
    owner.original = None
    assert trial.restart().advance() == "verify_removed"
    owner.persisted_absent = not yaml.safe_load(await hass.async_add_executor_job(path.read_text))["automation"]
    assert trial.restart().advance() == "removed"
    assert trial.restart().advance(rollback=True) == "pending_fence"
    assert trial.restart().advance() == "fenced" and owner.native == "off"
    with pytest.raises(Interrupted):
        trial.restart().advance(cut="before_recreate")
    original = json.loads(trial.backup.body)["original"]
    # A recreated entity may default to enabled. Stage it explicitly off.
    staged = dict(original, initial_state=False)
    assert await reload_file([staged]) == [staged]
    assert hass.states.is_state(entity, "off")
    assert original_inputs(component.get_entity(entity), trial.installed.path) == trial.installed.inputs
    assert await reload_file([original]) == [trial.original]
    owner.original = _json(original)
    if hass.states.is_state(entity, "on"):
        await hass.services.async_call("automation", "turn_off", {"entity_id": entity}, blocking=True)
    assert hass.states.is_state(entity, "off")
    assert trial.restart().advance() == "original_present"
    with pytest.raises(Interrupted):
        trial.restart().advance(cut="before_enable")
    await hass.services.async_call("automation", "turn_on", {"entity_id": entity}, blocking=True)
    owner.enabled = hass.states.is_state(entity, "on")
    assert trial.restart().advance() == "restored" and owner.enabled
    assert owner.native == "off" and owner.fenced
