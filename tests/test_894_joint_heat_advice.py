"""Read-only planner and synthetic held-out replay scenarios."""
from dataclasses import replace
from datetime import datetime

import pytest

from custom_components.daikin_cycle_ml.engine.joint_heat_advice import (
    Action, Advice, Space, Tank, TankOption, Window, plan, replay,
)

H = 3600.
W = tuple(Window(i*H, (i+1)*H, pv, .4, .05) for i, pv in enumerate((0, 2, 1, 0, 0, 0)))
TANK = Tank(0, 1.1, 0.1, .2, 40, .25, 6*H, ((3*H, 1.0), (4*H, .75)), True)
OPTIONS = tuple(TankOption(i*H, c, cop, 10, supported=True)
                for i, cop in enumerate((2.5, 3.0, 3.5))
                for c in (46, 52, 60)) + (TankOption(4*H, 55, 2.5, 10, native=True, supported=True),)
SPACE = Space(2*H, 5*H, .8, 1.0, 2, 4, 20.5, 21, True)


def advice(**kwargs):
    args = dict(now=0., tank=TANK, windows=W, tank_options=OPTIONS, space=SPACE,
                protections_clear=True)
    return plan(**(args | kwargs))


def test_serves_cumulative_draws_at_lowest_supported_target_then_hands_off():
    out = advice()
    assert out.reason == "urgent_reserve"
    assert out.next is not None
    assert (out.next.kind, out.next.start, out.next.target_c) == ("dhw", H, 52)
    assert [a.kind for a in out.ordered] == ["dhw", "space"]
    assert out.estimated.reserve_shortfall_kwh == 0
    assert out.estimated.backup_heat_kwh is None
    assert out.estimated.import_kwh == 0
    assert out.estimated.export_kwh == pytest.approx(sum(w.spare_kwh for w in W) - out.estimated.total_kwh)


def test_confirmed_reserve_prevents_duplicate_and_room_needs_real_headroom():
    tank = replace(TANK, reserve_kwh=6)
    assert advice(tank=tank).next.kind == "space"
    assert advice(tank=tank, space=replace(SPACE, room_peak_c=22)).next is None
    assert advice(tank=tank, space=replace(SPACE, heat_displaced_kwh=0)).next is None
    assert advice(tank=tank, space=replace(SPACE, early_kwh=1.1)).next is None
    assert advice(tank=tank, space=replace(SPACE, verified=False)).next is None
    assert advice(tank=tank, space=replace(SPACE, later=H)).next is None


def test_same_solar_window_cannot_be_consumed_twice_and_rest_constrained():
    out = advice(space=replace(SPACE, earlier=H), rest_s=300)
    assert len({a.start for a in out.ordered}) == len(out.ordered)
    assert all(a.end + 300 <= b.start for a, b in zip(out.ordered, out.ordered[1:]))
    assert [a.kind for a in out.ordered] != ["dhw", "space"] or out.next.start != H


def test_low_reserve_does_not_wait_for_later_sun():
    out = advice(tank=replace(TANK, reserve_kwh=0, draws=((H, .8), (2*H, .8))))
    assert out.next.start == 0
    assert out.reason == "urgent_reserve"


@pytest.mark.parametrize("kwargs", [
    {"protections_clear": False}, {"active_dhw": True},
])
def test_protections_and_active_native_keep_native(kwargs):
    assert advice(**kwargs) == Advice("keep_native_or_active")


def test_active_room_hold_preserved_and_delays_only_if_safe():
    out = advice(room_hold_until=H + 10)
    assert out.next.start >= H + 10
    assert advice(room_hold_until=6*H, tank_options=OPTIONS[:-1]).reason == "need_safe_reheat"


def test_loss_rate_cloud_and_unavailable_inputs_do_not_manufacture_cost():
    cloud = tuple(replace(w, spare_kwh=None, import_rate=None) for w in W)
    out = advice(windows=cloud)
    assert out.next is None or out.next.kind != "space"
    assert out.estimated.import_kwh is None and out.estimated.cost is None
    assert advice(tank=replace(TANK, sample_ts=-301)).reason == "unverified_inputs_keep_native"
    assert advice(tank=replace(TANK, verified=False)).reason == "unverified_inputs_keep_native"
    assert advice(windows=W[::-1]).reason == "invalid_windows_keep_native"
    assert advice(tank_options=OPTIONS + (OPTIONS[-1],)).reason == "ambiguous_native_keep_native"
    assert advice(tank_options=OPTIONS[:-1] + (replace(OPTIONS[-1], supported=False),)).reason == "unverified_native_keep_native"


def test_higher_target_with_poor_cop_does_not_win_and_no_electricity_for_self_consumption():
    extra = TankOption(H, 65, 1.5, 10, supported=True)
    out = advice(tank_options=OPTIONS + (extra,), space=replace(SPACE, early_kwh=1.1, deferred_kwh=.8))
    assert out.next.target_c == 52
    assert all(a.kind != "space" for a in out.ordered)


def test_quiet_day_and_incomplete_quote_keep_optional_room_unplanned():
    quiet = replace(TANK, reserve_kwh=5, draws=())
    no_rate = tuple(replace(w, export_rate=None) for w in W)
    assert advice(tank=quiet, tank_options=(), windows=no_rate).reason == "no_useful_action"
    assert advice(tank=quiet, tank_options=(), space=None).estimated.total_kwh == 0


def test_synthetic_held_out_draws_report_unknown_backup_and_separate_outcomes():
    out = advice()
    native = Action("native", 4*H, 5*H, 1.3, 55, 3, 3)
    single = Action("dhw", H, 2*H, .55, 52, 2.4, 1.65)
    native_room = Action("deferred_space", 5*H, 6*H, 1)
    results = replay(now=0, tank=TANK, actual_draws=((2.3*H, 1.2), (3.3*H, 1.2)),
                     windows=W, advice=out, native=(native, native_room), single=(single, native_room))
    assert set(results) == {"joint", "native", "single_purpose"}
    assert results["joint"].reserve_shortfall_kwh > 0
    assert results["native"].reserve_shortfall_kwh > results["joint"].reserve_shortfall_kwh
    assert results["joint"].starts == 2 and results["joint"].mode_changes == 1
    assert all(result.backup_heat_kwh is None for result in results.values())
    with pytest.raises(ValueError):
        replay(now=0, tank=TANK, actual_draws=((7*H, 1.2),), windows=W, advice=out)
    with pytest.raises(ValueError):
        replay(now=0, tank=TANK, actual_draws=(), windows=W, advice=out, native=(native, native))


def test_repeated_local_clock_slots_remain_disjoint():
    a = datetime.fromisoformat("2026-10-25T02:00:00+02:00").timestamp()
    b = datetime.fromisoformat("2026-10-25T02:00:00+01:00").timestamp()
    windows = (Window(a, b, 0, .4, 0), Window(b, b+H, 1, .4, 0))
    tank = Tank(a, 2, 0, .2, 40, .2, b+H, (), True)
    assert plan(now=a, tank=tank, windows=windows, tank_options=(), protections_clear=True).reason == "no_useful_action"

def test_held_out_draw_before_completion_cannot_create_free_heat():
    original = replace(TANK, reserve_kwh=1.1, loss_kwh_per_hour=0, draws=())
    planned = Action("dhw", 0, H, 0.25, 50, 2, 0.9)
    rows = replay(now=0, tank=original, actual_draws=((H/2, 1), (2*H, 1.6)),
                  windows=W, advice=Advice("test", ordered=(planned,)))
    assert rows["joint"].reserve_shortfall_kwh == pytest.approx(0.85)


def test_room_hold_and_shared_rest_can_block_the_handoff():
    # The only realistic DHW runs in the deferred room slot, and the early
    # room alternative is still inside an existing owned block.
    out = advice(tank_options=(TankOption(5*H, 58, 2.5, 10, True, True),),
                 room_hold_until=3*H)
    assert out.reason == "blocked_handoff_keep_native"
    assert out.next is None


def test_rejects_nonmatching_windows_or_insufficient_runtime():
    opts = (TankOption(100, 54, 2, 2, supported=True),)
    assert advice(tank_options=opts, min_run_s=1800).reason == "need_safe_reheat"
    with pytest.raises(ValueError, match="unordered"):
        replay(now=0, tank=TANK, actual_draws=(), windows=W[::-1], advice=advice())


def test_no_extra_energy_or_deficit_compared_with_safe_native_plan():
    tank = replace(TANK, reserve_kwh=1.1, draws=((5*H, 1.5),))
    opt = (
        TankOption(H, 60, 1, 10, supported=True),
        TankOption(2*H, 46, 3.5, 10, supported=True),
        TankOption(3*H, 53, 3.5, 10, native=True, supported=True),
    )
    out = advice(tank=tank, tank_options=opt, space=None)
    assert out.reason == "keep_native"
    assert out.estimated.reserve_shortfall_kwh == 0


def test_equal_cost_and_energy_do_not_move_native_target():
    tank = replace(TANK, loss_kwh_per_hour=0, draws=((5*H, 1.5),))
    opts = (TankOption(H, 50, 2, 10, supported=True), TankOption(3*H, 50, 2, 10, native=True, supported=True))
    fair = tuple(replace(w, spare_kwh=0) for w in W)
    assert advice(tank=tank, tank_options=opts, windows=fair, space=None).reason == "keep_native"


def test_solar_room_window_does_not_run_ahead_of_urgent_water():
    opts = tuple(o for o in OPTIONS if o.start >= 2*H)
    out = advice(tank_options=opts, space=replace(SPACE, earlier=H))
    assert out.reason == "urgent_reserve"
    assert out.next.kind == "dhw"
    assert all(action.kind != "space" for action in out.ordered)


def test_overlapping_baseline_cannot_double_spend_pv():
    windows = tuple(replace(w, spare_kwh={4*H: 1, 2*H: .8}.get(w.start, 0)) for w in W)
    out = advice(space=replace(SPACE, later=4*H), windows=windows)
    assert out.baseline is None and out.reason == "urgent_reserve"
    assert out.estimated.export_kwh >= 0
    assert out.estimated.reserve_shortfall_kwh == 0
    assert advice(rest_s=300).baseline is None


@pytest.mark.parametrize("start", [2*H, 5*H])
def test_minimum_room_duration(start):
    for seconds in (900, 1800):
        windows = tuple(replace(w, end=w.start+seconds) if w.start == start else w for w in W)
        for tank in (TANK, replace(TANK, reserve_kwh=4)):
            out = advice(tank=tank, windows=windows, min_run_s=1800)
            assert any(a.kind=="space" for a in out.ordered) == (seconds == 1800)


def test_held_early_room_keeps_feasible_deferred_baseline():
    out = advice(room_hold_until=3*H)
    assert out.baseline is not None
    assert all(a.kind != "space" for a in out.ordered)
