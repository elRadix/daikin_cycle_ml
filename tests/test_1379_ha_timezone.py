"""#1379: Notifications, diagnostics windows and hmax days follow Home Assistant's
time zone, not the host clock (a Docker install without TZ runs on UTC).

Replay: host clock UTC, Home Assistant set to Europe/Brussels, 23:30 UTC on
19 December = 00:30 on 20 December in Brussels.
"""
from __future__ import annotations

import os
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from freezegun import freeze_time

from custom_components.daikin_cycle_ml.engine import model_profile as mp
from custom_components.daikin_cycle_ml.engine.notification_engine import (
    build_cop_low_message,
    build_status_message,
    build_stooklijn_message,
)
from homeassistant.util import dt as dt_util

ZONE = dt_util.get_time_zone("Europe/Brussels")
NOW_UTC = "2026-12-19 23:30:00"
DAY = 86400.0


@pytest.fixture(autouse=True)
def _host_on_utc(monkeypatch):
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    yield
    monkeypatch.delenv("TZ")
    time.tzset()
    os.environ.pop("TZ", None)


@freeze_time(NOW_UTC)
def test_status_message_uses_the_home_assistant_clock():
    msg = build_status_message({"state": "idle"}, language="en", emoji_enabled=False, zone=ZONE)
    assert "2026-12-20 00:30" in msg
    assert "2026-12-19 23:30" not in msg


@freeze_time("2026-12-19 22:30:00")
def test_status_greeting_follows_the_home_assistant_hour():
    from custom_components.daikin_cycle_ml.engine.status_report import GREETINGS

    msg = build_status_message({"state": "idle"}, language="en", emoji_enabled=False, zone=ZONE)
    assert msg.splitlines()[0].endswith(GREETINGS["en"]["night"][1])  # 23:30 in Brussels, 22:30 on the host


@freeze_time(NOW_UTC)
def test_stooklijn_and_cop_low_messages_use_the_home_assistant_clock():
    stook = build_stooklijn_message({"state": "behoud"}, language="en", emoji_enabled=False, zone=ZONE)
    cop = build_cop_low_message(2.1, 40, language="en", emoji_enabled=False, zone=ZONE)
    assert "2026-12-20 00:30" in stook
    assert "2026-12-20 00:30" in cop


@freeze_time(NOW_UTC)
async def test_coordinator_status_update_passes_the_home_assistant_zone():
    from tests.test_audit_runtime import _bare
    from unittest.mock import MagicMock

    c = _bare(options={"notify_emoji_enabled": False})
    c.hass.config.time_zone = "Europe/Brussels"
    st = MagicMock()
    st.counters_snapshot.return_value = {"cycles_today": 5}
    st.last_cycle.return_value = None
    c.store = st
    c.baseline.total_samples.return_value = 100
    c.baseline.modes.return_value = ["Heating"]
    msg = await c.async_emit_status_update()
    assert "2026-12-20 00:30" in msg


@freeze_time(NOW_UTC)
async def test_diagnostics_day_windows_use_the_home_assistant_day(tmp_path):
    from custom_components.daikin_cycle_ml.diagnostics import _reports_summary
    from custom_components.daikin_cycle_ml.storage import reports as rs
    from tests.test_508_period_reports_coordinator import _mk_db

    db = await _mk_db(tmp_path)
    try:
        await rs.upsert_days(db._require(), [
            ("2026-12-20", "all", {"indoor_mean": 21.0, "outdoor_mean": 2.0}, [], False),
        ])
        coord = SimpleNamespace(db=db, hass=SimpleNamespace(config=SimpleNamespace(time_zone="Europe/Brussels")))
        out = await _reports_summary(coord)
        assert [r["day"] for r in out["building_day_last7"]] == ["2026-12-20"]
        assert "2026-12-20" in [r["day"] for r in out["expect_last14"]]
    finally:
        await db.async_close()


async def test_hmax_days_are_counted_in_home_assistant_days():
    from tests.test_473_hmax_learning import _coord

    start = 1_797_978_600.0  # 2026-12-22 22:30 UTC = 23:30 Brussels
    # 30 samples at 22:30 and 23:30 UTC over two UTC days = three Brussels days
    rows = [(start + (i % 2) * 3600 + ((i // 2) % 2) * DAY + i, -7, 35, 9.4, 60, 0) for i in range(30)]
    assert len({time.strftime("%Y-%m-%d", time.gmtime(r[0])) for r in rows}) == 2
    db = SimpleNamespace(async_hmax_samples=AsyncMock(return_value=rows), async_set_model_state=AsyncMock())
    c = _coord(profile=mp.edit({}, "epra12eav3", fields={"rps_max": 60}))
    c.hass = SimpleNamespace(config=SimpleNamespace(time_zone="Europe/Brussels"))
    await c._refresh_hmax_learned(db)
    assert [b["days"] for b in c.hmax_learned["bands"]] == [3], c.hmax_learned


def test_kmeans_stale_alert_shows_last_ok_on_the_home_assistant_clock():
    from tests.test_build_alert_context import _bare_coord, _default_store_mock
    from custom_components.daikin_cycle_ml.coordinator import DataSnapshot

    c = _bare_coord(store=_default_store_mock())
    c.hass = SimpleNamespace(config=SimpleNamespace(time_zone="Europe/Brussels"))
    c._kmeans_stale = {"hours_since_ok": 26, "last_ok_ts": 1797723000.0}  # 2026-12-19 23:30 UTC
    ctx = c._build_alert_context(DataSnapshot())
    assert ctx["kmeans_retrain_stale"]["last_ok_ts"] == "2026-12-20 00:30"
