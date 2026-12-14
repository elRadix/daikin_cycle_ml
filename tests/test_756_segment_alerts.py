"""Monitoring distinguishes detector segments from physical stops."""
from unittest.mock import patch

import pytest

from custom_components.daikin_cycle_ml import binary_sensor, coordinator
from custom_components.daikin_cycle_ml.coordinator import DataSnapshot, score_and_count, short_off_pause_of
from custom_components.daikin_cycle_ml.engine.cycle_detector import CycleDetector
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from custom_components.daikin_cycle_ml.storage.store import CycleStore
from tests.test_419_quality_runtime import PW, _attrs, _off
from tests.test_coordinator_alerts import _bare_coord


@pytest.mark.parametrize("segment", [False, True])
@pytest.mark.parametrize("hydrated", [False, True])
async def test_real_detector_split_does_not_count_as_short_run(tmp_path, segment, hydrated):
    detector = CycleDetector({}, dhw_present=True)
    detector.update(_attrs(), now=1000.0, power_w=PW)
    if segment:
        detector.update(_attrs(dhw=True), now=1600.0, power_w=PW)
        heat = detector.update(_attrs(dhw=True), now=1660.0, power_w=PW)
    else:
        heat = detector.update(_off(), now=1660.0, power_w=0.0)
    assert heat is not None and heat["duration_s"] == 660
    store = CycleStore()
    score_and_count(heat, {}, store, 1660)
    assert store.get("short_runs_today") == int(not segment)
    if hydrated:
        db = CycleDB(tmp_path / "events.db")
        await db.async_initialize()
        try:
            assert await db.async_insert_cycle(heat)
            rows = await db.async_fetch_recent_cycles_for_hydration()
            assert rows[0]["is_run_segment"] == int(segment)
            assert store.hydrate_from_rows(rows) == 1
        finally:
            await db.async_close()
    else:
        store.add_cycle(heat)
    c = _bare_coord(store=store)
    snap = DataSnapshot(mode="heating")
    with patch.object(binary_sensor, "_now", return_value=1670), patch.object(
        coordinator.time, "time", return_value=1670,
    ):
        assert binary_sensor._is_short_run(snap, c) is not segment
        assert c._alert_binary_states(snap)["short_run"] is not segment
        if not segment:
            c._short_run_alerted_key = heat["start_ts"]
            assert c._alert_binary_states(snap)["short_run"] is False
    assert store.count_short_in_window_mode(1670, 3600, 1200, "heating") == int(not segment)
    assert len(store.short_runs_in_window_mode(1670, 3600, 1200, "heating")) == int(not segment)


@pytest.mark.parametrize("segment", [False, True])
def test_short_tail_is_not_evidence_of_a_short_run_before_a_pause(segment):
    earlier = {"start_ts": 1000., "end_ts": 8200., "duration_s": 7200., "mode": "dhw", "ended_by": "split"}
    tail = {"start_ts": 8200., "end_ts": 8440., "duration_s": 240., "mode": "heating", "continued": segment}
    follow = {"start_ts": 8560., "end_ts": 10360., "duration_s": 1800., "mode": "heating"}
    c = _bare_coord(store=CycleStore())
    for row in (earlier, tail, follow):
        score_and_count(row, {}, c.store, row["end_ts"])
        c.store.add_cycle(row)
    assert short_off_pause_of(c, DataSnapshot(mode="heating"), 10361) == (
        None if segment else {"off_s": 120., "key": 8560.}
    )
