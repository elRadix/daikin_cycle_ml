"""Regression coverage for alert delivery, tests, and multi-entry isolation."""
from __future__ import annotations

import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.daikin_cycle_ml import coordinator as co
from custom_components.daikin_cycle_ml.engine.notification_engine import AlertSpec
from tests.test_coordinator_alerts import _bare_coord
from tests.test_47_emit_all_test_alerts import _bare as _test_coord


@pytest.mark.parametrize("capture", [False, True])
async def test_bulk_alert_test_respects_filters_unless_bypassed(capture):
    c = _test_coord({
        "alert_group_pendulum": False,
        "alert_group_cop_stooklijn": False,
        "quiet_hours_enabled": True,
        "quiet_hours_start": "00:00",
        "quiet_hours_end": "00:00",
    })
    c._last_alert_sent = {"source_stale": time.time()}
    c._boiler_kwargs_for_alerts = MagicMock(return_value={})
    # Fixed local midday. Quiet interval covering 23h avoids the ambiguous
    # identical-endpoint option and a wall-clock dependency.
    c.options["quiet_hours_end"] = "23:00"
    from unittest.mock import patch
    with patch.object(time, "time", return_value=time.mktime((2025, 6, 14, 12, 0, 0, 0, 0, -1))):
        await c.async_emit_test_alert("all_alerts", ignore_filters=capture)
        out = {call.args[0].alert_type for call in c._emit_alert.await_args_list}
        assert "source_stale" in out      # critical quiet-hours exception
        for alert in ("pendulum_hourly", "short_run", "cop_low", "stooklijn_advies"):
            assert (alert in out) is capture
        for alert in ("cop_low", "stooklijn_advies"):
            msg = await c.async_emit_test_alert(alert, ignore_filters=capture)
            assert msg.startswith("[filtered]") is not capture
    assert set(c._last_alert_sent) == {"source_stale"}


@pytest.mark.parametrize("persistent,notify", [(False, False), (False, True), (True, True)])
async def test_standalone_alerts_honor_persistent_notification_setting(persistent, notify):
    options = {"persistent_enabled": persistent}
    if notify:
        options["notify_service"] = "notify.test"
    c = _bare_coord(options)
    c._resolve_cop_sample_mode = lambda: "heating"
    c._dispatch_notify = AsyncMock(return_value=True)
    c._alert_store = None
    await c._maybe_notify_cop_low(time.time(), {"cop": 1.0, "samples_today": 50})
    await c._maybe_notify_stooklijn(time.time(), {
        "state": "lower_lwt", "step_c": 2, "betrouwbaarheid": 0.99,
        "besparing_cop_pct": 12, "comfort_impact": 0.0, "samples": 50,
    })
    assert c.hass.services.async_call.await_count == 2 * persistent
    assert c._dispatch_notify.await_count == 2 * notify


async def test_alert_state_and_dashboard_ids_are_entry_scoped(monkeypatch):
    from homeassistant.helpers import storage
    saved = {}

    class Store:
        def __init__(self, _hass, _version, key):
            self.key = key
        async def async_load(self):
            return saved.get(self.key)
        async def async_save(self, payload):
            saved[self.key] = payload

    monkeypatch.setattr(storage, "Store", Store)

    def coordinators():
        a, b = _bare_coord(), _bare_coord()
        a.entry = SimpleNamespace(entry_id="a", title="Upstairs")
        b.entry = SimpleNamespace(entry_id="b", title="Downstairs")
        for c in (a, b):
            c.hass.config_entries.async_entries.return_value = [a.entry, b.entry]
        return a, b

    a, b = coordinators()
    for c, key in [(b, "source_stale"), (a, "short_run")]:
        await c.async_setup_alert_persistence()
        c._last_alert_sent = {key: 100.0}
        await c._async_persist_last_alert_sent()
    a2, b2 = coordinators()
    await a2.async_setup_alert_persistence()
    await b2.async_setup_alert_persistence()
    assert a2._last_alert_sent == {"short_run": 100.0}
    assert b2._last_alert_sent == {"source_stale": 100.0}
    alert = AlertSpec("short_run", "warning", "test", "short_run", "short_run", True)
    await a2._emit_alert(alert)
    await b2._emit_alert(alert)
    a_payload, b_payload = [
        c.hass.services.async_call.await_args.args[2] for c in (a2, b2)
    ]
    assert a_payload["notification_id"] != b_payload["notification_id"]
    assert "Upstairs" in a_payload["title"]
    assert "Downstairs" in b_payload["title"]


@pytest.mark.parametrize(
    "source_type", [co.SOURCE_TYPE_MONOLITHIC, co.SOURCE_TYPE_INDIVIDUAL, co.SOURCE_TYPE_AUTO],
)
async def test_removed_source_dispatches_stale_alert_and_recovers(hass, monkeypatch, source_type):
    from custom_components.daikin_cycle_ml.binary_sensor import _is_source_stale
    from tests.test_v2_ha_lifecycle_e2e import (
        _make_entry, _patch_platforms, _set_mono_state, _set_v2_entities, _teardown,
    )

    _patch_platforms(hass)
    entry = _make_entry(hass, f"outage_{source_type}", source_type)
    c = co.DaikinCycleMLCoordinator(hass, entry)
    c._emit_alert = AsyncMock(return_value=co._AlertDelivery(succeeded=True))
    source_fixture = _set_v2_entities if source_type == co.SOURCE_TYPE_INDIVIDUAL else _set_mono_state
    await c._async_update_data()  # No notification before a source is ever seen.
    c._emit_alert.assert_not_awaited()
    before = set(hass.states.async_entity_ids())
    source_fixture(hass)
    source_ids = set(hass.states.async_entity_ids()) - before
    for _ in range(4):
        c.data = await c._async_update_data()
    healthy = c.data
    assert healthy.last_success_ts > 0
    assert not _is_source_stale(healthy, c)
    assert c.detector.state == "running"
    detector_before = c.detector.snapshot()
    c._emit_alert.reset_mock()

    for entity_id in source_ids:
        hass.states.async_remove(entity_id)
    with monkeypatch.context() as patch:
        now = [healthy.last_success_ts + 125.0]
        patch.setattr(time, "time", lambda: now[0])
        outage_clock = MagicMock(wraps=time)
        outage_clock.monotonic.side_effect = lambda: now[0]
        patch.setattr(co, "time", outage_clock)
        c.data = await c._async_update_data()
        assert c.data.last_success_ts == healthy.last_success_ts
        assert c.data.state == "running"
        assert c.detector.snapshot() == detector_before
        assert c._last_runtime_tick_ts == c.data.last_sample_ts
        assert _is_source_stale(c.data, c)
        c._emit_alert.assert_not_awaited()
        now[0] += 120
        c.data = await c._async_update_data()
        c._emit_alert.assert_not_awaited()
        now[0] += 1
        c.data = await c._async_update_data()
        assert [call.args[0].alert_type for call in c._emit_alert.await_args_list] == ["source_stale"]

    source_fixture(hass)
    c.data = await c._async_update_data()
    assert c.data.last_success_ts >= healthy.last_success_ts
    assert not _is_source_stale(c.data, c)
    assert c.detector.state == "running"
    assert c._emit_alert.await_count == 1
    await _teardown(hass, entry)



@pytest.mark.parametrize("persistent", [False, True])
async def test_failed_short_run_notification_remains_retryable(monkeypatch, persistent):
    clock = time.time()
    now = [clock]
    monkeypatch.setattr(time, "time", lambda: now[0])
    c = _bare_coord({
        "persistent_enabled": persistent, "notify_service": "notify.test",
    })
    c._alert_store = None
    c._dispatch_notify = AsyncMock(side_effect=[False, True])
    c.db = SimpleNamespace(async_insert_alert=AsyncMock())
    c._rollups_7d_ts = clock
    c.store.add_cycle({"start_ts": clock - 300, "end_ts": clock, "duration_s": 300, "mode": "heating"})

    await c._async_dispatch_alerts(co.DataSnapshot())
    assert ("short_run" in c._last_alert_sent) is persistent
    assert (getattr(c, "_short_run_alerted_key", None) is not None) is persistent
    assert c.db.async_insert_alert.await_count == 1
    assert c._dispatch_notify.await_count == 1
    assert c.hass.services.async_call.await_count == persistent

    # No attempt before the backoff. Only the failed channel is retried.
    now[0] += 5.0
    await c._async_dispatch_alerts(co.DataSnapshot())
    assert c._dispatch_notify.await_count == 1
    now[0] += 60.0
    await c._async_dispatch_alerts(co.DataSnapshot())
    assert c._dispatch_notify.await_count == 2
    assert c.hass.services.async_call.await_count == persistent
    assert c.db.async_insert_alert.await_count == 1
    assert c._short_run_alerted_key == clock - 300
    assert "short_run" in c._last_alert_sent

    await c._async_dispatch_alerts(co.DataSnapshot())
    assert c._dispatch_notify.await_count == 2
    assert c.db.async_insert_alert.await_count == 1


async def test_failed_dashboard_retry_does_not_duplicate_notify(monkeypatch):
    clock = time.time()
    now = [clock]
    monkeypatch.setattr(time, "time", lambda: now[0])
    c = _bare_coord({"notify_service": "notify.test"})
    c._rollups_7d_ts = clock
    c._dispatch_notify = AsyncMock(return_value=True)
    c.hass.services.async_call.side_effect = [RuntimeError("dashboard unavailable"), None]
    c.db = SimpleNamespace(async_insert_alert=AsyncMock())
    c.store.add_cycle({"start_ts": clock - 300, "end_ts": clock, "duration_s": 300, "mode": "heating"})
    await c._async_dispatch_alerts(co.DataSnapshot())
    now[0] += 60
    await c._async_dispatch_alerts(co.DataSnapshot())

    assert c._last_alert_sent["short_run"] == clock
    assert c.hass.services.async_call.await_count == 2
    assert c._dispatch_notify.await_count == 1
    assert c.db.async_insert_alert.await_count == 1


@pytest.mark.parametrize("configured", [False, True])
async def test_undeliverable_short_run_has_one_record_and_bounded_attempts(monkeypatch, configured):
    clock = time.time()
    now = [clock]
    monkeypatch.setattr(time, "time", lambda: now[0])
    options = {"persistent_enabled": False, "alert_agg_short_run_min": 0}
    if configured:
        options["notify_service"] = "notify.test"
    c = _bare_coord(options)
    c._refresh_7d_rollups = AsyncMock()
    c._dispatch_notify = AsyncMock(return_value=False)
    c.db = SimpleNamespace(async_insert_alert=AsyncMock())
    c.store.add_cycle({"start_ts": clock - 300, "end_ts": clock, "duration_s": 300, "mode": "heating"})
    for delay in (0, 60, 120, 60, 120, 900):
        now[0] += delay
        await c._async_dispatch_alerts(co.DataSnapshot())

    assert c._dispatch_notify.await_count == (3 if configured else 0)
    assert c.db.async_insert_alert.await_count == 1
    assert "short_run" not in c._last_alert_sent

    c.store.add_cycle({"start_ts": now[0] - 300, "end_ts": now[0], "duration_s": 300, "mode": "heating"})
    await c._async_dispatch_alerts(co.DataSnapshot())
    assert c.db.async_insert_alert.await_count == 2


async def test_retry_uses_only_original_enabled_channel_and_filters(monkeypatch):
    clock = time.time()
    now = [clock]
    monkeypatch.setattr(time, "time", lambda: now[0])
    c = _bare_coord({"persistent_enabled": False, "notify_service": "notify.original"})
    c._refresh_7d_rollups = AsyncMock()
    c._dispatch_notify = AsyncMock(return_value=False)
    c.store.add_cycle({"start_ts": clock - 300, "end_ts": clock, "duration_s": 300, "mode": "heating"})
    await c._async_dispatch_alerts(co.DataSnapshot())

    c.options["notify_service"] = "notify.replacement"
    now[0] += 60
    await c._async_dispatch_alerts(co.DataSnapshot())
    assert "short_run" not in c._last_alert_sent
    c._dispatch_notify.assert_awaited_once()

    # Start another event after the retry cooldown, then disable its group.
    now[0] += 901
    c.store.add_cycle({"start_ts": now[0] - 300, "end_ts": now[0], "duration_s": 300, "mode": "heating"})
    await c._async_dispatch_alerts(co.DataSnapshot())
    assert c._dispatch_notify.await_count == 2
    c.options["alert_group_short_cycle"] = False
    now[0] += 61
    await c._async_dispatch_alerts(co.DataSnapshot())
    assert c._dispatch_notify.await_count == 2


async def test_short_off_retry_preserves_original_pause_key(monkeypatch):
    clock = time.time()
    now = [clock]
    monkeypatch.setattr(time, "time", lambda: now[0])
    c = _bare_coord({"persistent_enabled": False, "notify_service": "notify.test", "short_run_threshold_min": 1})
    c._rollups_7d_ts = clock
    c._dispatch_notify = AsyncMock(side_effect=[False, True])
    c.store.add_cycle({
        "start_ts": clock - 300, "end_ts": clock, "duration_s": 300,
        "mode": "heating", "off_s": 30,
    })
    await c._async_dispatch_alerts(co.DataSnapshot())
    assert getattr(c, "_short_off_alerted_key", None) is None
    now[0] += 60
    await c._async_dispatch_alerts(co.DataSnapshot())
    assert c._short_off_alerted_key == clock - 300
    assert c._dispatch_notify.await_count == 2


async def test_outage_cancels_stale_retry_on_recovery_without_retrying_other_alerts(monkeypatch):
    clock = time.time()
    now = [clock]
    monkeypatch.setattr(time, "time", lambda: now[0])
    c = _bare_coord({"persistent_enabled": False, "notify_service": "notify.test"})
    c.source_entity = "sensor.test"
    online = MagicMock(state="Online")
    c.hass.states.get.return_value = online
    c._rollups_7d_ts = clock
    c._dispatch_notify = AsyncMock(return_value=False)
    c.store.add_cycle({"start_ts": clock - 300, "end_ts": clock, "duration_s": 300, "mode": "heating"})
    source_ids = (c.source_entity,)
    await c._async_dispatch_alerts(co.DataSnapshot(last_success_ts=clock, source_entity_ids=source_ids))
    c.hass.states.get.return_value = None
    outage_clock = MagicMock(wraps=time)
    outage_clock.monotonic.side_effect = lambda: now[0]
    monkeypatch.setattr(co, "time", outage_clock)
    now[0] += 1
    await c._async_dispatch_alerts(co.DataSnapshot(last_success_ts=clock), source_only=True)
    assert c._dispatch_notify.await_count == 1  # No outage before the observation window.
    now[0] += 121
    await c._async_dispatch_alerts(co.DataSnapshot(last_success_ts=clock), source_only=True)
    assert c._dispatch_notify.await_count == 2  # initial short run + initial stale only

    now[0] += 60
    c.hass.states.get.return_value = online
    await c._async_dispatch_alerts(co.DataSnapshot(last_success_ts=now[0], source_entity_ids=source_ids))
    assert "source_stale" not in c._alert_retries
    assert c._dispatch_notify.await_count == 3  # short run retry only, no stale notification
