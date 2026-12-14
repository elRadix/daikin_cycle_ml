"""Offline schedules share initial conditions and evidence, not device commands."""

import json
import subprocess
import sys

import pytest

from scripts.dhw_shadow_replay import compare_day


def window(start_s, end_s, source="heat_pump"):
    return {"start_s": start_s, "end_s": end_s, "source": source}


def recorded_day():
    return {
        "evidence": "recorded_day_inputs",
        "duration_s": 86400,
        "step_s": 900,
        "capacity_kwh": 10,
        "initial_kwh": 2,
        "currency": "EUR",
        "normal": [window(3600, 4500)],
        "preview": [window(7200, 8100)],
        "intervals": [
            {"offset_s": t, "draw_kwh": 3 if t == 10800 else 0, "loss_kwh": 0,
             "heat_pump_cop": 3, "heat_pump_kw": 4,
             "tariff_per_kwh": 0.1 if t == 7200 else 0.4}
            for t in range(0, 86400, 900)
        ],
    }


def test_complete_day_price_and_backup_are_labeled_as_modeled():
    day = recorded_day()
    result = compare_day(day)
    assert result["basis"] == "modeled" and result["input_evidence"] == "recorded_day_inputs"
    assert result["outcome"] == "preview_models_lower_cost"
    assert result["modeled_cost_reduction"] == pytest.approx(0.3)
    assert result["preview"]["draw_served_kwh"] == result["normal"]["draw_served_kwh"] == 3
    assert result["preview"]["heat_pump_starts"] == result["normal"]["heat_pump_starts"] == 1
    assert result["preview"]["end_reserve_kwh"] == result["normal"]["end_reserve_kwh"] == 2

    day["preview"] = [window(7200, 8100, "backup")]
    day["intervals"][8]["backup_kw"] = 12
    actual = compare_day(day)
    assert actual["preview"]["backup_electric_kwh"] == 3
    assert actual["preview"]["backup_starts"] == 1
    assert actual["preview"]["heat_pump_starts"] == 0


@pytest.mark.parametrize("price", [None, "0.1", float("inf")])
def test_unpriced_day_cannot_claim_savings(price):
    day = recorded_day()
    day["intervals"][8]["tariff_per_kwh"] = price
    result = compare_day(day)
    assert result["outcome"] == "cost_evidence_missing"
    assert result["preview"]["unmet_draw_kwh"] == 0
    assert result["preview"]["electric_cost"] is result["normal"]["electric_cost"] is None
    assert result["modeled_cost_reduction"] is None


@pytest.mark.parametrize("damage", ["interval", "draw", "cop", "initial", "duplicate", "backup"])
def test_sparse_or_invalid_evidence_cannot_report_success(damage):
    day = recorded_day()
    if damage == "interval":
        day["intervals"].pop()
    elif damage == "duplicate":
        day["intervals"][8] = day["intervals"][7]
    elif damage == "draw":
        del day["intervals"][8]["draw_kwh"]
    elif damage == "cop":
        del day["intervals"][8]["heat_pump_cop"]
    elif damage == "backup":
        day["preview"] = [window(7200, 8100, "backup")]
    else:
        day["initial_kwh"] = True
    result = compare_day(day)
    assert result["outcome"] == "insufficient_evidence"
    assert "preview" not in result and "normal" not in result


def test_service_and_end_reserve_take_precedence_over_price():
    day = recorded_day()
    day["intervals"][12]["draw_kwh"] = 4
    day["preview"] = [window(11700, 12600)]
    day["intervals"][13]["tariff_per_kwh"] = 0.01
    result = compare_day(day)
    assert result["outcome"] == "keep_normal_service_or_reserve"
    assert result["preview"]["unmet_draw_kwh"] == 2
    assert result["modeled_cost_reduction"] is None

    day["preview"] = []
    day["intervals"][12]["draw_kwh"] = 0
    result = compare_day(day)
    assert result["outcome"] == "keep_normal_service_or_reserve"
    assert result["preview"]["unmet_draw_kwh"] == result["normal"]["unmet_draw_kwh"] == 0


def test_equal_schedule_reports_no_gain_and_cli_is_read_only(tmp_path):
    day = recorded_day()
    day["evidence"] = "synthetic"
    day["preview"] = day["normal"]
    path = tmp_path / "shadow.json"
    payload = json.dumps(day)
    path.write_text(payload, encoding="utf-8")
    run = subprocess.run([sys.executable, "scripts/dhw_shadow_replay.py", str(path)],
                         check=True, capture_output=True, text=True)
    result = json.loads(run.stdout)
    assert result["input_evidence"] == "synthetic"
    assert result["outcome"] == "no_demonstrated_gain"
    assert result["modeled_cost_reduction"] is None
    assert path.read_text(encoding="utf-8") == payload


def test_batch_compares_each_day_and_rolls_up_matched_service():
    from scripts.dhw_shadow_replay import compare_days

    days = [{**recorded_day(), "date": f"2026-12-{day:02d}", "evidence": "synthetic"} for day in (10, 11)]
    both = compare_days(days)
    assert both["input_evidence"] == "synthetic"
    assert both["counts"] == {"requested": 2, "compared": 2, "excluded": 0}
    assert both["outcome"] == "preview_models_lower_cost"
    assert both["modeled_cost_reduction"] == pytest.approx(.6)
    assert both["compared_totals"]["preview"]["heat_pump_starts"] == 2

    # A cheap bad day cannot hide behind an unchanged result on another day.
    days[1]["intervals"][12]["draw_kwh"] = 4
    days[1]["preview"] = [window(11700, 12600)]
    days[1]["intervals"][13]["tariff_per_kwh"] = .01
    worse = compare_days(days)
    assert worse["outcome"] == "keep_normal_service_or_reserve"
    assert worse["service_regression_dates"] == ["2026-12-11"]
    assert worse["modeled_cost_reduction"] is None


def test_batch_distinguishes_incomplete_dates_rates_and_evidence():
    from scripts.dhw_shadow_replay import compare_days

    day1 = {**recorded_day(), "date": "2026-12-10"}
    day2 = {**recorded_day(), "date": "2026-12-11"}
    assert compare_days([])["outcome"] == "insufficient_evidence"
    assert compare_days([day1, day1])["reason"] == "use distinct ISO local dates"
    assert compare_days([day1, {**day2, "evidence": "synthetic"}])["reason"] == "do not mix synthetic and recorded days"
    day2["currency"] = "GBP"
    mixed_currency = compare_days([day1, day2])
    assert mixed_currency["outcome"] == "cost_evidence_missing"
    assert mixed_currency["compared_totals"]["normal"]["electric_cost"] is None
    del day2["intervals"][9]["draw_kwh"]
    sparse = compare_days([day1, day2])
    assert sparse["outcome"] == "insufficient_evidence"
    assert sparse["counts"] == {"requested": 2, "compared": 1, "excluded": 1}
    assert sparse["modeled_cost_reduction"] is None
