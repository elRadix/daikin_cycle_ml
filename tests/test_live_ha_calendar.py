"""Regression coverage for HA-local compressor telemetry and rolling starts."""
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml import sensor
from custom_components.daikin_cycle_ml.storage.store import CycleStore

BRUSSELS = ZoneInfo("Europe/Brussels")


@pytest.mark.parametrize("month, day", [(12, 22), (3, 29), (10, 25)])
@pytest.mark.parametrize("running", [False, True])
def test_compressor_today_and_rolling_across_ha_midnight(monkeypatch, month, day, running):
    now = datetime(2026, month, day, 0, 15, tzinfo=BRUSSELS).timestamp()
    monkeypatch.setattr(sensor, "_now", lambda: now)
    monkeypatch.setattr(sensor, "_attrs_source_health", lambda *_args: {"is_stale": False})

    def day_at(ts):
        return datetime.fromtimestamp(ts, BRUSSELS).date().isoformat()

    store = CycleStore(day_at=day_at)
    c = SimpleNamespace(
        hass=SimpleNamespace(config=SimpleNamespace(time_zone="Europe/Brussels")),
        store=store,
        detector=SimpleNamespace(_continued=False),
    )
    start = now - 1800
    s = SimpleNamespace(
        state="running" if running else "idle",
        cycle_start_ts=start if running else 0,
        attrs={"Stats: Compressor run today (min)": 600, "Stats: Compressor starts today": 45},
        mode="heating",
        report_hold=False,
    )
    if not running:
        store.add_cycle({"start_ts": start, "end_ts": now - 1200, "mode": "heating", "duration_s": 600})
    assert sensor._value_runtime_compressor_today_s(s, c) == (900 if running else 0)
    assert sensor._value_duty_cycle_today_pct(s, c) == (100.0 if running else 0.0)
    attrs = sensor._attrs_compressor_starts_today(s, c)
    assert attrs["native_count"] is None
    assert attrs["computed_count"] == 0
    assert attrs["computed_starts_last_hour"] == 1
    assert attrs["starts_last_hour"] == 1
    s.attrs = {"Stats: Compressor starts last hour": 0}
    attrs = sensor._attrs_compressor_starts_today(s, c)
    assert attrs["computed_starts_last_hour"] == 1
    assert attrs["starts_last_hour"] == 0
    assert attrs["starts_last_hour_source"] == "native"


@pytest.mark.parametrize("month, day, elapsed_hours", [(3, 29, 3), (10, 25, 5)])
def test_compressor_midnight_uses_elapsed_seconds_across_dst(month, day, elapsed_hours):
    now = datetime(2026, month, day, 4, tzinfo=BRUSSELS).timestamp()
    c = SimpleNamespace(hass=SimpleNamespace(config=SimpleNamespace(time_zone="Europe/Brussels")))
    assert now - sensor._local_midnight(now, c) == elapsed_hours * 3600


def test_rolling_scan_unavailable_store_does_not_invent_a_start(monkeypatch):
    monkeypatch.setattr(sensor, "_attrs_source_health", lambda *_args: {"is_stale": False})
    from unittest.mock import Mock

    now = datetime(2026, 12, 22, 0, 15, tzinfo=BRUSSELS).timestamp()
    monkeypatch.setattr(sensor, "_now", lambda: now)
    c = SimpleNamespace(
        hass=SimpleNamespace(config=SimpleNamespace(time_zone="Europe/Brussels")),
        store=SimpleNamespace(cycles_today=lambda _now: [], cycles=Mock(side_effect=RuntimeError)),
    )
    s = SimpleNamespace(state="idle", cycle_start_ts=0, attrs={}, report_hold=False)
    assert sensor._attrs_compressor_starts_today(s, c)["computed_starts_last_hour"] == 0
    c.store.cycles.assert_called_once()


@pytest.mark.parametrize(("hour", "minute", "second", "ahead"), [(12, 0, 0, 61), (23, 59, 50, 30)])
def test_running_start_does_not_bypass_today_boundary_or_tolerance(monkeypatch, hour, minute, second, ahead):
    monkeypatch.setattr(sensor, "_attrs_source_health", lambda *_args: {"is_stale": False})
    now = datetime(2026, 12, 22, hour, minute, second, tzinfo=BRUSSELS).timestamp()
    monkeypatch.setattr(sensor, "_now", lambda: now)
    c = SimpleNamespace(
        hass=SimpleNamespace(config=SimpleNamespace(time_zone="Europe/Brussels")),
        store=CycleStore(),
    )
    s = SimpleNamespace(state="running", cycle_start_ts=now + ahead, attrs={}, mode="heating", report_hold=False)
    assert sensor._attrs_compressor_starts_today(s, c)["computed_count"] == 0
