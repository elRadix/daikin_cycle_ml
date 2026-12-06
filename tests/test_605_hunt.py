"""#605 bug hunt: quiet hours typed in another format.

The quiet hours are free text. Only "HH:MM" was read: "22:30:00" (what a
time picker gives) and "22.30" (Dutch notation) silently fell back to the
default 22:00-07:00, so alerts came at hours the user had made quiet.
"""
from __future__ import annotations

import time

import pytest
import voluptuous as vol

from custom_components.daikin_cycle_ml.engine import notification_engine as ne


@pytest.mark.parametrize(("typed", "parsed"), [
    ("23:30", (23, 30)),
    ("23:30:00", (23, 30)),        # was (22, 0): the fallback
    ("23.30", (23, 30)),           # was (22, 0)
    ("23u30", (23, 30)),
    (" 6 ", (6, 0)),
    ("6:05", (6, 5)),
    ("24:00", (22, 0)),            # not a time: the fallback
    ("12:75", (22, 0)),
    ("junk", (22, 0)),
    (None, (22, 0)),
])
def test_typed_quiet_hours(typed: str | None, parsed: tuple[int, int]) -> None:
    assert ne._parse_hhmm(typed, "22:00") == parsed


def test_broken_fallback_is_midnight() -> None:
    assert ne._parse_hhmm("junk", "junk") == (0, 0)


def test_alert_inside_typed_quiet_hours_is_held() -> None:
    now = time.mktime((2026, 12, 6, 23, 45, 0, 0, 0, -1))
    opts = {"quiet_hours_enabled": True, "quiet_hours_start": "23.30", "quiet_hours_end": "06:00:00"}
    assert ne.passes_filters("short_off", ne.SEV_WARNING, opts, now) is False
    early = time.mktime((2026, 12, 6, 22, 30, 0, 0, 0, -1))         # quiet from 22:00 before
    assert ne.passes_filters("short_off", ne.SEV_WARNING, opts, early) is True


@pytest.mark.parametrize("day", ["2026-02-30", "2026-13-01", "2026-00-10"])
def test_report_range_rejects_a_date_that_does_not_exist(day: str) -> None:
    # passed the pattern, then get_range_report raised ValueError (no validation error)
    from custom_components.daikin_cycle_ml import services_reports as sr
    with pytest.raises(vol.Invalid):
        sr.SCHEMA_GET_REPORT({"period_type": "range", "start": day, "end": "2026-03-01"})
    with pytest.raises(vol.Invalid):
        sr.SCHEMA_EXPORT_REPORTS({"table": "days", "first_day": day})
    assert sr.SCHEMA_GET_REPORT({"period_type": "range", "start": "2028-02-29", "end": "2028-03-01"})["start"] == "2028-02-29"


def test_defrost_does_not_absorb_a_source_dropout() -> None:
    # #605: the defrost state is kept through a dropout (#308); a 30 min
    # dropout during a 2 min defrost counted 32 min of defrost
    from custom_components.daikin_cycle_ml.const import ATTR_DEFROST_OPERATION
    from tests.test_v1200_defrost_buh_fixes import _bare
    c = _bare()
    t0 = 1_796_500_000.0
    c._last_runtime_tick_ts = t0 - 30
    for i in range(5):                                   # defrost on for 2 min
        c._tick_buh_and_defrost({ATTR_DEFROST_OPERATION: "ON"}, t0 + 30 * i)
    for i in range(1, 61):                               # 30 min without the attribute
        c._tick_buh_and_defrost({}, t0 + 120 + 30 * i)
    c._tick_buh_and_defrost({ATTR_DEFROST_OPERATION: "OFF"}, t0 + 1950)
    assert c._defrost_count_today == 1
    assert c._defrost_duration_s == pytest.approx(120.0)            # was 1950
    c._tick_buh_and_defrost({ATTR_DEFROST_OPERATION: "ON"}, t0 + 1980)   # next defrost counts
    assert c._defrost_count_today == 2


@pytest.mark.parametrize("on", ["ON", "1", 1, True])
def test_backup_heater_alone_is_booked(on: object) -> None:
    # #605: the energy tick saw the backup heater only as True; ESPAltherma
    # sends "ON" (v1) or "1" (v2): BUH-only heating was never booked
    from custom_components.daikin_cycle_ml.const import ATTR_BUH_STEP1
    from tests.test_c5_coordinator_methods import _bare as _bare_c5, _zero_acc
    c = _bare_c5()
    c.detector.state = "idle"
    c._last_energy_tick_ts = 1000.0
    c._energy_acc = _zero_acc()
    c._tick_energy({ATTR_BUH_STEP1: on}, 1030.0, mode="heating", power_w=3000.0, cop=None)
    assert c._energy_acc["heating"]["el"] == pytest.approx(3.0 * 30 / 3600)
    assert c.energy_snapshot["heating"]["el"] == pytest.approx(3.0 * 30 / 3600)   # what the sensor reads
    c._tick_energy({ATTR_BUH_STEP1: "OFF"}, 1060.0, mode="heating", power_w=3000.0, cop=None)
    assert c._energy_acc["heating"]["el"] == pytest.approx(3.0 * 30 / 3600)       # off: standby not booked


async def test_no_cop_sample_with_the_compressor_off() -> None:
    # #605: pump overrun over the standby draw read as a COP sample
    from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator
    from tests.test_218_evlq_hybrid import _cop_coord
    c = _cop_coord(state="idle", boiler_active=False)
    await DaikinCycleMLCoordinator._maybe_collect_cop_sample(c, now=10000.0)
    c.db.async_insert_cop_sample.assert_not_awaited()
    c = _cop_coord(state="running", boiler_active=False)
    await DaikinCycleMLCoordinator._maybe_collect_cop_sample(c, now=10000.0)
    c.db.async_insert_cop_sample.assert_awaited_once()


def test_stale_defrost_without_a_start_and_energy_below_the_high_water_mark() -> None:
    from custom_components.daikin_cycle_ml.const import ATTR_BUH_STEP1, ATTR_DEFROST_OPERATION
    from tests.test_c5_coordinator_methods import _bare as _bare_c5, _zero_acc
    from tests.test_v1200_defrost_buh_fixes import _bare
    c = _bare()
    c._last_runtime_tick_ts = 1000.0
    c._prev_defrost, c._defrost_start_ts, c._defrost_on_ts = True, None, 1000.0   # no start known
    c._tick_buh_and_defrost({ATTR_DEFROST_OPERATION: "OFF"}, 1400.0)
    assert c._prev_defrost is False and c._defrost_duration_s == 0.0
    e = _bare_c5()
    e.detector.state = "idle"
    e._last_energy_tick_ts = 1000.0
    e._energy_acc = _zero_acc()
    e._ensure_energy_acc()
    e._energy_hwm["heating"]["el"] = 5.0                  # a higher value reported earlier today
    e._tick_energy({ATTR_BUH_STEP1: "ON"}, 1030.0, mode="heating", power_w=3000.0, cop=None)
    assert e.energy_snapshot["heating"]["el"] == 5.0
