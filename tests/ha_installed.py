"""Boot the HA CLI with the same on-disk integration and registry twice."""
from contextlib import closing
import asyncio
import json
import sqlite3
import os
from pathlib import Path
import shutil
import subprocess
import sys

DOMAIN = "daikin_cycle_ml"
ENTRY = "01JHG6KB9JAAJTB9ZZQZGSDC01"


def boot(root: Path, phase: int, release: str = ""):
    current = Path("/work/custom_components") / DOMAIN
    file = Path("blueprints/automation/daikin_cycle_ml/room_temp_climate_start_stop.yaml")
    original = Path("/work/releases") / release / file
    if phase == 1:
        root.mkdir()
        (root / "configuration.yaml").write_text(
            "homeassistant:\n  name: Replay\n  time_zone: Europe/Brussels\n"
            "  latitude: 51\n  longitude: 4\n  elevation: 10\n  unit_system: metric\n"
            "http:\n  server_host: 127.0.0.1\nboot_observer:\n"
        )
        if release:
            (root / file).parent.mkdir(parents=True)
            shutil.copyfile(original, root / file)
            settings = {"setpoint": 20.5, "min_on_minutes": 75, "house_settings": False}
            if release == "v2.0.0-beta.8":
                settings["run_mode"] = "advise"
            installed = dict(id="installed_room", alias="Installed room", use_blueprint={
                "path": "daikin_cycle_ml/" + file.name, "input": settings})
            (root / "automations.yaml").write_text(json.dumps([installed]))
            with (root / "configuration.yaml").open("a") as stream:
                print("automation: !include automations.yaml", file=stream)
        components = root / "custom_components"
        source = Path("/work/releases") / release / "custom_components" / DOMAIN if release else current
        shutil.copytree(source, components / DOMAIN)
        probe = components / "boot_observer"
        probe.mkdir()
        (probe / "manifest.json").write_text(json.dumps(dict(
            domain="boot_observer", name="Boot observer", version="1.0.0", requirements=[], codeowners=[])))
        shutil.copyfile(Path(__file__), probe / "__init__.py")
        storage = root / ".storage"
        storage.mkdir()
        entry = dict(entry_id=ENTRY, domain=DOMAIN, version=1, minor_version=1, title="Replay",
                     source="user", unique_id="offline", disabled_by=None, discovery_keys={},
                     pref_disable_new_entities=False, pref_disable_polling=False, subentries=[],
                     created_at="2026-01-01T00:00:00+00:00", modified_at="2026-01-01T00:00:00+00:00",
                     data=dict(model="epra12eav3", source_type="auto", source_sensor="sensor.althermasensors"),
                     options={"retention_enabled": False})
        (storage / "core.config_entries").write_text(json.dumps(dict(
            version=1, minor_version=5, key="core.config_entries", data=dict(entries=[entry]))))
    else:
        assert (root / ".storage/core.entity_registry").exists()
        assert (root / "1.json").exists()
        if release and phase == 2:
            # Replace only the component. Keep the installation, registry and DB.
            target = root / "custom_components" / DOMAIN
            shutil.rmtree(target)
            shutil.copytree(current, target)
    marker = root / f"{phase}.json"
    assert not marker.exists()
    try:
        process = subprocess.run([sys.executable, "-B", "-m", "homeassistant", "-c", str(root), "--skip-pip"],
                   cwd=root, env=dict(os.environ, PYTHONPATH="/deps", BOOT_PHASE=str(phase), BOOT_RELEASE=release),
                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=100)
    except subprocess.TimeoutExpired as exc:
        print(exc.stdout, file=sys.stderr)
        raise
    log = process.stdout
    print(log, file=sys.stderr)
    process.check_returncode()
    assert "daikin_cycle_ml" in log
    if not release or phase != 1:
        assert not any("Detected blocking call" in line and "daikin_cycle_ml" in line for line in log.splitlines())
    data = json.loads(marker.read_text())
    assert data["state"] == "loaded" and data["entities"] and data["database"], data
    first = json.loads((root / "1.json").read_text())
    if not release or phase == 3:
        assert data == json.loads((root / ("2.json" if release else "1.json")).read_text())
    if release:
        assert (root / file).read_bytes() == original.read_bytes()
        assert data["automation"] == first["automation"]
        config = json.loads((root / "automations.yaml").read_text())
        assert config[0]["id"] == "installed_room"
        assert config[0]["use_blueprint"]["input"]["setpoint"] == 20.5
        database = root / ".storage" / f"daikin_cycle_ml_{ENTRY}.db"
        assert database.is_file()
        with closing(sqlite3.connect(database)) as conn, conn:
            assert conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
            if phase == 1:
                conn.execute("INSERT INTO model_state(key,value_json,updated_ts) VALUES(?,?,?)",
                             ("test.installed", json.dumps(release), 1797000000))
            assert conn.execute("SELECT value_json FROM model_state WHERE key='test.installed'").fetchall() == [
                (json.dumps(release),)]
        old = {uid: entity for entity, uid in first["entities"]}
        new = {uid: entity for entity, uid in data["entities"]}
        common = old.keys() & new.keys()
        assert len(common) == len(first["entities"]) and all(new[k] == old[k] for k in common)
    return dict(phase=phase, restored_entities=len(data["entities"]), state=data["state"],
                retained=len(common) if release else len(data["entities"]))


async def async_setup(hass, config):
    """Observe boot from inside HA without manually invoking integration setup."""
    from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
    from homeassistant.helpers import entity_registry as er

    async def started(event):
        try:
            entry = hass.config_entries.async_get_entry(ENTRY)
            registry = er.async_get(hass)
            entities = sorted((e.entity_id, e.unique_id) for e in er.async_entries_for_config_entry(registry, ENTRY))
            assert entry.unique_id == "offline" and entry.options["retention_enabled"] is False
            assert entry.data["model"] == "epra12eav3" and entry.data["source_sensor"] == "sensor.althermasensors"
            data = dict(state=entry.state.value, entities=entities,
                        database=getattr(getattr(entry, "runtime_data", None), "db", None) is not None)
            release = os.environ["BOOT_RELEASE"]
            if release:
                entity = registry.async_get_entity_id("automation", "automation", "installed_room")
                assert entity
                retired = release == "v1.41.1" and os.environ["BOOT_PHASE"] != "1"
                for _ in range(100):
                    row = registry.async_get(entity)
                    if retired and row.disabled_by == er.RegistryEntryDisabler.INTEGRATION:
                        break
                    if not retired and hass.states.is_state(entity, "on"):
                        break
                    await asyncio.sleep(.05)
                assert row.disabled_by == (er.RegistryEntryDisabler.INTEGRATION if retired else None), row
                assert retired or hass.states.is_state(entity, "on")
                data["automation"] = [entity, row.id, row.unique_id]
            marker = Path(hass.config.path(os.environ["BOOT_PHASE"] + ".json"))
            await hass.async_add_executor_job(marker.write_text, json.dumps(data))
        finally:
            hass.async_create_task(hass.async_stop())

    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, started)
    return True
