"""#1831: notification preferences and Repairs do not silence freshness."""
from __future__ import annotations

import time
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.binary_sensor import _is_source_stale
from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.coordinator import _AlertDelivery, _AlertRetry
from custom_components.daikin_cycle_ml.engine.notification_engine import evaluate_alerts
from custom_components.daikin_cycle_ml.repairs import update_source_stale_repair
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.helpers import issue_registry as ir
from tests.test_47_emit_all_test_alerts import _bare as _test_coord
from tests.test_1104_esp_source_alert import PRIMARY, _coord, _sent, _snap


@pytest.mark.parametrize("kind", [
    "cop_degradation", "cop_vs_datasheet_low", "defrost_excessive", "buh_excessive",
    "dhw_pendulum", "high_cycle_rate", "energy_daily_anomaly", "kmeans_retrain_stale",
    "db_retention_warning", "source_stale", "missing_attributes",
])
def test_all_eleven_individual_switches(kind):
    states = {kind: True, "short_run": True}
    enabled = evaluate_alerts(states, {f"alert_enabled_{kind}": True}, now=1e9)
    assert {a.alert_type for a in enabled} == {kind, "short_run"}
    disabled = evaluate_alerts(states, {f"alert_enabled_{kind}": False}, now=1e9)
    assert {a.alert_type for a in disabled} == {"short_run"}
    assert {a.alert_type for a in evaluate_alerts(states, {}, now=1e9)} == {kind, "short_run"}


@pytest.mark.parametrize("kind", ["source_stale", "all_alerts"])
async def test_manual_sample_bypasses_individual_switch_only_if_requested(kind):
    c = _test_coord({"alert_enabled_source_stale": False})
    await c.async_emit_test_alert(kind, ignore_filters=False)
    assert "source_stale" not in {x.args[0].alert_type for x in c._emit_alert.await_args_list}
    c._emit_alert.reset_mock()
    await c.async_emit_test_alert(kind, ignore_filters=True)
    assert "source_stale" in {x.args[0].alert_type for x in c._emit_alert.await_args_list}
    assert c.options["alert_enabled_source_stale"] is False


async def test_disabled_failed_delivery_is_not_retried(hass):
    c = _coord(hass)
    now = time.time()
    [alert] = evaluate_alerts({"source_stale": True}, {}, now)
    c._alert_retries = {"source_stale": _AlertRetry(
        alert, None, now, now + 60, _AlertDelivery(False, frozenset({"notify.test"})),
    )}
    c.options["alert_enabled_source_stale"] = False
    await c._retry_alerts({"source_stale": True}, now + 61, True)
    c._emit_alert.assert_not_awaited()
    assert not c._alert_retries["source_stale"].delivery.failed


@pytest.mark.parametrize("source_only", [False, True])
@pytest.mark.parametrize("option", ["alert_enabled_source_stale", "alert_group_data_quality"])
async def test_real_repair_outage_lifecycle_and_diagnostic_independence(hass, freezer, source_only, option):
    c = _coord(hass)
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    c.entry = entry
    other = MockConfigEntry(domain=DOMAIN)
    other.add_to_hass(hass)
    registry = ir.async_get(hass)
    issue_id = f"source_stale_{entry.entry_id}"
    other_id = f"source_stale_{other.entry_id}"
    update_source_stale_repair(hass, other.entry_id, {}, outage=True)
    hass.states.async_set(PRIMARY, "20")
    snap = _snap((PRIMARY,))
    await c._async_dispatch_alerts(snap, source_only=source_only)
    freezer.tick(121)
    # Quiet but available can invalidate measurements without creating a Repair.
    assert _is_source_stale(snap, c)
    await c._async_dispatch_alerts(snap, source_only=source_only)
    assert registry.async_get_issue(DOMAIN, issue_id) is None
    assert not _sent(c)
    hass.states.async_set(PRIMARY, STATE_UNAVAILABLE)
    await c._async_dispatch_alerts(snap, source_only=source_only)
    freezer.tick(121)
    await c._async_dispatch_alerts(snap, source_only=source_only)
    assert len(_sent(c)) == 1
    assert registry.async_get_issue(DOMAIN, issue_id) is not None
    c.options[option] = False
    c._last_alert_sent.clear()
    c._emit_alert.reset_mock()
    await c._async_dispatch_alerts(snap, source_only=source_only)
    assert _is_source_stale(snap, c)
    assert not _sent(c)
    assert registry.async_get_issue(DOMAIN, issue_id) is None
    assert registry.async_get_issue(DOMAIN, other_id) is not None
    c.options[option] = True
    await c._async_dispatch_alerts(snap, source_only=source_only)
    assert len(_sent(c)) == 1
    assert registry.async_get_issue(DOMAIN, issue_id) is not None
    hass.states.async_set(PRIMARY, "20")
    await c._async_dispatch_alerts(_snap((PRIMARY,)), source_only=source_only)
    assert registry.async_get_issue(DOMAIN, issue_id) is None
    assert registry.async_get_issue(DOMAIN, other_id) is not None


async def test_repair_failure_does_not_break_alert_dispatch(hass):
    with patch.object(ir, "async_delete_issue", side_effect=RuntimeError("registry failed")):
        update_source_stale_repair(hass, "entry", {}, outage=False)


async def test_user_options_flow_off_setting_reaches_live_dispatch(hass, freezer):
    """Use the same options flow as the reporter, then the live outage path."""
    entry = MockConfigEntry(domain=DOMAIN, data={"source_sensor": PRIMARY, "model": "epra12eav3"})
    entry.add_to_hass(hass)
    manager = hass.config_entries.options
    result = await manager.async_init(entry.entry_id)
    result = await manager.async_configure(result["flow_id"], {"next_step_id": "notifications"})
    result = await manager.async_configure(result["flow_id"], {"next_step_id": "notifications_enabled"})
    assert result["step_id"] == "notifications_enabled"
    fields = {str(key): str(key) != "alert_enabled_source_stale" for key in result["data_schema"].schema}
    result = await manager.async_configure(result["flow_id"], fields)
    assert result["type"] == "create_entry"
    assert entry.options["alert_enabled_source_stale"] is False
    c = _coord(hass)
    c.entry = entry
    c.options = dict(entry.options)
    hass.states.async_set(PRIMARY, "20")
    snap = _snap((PRIMARY,))
    await c._async_dispatch_alerts(snap, source_only=True)
    hass.states.async_set(PRIMARY, STATE_UNAVAILABLE)
    await c._async_dispatch_alerts(snap, source_only=True)
    freezer.tick(121)
    await c._async_dispatch_alerts(snap, source_only=True)
    assert not _sent(c)
    assert _is_source_stale(snap, c)
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"source_stale_{entry.entry_id}") is None
