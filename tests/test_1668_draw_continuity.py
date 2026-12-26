"""A held or hourly tank report does not establish a modern draw."""
from __future__ import annotations

import pytest

from custom_components.daikin_cycle_ml.engine import dhw_balance as balance
from custom_components.daikin_cycle_ml.engine import dhw_tank as tank


def _rows(values: list[tuple[int, float, int]]) -> list[tank.Sample]:
    return [(1_800_000_000.0 + minute * 60, temp, flags) for minute, temp, flags in values]


@pytest.mark.parametrize("flags", [0, tank.HOURLY, tank.OBSERVED | tank.HOURLY])
def test_held_or_hourly_temperature_cannot_start_draw(flags: int) -> None:
    rows = _rows([(0, 50, tank.OBSERVED), (1, 48, flags), (2, 50, tank.OBSERVED)])
    assert tank.draws(rows, 230) == []


def test_long_unobserved_gap_cannot_create_draw() -> None:
    rows = _rows([(0, 50, tank.OBSERVED), (1, 50, 0), (2, 50, 0), (3, 48, tank.OBSERVED)])
    assert tank.draws(rows, 230) == []


def test_first_observed_point_does_not_inherit_historical_reference() -> None:
    rows = _rows([(0, 50, 0), (1, 48, tank.OBSERVED)])
    assert tank.draws(rows, 230) == []


def test_defrost_breaks_draw_reference_and_settles() -> None:
    rows = _rows([(0, 50, tank.OBSERVED), (1, 48, tank.OBSERVED | tank.DEFROSTING),
                  (2, 47, tank.OBSERVED)])
    assert tank.draws(rows, 230) == []


def test_legacy_and_brief_held_sample_keep_real_draws() -> None:
    historical = _rows([(0, 50, 0), (1, 48, 0)])
    modern = _rows([(0, 50, tank.OBSERVED), (1, 50, 0), (2, 48, tank.OBSERVED)])
    assert len(tank.draws(historical, 230)) == len(tank.draws(modern, 230)) == 1
    assert tank.draws(modern, 230)[0]["k"] == 2


def test_held_fall_stays_out_of_usage_with_reheat_reconciliation() -> None:
    rows = _rows([(minute, 50.0, tank.OBSERVED) for minute in range(250)]
                 + [(250, 48, 0), (251, 48, 0), (252, 50, tank.OBSERVED)]
                 + [(minute, 50.0, tank.OBSERVED) for minute in range(253, 501)])
    start, end = rows[0][0], rows[-1][0]
    runs = [{"start_ts": t - 3600, "end_ts": t, "kwh": 1., "compressor_only": True}
            for t in (start, end)]
    result = tank.usage(rows, 230, start, week_start=start,
                        size=lambda found, loss: balance.reconcile(found, rows, runs, 230, loss))
    assert result["draws"] == [] and result["draws_today"] == 0 and result["kwh_drawn"] == 0
    assert result["draws_provisional"] == 0


def test_pre_observation_legacy_draw_is_provisional_not_reheat_measured() -> None:
    rows = _rows([(0, 50, 0), (1, 48, 0)]
                 + [(minute, 48, tank.OBSERVED) for minute in range(2, 250)])
    start = rows[0][0]
    result = tank.usage(rows, 230, start, week_start=start,
                        size=lambda found, loss: balance.reconcile(found, rows, [], 230, loss))
    assert result["draws_today"] == result["draws_provisional"] == 1
    assert not result["draws"][0].get("measured")


def test_active_draw_is_not_split_by_short_reporting_gap() -> None:
    rows = _rows([(0, 50, tank.OBSERVED), (1, 48, tank.OBSERVED),
                  (2, 45, 0), (3, 43, 0), (4, 46, tank.OBSERVED), (5, 44, tank.OBSERVED)])
    found = tank.draws(rows, 230)
    assert len(found) == 1 and found[0]["k"] == 6
