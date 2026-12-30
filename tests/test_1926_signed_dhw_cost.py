"""Signed DHW tariffs, compared with a meter-side opportunity-cost oracle."""

import pytest

from custom_components.daikin_cycle_ml.engine import day_plan, dhw_best_time

H = 3600.0


@pytest.mark.parametrize(
    ("import_rate", "export_rate"),
    [
        (-0.20, 0.10),
        (-0.10, -0.04),
        (0.05, 0.35),
        (0.20, 0.35),
        (0.20, 0.05),
        (0.20, -0.10),
        (-0.20, -0.40),
        (0.15, 0.15),
    ],
)
def test_dhw_self_consumed_solar_opportunity_cost_matches_meter_balance(import_rate, export_rate):
    # One hour, 1 kWh electric needed; 0.6 kWh independently established
    # export opportunity after the 20% forecast safety margin.
    start = 12 * H
    export = {start: 0.72}
    solar = {start: 0.72}
    got = dhw_best_time.run(
        start,
        heat=4.0,
        cop=4.0,
        hours=1.0,
        solar=solar,
        export=export,
        price=lambda _: import_rate,
        export_rate=export_rate,
    )
    expected = 0.4 * import_rate + 0.6 * export_rate
    assert got["solar_kwh"] == pytest.approx(0.6, abs=0.001)
    assert got["cost"] == pytest.approx(expected, abs=0.00051)


def test_dhw_best_time_does_not_move_to_a_more_expensive_export_opportunity():
    hours = {h * H: 0.5 for h in range(24)}
    hours[11 * H] = 0.10
    hours[12 * H] = 0.05
    result = dhw_best_time.plan(
        [{"weekday": "monday", "time_s": 11 * H}],
        days=[(0.0, "monday")],
        now=7 * H,
        t_at=lambda _: 6.0,
        model={"a": 4.0, "b": 0.0, "t_min": -5.0, "t_max": 15.0},
        kwh_heat=4.0,
        kw=4.0,
        solar={12 * H: 3.0},
        export={12 * H: 3.0},
        price=hours.get,
        export_rate=0.30,
    )
    # 11:00 grid cost 10 cents; 12:00 forfeits 30 cents export.
    assert result["boost"] is None, result["boost"]


def test_planner_dhw_fallback_does_not_recommend_dearer_solar_slot():
    hours = [h * H for h in range(8, 15)]
    price = [{"ts": h, "v": 0.05 if h == 12 * H else 0.10 if h == 14 * H else 0.50} for h in hours]
    solar = [{"ts": h, "kw": 3.0 if h == 12 * H else 0.0} for h in hours]
    weather = [{"ts": h, "v": 6.0} for h in hours]
    result = day_plan.dhw_moves(
        [14 * H],
        hours=hours,
        now=8 * H,
        price=price,
        solar=solar,
        t_out=weather,
        cop_at=lambda _: 4.0,
        heat_kwh=4.0,
        loss_kw=0.0,
        export_price=0.30,
    )
    assert not result[0]["moved"], result


@pytest.mark.parametrize(
    ("import_rate", "export_rate", "solar_kw", "moved"),
    [
        (-0.20, 0.30, 3.0, False),
        (0.30, -0.10, 3.0, True),
        (-0.20, 0.30, 0.1, True),  # insufficient verified surplus: still import
        (0.30, None, 3.0, False),  # no known export tariff
    ],
)
def test_fallback_signed_rate_respects_surplus(import_rate, export_rate, solar_kw, moved):
    hours = [h * H for h in range(8, 15)]
    price = [
        {"ts": h, "v": import_rate if h == 12 * H else 0.10 if h == 14 * H else 0.50} for h in hours
    ]
    solar = [{"ts": h, "kw": solar_kw if h == 12 * H else 0.0} for h in hours]
    weather = [{"ts": h, "v": 6.0} for h in hours]
    result = day_plan.dhw_moves(
        [14 * H],
        hours=hours,
        now=8 * H,
        price=price,
        solar=solar,
        t_out=weather,
        cop_at=lambda _: 4.0,
        heat_kwh=4.0,
        loss_kw=0.0,
        export_price=export_rate,
    )
    assert result[0]["moved"] is moved


@pytest.mark.parametrize(
    ("price", "export_rate", "wanted"), [(0.25, None, 0.25), (None, 0.30, None)]
)
def test_native_missing_export_or_import_keeps_existing_policy(price, export_rate, wanted):
    got = dhw_best_time.run(
        12 * H,
        heat=4.0,
        cop=4.0,
        hours=1.0,
        solar={12 * H: 3.0},
        export={12 * H: 3.0},
        price=lambda _: price,
        export_rate=export_rate,
    )
    assert got["cost"] == wanted
