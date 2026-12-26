"""Synthetic, source-scoped fixtures for the shared defrost learner (#1523)."""
from __future__ import annotations

from typing import Any

import pytest

from custom_components.daikin_cycle_ml.engine import reversal_learning as rl

NOW = 2_000_000_000.0
SOURCE = "synthetic-same-pump"


def event(start: float, exposure: float = 14400, **kw: Any) -> rl.Row:
    return {"start": start, "end": start + 300, "exposure_s": exposure, "heating_exposure_s": exposure,
            "source": SOURCE, "operation": "defrost", "prior_mode": "heating", "coil_min_c": 4,
            "outdoor_c": 8, "rh_pct": 80, **kw}


def evidence(events: list[rl.Row], windows: list[rl.Row] | None = None, **kw: Any) -> rl.Row:
    return {"events": events, "windows": windows if windows is not None else [], "source": SOURCE,
            "ts": NOW - 10, "exposure_s": 13200, **kw}


def cadence_rows(n: int = 12, exposure: float = 14400) -> list[rl.Row]:
    return [event(NOW - (n-i)*86400, exposure + (i % 3 - 1)*30) for i in range(n)]


def test_periodic_exposure_not_elapsed_wall_clock() -> None:
    rows = cadence_rows()
    model = rl.summarize(evidence(rows), NOW)
    periodic = model["periodic"]
    assert model["status"] == "qualified"
    assert model["tier"] == "advanced"
    assert periodic["interval_min"] == 240
    assert periodic["due_in_run_min"] == 20
    assert periodic["due_range_run_min"] == [8, 32]
    assert periodic["training_count"] == 9
    assert periodic["holdout_count"] == 3
    assert periodic["error_min"] == .5
    assert periodic["within_tolerance"] == 1
    assert model["categories"]["periodic_likely"]["count"] == 12
    assert model["anomaly"]["status"] == "normal"
    assert SOURCE not in repr(model)
    assert rl.summarize(evidence(rows, exposure_s=16000), NOW)["periodic"]["due_in_run_min"] is None
    assert rl.summarize(evidence(rows, exposure_s=14500), NOW)["periodic"]["due_in_run_min"] == 0


def test_periodic_chronology_cutoff_stale_rebinding_and_sparse() -> None:
    rows = cadence_rows()
    assert rl.summarize(evidence(rows[:8]), NOW)["periodic"]["status"] == "learning"
    assert rl.summarize(evidence(rows, ts=NOW-181), NOW)["periodic"]["status"] == "stale"
    assert rl.summarize(evidence(rows, ts=NOW+1), NOW)["as_of"] is None
    assert rl.summarize(evidence(rows, source="new-binding"), NOW)["events"] == []
    assert rl.summarize(evidence(rows, source=None), NOW)["status"] == "unavailable"
    assert rl.summarize(evidence(rows, source=""), NOW)["periodic"]["status"] == "unavailable"
    # Events completed after cutoff cannot teach the predictor, including
    # partially captured current reversals and events older than retention.
    dirty = [event(NOW-92*86400), event(NOW-1), event(NOW+1), *rows]
    assert rl.summarize(evidence(dirty), NOW)["periodic"]["interval_min"] == 240
    changed_hours = [*rows[:9], *[dict(r, exposure_s=3600) for r in rows[9:]]]
    assert rl.summarize(evidence(changed_hours), NOW)["periodic"]["status"] == "rejected"
    scattered = [dict(r, exposure_s=3600*(i+1)) for i, r in enumerate(rows)]
    assert rl.summarize(evidence(scattered), NOW)["periodic"]["status"] == "rejected"


def test_deduplicate_and_reject_overlap_source_invalid() -> None:
    t = NOW-10000
    rows = [event(t-1000), event(t), event(t+100), event(t+200), event(t+500), {}, "invalid",
            event(t+1000, source="other"), event(t+2000, end=t+1999), dict(event(t+2500), start="bad"),
            event(t+2900, end=float("nan")), event(t+3000, coil_min_c=None)]
    result = rl._rows(evidence(rows), "events", NOW, rl.MAX_EVENTS)
    assert [r["start"] for r in result] == [t-1000, t+500, t+3000]
    assert rl._rows(dict(evidence(rows), events={}), "events", NOW, 256) == []
    # Bounded payload, not a second recorder history.
    assert len(rl.summarize(evidence(cadence_rows(25)), NOW)["events"]) == rl.VISIBLE_EVENTS


@pytest.mark.parametrize("value", [True, "4", float("inf"), float("nan"), None, -5, 6])
def test_numeric_guard(value: Any) -> None:
    assert rl._number(value, 0, 5) is None


@pytest.mark.parametrize(("row", "frost"), [
    ({"coil_min_c": -4, "outdoor_c": 2, "rh_pct": 90}, True),
    ({"coil_min_c": -5, "outdoor_c": 0, "dew_point_c": -1}, True),
    ({"coil_min_c": -4, "outdoor_c": 2, "dew_point_c": 8, "rh_pct": 90}, True),
    ({"coil_min_c": -4, "outdoor_c": 2, "rh_pct": 20}, False),
    ({"coil_min_c": 4, "outdoor_c": 2, "rh_pct": 90}, False),
    ({"coil_min_c": -9, "rh_pct": 90}, False),
    ({"coil_min_c": -9, "outdoor_c": 2}, False),
    ({"coil_min_c": -9, "outdoor_c": 2, "rh_pct": 0}, False),
])
def test_frost_evidence(row: rl.Row, frost: bool) -> None:
    assert rl._frost(row) is frost


def test_operation_and_inferred_trigger_independent() -> None:
    rows = cadence_rows()
    _, cadence = rl._cadence(rows)
    assert cadence is not None
    t = NOW-10000
    assert rl._trigger(event(t, coil_min_c=4), cadence) == "periodic_likely"
    assert rl._trigger(event(t, 3600, coil_min_c=-4, outdoor_c=1), cadence) == "icing_likely"
    assert rl._trigger(event(t, coil_min_c=-4, outdoor_c=1), cadence) == "mixed"
    assert rl._trigger(event(t, coil_min_c=None, outdoor_c=1), cadence) == "unknown"
    assert rl._trigger(event(t, 3600, coil_min_c=4), cadence) == "unknown"
    assert rl._trigger(event(t, operation="oil"), cadence) == "explicit_oil"
    assert rl._trigger(event(t, operation="overlap"), cadence) == "mixed"
    assert rl._trigger(event(t, operation="unknown"), cadence) == "unknown"
    assert rl._trigger(event(t, operation="bogus"), cadence) == "unknown"
    assert rl._trigger(event(t, coil_min_c=4), None) == "unknown"


def test_categories_preserve_energy_and_recovery_and_unknowns() -> None:
    t = NOW-10000
    rows = [event(t, 8000, operation="oil", electric_kwh=.1, heat_removed_kwh=.2,
                  buh_electric_kwh=0, recovery_s=120, recovery_electric_kwh=.13),
            event(t+500, 300, operation="oil", electric_kwh=.13, heat_removed_kwh=.3,
                  buh_electric_kwh=0, recovery_s=150),
            event(t+1000, 200, operation="unknown", coil_min_c=None, electric_kwh=.15,
                  heat_removed_kwh=-.04, rh_pct=60)]
    result = rl.summarize(evidence(rows), NOW)
    oil = result["categories"]["explicit_oil"]
    assert oil["count"] == 2 and oil["duration_s"] == 600
    assert oil["electric_kwh"] == .23 and oil["heat_removed_kwh"] == .5
    assert oil["buh_electric_kwh"] == 0 and oil["recovery_s"] == 270
    assert oil["recovery_electric_kwh"] is None and oil["measured_count"]["recovery_electric_kwh"] == 1
    unknown = result["categories"]["unknown"]
    assert unknown["electric_kwh"] == .15 and unknown["heat_removed_kwh"] is None
    assert result["categories"]["mixed"]["electric_kwh"] is None
    assert result["anomaly"]["status"] == "learning"
    assert rl.summarize(evidence([dict(rows[-1], coil_min_c=None)]), NOW)["tier"] == "enhanced"
    assert rl.summarize(evidence([dict(rows[-1], coil_min_c=None, rh_pct=None)]), NOW)["tier"] == "basic"


def test_learned_anomalies_separate_duration_and_frequency() -> None:
    rows = cadence_rows()
    rows[-1]["end"] += 500
    out = rl.summarize(evidence(rows), NOW)["anomaly"]
    assert out["status"] == "unusual" and out["reason"] == "duration"
    t = NOW-86400
    cold = [event(t+i*10000, 3600, coil_min_c=-5, outdoor_c=1) for i in range(7)]
    assert rl.summarize(evidence(cold), NOW)["anomaly"]["status"] == "normal"
    cold[-1]["exposure_s"] = 600
    out = rl.summarize(evidence(cold), NOW)["anomaly"]
    assert out["status"] == "unusual" and out["reason"] == "frequency"
    # No cadence/unknown-source assertions from a single event.
    assert rl.summarize(evidence(cold[:1]), NOW)["anomaly"]["status"] == "learning"
    assert rl.summarize(evidence([], ts=NOW-200), NOW)["anomaly"]["status"] == "unavailable"
    for r in cold:
        r["exposure_s"] = None
    assert rl.summarize(evidence(cold), NOW)["anomaly"]["status"] == "normal"


def exposure_window(t: float, event: bool, **kw: Any) -> rl.Row:
    return {"start": t, "end": t+1800, "exposure_s": 1800, "event": event,
            "source": SOURCE, "outdoor_c": 1, "rh_pct": 80, **kw}


def test_matched_windows_exclude_uncertain_overlap_and_bad_inputs() -> None:
    t = NOW-80000
    windows = [exposure_window(t+i*3600, ev) for i, ev in enumerate([False, True, True, True, True, False, True, False])]
    events = [event(windows[1]["end"], 3600, coil_min_c=-5, outdoor_c=1),
              event(windows[2]["end"], 3600, coil_min_c=None, outdoor_c=1),
              event(windows[3]["end"], 3600, operation="oil"),
              event(windows[4]["end"], 3600, coil_min_c=-5, outdoor_c=1, prior_mode="dhw"),
              event(windows[5]["end"], 3600, coil_min_c=-5, outdoor_c=1)]
    windows += [exposure_window(t+8*3600, False, exposure_s=5),
                exposure_window(t+9*3600, False, outdoor_c=None),
                exposure_window(t+10*3600, None)]
    assert [sample for _, sample in rl._exposures(windows, events)] == [(1, 80, 0), (1, 80, 1), (1, 80, 0)]
    # An event ongoing from before the left boundary or multiple overlapping
    # reversals inhibits the label even if `event` was true.
    w = exposure_window(t, True)
    assert rl._exposures([w], [event(t-1, coil_min_c=-5, outdoor_c=1)]) == []
    assert rl._exposures([w], [event(t+1, coil_min_c=-5, outdoor_c=1), event(t+500, coil_min_c=-4, outdoor_c=1)]) == []


def dated(rows: list[rl.Exposure]) -> list[rl.DatedExposure]:
    return [(i // 8, row) for i, row in enumerate(rows)]


def test_icing_models_match_cutoff_and_compare_increment() -> None:
    rows: list[rl.Exposure] = [(0.0, rh, label) for _ in range(40) for rh, label in ((30., 0), (90., 1))]
    simple, humid, status = rl._risk_models(dated(rows))
    assert simple is None and humid is not None and status == "qualified"
    assert humid.predict(0, 90) > .9
    assert humid.predict(0, 30) < .1
    assert humid.predict(0, None) is None
    assert humid.predict(-25, 30) is None
    assert humid.false_positive == 0
    rows = [(t, None, label) for _ in range(40) for t, label in ((-3., 1), (9., 0))]
    simple, humid, status = rl._risk_models(dated(rows))
    assert simple is not None and humid is None and status == "qualified"
    assert simple.predict(-3, None) > .9 and simple.gain > 0
    assert rl._predict(simple, None, -3, None) is not None
    assert rl._predict(simple, None, 25, None) is None
    assert rl._risk_models(dated(rows[:20]))[2] == "learning"
    assert rl._risk_models(dated([(0, None, 0)]*80))[2] == "rejected"


def test_weather_risk_reject_sparse_miscalibrated_no_increment() -> None:
    train = [(0., None, 0), (4., None, 1)]*15
    test = [(0., None, 1), (4., None, 0)]*5
    assert rl._risk_candidate(train, test, test, False) is None
    assert rl._risk_candidate(train, [(42., None, 0)]*10, test, False) is None
    train2 = [(-3., 90., 1), (9., 30., 0)]*30
    test2 = [(-3., 90., 1), (9., 30., 0)]*10
    assert rl._risk_candidate(train2, test2, test2, False) is not None
    assert rl._risk_candidate(train2, test2, test2, True) is None
    train3 = [(0., 80., i % 2) for i in range(60)]
    assert rl._risk_candidate(train3, train3[:20], train3[:20], False) is None


def weather_fixture() -> tuple[list[rl.Row], list[rl.Row]]:
    events = []
    windows = []
    for i in range(80):
        start = NOW-(82-i)*14400
        outcome = i % 2 == 1
        t = -3 if outcome else 9
        w = exposure_window(start, outcome, outdoor_c=t)
        windows.append(w)
        if outcome:
            events.append(event(w["end"], 1800, coil_min_c=-5, outdoor_c=t, rh_pct=90))
    return events, windows


def test_full_live_projection_and_forecast_do_not_leak_future() -> None:
    events, windows = weather_fixture()
    obs = evidence(events, windows, outdoor_c=-3, rh_pct=90)
    result = rl.summarize(obs, NOW)
    assert result["icing"]["status"] == "qualified"
    assert result["icing"]["risk"] > .9 and result["icing"]["exposure_min"] == 30
    assert result["icing"]["lead_time_min"] is None
    rows = [{"ts": NOW+3600, "src": "forecast", "v": -3},
            {"ts": NOW+7200, "src": "forecast", "v": 9},
            {"ts": NOW+10800, "src": "forecast", "v": 45},
            {"ts": NOW+14400, "src": "measured", "v": -3},
            {"ts": NOW+500*3600, "src": "forecast", "v": -3},
            {"ts": NOW+1800, "src": "forecast", "v": None}]
    risk = rl.forecast(obs, rows, NOW)
    assert len(risk) == 2 and risk[0]["risk"] > .9 and risk[1]["risk"] < .1
    assert all(x["scope"] == "heating_exposure" for x in risk)
    stale = dict(obs, ts=NOW-1000)
    assert rl.forecast(stale, rows, NOW) == []
    assert rl.summarize(stale, NOW)["icing"]["status"] == "stale"
    assert rl.summarize(stale, NOW)["icing"]["risk"] is None
    assert rl.summarize(dict(obs, outdoor_c=None), NOW)["icing"]["risk"] is None
    future = [event(NOW+i*7200, coil_min_c=-5, outdoor_c=-3) for i in range(10)]
    assert rl.forecast(dict(obs, events=events+future), rows, NOW) == risk


def test_exact_duplicate_retry_and_early_positive_exposure() -> None:
    t = NOW-5000
    e = event(t+300, 3600, coil_min_c=-5, outdoor_c=1)
    assert len(rl._rows(evidence([e, dict(e)]), "events", NOW, 20)) == 1
    w = exposure_window(t, True, end=t+300, exposure_s=300)
    assert rl._exposures([w], [e]) == [(int(w["end"] // 86400), (1, 80, 1))]
    assert rl._rates([(0, None, 1)], True) == {}


def test_frozen_tuning_bands_reject_failed_final_validation() -> None:
    train = [(-3., None, 1), (9., None, 0)]*30
    tune = [(-3., None, 1), (9., None, 0)]*10
    missing_band = [(-3., None, 1)]*20
    assert rl._risk_candidate(train, tune, missing_band, False) is None
    reversed_band = [(-3., None, 0), (9., None, 1)]*10
    assert rl._risk_candidate(train, tune, reversed_band, False) is None
    # Both selected bands survived calibration, but most final rows are not
    # covered. No selective survival-bias claim based on the remainder.
    partial = [(-3., None, 1), (9., None, 0)]*5 + [(40., None, 0)]*20
    assert rl._risk_candidate(train, tune, partial, False) is None


@pytest.mark.parametrize("patch", [{"trigger": "unknown"}, {"operation": "oil"}, {"prior_mode": "dhw"},
                                  {"outdoor_c": None}, {"outdoor_c": 20}, {"rh_pct": None}, {"rh_pct": 10}])
def test_anomaly_requires_comparable_conditions(patch: rl.Row) -> None:
    row = {"trigger": "icing_likely", "operation": "defrost", "prior_mode": "heating", "outdoor_c": 2, "rh_pct": 85}
    assert not rl._comparable({**row, **patch}, row)
    assert rl._comparable(dict(row, rh_pct=None), dict(row, rh_pct=None))
    assert not rl._comparable(row, dict(row, outdoor_c=None))
    assert not rl._comparable(row, dict(row, rh_pct=None))


def test_weather_windows_cannot_train_tune_and_validate_on_same_day() -> None:
    rows = [(0, (0., 30., 0)), (0, (0., 90., 1))] * 200
    assert rl._risk_models(rows) == (None, None, "learning")
    sparse = [(day, (0., 80., day % 2)) for day in range(10)]
    assert rl._risk_models(sparse) == (None, None, "learning")


def test_unconfirmed_phase_receipts_are_not_events_or_training():
    evidence = {"source": "synthetic", "ts": 1800000000, "events": [], "windows": [],
                "partial_receipts": [
                    {"source": "synthetic", "start": 1799999800, "end": 1799999850,
                     "status": "phase_without_wide"},
                    {"source": "synthetic", "start": 1799999800, "end": None,
                     "status": "phase_without_wide"},
                    {"source": "synthetic", "start": 1799999900, "end": None,
                     "status": "phase_without_wide"},
                    {"source": "other", "start": 1799999910, "end": None,
                     "status": "phase_without_wide"},
                    {"source": "synthetic", "start": 1799999920, "end": None, "status": "bad"},
                    {"source": "synthetic", "start": None, "end": None, "status": "phase_without_wide"},
                    {"source": "synthetic", "start": 1799999930, "end": 1799999900,
                     "status": "phase_without_wide"}, None]}
    result = rl.summarize(evidence, 1800000000)
    assert result["partial_phase_count"] == 2
    assert not result["events"] and result["status"] == "learning"
    assert rl.summarize({"partial_receipts": []}, 1800000000)["partial_phase_count"] == 0
