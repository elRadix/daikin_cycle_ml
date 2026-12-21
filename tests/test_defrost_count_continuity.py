"""Defrost edge continuity through a calendar rollover and runtime persistence."""
from __future__ import annotations

from datetime import datetime
import time
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml.const import ATTR_DEFROST_OPERATION
from custom_components.daikin_cycle_ml.coordinator import DEFROST_GAP_S
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from tests.test_v2_counters_e2e import _bare_counter_coord


def _sample(coord, state, now):
    coord._maybe_reset_daily_accumulators(now)
    coord._tick_buh_and_defrost({ATTR_DEFROST_OPERATION: state}, now)
    return coord.runtime_snapshot


@pytest.mark.parametrize("first_delay", [0.0, 20.0])
def test_one_start_when_defrost_crosses_midnight(first_delay):
    # A naive datetime deliberately follows the host calendar, as does a
    # coordinator with no HA timezone. This regression also applies to main.
    midnight = datetime(2026, 12, 20).timestamp()
    coord = _bare_counter_coord()
    coord._last_runtime_tick_ts = midnight - 90
    assert _sample(coord, True, midnight - 60)["defrost_count"] == 1
    old = _sample(coord, True, midnight - 20)
    assert old["defrost_duration_s"] == 40
    first = midnight + first_delay
    continued = _sample(coord, True, first)
    assert continued["defrost_count"] == 0
    assert continued["last_defrost_ts"] == midnight - 60
    assert continued["defrost_duration_s"] == 0
    stopped = _sample(coord, False, first + 30)
    assert stopped["defrost_count"] == 0
    assert stopped["defrost_duration_s"] == 30
    assert _sample(coord, True, first + 60)["defrost_count"] == 1


@pytest.mark.parametrize(("gap", "starts"), [
    (DEFROST_GAP_S, 0), (DEFROST_GAP_S + 1, 1),
])
def test_missing_midnight_reports_respect_existing_gap_limit(gap, starts):
    midnight = datetime(2026, 12, 20).timestamp()
    coord = _bare_counter_coord()
    coord._last_runtime_tick_ts = midnight - 90
    last = midnight - 30
    assert _sample(coord, True, last)["defrost_count"] == 1
    assert _sample(coord, "unavailable", midnight)["defrost_duration_s"] == 0
    recovered = _sample(coord, True, last + gap)
    assert recovered["defrost_count"] == starts
    assert recovered["defrost_duration_s"] == 0


@pytest.mark.parametrize("fresh", [True, False])
async def test_defrost_continuity_through_actual_runtime_db(tmp_path, monkeypatch, fresh):
    start = datetime(2026, 12, 20, 12).timestamp()
    newest = start + DEFROST_GAP_S
    recovered = newest + (30 if fresh else DEFROST_GAP_S + 1)
    monkeypatch.setattr("custom_components.daikin_cycle_ml.coordinator.time.time", lambda: recovered)
    path = str(tmp_path / "cycles.db")
    writer = CycleDB(path)
    await writer.async_open()
    await writer.async_initialize()
    try:
        coord = _bare_counter_coord()
        coord.db = writer
        coord._last_runtime_tick_ts = start - 30
        for now in range(int(start), int(newest) + 1, 30):
            assert _sample(coord, True, now)["defrost_count"] == 1
        await coord._persist_runtime_acc()
    finally:
        await writer.async_close()

    reader = CycleDB(path)
    await reader.async_open()
    try:
        coord = _bare_counter_coord()
        coord.db = reader
        coord._last_runtime_tick_ts = recovered - 30
        assert await coord._restore_runtime_acc()
        current = _sample(coord, True, recovered)
        assert current["defrost_count"] == (1 if fresh else 2)
        assert current["defrost_duration_s"] == newest - start
        assert current["last_defrost_ts"] == (start if fresh else recovered)
        assert _sample(coord, False, recovered + 30)["defrost_duration_s"] == newest - start + 30
        await coord._persist_runtime_acc()
        history = await reader.async_runtime_events_by_day()
        assert history["2026-12-20"]["defrost_events"] == (1 if fresh else 2)
    finally:
        await reader.async_close()


@pytest.mark.parametrize(("evidence", "starts"), [
    ("fresh", 0), ("ha_local", 0), ("stale", 1), ("previous_off", 1), ("first_off", 1),
    ("today", 2), ("missing", 1), ("malformed", 1), ("wrong_day", 1),
    ("outside_day", 1), ("future", 1), ("outside_window", 1),
])
async def test_restart_across_midnight_uses_only_fresh_observed_edge(
    tmp_path, monkeypatch, hass, evidence, starts,
):
    from zoneinfo import ZoneInfo

    zone = "Pacific/Auckland" if evidence == "ha_local" else None
    midnight = datetime(2026, 12, 20, tzinfo=ZoneInfo(zone) if zone else None).timestamp()
    if zone:
        hass.config.time_zone = zone
    last_on = midnight - (300 if evidence == "stale" else 20)
    recovered = midnight + (301 if evidence == "outside_window" else 10)
    monkeypatch.setattr("custom_components.daikin_cycle_ml.coordinator.time.time", lambda: recovered)
    path = str(tmp_path / "rollover.db")
    writer = CycleDB(path)
    await writer.async_open()
    await writer.async_initialize()
    try:
        coord = _bare_counter_coord()
        coord.hass = hass if zone else None
        coord.db = writer
        coord._last_runtime_tick_ts = last_on - 60
        _sample(coord, True, last_on - 30)
        previous = _sample(coord, True, last_on)
        yesterday = coord._runtime_day_key
        assert previous["defrost_count"] == 1
        assert previous["defrost_duration_s"] == 30
        if evidence == "previous_off":
            _sample(coord, False, last_on + 5)
        if evidence != "missing":
            await coord._persist_runtime_acc()
        if evidence in {"malformed", "wrong_day", "outside_day", "future"}:
            previous_payload = await writer.async_get_model_state(f"runtime_acc.{yesterday}")
            if evidence == "wrong_day":
                previous_payload["day"] = "1900-01-01"
            elif evidence == "outside_day":
                previous_payload["defrost_on_ts"] = midnight + 1
            elif evidence == "future":
                previous_payload["defrost_on_ts"] = recovered + 1
            else:
                previous_payload["defrost_on_ts"] = "not-a-timestamp"
            await writer.async_set_model_state(f"runtime_acc.{yesterday}", previous_payload)
        if evidence == "today":
            today_coord = _bare_counter_coord()
            today_coord.db = writer
            today_coord._last_runtime_tick_ts = midnight - 10
            _sample(today_coord, True, midnight + 1)
            _sample(today_coord, False, midnight + 5)
            await today_coord._persist_runtime_acc()
    finally:
        await writer.async_close()

    reader = CycleDB(path)
    await reader.async_open()
    try:
        coord = _bare_counter_coord()
        coord.hass = hass if zone else None
        coord.db = reader
        coord._last_runtime_tick_ts = 0.0  # real coordinator's first sensor poll
        await coord._restore_runtime_acc()
        state = evidence != "first_off"
        initial = _sample(coord, state, recovered)
        assert initial["defrost_count"] == (1 if evidence == "today" else 0)
        subsequent = _sample(coord, True, recovered + 30)
        assert subsequent["defrost_count"] == starts
        assert subsequent["defrost_duration_s"] == (
            30 if evidence in {"fresh", "ha_local"} else 4 if evidence == "today" else 0
        )
        await coord._persist_runtime_acc()
        history = await reader.async_runtime_events_by_day()
        assert history["2026-12-20"]["defrost_events"] == starts
        if evidence != "missing":
            assert history[yesterday]["defrost_events"] == 1
    finally:
        await reader.async_close()


def test_zero_or_backward_tick_cannot_replace_live_defrost_edge():
    coord = _bare_counter_coord()
    begin = datetime(2026, 12, 20, 12).timestamp()
    coord._last_runtime_tick_ts = begin - 30
    assert _sample(coord, True, begin)["defrost_count"] == 1
    assert _sample(coord, False, begin)["prev_defrost"] is True
    assert _sample(coord, False, begin - 1)["prev_defrost"] is True


# #1452 (ported from main): a fresh legacy defrost edge at the HA-calendar cutover.
@pytest.fixture
def utc_host(monkeypatch):
    try:
        with monkeypatch.context() as scoped:
            scoped.setenv("TZ", "UTC")
            time.tzset()
            yield
    finally:
        time.tzset()


async def test_upgrade_fresh_legacy_on_after_ha_midnight(tmp_path, monkeypatch, utc_host):
    zone = ZoneInfo("Europe/Brussels")
    midnight = datetime(2026, 12, 21, tzinfo=zone).timestamp()
    last_on, now = midnight + 90, midnight + 120
    monkeypatch.setattr("custom_components.daikin_cycle_ml.coordinator.time.time", lambda: now)
    path = str(tmp_path / "legacy-calendar.db")
    writer = CycleDB(path)
    await writer.async_open()
    await writer.async_initialize()
    try:
        # Legacy runtime payload used the UTC host date, not the HA date.
        await writer.async_set_model_state("runtime_acc.2026-12-20", {
            "day": "2026-12-20", "prev_defrost": True,
            "defrost_start_ts": last_on, "defrost_count": 1,
        })
    finally:
        await writer.async_close()
    reader = CycleDB(path, report_tz=zone)
    await reader.async_open()
    try:
        coord = _bare_counter_coord()
        coord.db = reader
        coord.hass = SimpleNamespace(states={}, config=SimpleNamespace(time_zone="Europe/Brussels"))
        coord._last_runtime_tick_ts = 0.0
        await coord._restore_runtime_acc()
        _sample(coord, True, now)
        subsequent = _sample(coord, True, now + 30)
        assert subsequent["defrost_count"] == 0
    finally:
        await reader.async_close()
