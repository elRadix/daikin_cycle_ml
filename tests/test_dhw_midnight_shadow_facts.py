"""Cross-midnight research never expands observed or prospective eligibility."""
from datetime import UTC, date, datetime, time, timedelta

from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml.engine import dhw_learning as v

TODAY = date(2026, 12, 31)
START = datetime.combine(TODAY - timedelta(days=2), time(), UTC).timestamp()
CUTOFF = START + 2 * 86400
D1 = TODAY - timedelta(days=2)
D2 = TODAY - timedelta(days=1)


def samples():
    return [(START + i * 60, 48., v.tank.OBSERVED) for i in range(2880)]


def crossing():
    return {"onset_ts": START + 86100, "end_ts": START + 86700,
            "kwh": 2., "measured": True, "reconciled_at": START + 88000}


def test_only_onset_is_recovered_in_shadow_without_duplicate_energy():
    rows, draws = samples(), [crossing()]
    observed = v.facts(rows, draws, TODAY, UTC)
    assert observed == {}
    shadow, info = v.midnight_shadow_facts(rows, draws, observed, TODAY, UTC, CUTOFF)
    assert shadow == {D1: [(1435, 2.)]}
    assert D2 not in shadow
    assert info == {"crossing_onset_days": 1, "recovered_onset_days": 1, "continuation_days_excluded": 1}
    assert observed == v.facts(rows, draws, TODAY, UTC) == {}


@pytest.mark.parametrize("reason", ["gap", "holiday", "unmeasured", "late", "duplicate", "overlap", "boundary_gap", "ordinary_duplicate", "cutoff"])
def test_uncertainty_never_recovers_a_day(reason):
    rows, draws = samples(), [crossing()]
    if reason == "gap":
        rows = [r for r in rows if not START + 86400 <= r[0] < START + 88400]
    elif reason == "holiday":
        rows = [(t, temp, f | v.tank.HOLIDAY if t >= START + 86400 else f) for t, temp, f in rows]
    elif reason == "unmeasured":
        draws[0]["measured"] = False
    elif reason == "late":
        draws[0]["reconciled_at"] = CUTOFF + 1
    elif reason == "duplicate":
        draws.append(dict(draws[0]))
    elif reason == "boundary_gap":
        rows = [r for r in rows if not START + 85620 <= r[0] <= START + 87240]
        assert set(v.facts(rows, [], TODAY, UTC)) == {D1, D2}
    elif reason == "ordinary_duplicate":
        ordinary = {"onset_ts": START + 25200, "end_ts": START + 25800, "kwh": 1.}
        draws.extend([ordinary, dict(ordinary)])
    elif reason == "cutoff":
        cutoff = START + 90000
        observed = v.facts(rows, draws, TODAY, UTC)
        assert v.midnight_shadow_facts(rows, draws, observed, TODAY, UTC, cutoff)[0] == observed
        return
    else:
        draws.append({"onset_ts": START + 85900, "end_ts": START + 86300, "kwh": 1.})
    observed = v.facts(rows, draws, TODAY, UTC)
    shadow, info = v.midnight_shadow_facts(rows, draws, observed, TODAY, UTC, CUTOFF)
    assert shadow == observed
    assert info["recovered_onset_days"] == 0

@pytest.mark.parametrize("today", [date(2026, 3, 30), date(2026, 10, 26)])
def test_dst_local_day_boundary_uses_actual_observation_timeline(today):
    zone = ZoneInfo("Europe/Brussels")
    day = today - timedelta(days=2)
    boundary = datetime.combine(day + timedelta(days=1), time(), zone).timestamp()
    first = datetime.combine(day, time(), zone).timestamp()
    cutoff = datetime.combine(today, time(), zone).timestamp()
    rows = [(float(ts), 48., v.tank.OBSERVED) for ts in range(int(first), int(cutoff), 60)]
    event = {"onset_ts": boundary - 300, "end_ts": boundary + 300,
             "kwh": 2., "measured": True, "reconciled_at": boundary + 900}
    obs = v.facts(rows, [event], today, zone)
    result, info = v.midnight_shadow_facts(rows, [event], obs, today, zone, cutoff)
    assert result == {day: [(1435, 2.)]}
    assert info["recovered_onset_days"] == 1


def test_real_reconciliation_crosses_midnight_once():
    from custom_components.daikin_cycle_ml.engine import dhw_balance as balance
    from tests.test_1668_shower_after_reheat import _site

    original, runs = _site(20., 9.)
    raw_draws = v.tank.draws(original, 230.)
    crossing = raw_draws[-1]
    midpoint = int((crossing["onset_ts"] + crossing["end_ts"]) // 120) * 60
    offset = START + 86400 - midpoint
    direct = [(ts + offset, temp, flags | v.tank.OBSERVED) for ts, temp, flags in original]
    trace = [(float(ts), direct[0][1], v.tank.OBSERVED) for ts in range(int(START), int(direct[0][0]), 60)]
    trace += direct
    trace += [(float(ts), direct[-1][1], v.tank.OBSERVED) for ts in range(int(direct[-1][0]) + 60, int(CUTOFF), 60)]
    shifted_runs = [{**run, "start_ts": run["start_ts"] + offset, "end_ts": run["end_ts"] + offset} for run in runs]
    measured = balance.reconcile(v.tank.draws(trace, 230.), trace, shifted_runs, 230., 0.)
    assert len(measured) == 2 and all(draw["measured"] for draw in measured)
    assert measured[-1]["onset_ts"] < START + 86400 < measured[-1]["end_ts"]
    incumbent = v.facts(trace, measured, TODAY, UTC)
    assert incumbent == {}
    recovered, counts = v.midnight_shadow_facts(trace, measured, incumbent, TODAY, UTC, CUTOFF)
    assert set(recovered) == {D1} and len(recovered[D1]) == 2
    assert sum(energy for _, energy in recovered[D1]) == pytest.approx(sum(draw["kwh"] for draw in measured))
    report = v.midnight_shadow(trace, measured, incumbent, TODAY, UTC, CUTOFF)
    assert report["counts"] == counts and report["outcomes_comparable_to_incumbent"] is False
    assert incumbent == {}


def test_crossing_from_before_window_is_only_continuation():
    oldest = TODAY - timedelta(weeks=v.profile.WEEKS)
    boundary = datetime.combine(oldest, time(), UTC).timestamp()
    rows = [(boundary + i * 60, 48., v.tank.OBSERVED) for i in range(1440)]
    event = {"onset_ts": boundary - 300, "end_ts": boundary + 300,
             "kwh": 2., "measured": True, "reconciled_at": boundary + 900}
    obs = v.facts(rows, [event], TODAY, UTC)
    result, info = v.midnight_shadow_facts(rows, [event], obs, TODAY, UTC, CUTOFF)
    assert result == obs == {}
    assert info == {"crossing_onset_days": 0, "recovered_onset_days": 0, "continuation_days_excluded": 1}


def test_qualified_daily_coverage_without_enclosing_end_reading():
    rows = [row for row in samples() if row[0] < CUTOFF - 300]
    event = {**crossing(), "end_ts": CUTOFF - 120, "reconciled_at": CUTOFF - 60}
    assert set(v.facts(rows, [], TODAY, UTC)) == {D1, D2}
    obs = v.facts(rows, [event], TODAY, UTC)
    result, info = v.midnight_shadow_facts(rows, [event], obs, TODAY, UTC, CUTOFF)
    assert result == obs == {} and info["recovered_onset_days"] == 0
