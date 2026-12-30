"""IQS Platinum: every rule claimed in quality_scale.yaml is checked in the code.

Home Assistant awards IQS levels only to core integrations; this custom
integration declares Platinum itself, so these tests keep the claim true:
an icon set in code, an entity or service without an icon, a raised error
without a translation, an undeclared library or an entity disabled by
default that a card needs makes them fail.
"""
from __future__ import annotations

import ast
import json
import re
import sys
from importlib.metadata import requires
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from custom_components.daikin_cycle_ml.binary_sensor import (
    BINARY_SENSOR_DEFS,
    DaikinCycleMLBinarySensor,
)
from custom_components.daikin_cycle_ml.sensor import SENSOR_DEFS
from homeassistant.const import EntityCategory

ROOT = Path(__file__).resolve().parent.parent
COMP = ROOT / "custom_components/daikin_cycle_ml"
MANIFEST = json.loads((COMP / "manifest.json").read_text())
ICONS = json.loads((COMP / "icons.json").read_text())
STRINGS = json.loads((COMP / "strings.json").read_text())
# libraries Home Assistant core itself requires
CORE_LIBS = {"homeassistant", "voluptuous", "aiohttp", "cryptography", "sqlalchemy", "astral"}

# Home Assistant Integration Quality Scale rule inventory, reviewed 2026-12-30.
# https://contributors.home-assistant.io/core/quality-scale/
IQS_RULES = {
    # Bronze (20)
    "action-setup",
    "appropriate-polling",
    "brands",
    "common-modules",
    "config-flow",
    "config-flow-test-coverage",
    "dependency-transparency",
    "docs-actions",
    "docs-conditions",
    "docs-high-level-description",
    "docs-installation-instructions",
    "docs-removal-instructions",
    "docs-triggers",
    "entity-event-setup",
    "entity-unique-id",
    "has-entity-name",
    "runtime-data",
    "test-before-configure",
    "test-before-setup",
    "unique-config-entry",
    # Silver (10)
    "action-exceptions",
    "config-entry-unloading",
    "docs-configuration-parameters",
    "docs-installation-parameters",
    "entity-unavailable",
    "integration-owner",
    "log-when-unavailable",
    "parallel-updates",
    "reauthentication-flow",
    "test-coverage",
    # Gold (21)
    "devices",
    "diagnostics",
    "discovery",
    "discovery-update-info",
    "docs-data-update",
    "docs-examples",
    "docs-known-limitations",
    "docs-supported-devices",
    "docs-supported-functions",
    "docs-troubleshooting",
    "docs-use-cases",
    "dynamic-devices",
    "entity-category",
    "entity-device-class",
    "entity-disabled-by-default",
    "entity-translations",
    "exception-translations",
    "icon-translations",
    "reconfiguration-flow",
    "repair-issues",
    "stale-devices",
    # Platinum (3)
    "async-dependency",
    "inject-websession",
    "strict-typing",
}


def _rules() -> dict[str, dict[str, str]]:
    rules: dict[str, dict[str, str]] = {}
    current = None
    for line in (COMP / "quality_scale.yaml").read_text().splitlines():
        m = re.match(r"^  ([a-z-]+):\s*$", line)
        if m:
            current = m.group(1)
            rules[current] = {}
            continue
        m = re.match(r"^    (status|comment):\s*(.*)$", line)
        if m and current:
            rules[current][m.group(1)] = m.group(2).split(" #")[0].strip()
    return rules


def _py_files():
    return sorted(p for p in COMP.rglob("*.py") if "__pycache__" not in p.parts)


def test_platinum_declared_and_every_rule_done_or_exempt():
    assert MANIFEST["quality_scale"] == "platinum"
    rules = _rules()
    assert set(rules) == IQS_RULES, (IQS_RULES - set(rules), set(rules) - IQS_RULES)
    for name, r in rules.items():
        assert r.get("status") in ("done", "exempt"), name
        if r["status"] == "exempt":
            assert r.get("comment"), f"{name}: an exempt rule says why"


def test_common_modules_are_used_by_entity_platforms():
    assert "class DaikinCycleMLCoordinator(DataUpdateCoordinator" in (COMP / "coordinator.py").read_text()
    assert "class DaikinCycleMLEntity(CoordinatorEntity" in (COMP / "entity.py").read_text()
    for module in ("sensor.py", "binary_sensor.py"):
        classes = [n for n in ast.walk(ast.parse((COMP / module).read_text()))
                   if isinstance(n, ast.ClassDef)]
        assert any(any(isinstance(base, ast.Name) and base.id == "DaikinCycleMLEntity"
                       for base in n.bases) for n in classes), module


@pytest.mark.parametrize("kind", ["trigger", "condition"])
def test_automation_documentation_exemptions_require_no_custom_platform(kind):
    assert _rules()[f"docs-{kind}s"]["status"] == "exempt"
    platform_names = {kind, f"{kind}s", f"device_{kind}"}
    assert not any(
        p.stem in platform_names or bool(platform_names.intersection(p.relative_to(COMP).parts[:-1]))
        for p in COMP.rglob("*") if p.is_file() and p.suffix in {".py", ".yaml", ".json"}
    )
    registration_names = {f"async_register_{kind}", f"async_get_{kind}s"}
    for f in _py_files():
        for node in ast.walk(ast.parse(f.read_text())):
            if isinstance(node, ast.Call):
                assert getattr(node.func, "id", getattr(node.func, "attr", "")) not in registration_names, f.name


def test_emhass_uses_home_assistants_shared_websession():
    assert _rules()["inject-websession"]["status"] == "done"
    bridge = ast.parse((COMP / "emhass_bridge.py").read_text())
    assert any(
        isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        and node.func.id == "async_get_clientsession"
        and len(node.args) == 1 and isinstance(node.args[0], ast.Name)
        and node.args[0].id == "hass"
        for node in ast.walk(bridge)
    )
    for f in _py_files():
        for node in ast.walk(ast.parse(f.read_text())):
            if isinstance(node, ast.Call):
                assert getattr(node.func, "id", getattr(node.func, "attr", "")) != "ClientSession", f.name


def test_dependency_transparency_every_library_declared():
    # Require the signature verifier and the recorder's database library
    # (#1570: its error class only) and the sun times (#1686) to be pinned directly by HA Core.
    pins = {req.split("==")[0].strip().lower() for req in requires("homeassistant")
            if "==" in req and ";" not in req}
    assert {"cryptography", "sqlalchemy", "astral"} <= pins
    mods = set()
    for f in _py_files():
        for n in ast.walk(ast.parse(f.read_text())):
            if isinstance(n, ast.Import):
                mods |= {a.name.split(".")[0] for a in n.names}
            elif isinstance(n, ast.ImportFrom) and n.level == 0 and n.module:
                mods.add(n.module.split(".")[0])
    third = {m for m in mods if m not in sys.stdlib_module_names} - CORE_LIBS
    declared = {re.split(r"[<>=!~\[]", r)[0].lower() for r in MANIFEST["requirements"]}
    assert third == {"aiosqlite"} and third <= declared


def test_icon_translations_every_entity_and_service_no_icon_in_code():
    assert not (COMP / "translations/icons.json").exists()     # Home Assistant never reads it there
    for plat, defs in (("sensor", SENSOR_DEFS), ("binary_sensor", BINARY_SENSOR_DEFS)):
        keys = {d["key"] for d in defs}
        assert set(ICONS["entity"][plat]) <= keys, plat
        for d in defs:
            assert "icon" not in d, d["key"]
            # an icon in icons.json, or the device class default icon
            assert d["key"] in ICONS["entity"][plat] or d.get("device_class"), d["key"]
        for k, v in ICONS["entity"][plat].items():
            assert v["default"].startswith("mdi:"), k
    for f in ("sensor.py", "binary_sensor.py", "entity.py"):
        assert "_attr_icon" not in (COMP / f).read_text(), f
    services = re.findall(r"^([a-z_]+):\s*$", (COMP / "services.yaml").read_text(), re.M)
    assert len(services) == 32 and set(services) == set(ICONS["services"])  # #656 emhass_runtime, #588 +2, #574 notify + report_action + set_blueprint_active, #646 release_control, #639 reset_savings_baseline, #645 dismiss_advice + approve_advice, #894 request/cancel_dhw_boost, #1572 set_unit_curve
    assert ICONS["services"]["emhass_runtime"]["service"].startswith("mdi:")


def test_exception_translations_every_raised_error():
    used: dict[str, set[str]] = {}
    for f in _py_files():
        for n in ast.walk(ast.parse(f.read_text())):
            if not (isinstance(n, ast.Raise) and isinstance(n.exc, ast.Call)):
                continue
            name = getattr(n.exc.func, "id", getattr(n.exc.func, "attr", ""))
            if name not in ("HomeAssistantError", "ServiceValidationError"):
                continue
            kw = {k.arg: k.value for k in n.exc.keywords}
            assert not n.exc.args and "translation_key" in kw and "translation_domain" in kw, f"{f.name}:{n.lineno}"
            ph = kw.get("translation_placeholders")
            used[kw["translation_key"].value] = {k.value for k in ph.keys} if isinstance(ph, ast.Dict) else set()
    assert len(used) == 15  # #1572 unit_curve_invalid, v2 native_only, #508 reports_build_failed, #495 building_recompute_failed, report_range_needs_dates, #588 setting_not_allowed / setting_invalid, #574 not_a_blueprint, #645 advice_not_open
    for lang in ("en", "nl", "fr", "it"):
        tr = json.loads((COMP / f"translations/{lang}.json").read_text())["exceptions"]
        for key, ph in used.items():
            msg = tr[key]["message"]
            assert set(re.findall(r"\{(\w+)\}", msg)) == ph, (lang, key)
    assert set(STRINGS["exceptions"]) == set(used)


def test_entities_disabled_by_default_are_not_used_by_any_card():
    off = [d["key"] for d in [*SENSOR_DEFS, *BINARY_SENSOR_DEFS] if d.get("enabled_default") is False]
    assert sorted(off) == ["boiler_dhw_demand", "boiler_operation_demand", "dhw_installed", "night_target"]
    cards = [*(COMP / "frontend").glob("*.js"), *(ROOT / "dashboard").rglob("*.yaml")]
    for key in off:
        for c in cards:
            assert not re.search(rf"\b{key}\b", c.read_text(encoding="utf-8", errors="ignore")), (key, c.name)


@pytest.mark.parametrize("plat", ["sensor", "binary_sensor"])
def test_platforms_typed_entry_and_parallel_updates(plat):
    src = (COMP / f"{plat}.py").read_text()
    assert "PARALLEL_UPDATES = 0" in src
    assert "entry: DaikinCycleMLConfigEntry" in src and "AddConfigEntryEntitiesCallback" in src
    assert "type DaikinCycleMLConfigEntry = ConfigEntry[DaikinCycleMLCoordinator]" in (COMP / "coordinator.py").read_text()


def test_binary_sensor_category_and_disabled_default_reach_the_entity():
    coord = MagicMock()
    coord.entry.entry_id = "e"
    coord.entry.data = {}
    s = DaikinCycleMLBinarySensor(coord, "boiler_dhw_demand", "x", lambda snap, c: True,
                                  entity_category=EntityCategory.DIAGNOSTIC, enabled_default=False)
    assert s.entity_category == EntityCategory.DIAGNOSTIC and s.entity_registry_enabled_default is False
    plain = DaikinCycleMLBinarySensor(coord, "short_run", "x", lambda snap, c: True)
    assert plain.entity_category is None and plain.entity_registry_enabled_default is True
