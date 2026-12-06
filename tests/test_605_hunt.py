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
