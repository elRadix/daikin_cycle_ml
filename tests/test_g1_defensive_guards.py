"""v1.14.0: defensive guards — bare coordinator fixtures + cycles_today."""

from datetime import UTC, datetime

from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator
from custom_components.daikin_cycle_ml.storage.store import CycleStore


def _bare():
    return object.__new__(DaikinCycleMLCoordinator)


def test_read_power_without_power_sensor_attr():
    c = _bare()
    assert c._read_power() is None


def test_read_power_w_without_power_sensor_attr():
    c = _bare()
    assert c._read_power_w() is None


def test_errors_total_class_default():
    assert DaikinCycleMLCoordinator._errors_total == 0


def _store_at_noon():
    s = CycleStore(day_at=lambda ts: datetime.fromtimestamp(ts, UTC).date().isoformat())
    now = datetime(2026, 12, 22, 12, tzinfo=UTC).timestamp()
    return s, now


def test_cycles_today_skips_future_start_ts():
    s, now = _store_at_noon()
    s.add_cycle(
        {
            "start_ts": now - 60,
            "end_ts": now,
            "duration_s": 60,
            "mode": "heating",
            "quality_score": 80,
        }
    )
    s.add_cycle(
        {
            "start_ts": now + 3600,
            "end_ts": now + 3660,
            "duration_s": 60,
            "mode": "heating",
            "quality_score": 80,
        }
    )
    today = s.cycles_today(now)
    assert [cycle["start_ts"] for cycle in today] == [now - 60]


def test_cycles_today_60s_tolerance():
    s, now = _store_at_noon()
    s.add_cycle(
        {
            "start_ts": now + 30,
            "end_ts": now + 90,
            "duration_s": 60,
            "mode": "heating",
            "quality_score": 80,
        }
    )
    today = s.cycles_today(now)
    assert [cycle["start_ts"] for cycle in today] == [now + 30]
    s.add_cycle({"start_ts": now + 60, "duration_s": 60, "mode": "heating"})
    s.add_cycle({"start_ts": now + 61, "duration_s": 60, "mode": "heating"})
    assert [cycle["start_ts"] for cycle in s.cycles_today(now)] == [now + 30, now + 60]


def test_cycles_today_non_numeric_start_ts_skipped():
    s, now = _store_at_noon()
    s.add_cycle({"start_ts": "invalid", "duration_s": 60, "mode": "heating"})
    s.add_cycle({"start_ts": None, "duration_s": 60, "mode": "heating"})
    s.add_cycle({"start_ts": now - 60, "duration_s": 60, "mode": "heating"})
    assert [cycle["start_ts"] for cycle in s.cycles_today(now)] == [now - 60]


def test_cycles_today_respects_midnight_even_within_clock_skew_tolerance():
    midnight = datetime(2026, 12, 22).timestamp()
    s = CycleStore()
    before = s.add_cycle({"start_ts": midnight - 24, "duration_s": 60, "mode": "heating"})
    after = s.add_cycle({"start_ts": midnight + 15, "duration_s": 60, "mode": "heating"})

    # A start 30 seconds ahead can still be tomorrow. At 00:00:36 the
    # cycle that started 60 seconds ago belongs to the previous day.
    assert s.cycles_today(midnight - 15) == [before]
    assert s.cycles_today(midnight + 36) == [after]
