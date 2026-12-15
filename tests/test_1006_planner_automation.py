"""Planner per-automation details and no-write verified draft handoff."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import planner_automation as pa
from custom_components.daikin_cycle_ml.const import DOMAIN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import Unauthorized
from homeassistant.helpers import entity_registry as er

ROOT = Path(__file__).resolve().parents[1]
BP = "cheap_hours_preheat"
CONTROLS = {"p1p2": {"lwt_offset": "number.bound_offset"}}


def cycle(hass: HomeAssistant, name: str, controls=None) -> tuple[str, str]:
    entry = MockConfigEntry(domain=DOMAIN, entry_id=name)
    entry.add_to_hass(hass)
    entity = er.async_get(hass).async_get_or_create(
        "sensor", DOMAIN, f"{DOMAIN}_{name}_cycle_state", suggested_object_id=name,
    )
    hass.states.async_set(entity.entity_id, "idle", {
        "configured_entry_id": name, "entity_map": {}, "automation": {},
        "controls": controls or {},
    })
    return name, entity.entity_id


def target(hass: HomeAssistant, obj: str = "bound_offset", domain: str = "number",
           platform: str = "mqtt", *, state: str = "0") -> str:
    e = er.async_get(hass).async_get_or_create(domain, platform, obj, suggested_object_id=obj)
    hass.states.async_set(e.entity_id, state)
    return e.entity_id


def automation(hass: HomeAssistant, inputs: dict, *, source: str = BP,
               unique_id: str | None = "1006", expanded: bool = True) -> str:
    ent = er.async_get(hass).async_get_or_create(
        "automation", "automation", unique_id or "hidden", suggested_object_id="planner_config",
    )
    path = f"elRadix/{source}.yaml"
    use = {"use_blueprint": {"path": path, "input": inputs}}
    row = SimpleNamespace(entity_id=ent.entity_id, unique_id=unique_id, referenced_blueprint=path,
                          raw_config={"actions": []} if expanded else use,
                          _blueprint_inputs=use if expanded else None)
    hass.data["automation"] = SimpleNamespace(entities=[row])
    hass.states.async_set(ent.entity_id, "off", {"id": unique_id})
    return ent.entity_id


def install(hass: HomeAssistant, tmp_path: Path, bp: str = BP) -> Path:
    hass.config.config_dir = str(tmp_path)
    dest = tmp_path / "blueprints" / "automation" / "elRadix" / f"{bp}.yaml"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes((ROOT / "blueprints" / "automation" / "daikin_cycle_ml" / dest.name).read_bytes())
    return dest


async def call(hass: HomeAssistant, entry: str, sensor: str, **fields) -> Mock:
    conn = Mock(user=SimpleNamespace(is_admin=True))
    msg = {"id": 1, "type": pa.COMMAND, "entry_id": entry, "sensor": sensor, **fields}
    pa._command(hass, conn, msg)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not conn.async_handle_exception.called, conn.async_handle_exception.call_args
    return conn


async def test_register_and_non_admin(hass: HomeAssistant) -> None:
    pa.async_register_planner_automation(hass)
    pa.async_register_planner_automation(hass)
    handler, schema = hass.data["websocket_api"][pa.COMMAND]
    from voluptuous import Invalid
    with pytest.raises(Invalid):
        schema({"id": 1, "type": pa.COMMAND, "entry_id": "hp", "sensor": "sensor.hp",
                "automation": "automation.test", "blueprint": BP})
    msg = schema({"id": 1, "type": pa.COMMAND, "entry_id": "hp", "sensor": "sensor.hp", "blueprint": BP})
    conn = Mock(user=SimpleNamespace(is_admin=False))
    with pytest.raises(Unauthorized):
        handler(hass, conn, msg)
    conn.send_result.assert_not_called()


@pytest.mark.parametrize("expanded", [True, False])
async def test_existing_reads_ha_inputs_every_time(hass: HomeAssistant, expanded: bool) -> None:
    entry, sensor = cycle(hass, "hp")
    inputs = {"dcm_sensor": sensor, "run_mode": "ask", "room_up_k": 1.0, "private_input": "hidden"}
    auto = automation(hass, inputs, expanded=expanded)
    conn = await call(hass, entry, sensor, automation=auto)
    result = conn.send_result.call_args.args[1]
    assert result == {"kind": "existing", "automation": auto, "blueprint": BP, "enabled": False,
                      "mode": "ask", "provenance": "read_only",
                      "inputs": {"dcm_sensor": sensor, "run_mode": "ask", "room_up_k": 1.0},
                      "editor_url": "/config/automation/edit/1006"}
    inputs["run_mode"] = "advise"
    inputs["room_up_k"] = float("nan")
    conn = await call(hass, entry, sensor, automation=auto)
    result = conn.send_result.call_args.args[1]
    assert result["mode"] == "advise" and "room_up_k" not in result["inputs"]


async def test_existing_requires_bound_source_and_identity(hass: HomeAssistant) -> None:
    entry, sensor = cycle(hass, "hp")
    auto = automation(hass, {}, unique_id=None)
    conn = await call(hass, entry, sensor, automation=auto)
    assert conn.send_result.call_args.args[1]["editor_url"] is None
    other, other_sensor = cycle(hass, "hp_other")
    assert (await call(hass, entry, sensor, automation=auto)).send_error.called
    auto = automation(hass, {"dcm_sensor": other_sensor})
    assert (await call(hass, entry, sensor, automation=auto)).send_error.called
    assert (await call(hass, other, other_sensor, automation=auto)).send_result.called
    assert (await call(hass, entry, other_sensor, automation=auto)).send_error.called
    assert (await call(hass, entry, sensor, automation="script.not_automation")).send_error.called


@pytest.mark.parametrize(("bp", "ctrls", "role", "domain", "method"), [
    (BP, CONTROLS, "bound_offset", "number", "offset"),
    ("solar_boost", CONTROLS, "bound_offset", "number", "offset"),
    ("smart_hot_water", {"p1p2": {"dhw_boost": "switch.bound_boost"}}, "bound_boost", "switch", "switch"),
])
async def test_real_ha_validation_is_read_only(
    hass: HomeAssistant, tmp_path: Path, bp: str, ctrls: dict, role: str, domain: str, method: str,
) -> None:
    entry, sensor = cycle(hass, "hp", ctrls)
    target_entity = target(hass, role, domain)
    installed = install(hass, tmp_path, bp)
    before = installed.read_bytes()
    with patch.object(type(hass.services), "async_call", autospec=True) as calls:
        conn = await call(hass, entry, sensor, blueprint=bp)
        calls.assert_not_awaited()
    assert not conn.send_error.called, conn.send_error.call_args
    result = conn.send_result.call_args.args[1]
    assert result["target"] == target_entity
    assert result["editor_url"] == "/config/blueprint/dashboard"
    draft = result["draft"]
    assert draft["initial_state"] is False
    assert draft["use_blueprint"]["path"] == f"elRadix/{bp}.yaml"
    assert draft["use_blueprint"]["input"] == {
        "dcm_sensor": sensor, "run_mode": "advise", "method": method, "control_entity": target_entity,
        **({"strategy": "extra"} if bp == "smart_hot_water" else {}),
    }
    assert not (tmp_path / "automations.yaml").exists()
    assert installed.read_bytes() == before and not hass.states.async_all("automation")


@pytest.mark.parametrize("val", ["modified", "source", "duplicate-file", "duplicate-automation",
                                "other-entry", "unavailable", "ambiguous", "invalid-selection"])
async def test_draft_fails_closed(hass: HomeAssistant, tmp_path: Path, val: str) -> None:
    ctrls = {"p1p2": {"lwt_offset": "number.bound_offset"}}
    if val == "ambiguous":
        ctrls["onecta"] = {"room_climate": target(hass, "room", "climate", "daikin_onecta")}
    entry, sensor = cycle(hass, "hp", ctrls)
    target(hass, state="unavailable" if val == "unavailable" else "0")
    path = install(hass, tmp_path)
    if val == "modified":
        path.write_text(path.read_text().replace("mode: single", "mode: restart"))
    elif val == "source":
        path.write_text(path.read_text().replace("github.com/elRadix/", "github.com/SomeoneElse/"))
    elif val == "duplicate-file":
        dest = path.parent.parent / "other" / path.name
        dest.parent.mkdir()
        dest.write_bytes(path.read_bytes())
    elif val == "duplicate-automation":
        automation(hass, {"dcm_sensor": sensor})
    elif val == "other-entry":
        cycle(hass, "hp_other", ctrls)
    fields = {} if val == "invalid-selection" else {"blueprint": BP}
    conn = await call(hass, entry, sensor, **fields)
    assert conn.send_error.called and not conn.send_result.called


async def test_existing_rejects_mismatched_runtime_provenance(hass: HomeAssistant) -> None:
    entry, sensor = cycle(hass, "hp")
    auto = automation(hass, {"dcm_sensor": sensor}, source="p1p2_curve_sync")
    assert (await call(hass, entry, sensor, automation=auto)).send_error.called
    auto = automation(hass, {"dcm_sensor": sensor})
    row = hass.data["automation"].entities[0]
    row.raw_config, row._blueprint_inputs = {}, None
    assert (await call(hass, entry, sensor, automation=auto)).send_error.called
    row.referenced_blueprint = None
    assert (await call(hass, entry, sensor, automation=auto)).send_error.called

    auto = automation(hass, {"dcm_sensor": sensor})
    row = hass.data["automation"].entities[0]
    row.unique_id = "missing-registry-identity"
    hass.states.async_set(auto, "unknown", {"id": row.unique_id})
    result = (await call(hass, entry, sensor, automation=auto)).send_result.call_args.args[1]
    assert result["editor_url"] is None and result["enabled"] is None


async def test_draft_rejects_unlinked_or_unsupported_targets(hass: HomeAssistant, tmp_path: Path) -> None:
    entry, sensor = cycle(hass, "hp", CONTROLS)
    install(hass, tmp_path)
    assert (await call(hass, entry, sensor, blueprint="learning_phase_guard")).send_error.called
    assert (await call(hass, entry, sensor, blueprint=BP)).send_error.called  # no registry target
    target(hass, platform="template")
    assert (await call(hass, entry, sensor, blueprint=BP)).send_error.called  # wrong platform
    target(hass)
    _, second = cycle(hass, "offline")
    hass.states.async_remove(second)
    assert (await call(hass, entry, sensor, blueprint=BP)).send_error.called


async def test_draft_refuses_cached_blueprint_changed_on_disk(hass: HomeAssistant, tmp_path: Path) -> None:
    entry, sensor = cycle(hass, "hp", CONTROLS)
    target(hass)
    path = install(hass, tmp_path)
    before = path.read_bytes()
    path.write_text(path.read_text().replace("mode: single", "mode: restart"))
    await pa.async_get_blueprints(hass).async_get_blueprint(f"elRadix/{path.name}")
    path.write_bytes(before)
    assert "loaded a different copy" in (await call(
        hass, entry, sensor, blueprint=BP,
    )).send_error.call_args.args[2]


@pytest.mark.parametrize("changed", ["invalid", "file", "target", "duplicate"])
async def test_draft_rechecks_changes_during_preflight(
    hass: HomeAssistant, tmp_path: Path, changed: str,
) -> None:
    entry, sensor = cycle(hass, "hp", CONTROLS)
    control = target(hass)
    path = install(hass, tmp_path)
    other_entry, other_sensor = cycle(hass, "hp_other")
    automation(hass, {"dcm_sensor": other_sensor})  # independent binding is not a duplicate
    assert (await call(hass, entry, sensor, blueprint=BP)).send_result.called
    assert (await call(hass, other_entry, other_sensor, blueprint=BP)).send_error.called
    automation(hass, {"dcm_sensor": sensor}, source="solar_boost")  # not the selected blueprint

    async def concurrent(hass_: HomeAssistant, _key, _config):
        if changed == "invalid":
            raise ValueError("HA rejected validation")
        if changed == "file":
            path.rename(path.with_name("another-name.yaml"))
            dest = path.parent.parent / "new-location" / path.name
            dest.parent.mkdir()
            path.with_name("another-name.yaml").rename(dest)
        elif changed == "target":
            hass_.states.async_set(control, "unavailable")
        else:
            automation(hass_, {"dcm_sensor": sensor})

    with patch.object(pa, "async_validate_config_item", side_effect=concurrent):
        conn = await call(hass, entry, sensor, blueprint=BP)
    assert conn.send_error.called and not conn.send_result.called
    assert not (tmp_path / "automations.yaml").exists()


def test_refuse_non_regular_blueprint_copy(tmp_path: Path) -> None:
    directory = tmp_path / "blueprints"
    directory.mkdir()
    external_path = tmp_path / f"{BP}.yaml"
    external_path.touch()
    (directory / external_path.name).symlink_to(external_path)
    with pytest.raises(pa.PlannerAutomationError, match="could not be verified"):
        pa._installed_path(directory, BP)


def test_native_import_rewrite_and_unknown_metadata(tmp_path: Path) -> None:
    directory = tmp_path / "blueprints"
    directory.mkdir()
    path = directory / f"{BP}.yaml"
    data = pa.load_yaml_dict(ROOT / "blueprints" / "automation" / "daikin_cycle_ml" / path.name)
    data["blueprint"]["source_url"] = pa.bt.RAW_URL.format(ref="beta", domain="automation", bp=BP)
    path.write_text(pa.dump(data))
    assert pa._installed_path(directory, BP)[0] == path.name
    data["blueprint"]["source_url"] = ["unsupported"]
    path.write_text(pa.dump(data))
    with pytest.raises(pa.PlannerAutomationError, match="does not match"):
        pa._installed_path(directory, BP)
