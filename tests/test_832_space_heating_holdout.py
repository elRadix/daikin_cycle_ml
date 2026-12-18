"""Chronological P2 replay accepts only inputs available at issue time."""

from __future__ import annotations

import datetime as dt
import gzip
import json
import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest

from tools import replay_space_heating_v3 as replay


def test_synthetic_response_by_emitter_and_coverage():
    scores = replay.evaluate(replay.synthetic())
    for emitter, min_baseline in (("underfloor", .5), ("radiators", .25), ("fan_coils", .2)):
        row = scores[emitter]
        assert row["paired_slots"] == row["availability"]["candidate_slots"] == 8
        assert row["immediate_mae_k"] > min_baseline
        assert row["delayed_mae_k"] < .001
        assert row["delayed_interval_coverage"] == 1
        assert row["observed_endpoint_below_target_degree_hours"] == pytest.approx(
            row["delayed_endpoint_below_target_degree_hours"], abs=.001)
        assert row["observed_endpoint_below_target_hours"] == row["delayed_endpoint_below_target_hours"]
        assert row["immediate_endpoint_below_target_hours"] < row["delayed_endpoint_below_target_hours"]
    mixed = scores["unsupported"]
    assert mixed["availability"]["unsupported_emitter"] == 1
    assert mixed["availability"]["immediate_slots"] == 8
    assert mixed["availability"]["candidate_slots"] == mixed["paired_slots"] == 0
    assert mixed["delayed_interval_coverage"] is None


@pytest.mark.parametrize(("changes", "reason"), [
    ({"emitter": "unknown"}, "unsupported_emitter"),
    ({"delay_validated": False}, "missing_validated_delay_or_warm_start"),
    ({"delay_h": None}, "missing_validated_delay_or_warm_start"),
    ({"pending_kw": None}, "missing_validated_delay_or_warm_start"),
    ({"pending_ts": 0.0}, "missing_validated_delay_or_warm_start"),
    ({"pending_kw": (.8, .2)}, "invalid_warm_start"),
    ({"outdoor_support_c": (2.0, 3.0)}, "outside_learned_weather"),
])
def test_candidate_abstains_without_changing_the_immediate_forecast(changes, reason):
    origin, slots, _ = replay.synthetic()[0]
    baseline, _ = replay.predict(origin, slots)
    rows, got = replay.predict(replace(origin, **changes), slots)
    assert got == reason
    assert [r.immediate_c for r in rows] == [r.immediate_c for r in baseline]
    assert all(r.delayed_low_c is None and r.delayed_high_c is None for r in rows)


@pytest.mark.parametrize("changes", [
    {"model_made_ts": 2_000_001}, {"training_through_ts": 2_000_001},
    {"room_ts": 2_000_001}, {"room_ts": 1_999_700}, {"mode": "dhw"}, {"mode": "defrost"},
    {"ua_w_k": float("inf")}, {"capacity_kwh_k": 0.0}, {"gains_kw": -1},
])
def test_entire_episode_has_no_prediction_when_origin_is_not_valid(changes):
    origin, slots, _ = replay.synthetic()[0]
    assert replay.predict(replace(origin, **changes), slots) == ([], "missing_decision_inputs")


def test_forecast_issuance_partial_slot_and_contiguity():
    o, slots, _ = replay.synthetic()[0]
    first = slots[0]
    for s in (
        replace(first, issued_ts=o.ts + 1), replace(first, issued_ts=o.ts - 10801),
        replace(first, start_ts=o.ts + 1), replace(first, end_ts=o.ts + 29),
        replace(first, outdoor_c=float("nan")), replace(first, planned_heat_kw=-1),
    ):
        assert replay.predict(o, [s, *slots[1:]]) == ([], "missing_stale_or_noncontiguous_forecast")
    assert replay.predict(o, []) == ([], "no_horizon")

    half = o.ts + 1800
    partial = replace(o, ts=half, room_ts=half, pending_ts=half)
    rows, reason = replay.predict(partial, [replace(first, start_ts=half), *slots[1:]])
    assert reason is None
    assert rows[0].hours == .5 and rows[0].end_ts == first.end_ts and rows[1].hours == 1


@pytest.mark.parametrize(("changes", "reason"), [
    ({"phase": "dhw"}, "unverified_heat_path"), ({"phase": "defrost"}, "unverified_heat_path"),
    ({"phase": "restart"}, "unverified_heat_path"), ({"phase": "buh"}, "unverified_heat_path"),
    ({"delivered_heat_kw": None}, "unverified_heat_path"), ({"delivered_heat_kw": .5}, "unexecuted_dispatch"),
])
def test_no_counterfactual_truth_after_a_different_or_unproven_heat_path(changes, reason):
    o, slots, actual = replay.synthetic()[0]
    scores = replay.evaluate([(o, slots, [*actual[:1], replace(actual[1], **changes), *actual[2:]])])
    row = scores["underfloor"]
    assert row["availability"]["candidate_slots"] == 8
    assert row["paired_slots"] == 1 and row["availability"][reason] == 7


@pytest.mark.parametrize("index", [0, 1])
def test_idle_cannot_supply_positive_heat_even_if_close_to_plan(index):
    o, slots, actual = replay.synthetic()[0]
    # The first slot plans zero; a tiny measured positive value is within the
    # dispatch tolerance but still contradicts verified idle. The second slot
    # plans active heat; giving it the exact planned power cannot cure the label.
    contradictory = replace(actual[index], phase="idle", delivered_heat_kw=(.04, 5.0)[index])
    actual[index] = contradictory
    row = replay.evaluate([(o, slots, actual)])["underfloor"]
    assert row["availability"]["candidate_slots"] == 8
    assert row["paired_slots"] == index
    assert row["availability"]["unverified_heat_path"] == 8 - index
    assert "unexecuted_dispatch" not in row["availability"]


def test_missing_room_can_skip_endpoint_but_not_bridge_missing_heat():
    o, slots, actual = replay.synthetic()[0]
    rows = replay.evaluate([(o, slots, [replace(actual[0], room_c=None), *actual[1:]])])
    assert rows["underfloor"]["paired_slots"] == 7
    assert rows["underfloor"]["availability"]["missing_room_outcome"] == 1
    rows = replay.evaluate([(o, slots, actual[1:])])
    assert rows["underfloor"]["paired_slots"] == 0
    assert rows["underfloor"]["availability"]["unverified_heat_path"] == 8
    with pytest.raises(ValueError, match="ambiguous"):
        replay.evaluate([(o, slots, [actual[0], *actual])])
    with pytest.raises(ValueError, match="overlapping"):
        replay.evaluate([(o, slots, actual), (o, slots, actual)])


def test_duration_accounting_separates_prediction_availability_from_qualified_outcomes():
    heat, rad, fan, mixed = replay.synthetic()
    o, slots, actual = heat
    half = o.ts + 1800
    heat = (
        replace(o, ts=half, room_ts=half, pending_ts=half),
        [replace(slots[0], start_ts=half), *slots[1:]],
        [actual[0], replace(actual[1], room_c=None), replace(actual[2], delivered_heat_kw=None), *actual[3:]],
    )
    o, slots, actual = rad
    rad = (o, [replace(slots[0], issued_ts=o.ts + 1), *slots[1:]], actual)
    o, slots, actual = fan
    fan = (o, slots, [*actual[:1], replace(actual[1], delivered_heat_kw=0), *actual[2:]])
    rows = replay.evaluate([heat, rad, fan, mixed])
    assert rows["underfloor"]["paired_hours"] == .5
    assert rows["underfloor"]["hours_accounting"] == {
        "requested": 7.5, "immediate_available": 7.5, "candidate_available": 7.5,
        "abstained_by_reason": {"missing_room_outcome": 1, "unverified_heat_path": 6},
    }
    assert rows["radiators"]["hours_accounting"] == {
        "requested": 8, "immediate_available": 0, "candidate_available": 0,
        "abstained_by_reason": {"missing_stale_or_noncontiguous_forecast": 8},
    }
    assert rows["fan_coils"]["hours_accounting"]["abstained_by_reason"] == {"unexecuted_dispatch": 7}
    assert rows["unsupported"]["hours_accounting"] == {
        "requested": 8, "immediate_available": 8, "candidate_available": 0,
        "abstained_by_reason": {"candidate_abstained": 8},
    }
    for row in rows.values():
        accounting = row["hours_accounting"]
        assert row["paired_hours"] + sum(accounting["abstained_by_reason"].values()) == accounting["requested"]


def test_unknown_duration_does_not_invent_hours_when_episode_abstains():
    o, slots, actual = replay.synthetic()[0]
    row = replay.evaluate([(o, [*slots[:-1], replace(slots[-1], end_ts=float("nan"))], actual)])["underfloor"]
    assert row["availability"]["requested_slots"] == 8
    assert row["availability"]["unknown_duration_slots"] == 1
    assert row["hours_accounting"] == {
        "requested": 7, "immediate_available": 0, "candidate_available": 0,
        "abstained_by_reason": {"missing_stale_or_noncontiguous_forecast": 7},
    }
    assert replay.evaluate([(o, [], [])])["underfloor"]["hours_accounting"] == {
        "requested": 0, "immediate_available": 0, "candidate_available": 0, "abstained_by_reason": {},
    }


def test_public_fixture_has_limited_chronological_daily_evidence_but_no_room_or_cost():
    x = replay.recorded()
    assert x["counts"] == {"archived_forecasts": 8, "issued_before_target_day": 8,
                           "logged_heat_available": 8, "native_cop_available": 8, "weather_matched_available": 8,
                           "weather_matched_fallback": 0, "no_finalized_outcome": 3, "valid_daily_outcome": 5}
    assert x["daily_heat_kwh"]["paired_days"] == x["daily_conditional_cop"]["paired_days"] == 5
    assert x["daily_heat_kwh"]["baseline_mae"] == pytest.approx(11.2714)
    assert x["daily_heat_kwh"]["candidate_mae"] == pytest.approx(7.7330)
    assert x["daily_conditional_cop"]["baseline_mae"] == pytest.approx(.12422)
    assert x["daily_conditional_cop"]["candidate_mae"] == pytest.approx(.092)
    assert x["indoor_holdout"]["paired_origins"] == 0
    assert x["indoor_holdout"]["room_mae_k"] is x["comparable_comfort_cost"] is None


def test_archive_rejects_revised_future_and_prematurely_finalized_rows(tmp_path: Path):
    tz = dt.timezone(dt.timedelta(hours=1))
    def epoch(s: str) -> float:
        return dt.datetime.fromisoformat(s).replace(tzinfo=tz).timestamp()
    db = sqlite3.connect(":memory:")
    db.executescript(
        "CREATE TABLE model_state (key,value_json,updated_ts);"
        "CREATE TABLE daily_stats (day,data_json,checks,finalised,updated_ts,mode);"
        "CREATE TABLE cop_samples (mode,thermal_kw,is_reconstructed);")
    data = {"outdoor_run_mean": 5.2, "th_kwh": 80, "el_kwh": 20, "cop": 4}
    for date, available in (
        ("2026-12-01", "2026-12-03T02:00:00"),
        ("2026-12-02", "2026-12-10T02:00:00"),  # Retrospective revision: exclude.
        ("2026-12-03", "2026-12-03T02:00:00"),  # Day incomplete at claimed finalization.
        ("2026-12-05", "2026-12-07T02:00:00"),  # Complete target.
    ):
        db.execute("INSERT INTO daily_stats VALUES (?,?,?,1,?,'heating')",
                   (date, json.dumps(data), "", epoch(available)))
    early = epoch("2026-12-04T22:00:00")
    future = epoch("2026-12-06T01:00:00")
    for day, made in (("2026-12-05", early), ("2026-12-06", future)):
        db.execute("INSERT INTO model_state VALUES (?,?,?)",
                   (f"forecast_log.{day}", json.dumps({"made_ts": made, "t_out": 5.2, "heat_kwh": 81}), made + 1))
    path = tmp_path / "fake-fixture.sql.gz"
    path.write_bytes(gzip.compress("\n".join(db.iterdump()).encode()))
    db.close()
    x = replay.recorded(path)
    assert x["counts"]["no_valid_issuance"] == 1
    assert x["counts"]["weather_matched_fallback"] == 1
    assert x["counts"]["native_cop_available"] == 0
    assert x["daily_heat_kwh"]["paired_days"] == 0
    assert x["daily_heat_kwh"]["candidate_mae"] is None


def test_policy_includes_fallback_but_cannot_credit_unverified_heat():
    origin, slots, actual = replay.synthetic()[0]
    case = replace(origin, delay_validated=False), slots, actual
    result = replay.evaluate([case])["underfloor"]
    assert result["paired_slots"] == 0
    policy = result["with_fallback"]
    assert policy["policy_mae_k"] == policy["baseline_mae_k"] > 0
    assert policy["unscored_fraction"] == 0
    actual[1] = replace(actual[1], phase="defrost")
    partial = replay.evaluate([case])["underfloor"]["with_fallback"]
    assert partial["evaluated_h"] == 1 and partial["unscored_fraction"] == .875
    assert replay.evaluate([(origin, [], [])])["underfloor"]["with_fallback"]["policy_mae_k"] is None
