"""Private matched DHW outcome reporting must never become inferred savings."""
from copy import deepcopy
from datetime import datetime
from zoneinfo import ZoneInfo

from scripts import dhw_outcome as report
from tests.test_1519_dhw_outcome import evidence


def stamp(day, hour=0):
    return datetime(2026, 12, day, hour, tzinfo=ZoneInfo("Europe/Brussels")).timestamp()


def pair(day, key, *, electricity=2.2, hours=4):
    row = evidence()
    start, end = stamp(day, 8), stamp(day, 8+hours)
    base_start = stamp(day-1, 8)
    row["actual"].update(start=start, end=end, proposal=key, electricity_kwh=electricity)
    row["baseline"].update(start=base_start, end=base_start+end-start)
    row["event"].update(proposal=key, applied_at=start+1800, measured=start+3600)
    return row


def data(*pairs, as_of=None):
    return dict(pairs=list(pairs), as_of=as_of or stamp(27), timezone="Europe/Brussels")


def test_period_report_only_mature_nonoverlapping_equal_service_pairs():
    result = report.evaluate(data(pair(4, "a"), pair(6, "b", electricity=3.5)))
    assert result["basis"] == "matched_dhw_service_observation"
    assert result["causal"] is False
    assert result["matched_pairs"] == 2 and result["excluded"] == {}
    week = result["weekly"]["2026-W49"]
    month = result["monthly"]["2026-12"]
    assert week == month
    assert week == dict(matched_pairs=2, sampled_hours=8, actual_electricity_kwh=5.7,
                        baseline_electricity_kwh=6.0, observed_electricity_difference_kwh=.3,
                        basis="matched_samples_only")
    assert "opaque" not in str(result)  # no private identifiers


def test_conflicting_invalid_overlap_and_duplicate_baseline_are_not_counted():
    a, b = pair(4, "a"), pair(6, "b")
    b["baseline"] = deepcopy(a["baseline"])
    assert report.evaluate(data(a, b))["excluded"] == {"overlapping_windows": 2}
    assert report.evaluate(data(a, deepcopy(a)))["excluded"] == {"overlapping_windows": 2}
    # A bad overlapping measurement must also prevent the other row looking clean.
    b = deepcopy(a)
    b["actual"]["tap_metered"] = False
    result = report.evaluate(data(a, b))
    assert result["matched_pairs"] == 0
    assert result["excluded"] == {"overlapping_windows": 1, "measurement": 1}
    assert result["weekly"] == result["monthly"] == {}


def test_mixed_scopes_and_unmatured_windows_cannot_report_observed_result():
    a, b = pair(4, "a"), pair(6, "b")
    b["actual"]["electricity_boundary"] = b["baseline"]["electricity_boundary"] = "changed"
    assert report.evaluate(data(a, b))["excluded"] == {"mixed_boundaries": 2}
    assert report.evaluate(data(a, as_of=stamp(4, 9)))["excluded"] == {"not_mature": 1}
    assert report.evaluate(dict(data(a), timezone="invalid")) == {"excluded": "invalid_period"}
    assert report.evaluate(dict(data(a), as_of=True)) == {"excluded": "invalid_period"}
    assert report.evaluate(dict(data(a), pairs=None)) == {"excluded": "invalid_period"}


def test_cross_calendar_boundary_is_never_prorated():
    a = pair(6, "a", hours=8)
    # Sunday 22:00 to Monday 06:00, crosses calendar week but not month.
    start, end = stamp(6, 22), stamp(7, 6)
    a["actual"].update(start=start, end=end)
    a["baseline"].update(start=stamp(5, 22), end=stamp(6, 6))
    a["event"].update(applied_at=start+1800, measured=start+3600)
    result = report.evaluate(data(a))
    assert result["matched_pairs"] == 1
    assert result["weekly"] == {} and result["monthly"]["2026-12"]["sampled_hours"] == 8
    assert result["cross_period"] == {"weekly": 1, "monthly": 0}


def test_dst_elapsed_hours_and_exact_calendar_boundary():
    zone = ZoneInfo("Europe/Brussels")
    a = pair(6, "a")
    start = datetime(2026, 10, 25, 1, tzinfo=zone).timestamp()
    end = datetime(2026, 10, 25, 4, tzinfo=zone).timestamp()
    a["actual"].update(start=start, end=end)
    a["baseline"].update(start=start-86400, end=end-86400)
    a["event"].update(applied_at=start+1800, measured=start+3600)
    result = report.evaluate(data(a))
    assert result["weekly"]["2026-W43"]["sampled_hours"] == 4
    start, end = stamp(6, 20), stamp(7)
    a["actual"].update(start=start, end=end)
    a["baseline"].update(start=start-86400, end=end-86400)
    a["event"].update(applied_at=start+1800, measured=start+3600)
    assert report.evaluate(data(a))["weekly"]["2026-W49"]["sampled_hours"] == 4


def test_private_cli_supports_old_pair_and_new_batch():
    import json
    import subprocess
    import sys

    a = pair(4, "a")
    for value in (a, data(a), data(None)):
        run = subprocess.run([sys.executable, "-m", "scripts.dhw_outcome"],
                             input=json.dumps(value), capture_output=True, text=True, check=True)
        assert json.loads(run.stdout) == report.evaluate(value)
    assert report.evaluate(data(None))["excluded"] == {"missing_window": 1}
    assert report.evaluate(data(a, pair(6, "a")))["excluded"] == {"overlapping_windows": 2}
