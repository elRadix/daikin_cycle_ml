"""Past-only advisory research for #1987; never changes the incumbent."""
from datetime import UTC, date, timedelta

from custom_components.daikin_cycle_ml.engine import dhw_learning as v

TODAY = date(2026, 12, 31)


def test_quiet_days_affect_candidate_not_legacy_probability():
    monday = date(2026, 12, 28)
    history = {monday - timedelta(weeks=i): [(420, 2.)] if i <= 3 else [] for i in range(1, 7)}
    old = v.baseline(monday, history)
    candidate = v.baseline(monday, history, include_no_use=True)
    assert old[0][2] == 1
    assert 0.5 <= candidate[0][2] < 1
    assert v.baseline(monday, history) == old
    # Missing days are not synthetic negative labels.
    assert v.baseline(monday, {d: e for d, e in history.items() if e}, include_no_use=True) == old


def test_windows_share_outcomes_and_ignore_future():
    history = {TODAY - timedelta(days=i): [(420, 2.), (1100, 1.)] if i % 4 else []
               for i in range(1, 43)}
    report = v.learn(history, TODAY)
    shadow = v.window_shadow(history, TODAY, UTC)
    assert shadow["mode"] == "comparison_only"
    assert shadow["status"] == "evaluated"
    assert set(shadow["scores"]) == {"baseline", "baseline_no_use", "ordered_7d", "ordered_14d",
                                     "ordered_28d", "ordered_56d", "ordered_fresh_context", "aligned"}
    assert len({(score["days"], score["draws"]) for score in shadow["scores"].values()}) == 1
    assert shadow["insufficient_context_days"]["ordered_7d"] > 0
    assert shadow["insufficient_context_days"]["ordered_56d"] == 0
    assert shadow["window_coverage"]["ordered_56d"]["calendar_max"] < 56
    assert shadow["window_coverage"]["ordered_7d"]["observed_max"] <= 7
    assert report["reserve_kwh"] >= v.comfort.BUFFER_KWH
    assert "research_shadow" not in report
    assert v.learn(history, TODAY) == report
    future = {**history, TODAY: [(30, 999.)], TODAY + timedelta(days=1): [(30, 999.)]}
    assert v.learn(future, TODAY) == report
    assert v.window_shadow(future, TODAY, UTC) == shadow


def test_bounds_and_empty_history_do_not_qualify():
    assert v.window_shadow({}, TODAY, UTC)["status"] == "insufficient_history"
    history = {TODAY - timedelta(days=1): [(i, 1.) for i in range(v.SHADOW_MAX_DAY_EVENTS + 1)]}
    shadow = v.window_shadow(history, TODAY, UTC)
    assert shadow["status"] == "bounded_input"
    assert shadow["scores"] == {}


def test_stale_shift_context_does_not_erase_long_term_routine():
    # Eight older comparable weekdays, then three shifted observations.
    day = date(2026, 12, 31)  # Thursday
    prior = {d: [(420, 2.)] for i in range(20, 35)
             if (d := day - timedelta(days=i)).weekday() < 5}
    shifted = {d: [(600, 2.)] for i in range(10, 15)
               if (d := day - timedelta(days=i)).weekday() < 5}
    assert len(shifted) >= 3
    history = prior | shifted
    assert v.adaptive(day, history, ordered_matching=True)[1] is True
    forecast, changed = v.adaptive(day, history, ordered_matching=True, require_recent_context=True)
    assert changed is False and any(t == 420 for t, _, _ in forecast)
    # Fresh comparable observations support the temporary shifted routine.
    recent = {d: [(600, 2.)] for i in range(1, 7)
              if (d := day - timedelta(days=i)).weekday() < 5}
    assert v.adaptive(day, prior | recent, ordered_matching=True, require_recent_context=True)[1] is True
    # A subsequent fresh reversal replaces the temporary context, no historical deletion.
    reversal = {d: [(420, 2.)] for i in range(1, 7)
                if (d := day - timedelta(days=i)).weekday() < 5}
    reversed_forecast = v.adaptive(day, history | reversal, ordered_matching=True, require_recent_context=True)[0]
    assert [t for t, _, _ in reversed_forecast] == [420]


def test_weekend_context_includes_fourteen_day_boundary_not_fifteen():
    day = date(2026, 12, 27)
    recent = [day - timedelta(days=i) for i in (14, 8, 7)]
    stale = [day - timedelta(days=i) for i in (15, 8, 7)]
    assert v._fresh_shift_context(day, recent) is True
    assert v._fresh_shift_context(day, stale) is False
    assert not v._fresh_shift_context(day, recent[-2:])
    earlier = {d: [(420, 2.)] for i in range(21, 49)
               if (d := day - timedelta(days=i)).weekday() >= 5}
    assert v.adaptive(day, earlier | dict.fromkeys(recent, [(600, 2.)]), ordered_matching=True, require_recent_context=True)[1]
    assert not v.adaptive(day, earlier | dict.fromkeys(stale, [(600, 2.)]), ordered_matching=True, require_recent_context=True)[1]


def test_small_shift_requires_recent_comparable_observations():
    day = date(2026, 12, 31)
    prior = {d: [(420, 2.)] for i in range(20, 35)
             if (d := day - timedelta(days=i)).weekday() < 5}
    stale = [d for i in range(10, 15) if (d := day - timedelta(days=i)).weekday() < 5]
    recent = [d for i in range(1, 7) if (d := day - timedelta(days=i)).weekday() < 5]
    old = prior | dict.fromkeys(stale, [(465, 2.)])
    assert v.adaptive(day, old, ordered_matching=True)[1]
    assert not v.adaptive(day, old, ordered_matching=True, require_recent_context=True)[1]
    fresh = v.adaptive(day, prior | dict.fromkeys(recent, [(465, 2.)]), ordered_matching=True, require_recent_context=True)
    assert fresh[1] and [t for t, _, _ in fresh[0]] == [465]
    # Check that sparse history is explicitly counted as insufficient context.
    report = v.window_shadow(old | {day: [(420, 2.)]}, day + timedelta(days=1), UTC)
    assert report["insufficient_context_days"]["ordered_fresh_context"] > 0
