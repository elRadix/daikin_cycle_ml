"""One shared forecast, independent observed outdoor holdout and hypothetical loads."""
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest

from custom_components.daikin_cycle_ml.engine import blueprint_heat_shadow as shadow
from custom_components.daikin_cycle_ml.engine.delayed_house_plan import Bounds, Physics, State
from custom_components.daikin_cycle_ml.engine.joint_heat_advice import Action, TankOption, Window
from custom_components.daikin_cycle_ml.engine.native_heat_plan import Horizon, matched_replay, review_horizon
from tests.test_1086_nc4_plan import FRAME, GUARD, HEAT, ROOM, SOLAR, WATER, copy
from tests.test_894_joint_heat_advice import H, SPACE, TANK
from tools.ingest_db import load


def horizon():
    windows = tuple(Window(i*H, (i+1)*H, pv, .4, .05) for i, pv in enumerate((1, 0, 1, 0, 0, 0, 0, 0)))
    options = (TankOption(0, 52, 3, 10, supported=True), TankOption(4*H, 52, 2.5, 10, True, True))
    tank = replace(TANK, loss_kwh_per_hour=0, draws=((5.5*H, 1.6),), through_ts=8*H)
    return Horizon(FRAME, (WATER, SOLAR, HEAT), windows, tank, options, replace(SPACE, later=6*H),
                   False, True, True, True, 300, 1200)


def test_constraints_and_replanning():
    data = horizon()
    original = review_horizon(data, 0)
    assert original.current(data, 0).kind == "dhw"
    assert [a.kind for a in original.schedule.advice.ordered] == ["dhw", "space"]
    assert original.current(data, 121) is None
    for changes, reason in [
        (dict(frame=replace(FRAME, defrost=True)), "protected_or_unverified"),
        (dict(peak_clear=False), "protected_or_unverified"),
        (dict(active_dhw=True), "protected_or_unverified"),
        (dict(forecast_fresh=False), "keep_native_forecast"),
        (dict(windows=data.windows[1:]), "incomplete_horizon"),
        (dict(windows=(replace(data.windows[0], import_rate=None), *data.windows[1:])), "keep_native_tariff"),
        (dict(copies=(WATER, GUARD, ROOM)), "room_priority"),
        (dict(copies=(copy("smart_hot_water", strategy="extra"),)), "unsupported_policy"),
        (dict(blocked_starts=frozenset({0, 2*H})), "keep_native"),
        (dict(tank=replace(data.tank, draws=((H, 5),))), "reserve_not_met"),
    ]:
        changed = replace(data, **changes)
        assert original.current(changed, 0) is None
        revised = review_horizon(changed, 0)
        assert revised.reason == reason
        assert revised.current(changed, 0) is None
    for changes in (dict(battery_ready=False), dict(copies=(HEAT, WATER)),
                    dict(windows=(replace(data.windows[0], spare_kwh=None), *data.windows[1:]))):
        changed = replace(data, **changes)
        plan = review_horizon(changed, 0)
        assert plan.reason.startswith("grid_only_") and plan.schedule.spare_kwh == 0
        assert plan.schedule.advice.estimated.import_kwh == plan.schedule.advice.estimated.total_kwh
        assert all(a.kind != "space" for a in plan.schedule.advice.ordered)
    new = replace(data, frame=replace(FRAME, forecast=2), blocked_starts=frozenset({0}))
    assert original.current(new, 0) is None
    assert review_horizon(new, 0).schedule.advice.next.start == 2*H


def test_holdout_recovery():
    data = horizon()
    decision = review_horizon(data, 0)
    # Decide before opening the chronological holdout. Only outdoor temperatures
    # are measured. No inference of draw, weather forecast, price or room history.
    with closing(load(Path("tests/fixtures/db/epra12eav3_20261206.sql.gz"))) as db:
        history = db.execute(
            "SELECT CAST(ts/3600 AS INTEGER) AS hour, AVG(outdoor) FROM cop_samples "
            "WHERE is_reconstructed=0 AND is_transition_artifact=0 AND outdoor IS NOT NULL "
            "GROUP BY hour HAVING COUNT(*) >= 6 ORDER BY hour"
        ).fetchall()
    held = history[2*len(history)//3:]
    compared = 0
    for start in range(0, len(held)-7, 8):
        trace = held[start:start+8]
        if trace[-1][0] - trace[0][0] != 7:
            continue
        weather = tuple(shadow.Window(1, outdoor, 0, 6, 19.5, 22.5, True, .4, 2, True)
                        for _, outdoor in trace)
        baseline = (Action("native", 4*H, 5*H, 1.3/2.5, 52, 2.4, 1.3),
                    Action("deferred_space", 6*H, 7*H, 1))
        args = dict(reference=baseline, weather=weather, physics=Physics(1, .2, .1, 25),
                    initial=Bounds(State(20.9, 0), State(21.1, 0)))
        result = matched_replay(decision.schedule, actual_draws=((6*H, 1.7),), **args)
        assert result is not None
        a, b = result["native"], result["joint"]
        assert a.starts == b.starts == 2 and a.reserve_shortfall_kwh == b.reserve_shortfall_kwh == 0
        assert b.total_kwh < a.total_kwh and b.cost < a.cost
        assert b.import_kwh == 0 and b.export_kwh < a.export_kwh
        assert matched_replay(decision.schedule, actual_draws=((.5*H, 2),), **args) is None
        compared += 1
    print(f"{compared} contiguous held-out weather traces")
    assert compared > 0 and review_horizon(data, 0) == decision


def test_existing_solar_owner_blocks_price_and_hot_water():
    from custom_components.daikin_cycle_ml.engine.control_tracker import arbitrate
    data = horizon()
    original = review_horizon(data, 0)
    instances = {item.instance: dict(blueprint=item.feature, enabled=item.enabled, since=1,
                                     target="number.hp", entry_id=item.entry, targets=["number.hp"],
                                     target_changed_ts=2) for item in data.copies}
    held = {SOLAR.instance: {"hold": {"entity": "number.hp", "changed_ts": 2}}}
    verdicts = arbitrate(instances, held)
    blocked = frozenset(key for key, gate in verdicts.items() if not gate["allowed"])
    assert blocked == {HEAT.instance, WATER.instance}
    changed = replace(data, blocked_instances=blocked)
    assert original.current(changed, 0) is None
    assert review_horizon(changed, 0).reason == "existing_owner"
    assert all(v["allowed"] for v in arbitrate(instances, {}).values())
    old = replace(WATER, version="1.1.2")
    assert review_horizon(replace(data, copies=(old,)), 0).reason == "archived_schedule"
