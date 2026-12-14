"""Quiet hours use the configured HA wall clock, not the process clock."""
from datetime import datetime
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml.blueprint_support import async_notify
from custom_components.daikin_cycle_ml.coordinator import DataSnapshot
from custom_components.daikin_cycle_ml.engine.notification_engine import _in_quiet_hours
from tests.test_coordinator_alerts import _bare_coord


@pytest.mark.parametrize(("instant", "allowed"), [
    ("2026-12-14T20:59:59+00:00", True),
    ("2026-12-14T21:00:00+00:00", False),
    ("2026-12-14T21:30:00+00:00", False),
    ("2026-12-15T05:59:59+00:00", False),
    ("2026-12-15T06:00:00+00:00", True),
    ("2026-12-15T06:30:00+00:00", True),
    ("2026-07-14T20:00:00+00:00", False),
])
async def test_dispatch_and_blueprint_use_same_configured_timezone(monkeypatch, instant, allowed):
    stamp = datetime.fromisoformat(instant).timestamp()
    monkeypatch.setattr(time, "time", lambda: stamp)
    monkeypatch.setattr(time, "localtime", time.gmtime)  # process clock in UTC
    c = _bare_coord(dict(
        quiet_hours_enabled=True, quiet_hours_start="22:00", quiet_hours_end="07:00",
        persistent_enabled=False, notify_service="notify.synthetic",
    ))
    c.hass.config = SimpleNamespace(time_zone="Europe/Brussels")
    c._rollups_7d_ts = stamp
    c._alert_binary_states = lambda snap: {"pendulum_hourly": True, "source_stale": True}
    c._build_alert_context = lambda snap: {}
    c._boiler_kwargs_for_alerts = lambda: {}
    c._dispatch_notify = AsyncMock(return_value=True)
    c._record_detected_alert = AsyncMock()
    c._mark_alert_handoff = lambda *_: None
    c._emit_alert = AsyncMock(return_value=SimpleNamespace(succeeded=True, failed=False))

    await c._async_dispatch_alerts(DataSnapshot())
    alerts = {a.args[0].alert_type for a in c._emit_alert.await_args_list}
    assert "source_stale" in alerts
    assert ("pendulum_hourly" in alerts) is allowed
    assert (await async_notify(c.hass, c, {"message": "Synthetic"}))["sent"] is allowed
    assert (await async_notify(c.hass, c, {"message": "Synthetic", "respect_quiet_hours": False}))["sent"]


@pytest.mark.parametrize(("instant", "quiet"), [
    ("2026-10-25T00:30:00+00:00", True),  # first 02:30
    ("2026-10-25T01:30:00+00:00", True),  # repeated 02:30
    ("2026-03-29T00:59:59+00:00", False),  # immediately before skipped hour
    ("2026-03-29T01:00:00+00:00", False),  # jumps directly to boundary 03:00
])
def test_quiet_window_across_dst_changes(instant, quiet):
    stamp = datetime.fromisoformat(instant).timestamp()
    assert _in_quiet_hours(stamp, (2, 0), (3, 0), zone=ZoneInfo("Europe/Brussels")) is quiet


@pytest.mark.parametrize(("instant", "allowed"), [
    ("2026-12-14T21:30:00+00:00", False),
    ("2026-12-15T06:30:00+00:00", True),
])
async def test_standalone_filtered_test_and_retry_use_ha_clock(monkeypatch, instant, allowed):
    from custom_components.daikin_cycle_ml.coordinator import _AlertDelivery, _AlertRetry
    from custom_components.daikin_cycle_ml.engine.notification_engine import AlertSpec

    now = datetime.fromisoformat(instant).timestamp()
    monkeypatch.setattr(time, "time", lambda: now)
    monkeypatch.setattr(time, "localtime", time.gmtime)  # process clock in UTC
    c = _bare_coord(dict(
        quiet_hours_enabled=True, quiet_hours_start="22:00", quiet_hours_end="07:00",
        persistent_enabled=False,
    ))
    c.hass.config = SimpleNamespace(time_zone="Europe/Brussels")
    c._emit_alert = AsyncMock(return_value=_AlertDelivery(succeeded=True))
    c._schedule_alert_save = lambda: None
    c._build_alert_context = lambda snap: {}
    await c._maybe_notify_cop_low(now, {"cop": 1.0, "samples_today": 100})
    await c._maybe_notify_stooklijn(now, {"state": "lower_lwt", "betrouwbaarheid": 1.0,
                                      "besparing_cop_pct": 12.0, "comfort_impact": -0.2})
    assert c._emit_alert.await_count == (2 if allowed else 0)

    c._emit_alert.reset_mock()
    await c.async_emit_test_alert("cop_low", ignore_filters=False)
    assert c._emit_alert.await_count == int(allowed)
    await c.async_emit_test_alert("cop_low", ignore_filters=True)
    assert c._emit_alert.await_count == int(allowed) + 1

    c._emit_alert.reset_mock()
    spec = AlertSpec("pendulum_hourly", "warning", "test", "synthetic", "synthetic", False)
    c._alert_retries = {"pendulum_hourly": _AlertRetry(
        spec, None, now - 61, now - 1, _AlertDelivery(failed=frozenset({"notify"})),
    )}
    await c._retry_alerts({}, now, False)
    assert c._emit_alert.await_count == int(allowed)
