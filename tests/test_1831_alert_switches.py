"""Per-alert mute switches and outage-qualified source Repairs (#1831)."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.binary_sensor import _is_source_stale
from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.coordinator import DataSnapshot, _AlertDelivery
from custom_components.daikin_cycle_ml.engine.notification_engine import evaluate_alerts
from custom_components.daikin_cycle_ml.repairs import sync_source_stale_repair
from tests.test_1104_esp_source_alert import PRIMARY, _coord, _sent, _snap
from tests.test_47_emit_all_test_alerts import _bare as _test_coord


@pytest.mark.parametrize("kind", [
    "cop_degradation", "cop_vs_datasheet_low", "defrost_excessive", "buh_excessive",
    "dhw_pendulum", "high_cycle_rate", "energy_daily_anomaly", "kmeans_retrain_stale",
    "db_retention_warning", "source_stale", "missing_attributes",
])
def test_each_ui_alert_switch_controls_dispatch(kind):
    assert {a.alert_type for a in evaluate_alerts({kind: True}, {}, 1e9)} == {kind}
    assert evaluate_alerts({kind: True}, {f"alert_enabled_{kind}": False}, 1e9) == []
    assert {a.alert_type for a in evaluate_alerts({kind: True}, {f"alert_enabled_{kind}": True}, 1e9)} == {kind}


@pytest.mark.parametrize("ignore", [False, True])
@pytest.mark.parametrize("kind", ["source_stale", "all_alerts"])
async def test_manual_example_honors_switch_unless_explicitly_bypassed(ignore, kind):
    c = _test_coord({"alert_enabled_source_stale": False})
    c._boiler_kwargs_for_alerts = MagicMock(return_value={})
    await c.async_emit_test_alert(kind, ignore_filters=ignore)
    assert any(call.args[0].alert_type == "source_stale" for call in c._emit_alert.await_args_list) is ignore
    assert c.options["alert_enabled_source_stale"] is False


@pytest.mark.parametrize("key", ["alert_enabled_source_stale", "alert_group_data_quality"])
@pytest.mark.parametrize("source_only", [True, False])
async def test_source_repair_and_alert_share_switch_without_disabling_freshness(hass, freezer, key, source_only):
    c = _coord(hass)
    c.entry = entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    issue_id = f"source_stale_{entry.entry_id}"
    reg = ir.async_get(hass)
    hass.states.async_set(PRIMARY, "20")
    fresh = _snap((PRIMARY,))
    await c._async_dispatch_alerts(fresh, source_only=source_only)
    # Silence alone remains a stale measurement, never a critical notification or Repair.
    freezer.tick(180)
    assert _is_source_stale(fresh, c)
    await c._async_dispatch_alerts(fresh, source_only=source_only)
    assert not _sent(c)
    assert reg.async_get_issue(DOMAIN, issue_id) is None

    # The previously working source goes explicitly unavailable; debounce independently of stale age.
    hass.states.async_set(PRIMARY, STATE_UNAVAILABLE)
    freezer.tick(120)
    await c._async_dispatch_alerts(fresh, source_only=source_only)
    assert not _sent(c)
    assert reg.async_get_issue(DOMAIN, issue_id) is None
    freezer.tick(1)
    c._emit_alert.return_value = _AlertDelivery(failed=frozenset({"persistent"}))
    await c._async_dispatch_alerts(fresh, source_only=source_only)
    assert len(_sent(c)) == 1
    assert reg.async_get_issue(DOMAIN, issue_id) is not None
    assert "source_stale" in c._alert_retries

    # Mute during the same confirmed outage (including frozen ticks and queued retries).
    c.options[key] = False
    freezer.tick(120)
    await c._async_dispatch_alerts(fresh, source_only=source_only)
    assert len(_sent(c)) == 1
    assert reg.async_get_issue(DOMAIN, issue_id) is None
    assert _is_source_stale(fresh, c)
    freezer.tick(3700)
    await c._async_dispatch_alerts(fresh, source_only=source_only)
    assert len(_sent(c)) == 1
    assert reg.async_get_issue(DOMAIN, issue_id) is None

    # Re-enabling restores outage notifications; recovery clears the Repair.
    c.options[key] = True
    c._emit_alert.return_value = _AlertDelivery(succeeded=True)
    freezer.tick(3700)
    await c._async_dispatch_alerts(fresh, source_only=source_only)
    assert len(_sent(c)) == 2
    assert reg.async_get_issue(DOMAIN, issue_id) is not None
    hass.states.async_set(PRIMARY, "20")
    await c._async_dispatch_alerts(_snap((PRIMARY,)), source_only=source_only)
    assert reg.async_get_issue(DOMAIN, issue_id) is None
    assert not _is_source_stale(_snap((PRIMARY,)), c)


async def test_cold_unobserved_repair_kept_unless_explicit_muted(hass):
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    reg = ir.async_get(hass)
    issue_id = f"source_stale_{entry.entry_id}"
    sync_source_stale_repair(hass, entry.entry_id, outage=True, has_observation=False, options={})
    assert reg.async_get_issue(DOMAIN, issue_id) is not None
    sync_source_stale_repair(hass, entry.entry_id, outage=False, has_observation=False, options={})
    assert reg.async_get_issue(DOMAIN, issue_id) is not None
    sync_source_stale_repair(hass, entry.entry_id, outage=False, has_observation=False,
                             options={"alert_enabled_source_stale": False})
    assert reg.async_get_issue(DOMAIN, issue_id) is None


async def test_source_repair_registry_failure_never_blocks_alert_dispatch(hass, freezer):
    c = _coord(hass)
    c.entry = MockConfigEntry(domain=DOMAIN)
    c.entry.add_to_hass(hass)
    hass.states.async_set(PRIMARY, "20")
    await c._async_dispatch_alerts(_snap((PRIMARY,)), source_only=True)
    hass.states.async_set(PRIMARY, STATE_UNAVAILABLE)
    freezer.tick(121)
    with patch.object(ir, "async_create_issue", side_effect=RuntimeError("registry failed")):
        await c._async_dispatch_alerts(DataSnapshot(last_success_ts=1, source_entity_ids=(PRIMARY,)), source_only=True)
    assert len(_sent(c)) == 1


async def test_real_options_flow_mutes_new_coordinator(hass, freezer):
    """The UI saves False, and the next coordinator configuration respects it."""
    entry = MockConfigEntry(domain=DOMAIN, data={"source_sensor": PRIMARY, "model": "epra12eav3"})
    entry.add_to_hass(hass)
    manager = hass.config_entries.options
    result = await manager.async_init(entry.entry_id)
    result = await manager.async_configure(result["flow_id"], user_input={"next_step_id": "notifications"})
    result = await manager.async_configure(result["flow_id"], user_input={"next_step_id": "notifications_enabled"})
    assert result["step_id"] == "notifications_enabled"
    result = await manager.async_configure(result["flow_id"], user_input={"alert_enabled_source_stale": False})
    assert result["type"] == "create_entry"
    assert entry.options["alert_enabled_source_stale"] is False
    c = _coord(hass)
    c.entry = entry
    c.options = dict(entry.options)
    hass.states.async_set(PRIMARY, "20")
    await c._async_dispatch_alerts(_snap((PRIMARY,)), source_only=True)
    hass.states.async_set(PRIMARY, STATE_UNAVAILABLE)
    freezer.tick(121)
    snap = DataSnapshot(source_entity_ids=(PRIMARY,), last_success_ts=1)
    await c._async_dispatch_alerts(snap, source_only=True)
    assert c._source_stale_alert(snap)
    assert not _sent(c)
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"source_stale_{entry.entry_id}") is None


async def test_p1p2_confirmed_outage_and_muting(hass, freezer):
    from tests.test_1160_p1p2_source_alert import _clock, _setup, _stage

    c, ids = _setup(hass)
    entry = c.entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    issue_id = f"source_stale_{entry.entry_id}"
    reg = ir.async_get(hass)
    _stage(hass, ids, "20")
    snap = DataSnapshot(last_success_ts=_clock(), source_entity_ids=tuple(ids))
    await c._async_dispatch_alerts(snap, source_only=True)
    freezer.tick(180)
    await c._async_dispatch_alerts(snap, source_only=True)
    assert _is_source_stale(snap, c)
    assert reg.async_get_issue(DOMAIN, issue_id) is None
    _stage(hass, ids, STATE_UNAVAILABLE)
    freezer.tick(121)
    await c._async_dispatch_alerts(snap, source_only=True)
    assert len(_sent(c)) == 1
    assert reg.async_get_issue(DOMAIN, issue_id) is not None
    c.options["alert_enabled_source_stale"] = False
    await c._async_dispatch_alerts(snap, source_only=True)
    assert reg.async_get_issue(DOMAIN, issue_id) is None
    freezer.tick(3700)
    await c._async_dispatch_alerts(snap, source_only=True)
    assert len(_sent(c)) == 1
    assert _is_source_stale(snap, c)
