"""Home Assistant 2026.11 / 2026.12 developer changes (contributors blog).

- 2026.12 deprecates the UNDEFINED / UndefinedType sentinel
  (blog 2026-11-01): the integration no longer uses it; a reconfigure
  passes ``title`` only when the entry is renamed.
- 2026.11 changes an entity_id in place instead of removing and adding the
  entity again, for custom integrations only when they implement
  ``async_entity_id_changed`` (blog 2026-10-12; the old path goes in
  2027.11). The base entity opts in and calls the base class when it has
  the hook (it does not before 2026.11).
- The device registry gives every device ``config_entry_id``; the old
  ``config_entries`` list is deprecated and removed in 2027.8, and child
  devices have none (blog 2026-08-19). The cards read ``config_entry_id``
  first.
"""
from __future__ import annotations

import json
import pathlib
import re
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from custom_components.daikin_cycle_ml import entity as ent_mod

ROOT = pathlib.Path(__file__).resolve().parent.parent
COMP = ROOT / "custom_components/daikin_cycle_ml"
FRONT = COMP / "frontend"


def test_no_undefined_sentinel():
    for path in COMP.rglob("*.py"):
        src = path.read_text(encoding="utf-8")
        assert not re.search(r"^\s*from homeassistant\.helpers\.(typing|entity) import .*\b(UNDEFINED|UndefinedType)\b", src, re.M), path
        assert "UndefinedType" not in src, path


def _entity():
    e = ent_mod.DaikinCycleMLEntity.__new__(ent_mod.DaikinCycleMLEntity)
    return e


def test_entity_id_change_in_place_opt_in(monkeypatch):
    # implemented on our own class: HA 2026.11+ updates the entity in place
    assert "async_entity_id_changed" in vars(ent_mod.DaikinCycleMLEntity)
    # before 2026.11 the base class has no hook: nothing to call, no error
    _entity().async_entity_id_changed("sensor.old")

    # Observe the actual parent in the MRO. A sibling after Entity is
    # unreachable when HA implements its own hook.
    calls = []
    parent = ent_mod.CoordinatorEntity
    original = getattr(parent, "async_entity_id_changed", None)

    def record(self, old_entity_id):
        calls.append(old_entity_id)
        if original is not None:
            original(self, old_entity_id)

    monkeypatch.setattr(parent, "async_entity_id_changed", record, raising=False)
    _entity().async_entity_id_changed("sensor.old_name")
    assert calls == ["sensor.old_name"]


RUNNER = r"""
const vm = require('vm'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
const out = {};
// the DCM-DIAG lookup (same block in every native card)
const src = fs.readFileSync(D.card, 'utf8');
const fn = src.match(/function dcmDiagEntry\(hass, ids\) \{[\s\S]*?\n  \}/)[0];
const diag = vm.runInNewContext('(' + fn + ')');
const hass = (dev) => ({ entities: { 'sensor.x': { device_id: 'd1' } }, devices: { d1: dev } });
out.diag = D.devices.map((d) => diag(hass(d), { a: 'sensor.x' }));
// the models that resolve their entry
for (const f of D.models) {
  const win = {}; vm.runInNewContext(fs.readFileSync(f.path, 'utf8'), { window: win, Intl, Date, Math, JSON, Object, Array, String, Number, Set, isFinite, parseFloat, RegExp, Error, console });
  const P = win[f.parts];
  out[f.name] = D.devices.map((d) => f.byIds ? P.model.entryOf(hass(d), { a: 'sensor.x' }) : P.model.entryOf(hass(d), 'sensor.x'));
}
process.stdout.write(JSON.stringify(out));
"""


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_cards_read_config_entry_id_first():
    devices = [
        {"config_entry_id": "new", "config_entries": ["new"]},   # HA 2026.8 - 2027.7: both
        {"config_entry_id": "child"},                             # child device / HA 2027.8+
        {"config_entries": ["old"]},                              # before 2026.8
        {},                                                        # no entry
    ]
    models = [{"name": "reports", "path": str(FRONT / "dcm-reports-model.js"), "parts": "DaikinReportsCardParts", "byIds": True},
              {"name": "performance", "path": str(FRONT / "dcm-performance-model.js"), "parts": "DaikinPerformanceCardParts", "byIds": False}]
    proc = subprocess.run(["node", "-e", RUNNER], capture_output=True, text=True, timeout=60, check=False,
                          input=json.dumps({"card": str(FRONT / "daikin-reports-card.js"), "devices": devices, "models": models}))
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    want = ["new", "child", "old", None]
    assert out["diag"] == want and out["reports"] == want and out["performance"] == want
    # every card and model that looks up its entry reads config_entry_id first
    for path in FRONT.glob("*.js"):
        src = path.read_text(encoding="utf-8")
        if "config_entries" in src:
            assert src.index("config_entry_id") < src.index("config_entries"), path.name


def test_reconfigure_passes_title_only_when_renamed():
    from custom_components.daikin_cycle_ml.config_flow import _title_update, entry_title
    old = {"model": "epra08eav3", "source_sensor": "sensor.x"}
    auto = SimpleNamespace(title=entry_title(old), data=old)
    own = SimpleNamespace(title="Heat pump", data=old)
    assert _title_update(auto, {"model": "erra08eav3"}).endswith("(sensor.x)")
    assert _title_update(own, {"model": "erra08eav3"}) is None


def test_readme_leaves_github_only_parts_out_of_the_marketplace():
    """Marketplace 2026.12 (blog 2026-11-25): sections between
    ``<!-- ha-marketplace:exclude-start -->`` and ``-end`` are not shown."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    marks = re.findall(r"<!--\s*ha-marketplace:exclude-(start|end)\s*-->", readme)
    assert marks and marks == ["start", "end"] * (len(marks) // 2)          # paired, never nested
    shown = re.sub(r"<!--\s*ha-marketplace:exclude-start\s*-->.*?<!--\s*ha-marketplace:exclude-end\s*-->", "", readme, flags=re.S)
    # GitHub-only: install instructions, build badges, quality, development
    for gone in ("## Installation", "## Quality", "## Contributing", "## Contents", "img.shields.io/badge/version-", "marketplace_repository.svg"):
        assert gone not in shown, gone
    # what a Marketplace user needs stays
    for kept in ("## Native cards", "## What it does", "## Setup", "## Supported heat pumps", "## Documentation",
                 "## Support", "## License", "Setup guide"):
        assert kept in shown, kept


async def test_reconfigure_keeps_a_title_the_user_gave(hass):
    """A real reconfigure: an automatic title follows the new source; a name
    the user gave stays, and no title (no UNDEFINED) is passed for it."""
    from unittest.mock import AsyncMock, patch

    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.daikin_cycle_ml.const import DOMAIN, MODEL_EPRA12EAV3, REQUIRED_ATTRIBUTES, SOURCE_SENSOR_ENTITY
    attrs = dict.fromkeys(REQUIRED_ATTRIBUTES, 0)
    hass.states.async_set(SOURCE_SENSOR_ENTITY, "ok", attrs)
    hass.states.async_set("sensor.alt_source", "ok", attrs)
    titles = {}
    with patch("custom_components.daikin_cycle_ml._async_setup_database", new=AsyncMock()):
        for name, title in (("own", "Heat pump"), ("auto", None)):
            # Different installations must not claim the same telemetry source.
            source = "sensor.own_source" if name == "own" else SOURCE_SENSOR_ENTITY
            target = "sensor.own_alt_source" if name == "own" else "sensor.alt_source"
            hass.states.async_set(source, "ok", attrs)
            hass.states.async_set(target, "ok", attrs)
            data = {"source_sensor": source, "model": MODEL_EPRA12EAV3}
            from custom_components.daikin_cycle_ml.config_flow import entry_title
            entry = MockConfigEntry(domain=DOMAIN, data=data, title=title or entry_title(data))
            entry.add_to_hass(hass)
            r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id})
            r = await hass.config_entries.flow.async_configure(r["flow_id"], {"next_step_id": "reconfigure_basic"})
            r = await hass.config_entries.flow.async_configure(r["flow_id"], {"source_sensor": target, "model": MODEL_EPRA12EAV3})
            await hass.async_block_till_done()
            assert r["reason"] == "reconfigure_successful"
            titles[name] = hass.config_entries.async_get_entry(entry.entry_id).title
    assert titles["own"] == "Heat pump"
    assert titles["auto"].endswith("(sensor.alt_source)")
