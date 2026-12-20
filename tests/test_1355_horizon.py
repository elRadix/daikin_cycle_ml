"""Cross-day dispatch, energy-conserving decisions and priority deferrals."""
from datetime import datetime
from types import SimpleNamespace as NS

import pytest

from custom_components.daikin_cycle_ml.engine import defrost_schedule as ds
from custom_components.daikin_cycle_ml.engine import rolling_heat as rh
from custom_components.daikin_cycle_ml.native_decisions import defrost_delay
from custom_components.daikin_cycle_ml.native_profiles import SUN
from tests.test_652_day_plan import TZ, H, _inp
from tests.test_1086_profiles import decide, native


@pytest.mark.parametrize("month,day", [(3,28), (10,24)])
def test_rolling_dst(month, day):
    start = datetime(2026, month, day, 23, 30, tzinfo=TZ)
    now = start.timestamp()
    t = now+5*H
    data = _inp(prices=[(now,.3),(now+6*H,None)], solar_wh={now-1800:1000},
                solar_plan={"ok":True,"start":now-1,"end":now+1}, house={})
    result = rh.build(start.date(), TZ, now, data, {"reheats":[t], "native_reheats":[t]},
                      {now+1800:2000}, [{"ts":now, "cycle_fraction":.7}])
    assert result["start"] == now and result["end"] == now+86400
    assert len({r["ts"] for r in result["price"]}) == 24
    assert result["price"][6]["v"] is None
    assert result["solar"][0]["kw"] == 1.5
    assert result["next"]["start"] == t
    empty = rh.build(start.date(), TZ, now, dict(data, price_kind="entity"), {}, {}, [])
    assert not empty["next"] and empty["price"][0]["v"] is None


@pytest.mark.parametrize(("kind", "end_hours", "weather_hours", "estimated_hours"), [
    ("fixed", 24, 24, 24),
    ("dynamic", 7, 24, 7),
    ("dynamic", 2, 24, None),
    ("fixed", 24, 5, 5),
    ("fixed", 24, 0, None),
    ("entity", 24, 24, None),
])
def test_rolling_estimates_report_only_modeled_hours(kind, end_hours, weather_hours, estimated_hours):
    day = datetime(2026, 12, 19, 20, 0, tzinfo=TZ)
    now = day.timestamp()
    prices = [(now, .25)] + ([(now + end_hours * H, None)] if kind == "dynamic" else [])
    data = _inp(
        prices=prices, price_kind=kind, solar_wh={}, dhw={}, measured_out={},
        forecast_t=lambda at: 4.0 if at < now + weather_hours * H else None,
    )

    plan = rh.build(day.date(), TZ, now, data, {}, {}, [])

    assert len(plan["hp_plan"]) == (estimated_hours or 0)
    assert plan["heating_estimate_end"] == (
        None if estimated_hours is None else now + estimated_hours * H
    )
    assert (plan["estimates"]["heat_kwh"] is not None) == (estimated_hours is not None)
    if kind == "entity":
        assert all(slot["v"] is None for slot in plan["price"])


def test_priority():
    def row(k, t):
        return dict(kind=k, start=t, end=t+10)

    for water, reason in ((True, "hot_water_priority"), (False, "solar_priority")):
        plan = dict(actions=[row("cheap",0), row("solar_boost",10), row("preheat",10),
                             row("coast",20), row("dhw_reheat",40)], estimates={"cop":4})
        rh.coordinate(plan, [10] if water else [])
        assert plan["deferred"][-1]["reason"] == reason
        assert plan["estimates"]["cop"] is None and plan["saving_cost"] is None
        assert plan["next"]["kind"] == ("dhw_reheat" if water else "solar_boost")


def test_defrost_schedule(monkeypatch):
    base = dict(hp_kw=[1,0,0], trajectory=[21,21,21,21], backup_kw=[0]*3, cost=.30)
    proposed = dict(base, hp_kw=[0,.9,0], infeasible=False, cost=.99)
    params = NS(cop_fn=lambda s,t: 3)
    risk = {0:.7,3600:.2,7200:.1}

    def choose(scores=risk, **kwargs):
        monkeypatch.setattr(ds.heat_dp, "solve", lambda *args, **kw: dict(proposed, **kwargs))
        return ds.select(base, params, [0,3600,7200], [.3]*3, [0,5,7], 21, scores)

    assert choose({0:.5}) is base and choose(infeasible=True) is base
    assert choose(trajectory=[21,20,20,21]) is base
    assert choose(hp_kw=[.3,0,.4]) is base
    assert choose(hp_kw=[0,1.1,0]) is base
    chosen = choose()
    assert chosen["cost"] == pytest.approx(.27)
    assert chosen["defrost_shift"]["reduced_hours"] == [0]
    day = dict(now=0, defrost_shift=chosen["defrost_shift"])
    assert defrost_delay(day,0) and not defrost_delay(day,1801)
    assert not defrost_delay(dict(day, now=3600),3600)
    assert decide(native(SUN), day=day, advice={SUN:1})["decisions"][SUN] == "defrost_rescheduled"


def test_rolling_veto():
    from custom_components.daikin_cycle_ml.native_decisions import PRICE, rolling_priority
    roll = dict(start=10, now=10, tank_reservations=[100],
                actions=[dict(kind="solar_boost", start=20, end=50)],
                defrost_shift=dict(modeled_input_reduction_kwh=.1, reduced_hours=[10]))
    day = dict(rolling=roll)
    assert defrost_delay(day, 30)
    assert rolling_priority(day, 30, 101, PRICE) == "hot_water_priority"
    assert rolling_priority(day, 30, 100, PRICE) == "solar_priority"
    assert not rolling_priority(day, 30, 100, SUN)
    assert not rolling_priority(day, 2000, 3000, PRICE)
    roll["tank_reservations"] = [0]
    assert decide(native(SUN), day=dict(rolling=dict(roll, start=0, defrost_shift=None)),
                  advice={SUN:1})["decisions"][SUN] == "hot_water_priority"


def test_partial_tank_slots_reserve_but_do_not_reschedule():
    from custom_components.daikin_cycle_ml.native_decisions import PRICE, rolling_priority
    day = datetime(2026, 12, 19, 23, 45, tzinfo=TZ)
    now = day.timestamp()
    end = now + 24 * H
    data = _inp(prices=[(now, .3)], solar_wh={}, solar_plan={}, house={})
    data["dhw"] = {"reheats": [now-H, now-60]}
    tomorrow = {"reheats": [end-60, end], "native_reheats": [end-60, end]}
    plan = rh.build(day.date(), TZ, now, data, tomorrow, {}, [])
    assert plan["tank_reservations"] == [now-60, end-60]
    assert not any(a["kind"] == "dhw_reheat" for a in plan["actions"])
    assert rolling_priority({"rolling": plan}, now, now+60, PRICE) == "hot_water_priority"


def test_advice_checks_entire_window_and_input_quality():
    from custom_components.daikin_cycle_ml.native_profiles import PRICE

    def choice(name, day, end=300):
        auto = {"price_shift": {"window": {"end": end}}, "solar_boost": {"boost": {"end": end}}}
        return decide(native(name), auto=auto, day=day, advice={name: 1})["decisions"][name]

    day = {"rolling": {"start": 0, "tank_reservations": [240]}}
    assert choice(SUN, day) == choice(PRICE, day) == "hot_water_priority"
    assert choice(SUN, day, 240) == "review_solar"
    assert choice(PRICE, {}, None) == "unverified_prediction"
    bad = {"input_freshness": {"price": {"status": "cached"}, "pv": {"status": "partial"}}}
    assert choice(SUN, bad) == choice(PRICE, bad) == "unverified_prediction"
    assert choice(PRICE, dict(bad, price_kind="fixed")) == "review_price_window"


def test_rolling_dhw_never_allocates_the_same_compressor_hour_twice():
    day = datetime(2026, 12, 19, 9, 0, tzinfo=TZ)
    now = day.timestamp()
    planned = [now + 3 * H, now + 4 * H]
    data = _inp(
        prices=[(now + i * H, p) for i, p in enumerate([.4, .4, .1, .2, .4, .4])],
        solar_wh={}, house={}, dhw={"reheats": planned, "cop_at": lambda _: 2,
                                   "heat_kwh": 2, "loss_kw": 0},
    )
    plan = rh.build(day.date(), TZ, now, data, {}, {}, [])
    water = [row for row in plan["actions"] if row["kind"] == "dhw_reheat"]
    assert [(a["start"], a["moved"]) for a in water] == [(now + 2 * H, True), (planned[1], False)]
    assert plan["saving_cost"] == pytest.approx(.1)
    assert plan["tank_reservations"] == [now + 2 * H, *planned]


def test_rolling_dhw_preserves_an_active_off_grid_native_slot():
    day = datetime(2026, 12, 19, 9, 30, tzinfo=TZ)
    now = day.timestamp()
    native = now - .5 * H
    due = now + 2 * H
    data = _inp(
        prices=[(now, .1), (now + H, .4), (due, .4)],
        solar_wh={}, house={}, dhw={"reheats": [native, due], "cop_at": lambda _: 2,
                                   "heat_kwh": 2, "loss_kw": 0},
    )
    plan = rh.build(day.date(), TZ, now, data, {}, {}, [])
    water = next(row for row in plan["actions"] if row["kind"] == "dhw_reheat")
    assert water["start"] == due and not water["moved"]
    assert plan["tank_reservations"] == [native, due]
