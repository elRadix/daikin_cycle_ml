"""#1541: HA entry ownership and framework-level repair redaction."""
from __future__ import annotations

import inspect
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import async_remove_entry, diagnostics, repairs
from custom_components.daikin_cycle_ml.const import DOMAIN
from homeassistant.components import diagnostics as ha_diagnostics
from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.helpers import issue_registry as ir


def _entry(hass):
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    return entry


def _id(kind, entry):
    return f"{kind}_{entry.entry_id}"


def _raise(hass, kind, entry):
    repairs._create_entry_issue(
        hass, entry.entry_id, _id(kind, entry), is_fixable=False,
        severity=ir.IssueSeverity.WARNING, translation_key=kind,
    )


async def test_real_registry_ownership_and_ignore(hass, monkeypatch):
    """Actual registry; old Core ignores ownership, newer Core records it."""
    first, second = _entry(hass), _entry(hass)
    kind = repairs.ISSUE_SOURCE_STALE
    reg = ir.async_get(hass)
    _raise(hass, kind, first)
    _raise(hass, kind, second)
    issue_id = _id(kind, first)
    before = reg.async_get_issue(DOMAIN, issue_id)
    assert before is not None
    if "config_entry_id" in inspect.signature(ir.async_create_issue).parameters:
        assert before.config_entry_id == first.entry_id
        assert reg.async_get_issue(DOMAIN, _id(kind, second)).config_entry_id == second.entry_id
    ir.async_ignore_issue(hass, DOMAIN, issue_id, True)
    ignored = reg.async_get_issue(DOMAIN, issue_id)
    _raise(hass, kind, first)
    assert reg.async_get_issue(DOMAIN, issue_id) == ignored
    assert reg.async_get_issue(DOMAIN, _id(kind, second)) is not None
    # The HA lifecycle reloads the entry when disabled. No equipment/setup here.
    monkeypatch.setattr(hass.config_entries, "async_reload", AsyncMock(return_value=True))
    await hass.config_entries.async_set_disabled_by(first.entry_id, ConfigEntryDisabler.USER)
    if hasattr(reg, "async_is_hidden"):
        assert reg.async_is_hidden(reg.async_get_issue(DOMAIN, issue_id))
        assert not reg.async_is_hidden(reg.async_get_issue(DOMAIN, _id(kind, second)))
    await hass.config_entries.async_set_disabled_by(first.entry_id, None)
    if hasattr(reg, "async_is_hidden"):
        assert not reg.async_is_hidden(reg.async_get_issue(DOMAIN, issue_id))
    assert reg.async_get_issue(DOMAIN, issue_id) == ignored


async def test_ownership_adapter_uses_existing_entry_only(hass, monkeypatch):
    """Exercise new API forwarding even when CI uses pre-2026.11 Core."""
    entry = _entry(hass)
    create = MagicMock()
    monkeypatch.setattr(repairs, "_ENTRY_OWNED_REPAIRS", True)
    monkeypatch.setattr(ir, "async_create_issue", create)
    _raise(hass, repairs.ISSUE_SOURCE_STALE, entry)
    assert create.call_args.kwargs["config_entry_id"] == entry.entry_id
    assert create.call_args.args[2] == _id(repairs.ISSUE_SOURCE_STALE, entry)
    create.reset_mock()
    _raise(hass, repairs.ISSUE_SOURCE_STALE, SimpleNamespace(entry_id="removed"))
    create.assert_not_called()


async def test_older_registry_does_not_get_new_kwarg(hass, monkeypatch):
    entry = _entry(hass)
    create = MagicMock()
    monkeypatch.setattr(repairs, "_ENTRY_OWNED_REPAIRS", False)
    monkeypatch.setattr(ir, "async_create_issue", create)
    _raise(hass, repairs.ISSUE_SOURCE_STALE, entry)
    assert "config_entry_id" not in create.call_args.kwargs


async def test_actual_remove_cleans_exact_legacy_ids_only(hass):
    """Entry removal hook covers old unowned rows and does not touch neighbors."""
    first, second = _entry(hass), _entry(hass)
    reg = ir.async_get(hass)
    attrs = dict(is_fixable=False, severity=ir.IssueSeverity.WARNING,
                 translation_key=repairs.ISSUE_SOURCE_STALE)
    for kind in repairs._ENTRY_ISSUES:
        for entry in (first, second):
            ir.async_create_issue(hass, DOMAIN, _id(kind, entry), **attrs)
    global_id = f"global_{first.entry_id}"
    ir.async_create_issue(hass, DOMAIN, global_id, **attrs)
    # The diagnostics for one installation must not list another's repairs.
    own = {r["issue_id"] for r in diagnostics._repairs_snapshot(hass, first.entry_id)["active"]}
    assert global_id in own and all(_id(kind, first) in own for kind in repairs._ENTRY_ISSUES)
    assert all(_id(kind, second) not in own for kind in repairs._ENTRY_ISSUES)
    # Unload/reload is not removal; unchanged issues are not deleted/recreated.
    await async_remove_entry(hass, first)
    for kind in repairs._ENTRY_ISSUES:
        assert reg.async_get_issue(DOMAIN, _id(kind, first)) is None
        assert reg.async_get_issue(DOMAIN, _id(kind, second)) is not None
    assert reg.async_get_issue(DOMAIN, global_id) is not None


async def test_cleanup_continues_after_one_registry_error(hass, monkeypatch):
    first = _entry(hass)
    delete = MagicMock(side_effect=[RuntimeError("registry unavailable"), *([None] * (len(repairs._ENTRY_ISSUES) - 1))])
    monkeypatch.setattr(ir, "async_delete_issue", delete)
    repairs.clear_entry_repairs(hass, first.entry_id)
    assert delete.call_count == len(repairs._ENTRY_ISSUES)


async def test_missing_observation_or_failed_check_keeps_existing_issue(hass, monkeypatch):
    entry = _entry(hass)
    reg = ir.async_get(hass)
    _raise(hass, repairs.ISSUE_SOURCE_STALE, entry)
    old = reg.async_get_issue(DOMAIN, _id(repairs.ISSUE_SOURCE_STALE, entry))
    await repairs.async_check_repairs(hass, entry.entry_id, SimpleNamespace(last_success_ts=0))
    assert reg.async_get_issue(DOMAIN, _id(repairs.ISSUE_SOURCE_STALE, entry)) == old
    _raise(hass, repairs.ISSUE_MODEL_MISMATCH, entry)
    monkeypatch.setattr(repairs, "model_check", lambda *a, **k: {"unit_model": None})
    coord = SimpleNamespace(entry=entry)
    repairs._check_model_mismatch(hass, entry.entry_id, coord)
    assert reg.async_get_issue(DOMAIN, _id(repairs.ISSUE_MODEL_MISMATCH, entry)) is not None
    _raise(hass, repairs.ISSUE_DHW_MISSING_SUSPECT, entry)
    coord = SimpleNamespace(dhw_present=False, db=SimpleNamespace(async_get_dhw_cycle_count=AsyncMock(side_effect=RuntimeError("read failed"))))
    # async_check_repairs catches the DB failure; no global refresh can delete
    # the existing unresolved repair merely because this check failed.
    await repairs.async_check_repairs(hass, entry.entry_id, SimpleNamespace(last_success_ts=0), coord)
    assert reg.async_get_issue(DOMAIN, _id(repairs.ISSUE_DHW_MISSING_SUSPECT, entry)) is not None


async def test_framework_repair_redaction_contract(hass):
    """Real HA issue JSON + HA redactor; 2027.1 applies this set to both fields."""
    entry = _entry(hass)
    secret = "SYNTHETIC_SECRET_REPAIR_1541"
    data = {"entry_id": secret, "api_key": secret, "model": "epra12eav3"}
    placeholders = dict.fromkeys(("target", "error", "first", "found", "reason", "assigned_title", "legacy_path", "labels", "unit_model"), secret)
    placeholders.update(count="3", configured="EPRA12", candidates="EPRA08")
    issue_id = _id(repairs.ISSUE_NOTIFY_FAILED, entry)
    repairs._create_entry_issue(hass, entry.entry_id, issue_id, is_fixable=False, is_persistent=True,
                                severity=ir.IssueSeverity.WARNING, translation_key=repairs.ISSUE_NOTIFY_FAILED,
                                data=data, translation_placeholders=placeholders)
    second = _entry(hass)
    _raise(hass, repairs.ISSUE_SOURCE_STALE, second)
    actual = ir.async_get(hass).async_get_issue(DOMAIN, issue_id).to_json()
    assert secret in json.dumps(actual)
    framework_export = getattr(ha_diagnostics, "_async_get_issues", None)
    if framework_export is not None and "issue_keys_to_redact" in inspect.signature(framework_export).parameters:
        # Actual HA 2027.1 framework path, including its config-entry filtering.
        exported = framework_export(hass, entry, diagnostics.ISSUE_KEYS_TO_REDACT)
        assert secret not in json.dumps(exported)
        assert not any(row["issue_id"] == _id(repairs.ISSUE_SOURCE_STALE, second) for row in exported)
        actual = next(row for row in exported if row["issue_id"] == issue_id)
    else:
        # Older supported HA lacks the hook; exercise the documented transformation
        # with real HA issue JSON and the same official redaction implementation.
        for key in ("data", "translation_placeholders"):
            actual[key] = async_redact_data(actual[key], diagnostics.ISSUE_KEYS_TO_REDACT)
    assert secret not in json.dumps(actual)
    assert actual["data"]["model"] == "epra12eav3"
    assert actual["translation_placeholders"]["count"] == "3"
    assert actual["translation_placeholders"]["configured"] == "EPRA12"
    assert actual["issue_id"] == issue_id
    snapshot = diagnostics._repairs_snapshot(hass, entry.entry_id)
    assert secret not in json.dumps(snapshot)
    assert any(row["issue_id"] == issue_id for row in snapshot["active"])
