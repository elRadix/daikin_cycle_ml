"""Cross-day dispatch, energy-conserving decisions and priority deferrals."""
from datetime import datetime
from types import SimpleNamespace as NS

import pytest

from custom_components.daikin_cycle_ml.engine import defrost_schedule as ds, rolling_heat as rh
from custom_components.daikin_cycle_ml.native_decisions import defrost_delay
from custom_components.daikin_cycle_ml.native_profiles import SUN
from tests.test_652_day_plan import H, TZ, _inp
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
