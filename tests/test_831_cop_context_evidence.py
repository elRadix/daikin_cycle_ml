"""Conservative COP evidence audit; historical benchmark and runtime unchanged."""
from __future__ import annotations

from contextlib import closing
from dataclasses import replace
import json
import sqlite3
import sys

import pytest

from custom_components.daikin_cycle_ml.engine import cop_context_evidence as e
from tools.replay_cop_evidence import _read, _score, main, report
from tools.replay_cop_context import synthetic

ROWS = (10, 310, 910, 1510, 1810, 2410, 2710, 3310)
BASE = {"mode": "heating", "source": "interval", "cop": 4.1, "outdoor": 4.0, "lwt": 32.0,
        "power_w": 1000.0, "is_transition_artifact": 0, "boiler_active": 0, "buh_active": 0,
        "is_reconstructed": 0, "power_stable": 1, "cop_source": "computed_power_meter"}


def _row(ts, **kwargs):
    return {**BASE, "ts": ts, **kwargs}


def test_disjoint_signal_rows_do_not_make_a_complete_context():
    disjoint = [_row(ts, lwt=None) if i % 2 else _row(ts, power_w=None) for i, ts in enumerate(ROWS)]
    # The old independent averages all have at least one sample here.
    assert all(any(row[key] is not None for row in disjoint) for key in ("outdoor", "lwt", "power_w"))
    hours, audit = e.aggregate(disjoint)
    assert audit["weather_only_hours"] == 1
    assert hours == [e.EvidenceHour(0, "heating", None, 4.0, 4.1, 8, "computed_power_meter")]


def test_complete_context_uses_only_matched_records_in_all_quarters():
    rows = [_row(ts, outdoor=4.0 + i) for i, ts in enumerate(ROWS)]
    rows[-1] = _row(ROWS[-1], outdoor=20.0, power_w=0.0, cop_source=None)
    hours, audit = e.aggregate(list(reversed(rows)))
    assert audit["matched_context_hours"] == 1
    assert hours[0].x == (7.0, 32.0, 1.0)
    assert hours[0].outdoor == pytest.approx((sum(range(4, 11)) + 20) / 8)
    assert hours[0].provenance == "mixed"
    # Fewer matched samples or no match in the fourth quarter still abstains.
    rows[-2] = _row(ROWS[-2], power_w=0)
    assert e.aggregate(rows)[0][0].x is None
    target_only = [_row(ts, outdoor=None, cop_source="notify.some_untrusted_value") for ts in ROWS]
    hours, audit = e.aggregate(target_only)
    assert audit["target_only_hours"] == 1 and hours[0].outdoor is None
    assert hours[0].provenance == "unrecorded"


def test_rejections_do_not_become_clean_missing_values_or_double_count():
    rows = [_row(ts) for ts in ROWS]
    rows.extend([
        _row(float("nan")), _row(11, source="cycle_close"),
        _row(ROWS[1], cop=5.0), _row(12, mode="unknown"),
        _row(13, boiler_active=None), _row(14, buh_active="0"),
        _row(15, is_reconstructed=1), _row(16, power_stable=0),
        _row(17, is_transition_artifact=1), _row(18, cop=True),
        _row(19, cop=float("inf")), _row(20, cop=0),
    ])
    hours, audit = e.aggregate(rows)
    assert audit["duplicate_timestamp"] == 2
    assert audit["not_interval"] == audit["invalid_timestamp"] == audit["unknown_mode"] == 1
    assert audit["flag_unrecorded"] == 2 and audit["reported_exclusion"] == audit["invalid_cop"] == 3
    assert audit["sampled_cop_rows"] == 7
    assert not hours and audit["mixed_mode_hours"] == 1
    sparse, audit = e.aggregate([_row(ts) for ts in ROWS[:6]])
    assert not sparse and audit["sparse_target_hours"] == 1


def test_prevents_an_unbounded_selected_window():
    with pytest.raises(ValueError, match="bounded"):
        e.aggregate([BASE] * (e.MAX_ROWS + 1))


def test_sqlite_window_is_bounded_and_accepts_explicitly_missing_optional_provenance():
    cols = ("ts", "mode", "source", "cop", "outdoor", "lwt", "power_w", "power_stable",
            "is_transition_artifact", "boiler_active", "buh_active", "is_reconstructed")
    with closing(sqlite3.connect(":memory:")) as db:
        with pytest.raises(ValueError, match="schema"):
            _read(db, 0, e.HOUR)
        with pytest.raises(ValueError, match="window"):
            _read(db, 42, 42)
        db.execute(f"CREATE TABLE cop_samples ({','.join(cols)})")
        db.executemany(f"INSERT INTO cop_samples VALUES ({','.join('?' for _ in cols)})",
                       [tuple(_row(ts)[k] for k in cols) for ts in ROWS])
        db.execute("PRAGMA query_only=ON")
        hours, audit = _read(db, 0, e.HOUR)
    assert hours[0].provenance == "unrecorded" and audit["target_hours"] == 1


def test_report_stratifies_lagged_context_and_never_uses_holdout_for_calibration():
    rows = [e.EvidenceHour(r.ts, r.mode, r.x, r.x[0], r.cop, r.count, "computed_power_meter")
            for r in synthetic() if r.x is not None]
    rows[-4] = replace(rows[-4], x=None)
    rows.pop(-2)
    result = report(rows)["heating"]
    strata = result["quality"]
    assert strata["matched_context"]["calibrated_interval_count"] > 0
    assert strata["matched_context"]["candidate_available"] > 0
    assert strata["outdoor_only"]["target_hours"] == 1
    assert strata["no_prior_context"]["target_hours"] == 1
    assert strata["outdoor_only"]["candidate_available"] == strata["no_prior_context"]["candidate_available"] == 0
    after = report([*rows[:-1], replace(rows[-1], cop=7.0)])["heating"]
    assert result["nominal_90pct_radius"] == after["nominal_90pct_radius"]
    assert result["calibration_residuals"] == after["calibration_residuals"]
    common = result["paired_interval_calibration"]
    assert 12 <= common["hours"] <= result["calibration_residuals"]
    assert common == after["paired_interval_calibration"]
    assert strata["matched_context"]["paired_interval"]["hours"] == strata["matched_context"]["paired_hours"]
    with pytest.raises(ValueError, match="chronological"):
        report(list(reversed(rows)))


def test_interval_coverage_compares_only_hours_both_methods_forecast():
    rows = [(4.0, 4.1, 4.9), (4.0, 4.4, None), (4.0, None, 4.0), (4.0, 5.0, 4.1)]
    scored = _score(rows, 0.5, (0.25, 0.95))
    assert scored["paired_hours"] == scored["paired_interval"]["hours"] == 2
    assert scored["paired_interval"]["candidate_coverage"] == 0.5
    assert scored["paired_interval"]["planner_hourly_coverage"] == 1.0
    assert scored["calibrated_interval_count"] == 3  # Old candidate-only summary stays intact.
    assert _score(rows, 0.5, (0.25, None))["paired_interval"] is None
    assert _score(rows[1:3], 0.5, (0.25, 0.95))["paired_interval"] is None


def test_small_chronological_cohort_does_not_claim_calibrated_intervals():
    rows = [e.EvidenceHour(r.ts, r.mode, r.x, r.x[0], r.cop, r.count, "computed_power_meter")
            for r in synthetic()[:35] if r.x is not None]
    out = report(rows)["heating"]
    assert out["paired_interval_calibration"]["hours"] < 12
    assert out["paired_interval_calibration"]["candidate_radius"] is None
    assert out["paired_interval_calibration"]["planner_hourly_radius"] is None
    assert all(group["paired_interval"] is None for group in out["quality"].values())


def test_cli_leaves_local_copy_untouched_and_prints_no_raw_observations(tmp_path, monkeypatch, capsys):
    db_path = tmp_path / "private-home-copy.db"
    cols = ("ts", *BASE)
    with closing(sqlite3.connect(db_path)) as db:
        db.execute(f"CREATE TABLE cop_samples ({','.join(cols)})")
        db.executemany(f"INSERT INTO cop_samples VALUES ({','.join('?' for _ in cols)})",
                       [tuple(_row(ts)[key] for key in cols) for ts in ROWS])
        db.commit()
    before = db_path.read_bytes()
    monkeypatch.setattr(sys, "argv", ["replay", "--db-copy", str(db_path), "--first-ts", "0", "--last-ts", str(e.HOUR)])
    main()
    out = capsys.readouterr().out
    data = json.loads(out)
    assert db_path.read_bytes() == before
    assert str(db_path) not in out and "rows_raw" not in data
    assert data["cohort"] == "local_copy" and data["qualification"]["target_hours"] == 1
    assert data["recorded_health_or_meter_truth"] is None


def test_policy_charges_fallback_and_records_missing_planner():
    x = _score([(3, 3.5, 3.2), (3, None, 4), (3, 3, None)], None, (None, None))
    assert x["with_fallback"]["hours"] == 2 and x["with_fallback"]["unscored"] == 1
    assert x["with_fallback"]["policy"]["mae"] == .75
    assert x["with_fallback"]["planner"]["mae"] == .6
