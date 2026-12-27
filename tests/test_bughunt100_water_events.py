"""Conservative tank observations and source-bound reversal evidence."""

from __future__ import annotations

import datetime as dt

import pytest

from custom_components.daikin_cycle_ml.engine import dhw_balance as balance
from custom_components.daikin_cycle_ml.engine import dhw_learning as learning
from custom_components.daikin_cycle_ml.engine import dhw_profile as profile
from custom_components.daikin_cycle_ml.engine import dhw_stock as stock
from custom_components.daikin_cycle_ml.engine import dhw_tank as tank
from custom_components.daikin_cycle_ml.engine.defrost_evidence import DefrostEvidence, Observation

DAY = 86400
T0 = 1_798_848_000.0  # exact UTC midnight
OBS = tank.OBSERVED
BOTH = tank.OBSERVED | tank.HOURLY


def _day_at(ts: float) -> profile.Day:
    d = dt.datetime.fromtimestamp(ts, dt.UTC).date()
    return d.isoformat(), d.weekday()


def test_standing_loss_rejects_held_cooling_after_live_observation() -> None:
    samples = [(T0, 52.0, OBS)]
    samples += [(T0 + m * 60, 52.0 - m / 120, 0) for m in range(1, 200)]
    # The cache contains held/unqualified points, not a measured cooling window.
    assert tank.standing_loss(samples, []) is None


def test_standing_loss_never_calibrates_from_tank_defrost() -> None:
    samples = [(T0 + m * 60, 52.0 - (3 if m >= 90 else 0), OBS | (tank.DEFROSTING if m == 90 else 0))
               for m in range(240)]
    # The thermal reversal and settling break the sole four-hour window.
    assert tank.standing_loss(samples, []) is None
    ordinary = [(ts, 52.0 - i / 120, OBS) for i, (ts, _, _) in enumerate(samples)]
    loss = tank.standing_loss(ordinary, [])
    assert loss is not None and loss["k_per_h"] == pytest.approx(.5)


def test_modern_profile_coverage_does_not_count_held_minutes() -> None:
    samples = [(T0 + m * 60, 52.0, OBS if m % 10 == 0 else 0) for m in range(1440)]
    date = _day_at(T0)[0]
    assert profile.days_of(samples, _day_at)[date][1] == pytest.approx(.1)
    legacy = [(ts, temp, 0) for ts, temp, _ in samples]
    assert profile.days_of(legacy, _day_at)[date][1] == 1


def test_reconstructed_observations_cannot_validate_activity_or_quiet_days() -> None:
    samples = [(T0 + m * 60, 50.0, BOTH) for m in range(1440)]
    today = dt.datetime.fromtimestamp(T0 + DAY, dt.UTC).date()
    assert not profile.absent(samples, None, T0 + DAY)
    assert profile.quiet_weekdays(samples, [], today, dt.UTC) == {}
    assert learning.facts(samples, [], today, dt.UTC) == {}
    # Reconstructed flags cannot establish an observed reheat endpoint.
    heat = [(ts, v, f | tank.HEATING) for ts, v, f in samples[:3]]
    assert tank.observed_reheats(heat, T0, T0 + 300) == []
    assert tank.last_observed_reheat(heat, T0, T0 + 300) is None


def test_reconstructed_modern_prefix_cannot_be_a_legacy_shower() -> None:
    assert tank.draws([(T0, 50, BOTH), (T0 + 60, 48, BOTH)], 230) == []


def test_regular_actual_reports_can_skip_one_held_minute_in_loss() -> None:
    rows = [(T0 + m * 60, 52 - m / 120 if m % 2 == 0 else 20,
             OBS if m % 2 == 0 else 0) for m in range(241)]
    loss = tank.standing_loss(rows, [])
    assert loss is not None and loss["k_per_h"] == pytest.approx(.5)


def test_defrost_only_does_not_create_observed_tank_reheat() -> None:
    rows = [(T0 + m * 60, 50 - m, OBS | tank.HEATING | tank.DEFROSTING) for m in range(3)]
    assert tank.observed_reheats(rows, T0, T0 + 300) == []
    assert tank.last_observed_reheat(rows, T0, T0 + 300) is None
    resumed = [(T0 + 180, 48, OBS | tank.HEATING)]
    assert tank.last_observed_reheat([*rows, *resumed], T0, T0 + 300) == {
        "first_ts": T0 + 180, "last_ts": T0 + 180, "auxiliary": False}


def test_cross_midnight_draw_cannot_certify_next_day_as_no_use() -> None:
    samples = [(T0 + m * 60, 52.0, OBS) for m in range(3 * 1440)]
    today = dt.datetime.fromtimestamp(T0 + 3 * DAY, dt.UTC).date()
    draw = {"onset_ts": T0 + DAY - 120, "end_ts": T0 + DAY + 300, "kwh": 2.0}
    assert len(learning.facts(samples, [], today, dt.UTC)) == 3
    assert learning.facts(samples, [draw], today, dt.UTC) == {today - dt.timedelta(days=1): []}
    assert profile.quiet_weekdays(samples, [draw], today, dt.UTC) == {"monday": 1}
    assert profile.quiet_weekdays(samples, [], today, dt.UTC) == {"saturday": 1, "sunday": 1, "monday": 1}


def _obs(ts: float, defrost: bool, oil: bool | None) -> Observation:
    return Observation(ts, "pump", True, "heating", defrost, oil=oil,
                       electric_w=1000, thermal_kw=2, buh_w=0)


def test_oil_receipt_loss_during_wide_defrost_never_closes_unproven_event() -> None:
    evidence = DefrostEvidence()
    evidence.observe(_obs(T0, False, False))
    evidence.observe(_obs(T0 + 60, True, True))
    evidence.observe(_obs(T0 + 120, True, None))
    evidence.observe(_obs(T0 + 180, False, None))
    assert evidence.events == [] and evidence.exposure_s is None


def test_defrost_with_optional_oil_never_reported_still_closes() -> None:
    evidence = DefrostEvidence()
    evidence.observe(_obs(T0, False, None))
    evidence.observe(_obs(T0 + 60, True, None))
    evidence.observe(_obs(T0 + 120, False, None))
    assert len(evidence.events) == 1 and evidence.events[0]["operation"] == "defrost"



def test_explicit_oil_end_before_defrost_end_is_retained_if_oil_later_missing() -> None:
    evidence = DefrostEvidence()
    evidence.observe(_obs(T0, False, False))
    evidence.observe(_obs(T0 + 60, True, True))
    evidence.observe(_obs(T0 + 120, True, False))
    evidence.observe(_obs(T0 + 180, True, None))
    evidence.observe(_obs(T0 + 240, False, None))
    assert len(evidence.events) == 1 and evidence.events[0]["operation"] == "overlap"



def test_tank_reversal_and_settling_are_not_small_use_evidence() -> None:
    rows = [(T0, 54, tank.HEATING | OBS), (T0 + 1860, 54, OBS),
            (T0 + 1920, 52, OBS | tank.DEFROSTING), (T0 + 1980, 52, OBS)]
    assert balance._small(rows, T0, T0 + 2100, [], 0, 230) == []
    interrupted = [(T0, 54, tank.HEATING | OBS), (T0 + 1740, 54, OBS | tank.DEFROSTING),
                   (T0 + 1860, 54, OBS), (T0 + 1920, 52, OBS)]
    assert balance._small(interrupted, T0, T0 + 2100, [], 0, 230) == []
    rows = [(T0, 54, tank.HEATING | OBS)]
    for m in range(1, 180):
        flags = OBS | (tank.DEFROSTING if m in (40, 110) else 0)
        temp = 54 - sum(.2 for start in (40, 110) for delay in (1, 6, 11) if m >= start + delay)
        rows.append((T0 + m * 60, temp, flags))
    assert balance.weak_use_candidates(rows, [], .2, T0) == []
    assert not balance.someone_home(rows, [], .2, T0)


def test_reconstructed_modern_prefix_cannot_calibrate_legacy_stock() -> None:
    rows = [(T0, 40, BOTH)]
    runs = []
    for i in range(5):
        start = T0 + 7200 * (i + 1)
        rows.extend([(start, 39., 0), (start + 3600, 54., 0)])
        runs.append(dict(start_ts=start, end_ts=start + 3600, kwh=8., compressor_only=True))
    assert balance.calibration_samples(rows) == []
    assert stock.learn(rows, runs, 230) is None
