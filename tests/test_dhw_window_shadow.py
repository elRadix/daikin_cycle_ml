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
                                     "ordered_28d", "ordered_56d"}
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
