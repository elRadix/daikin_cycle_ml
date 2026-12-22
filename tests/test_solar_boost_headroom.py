"""Solar Boost ranks windows by what the heat pump can actually absorb."""

import pytest

from custom_components.daikin_cycle_ml.engine import solar_plan as sp

H = 3600.0


@pytest.mark.parametrize("early_normal_kw", [4.0, 3.75])
def test_solar_boost_prefers_usable_headroom_over_gross_surplus(
    early_normal_kw: float,
) -> None:
    plan = sp.plan(
        hours=[H, 2 * H, 3 * H, 4 * H],
        now=0.0,
        pv_kwh={H: 10.0, 3 * H: 2.0, 4 * H: 5.0},
        base_kw=lambda _: 0.4,
        hp_kw={H: early_normal_kw, 4 * H: 3.0},
        battery_need_kwh=1.0,
        battery_max_kw=1.0,
        store_kwh_k=6.0,
        cop=3.0,
        hp_max_kw=4.0,
        ramp_min=20.0,
    )
    assert plan["ok"]
    assert plan["battery_kwh"] == 1.0
    assert [row["battery"] for row in plan["rows"]] == [1.0, 0.0, 0.0]
    # The missing forecast prevents ramping across the gap.
    assert plan["start"] == 3 * H
    assert plan["end"] == 5 * H
    # The selected block has 1.6 + 1.0 kWh of usable headroom, capped by comfort.
    assert plan["boost_kwh"] == 2.0
    assert plan["extra_k"] == 1.0


def test_solar_boost_below_minimum_still_has_no_proposal() -> None:
    plan = sp.plan(
        hours=[H],
        now=0.0,
        pv_kwh={H: 10.0},
        base_kw=lambda _: 0.4,
        hp_kw={H: 3.75},
        store_kwh_k=6.0,
        cop=3.0,
        hp_max_kw=4.0,
        ramp_min=None,
    )
    assert not plan["ok"]
    assert plan["reason"] == "too_small"
