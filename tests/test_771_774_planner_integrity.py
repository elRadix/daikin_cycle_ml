"""Regression cases for real beta house and civil-time DHW planning."""
import datetime as dt
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from homeassistant.util import dt as dt_util

from custom_components.daikin_cycle_ml.engine import day_plan as d, price_shift as ps
from custom_components.daikin_cycle_ml.plan_builder import dhw_inputs
from tests.test_652_day_plan import DAY, TZ, HOURS, FIT, COOL, _inp, _price


def _house(*, room=20.3, now=HOURS[9], temps=None, vals=None):
    return d.house_plan(hours=HOURS, now=now, price=[{"v":x} for x in (vals or [_price(i) for i in range(len(HOURS))])],
        t_out=[{"v":x} for x in temps] if temps else d.t_out_row(HOURS,now,{},lambda _:4.0),
        fit=FIT,cooldown=COOL,room_c=room,target_c=20.5,supply_c=lambda _:35,
        cop_at=lambda _:3.5,hp_max_kw=3,max_heat_kw=None)


def test_cold_initial_room_retains_actual_heat_deficit():
    cold, edge = _house(room=18), _house(room=20)
    assert cold["ok"] and edge["ok"]
    assert cold["room_plan"][0]["v"] <= 18 + 3 * 3.5 / 8 + 0.01
    assert cold["room_plan"][0]["v"] < edge["room_plan"][0]["v"]
    assert max(r["kw"] for r in cold["hp_plan"]) <= 3
    assert _house(room=22)["reason"] == "infeasible"
    assert _house(room=20.31)["ok"]


def test_short_and_leading_gap_are_not_publishable():
    temps = [None] * len(HOURS)
    for i in [9,11,12]:
        temps[i] = 4
    assert _house(temps=temps) is None
    temps[9] = None
    temps[13] = 4
    assert _house(temps=temps) is None
    assert _house()["ok"]


def test_valid_negative_tariff_can_recommend_material_saving():
    r = _house(vals=[-(x+1)*0.07 for x in range(len(HOURS))])
    assert r["flat_cost"] < 0 and r["plan_cost"] < r["flat_cost"]
    assert r["saving_cost"] > 4 and r["actions"]
    for tariff in (0, 0.25):
        flat = _house(room=20.5, vals=[tariff]*len(HOURS))
        assert not flat["actions"]


@pytest.mark.parametrize("offset,first", [(0,9),(1800,10),(3590,10),(3600,10)])
def test_house_timeline_never_charges_elapsed_slot(offset, first):
    now = HOURS[9] + offset
    inp = _inp(prices=[(h, 0.05 if i==9 else 0.65) for i,h in enumerate(HOURS)], dhw={})
    out = d.build(day=DAY, tz=TZ, now=now, inp=inp)
    assert out["hp_plan"][0]["ts"] == HOURS[first]
    assert all(a["start"] >= now for a in out["actions"] if a["kind"] in {"preheat","coast"})
    if offset:
        assert ps.decide(out, now=now, defrost=False, solar_want=False)["want"] != "preheat"


def test_decision_skips_last_seconds_of_older_plan():
    data = {"house": {"ok": True}, "actions": [{"kind": "preheat", "start": HOURS[9], "end": HOURS[10]}]}
    assert ps.decide(data, now=HOURS[10]-10, defrost=False, solar_want=False)["want"] is None
    assert ps.decide(data, now=HOURS[10]-90, defrost=False, solar_want=False)["want"] == "preheat"


@pytest.mark.parametrize("zone,date", [
    ("Europe/Brussels", (2026,3,29)), ("Europe/Brussels",(2026,10,25)),
    ("Europe/Brussels",(2026,12,14)), ("Asia/Kolkata",(2026,12,14)),
])
def test_dhw_recurrence_keeps_civil_time_and_resolves_dst(monkeypatch, zone, date):
    tz = ZoneInfo(zone)
    midnight = dt.datetime(*date, tzinfo=tz)
    c = SimpleNamespace(dhw_schedule={"reheats":[{"weekday":"daily","time_s":v} for v in (9000,10800,86400)]})
    with monkeypatch.context() as mp:
        mp.setattr(dt_util, "get_default_time_zone", lambda: tz)
        stamps = dhw_inputs(c, midnight.timestamp())["reheats"]
    local = [dt.datetime.fromtimestamp(ts, tz) for ts in stamps]
    assert (local[-1].hour, local[-1].minute) == (3,0)
    if date[1] == 3:
        assert len(local) == 1
    else:
        assert len(local) == 2 and (local[0].hour, local[0].minute, local[0].fold) == (2,30,0)


@pytest.mark.parametrize(("flat","plan","worth"), [
    (-10,-8,False), (-10,-10.01,False), (-10,-10.30,True),
    (0,-0.01,True), (0,-0.005,False), (10,9.95,False), (10,9.7,True),
])
def test_shift_gate_uses_signed_improvement_and_a_nonzero_scale(flat,plan,worth):
    assert d._worth_shifting(flat,plan) is worth
