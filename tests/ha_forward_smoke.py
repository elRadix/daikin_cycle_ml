"""Fresh installed DCM smoke in an exact, network-isolated official HA image.

The observer is copied as an integration and runs only inside disposable HA.
No production config, API keys, remote devices, or equipment services are used.
"""

from __future__ import annotations

from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys

DOMAIN = "daikin_cycle_ml"
ENTRY = "01JHG6KB9JAAJTB9ZZQZGSDC01"


def boot(root: Path, phase: int):
    if phase == 1:
        root.mkdir()
        (root / "configuration.yaml").write_text(
            "homeassistant:\n  name: Isolated compatibility\n  time_zone: Europe/Brussels\n"
            "  latitude: 51\n  longitude: 4\n  elevation: 10\n  unit_system: metric\n"
            "http:\n  server_host: 127.0.0.1\nrecorder:\n  commit_interval: 0\ncompat_observer:\n",
            encoding="utf-8",
        )
        components = root / "custom_components"
        shutil.copytree(Path(__file__).resolve().parents[1] / "custom_components" / DOMAIN, components / DOMAIN)
        probe = components / "compat_observer"
        probe.mkdir()
        (probe / "manifest.json").write_text(json.dumps({
            "domain": "compat_observer", "name": "Compatibility observer",
            "version": "1.0.0", "requirements": [], "codeowners": [],
        }), encoding="utf-8")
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
            version=1, minor_version=5, key="core.config_entries", data=dict(entries=[entry]))),
            encoding="utf-8")
    marker = root / f"{phase}.json"
    assert not marker.exists()
    process = subprocess.run(
        [sys.executable, "-B", "-m", "homeassistant", "-c", str(root), "--skip-pip"],
        cwd=root, env=dict(os.environ, PYTHONPATH=os.environ.get("DCM_SMOKE_DEPS", "/deps"),
                       COMPAT_PHASE=str(phase)),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=180, check=False,
    )
    print(process.stdout, file=sys.stderr)
    process.check_returncode()
    data = json.loads(marker.read_text(encoding="utf-8"))
    assert data["ha"] == os.environ["HA_VERSION"]
    assert data["state"] == "loaded" and data["entities"] and data["database"], data
    assert data["flows"] == ["user", "reconfigure", "init"], data
    assert data["reloaded"] and data["telemetry"], data
    db = root / ".storage" / f"daikin_cycle_ml_{ENTRY}.db"
    assert db.is_file()
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
    if phase == 2:
        first = json.loads((root / "1.json").read_text(encoding="utf-8"))
        assert first["entities"] == data["entities"], (first, data)
    return data


async def async_setup(hass, config):
    """Observe actual startup via HA after the installed entry is loaded."""
    from homeassistant.const import EVENT_HOMEASSISTANT_STARTED, __version__
    from homeassistant.helpers import entity_registry as er

    async def started(event):
        try:
            assert __version__ == os.environ["HA_VERSION"]
            entry = hass.config_entries.async_get_entry(ENTRY)
            assert entry is not None
            assert entry.state.value == "loaded", entry.state
            hass.states.async_set(
                "sensor.althermasensors", "online",
                {"Leaving water temp. before BUH (R1T)": 34,
                 "Inlet water temp.(R4T)": 29,
                 "Outdoor air temp.(R1T)": 5,
                 "Flow sensor (l/min)": 14, "INV frequency (rps)": 31,
                 "Unit model": "ETVX12S23EJ6V"},
            )
            # Exercise the actual HA flow managers; abort all previews without
            # creating or changing any user entries.
            flows = []
            for source in ("user", "reconfigure"):
                ctx = {"source": source}
                if source == "reconfigure":
                    ctx["entry_id"] = ENTRY
                result = await hass.config_entries.flow.async_init(DOMAIN, context=ctx)
                assert result["type"] in ("form", "menu"), result
                assert result["step_id"], result
                flows.append(source)
                hass.config_entries.flow.async_abort(result["flow_id"])
            options = await hass.config_entries.options.async_init(ENTRY)
            assert options["type"] in ("form", "menu") and options["step_id"], options
            flows.append("init")
            hass.config_entries.options.async_abort(options["flow_id"])

            assert await hass.config_entries.async_reload(ENTRY)
            entry = hass.config_entries.async_get_entry(ENTRY)
            assert entry is not None and entry.state.value == "loaded"
            coordinator = entry.runtime_data
            await coordinator.async_request_refresh()
            telemetry = bool(coordinator.data and coordinator.data.last_success_ts
                             and "sensor.althermasensors" in (coordinator.data.source_entity_ids or ()))
            assert telemetry
            registry = er.async_get(hass)
            entities = sorted((e.entity_id, e.unique_id)
                              for e in er.async_entries_for_config_entry(registry, ENTRY))
            data = dict(state=entry.state.value, entities=entities,
                        database=coordinator.db is not None, ha=__version__, flows=flows,
                        reloaded=True, telemetry=telemetry)
            marker = Path(hass.config.path(os.environ["COMPAT_PHASE"] + ".json"))
            await hass.async_add_executor_job(marker.write_text, json.dumps(data))
        finally:
            hass.async_create_task(hass.async_stop())

    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, started)
    return True


if __name__ == "__main__":
    print(json.dumps(boot(Path(sys.argv[1]) / "installed", int(sys.argv[2]))))
