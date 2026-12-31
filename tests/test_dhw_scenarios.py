"""Chronological, source-bound scenario diagnostics."""
import datetime as dt
import math
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml.engine import dhw_risk
from scripts import dhw_scenarios as study
from scripts.dhw_policy_replay import BACKENDS


def fixture(backend="onecta", context="normal", target=dt.date(2026, 12, 31)):
    source = dict(backend=backend, model="trial", route="tank", primary="lower", upper="upper", epoch="1",
                  volume_verified=True, litres=230, mapping_verified=True, evidence="synthetic")
    issued = dt.datetime.combine(target, dt.time(), ZoneInfo("Europe/Brussels")).timestamp() - 7200
    days = []
    for i in range(2, 58):
        date = target - dt.timedelta(days=i)
        if (date.weekday() < 5) != (target.weekday() < 5):
            continue
        hourly = [0.] * 24
        if len(days) % 2:
            hourly[7:9] = [2., 3.]
        days.append(dict(source, date=date.isoformat(), recorded=issued, hourly_kwh=hourly,
                         context=context, complete=True, reconciled=True))
        if len(days) == 10:
            break
    run = dict(source, start=issued-7200, end=issued-3600, recorded=issued, defrost=False,
               after=issued-3000, idle_verified=True, no_draw_verified=True, positions_verified=True,
               lower_c=45, upper_c=53, after_lower_c=48, after_upper_c=50, pair_age_s=20,
               meter_split_verified=True, compressor_heat_kwh=3, compressor_electric_kwh=1,
               auxiliary_electric_kwh=0)
    return dict(source, zone="Europe/Brussels", target=target.isoformat(), context=context,
                issued=issued, days=days, runs=[run])


@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize("context", study.CONTEXTS)
def test_daily_cumulative_quantiles_and_stratification(backend, context):
    data = fixture(backend, context)
    result = study.compare(data)
    assert result["mode"] == "comparison_only" and result["basis"] == "synthetic"
    demand = result["demand"]
    assert demand["days"] == 10 and demand["p50_kwh"][6:9] == [0, 1, 2.5]
    assert demand["p90_kwh"][6:9] == [0, 2, 5]
    assert result["thermal"]["possible_mixing"] == 1
    assert result["thermal"]["compressor"]["ordinary"] == {"runs": 1, "median_kw": 1, "median_cop": 3}
    data["days"][0]["hourly_kwh"][23] = 50
    # Check the offline upper rank against the existing shortfall study
    # without letting its reserve settings participate in the prediction.
    totals = sorted(sum(row["hourly_kwh"]) for row in data["days"])
    rank = math.ceil(dhw_risk.PERCENTILE * len(totals))
    assert study.compare(data)["demand"]["p90_kwh"][-1] == totals[rank - 1] == 5


def test_unknown_quiet_day_is_never_zero_and_context_expires():
    data = fixture()
    for i, patch in enumerate([{"complete": False}, {"reconciled": False}, {"recorded": data["issued"]+1},
                               {"context": "away"}, {"context": "guests"}]):
        data["days"][i].update(patch)
    demand = study.compare(data)["demand"]
    assert demand["days"] == 5 and demand["status"] == "insufficient_evidence"
    data["context"] = "guests"
    assert study.compare(data)["demand"]["days"] == 1
    data["context"] = "away"
    assert study.compare(data)["status"] == "insufficient_evidence"


@pytest.mark.parametrize("target", [dt.date(2026, 3, 29), dt.date(2026, 10, 25)])
def test_dst_does_not_invent_fixed_length_day(target):
    assert study.compare(fixture(target=target))["demand"]["status"] == "insufficient_evidence"
    assert study.compare(fixture(target=target + dt.timedelta(days=7)))["demand"]["days"] == 9


@pytest.mark.parametrize("patch", [dict(no_draw_verified=False), dict(positions_verified=False),
                                   dict(pair_age_s=121), dict(idle_verified=False), dict(compressor_heat_kwh=0),
                                   dict(meter_split_verified=False)])
def test_do_not_guess_mixing_or_unmetered_energy(patch):
    data = fixture()
    data["runs"][0].update(patch)
    thermal = study.compare(data)["thermal"]
    assert thermal["idle_pairs"] == 0 and thermal["possible_mixing"] is None
    if "meter_split_verified" in patch:
        assert thermal["metered_auxiliary_kwh"] is None and thermal["excluded_runs"] == 1


def test_defrost_and_auxiliary_stay_separate():
    data = fixture()
    data["runs"][0].update(defrost=True, auxiliary_electric_kwh=2)
    result = study.compare(data)["thermal"]
    assert result["compressor"] == {"defrost": {"runs": 1, "median_kw": 1, "median_cop": 3}}
    assert result["metered_auxiliary_kwh"] == 2 and result["idle_pairs"] == 0


@pytest.mark.parametrize(("key", "patch"), [
    ("days", {"hourly_kwh": [0] * 23}), ("days", {"epoch": "2"}), ("days", {"evidence": "historical"}),
    ("runs", {"compressor_electric_kwh": 0}), ("runs", {"model": "other"}), ("runs", {"end": 0}),
    ("runs", {"after_upper_c": float("nan")}), ("runs", {"recorded": 1e11}),
])
def test_incomparable_evidence(key, patch):
    data = fixture()
    data[key][0].update(patch)
    assert study.compare(data) == {"mode": "comparison_only", "status": "insufficient_evidence"}
    data = fixture()
    data[key].append(data[key][0])
    assert study.compare(data)["status"] == "insufficient_evidence"
