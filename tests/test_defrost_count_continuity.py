"""Defrost edge continuity through a calendar rollover and runtime persistence."""
from __future__ import annotations

from datetime import datetime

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
