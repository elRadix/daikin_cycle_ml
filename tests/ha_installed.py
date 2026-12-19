"""Boot the HA CLI with the same on-disk integration and registry twice."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

DOMAIN = "daikin_cycle_ml"
ENTRY = "01JHG6KB9JAAJTB9ZZQZGSDC01"


def boot(root: Path, phase: int):
    if phase == 1:
        root.mkdir()
        (root / "configuration.yaml").write_text(
            "homeassistant:\n  name: Replay\n  time_zone: Europe/Brussels\n"
            "  latitude: 51\n  longitude: 4\n  elevation: 10\n  unit_system: metric\n"
            "http:\n  server_host: 127.0.0.1\nboot_observer:\n"
        )
        components = root / "custom_components"
        shutil.copytree(Path("/work/custom_components") / DOMAIN, components / DOMAIN)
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
    marker = root / f"{phase}.json"
    assert not marker.exists()
    process = subprocess.run([sys.executable, "-B", "-m", "homeassistant", "-c", str(root), "--skip-pip"],
                   cwd=root, env=dict(os.environ, PYTHONPATH="/deps", BOOT_PHASE=str(phase)),
                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=100)
    log = process.stdout
    print(log, file=sys.stderr)
    process.check_returncode()
    assert "daikin_cycle_ml" in log
    assert not any("Detected blocking call" in line and "daikin_cycle_ml" in line for line in log.splitlines())
    data = json.loads(marker.read_text())
    assert data["state"] == "loaded" and data["entities"] and data["database"], data
    assert data == json.loads((root / "1.json").read_text())
    return dict(phase=phase, restored_entities=len(data["entities"]), state=data["state"])


async def async_setup(hass, config):
    """Observe boot from inside HA without manually invoking integration setup."""
    from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
    from homeassistant.helpers import entity_registry as er

    async def started(event):
        try:
            entry = hass.config_entries.async_get_entry(ENTRY)
            registry = er.async_get(hass)
            entities = sorted((e.entity_id, e.unique_id) for e in er.async_entries_for_config_entry(registry, ENTRY))
            data = dict(state=entry.state.value, entities=entities,
                        database=getattr(getattr(entry, "runtime_data", None), "db", None) is not None)
            marker = Path(hass.config.path(os.environ["BOOT_PHASE"] + ".json"))
            await hass.async_add_executor_job(marker.write_text, json.dumps(data))
        finally:
            hass.async_create_task(hass.async_stop())

    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, started)
    return True
