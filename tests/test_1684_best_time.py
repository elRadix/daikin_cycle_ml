"""#1684: a tank at 40.6 °C with a setting of 51 °C is not full. *Find the best time* said
so because a small use was expected within the hour, and named a start at 05:12.
Values of a real install: 230 L, 0.242 K/h, learned stock shares 0.416 and 0.518."""
from __future__ import annotations

from custom_components.daikin_cycle_ml.engine import dhw_extra, dhw_stock

H = 3600.0
# from 21:35: 22:30, then Saturday 08:30, and the regular reheat at 12:00
DRAWS = [(0.9 * H, 0.81), (10.9 * H, 1.67)]


def _preview(**over):
    base = dict(now=0.0, tank_c=40.6, litres=230.0, loss_kph=0.242, max_c=51.0, draws=DRAWS,
                native_ts=14.4 * H, cop_at=lambda _: 3.87, spare_kw={}, look_ahead=True,
                stock=dhw_stock.Stock(230.0, 0.416, 51.1, 0.518), upper_c=41.5)
    return dhw_extra.preview(**{**base, **over})


def test_a_tank_with_room_gets_a_time_before_it_runs_short() -> None:
    out = _preview()
    assert (out["state"], out["reason"], out["start_ts"]) == ("preview", "cop", 0.0)
    assert out["ready_by_ts"] <= dhw_extra.MAX_WAIT_S
    warmer = _preview(cop_at=lambda ts: 4.5 if ts > 2 * H else 3.5)
    assert 1.5 * H < warmer["start_ts"] <= warmer["ready_by_ts"] - H
    # The bottom is cold: far more heat than the 3 K the sensor still has to rise.
    assert 0.8 < warmer["estimated_kwh"] < 1.6


def test_a_reserve_that_is_short_at_once_is_heated_now() -> None:
    out = _preview(draws=[(0.4 * H, 6.3)])
    assert (out["state"], out["start_ts"], out["ready_by_ts"]) == ("preview", 0.0, H)
    assert _preview(draws=[(0.4 * H, 6.3)], native_ts=0.8 * H)["reason"] == "native_reheat"
    # A queued request keeps its rule: it cannot be ready in time.
    assert _preview(draws=[(0.4 * H, 6.3)], look_ahead=False)["reason"] == "need_soon"


def test_a_full_tank_still_waits_for_the_use() -> None:
    assert _preview(tank_c=50.9, draws=[(0.4 * H, 9.0)])["reason"] == "after_use"


def test_without_a_schedule_the_later_use_counts_too() -> None:
    """The time moved past the first small use, but the heat only covered that one."""
    over = dict(native_ts=None, loss_kph=0.0, max_c=51.0)
    out = _preview(draws=[(3240, 1.6), (7200, 6.0)], **over)
    assert (out["ready_by_ts"], out["target_c"], out["partial"]) == (7200, 51.0, True)
    small = _preview(draws=[(3240, 1.6), (7200, 4.0)], **over)
    assert 40.6 < small["target_c"] < 51.0 and small["partial"] is False
    queued = _preview(draws=[(3240, 1.6), (7200, 6.0)], look_ahead=False, **over)
    assert (queued["reason"], queued["ready_by_ts"]) == ("need_soon", 3240)
