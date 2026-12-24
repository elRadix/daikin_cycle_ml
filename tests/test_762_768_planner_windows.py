"""Offline forecast coverage and actionable planner windows."""
import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml.engine import day_plan as d, solar_plan as s
from custom_components.daikin_cycle_ml.engine.energy_detect import price_intervals
from custom_components.daikin_cycle_ml.plan_builder import prices

H = 3600
DAY = dt.date(2026, 12, 14)


def _build(zone, offset=0):
    tz = ZoneInfo(zone)
    t = d.day_hours(DAY, tz)[0]
    return t, d.build(day=DAY, tz=tz, now=t+offset, inp={
        "prices": [(t, 0.05), (t+H, 0.30), (t+2*H, 0.50)],
        "forecast_t": lambda _: 5,
        "dhw": {"reheats": [t+2*H], "cop_at": lambda _: 3, "heat_kwh": 3,
                "loss_kw": 0.01, "tank_c": 41, "loss_k_per_h": 1, "top_c": 55},
    })


@pytest.mark.parametrize("zone", ["UTC", "Asia/Kolkata"])
def test_dhw_uses_local_grid_and_only_future_hour_starts(zone):
    t, result = _build(zone, H / 2)
    move = next(a for a in result["actions"] if a["kind"] == "dhw_reheat")
    assert move["moved"] and move["start"] == t + H
    assert max(x["v"] for x in result["tank_plan"]) == 55
    t, result = _build(zone)
    assert next(a for a in result["actions"] if a["kind"] == "dhw_reheat")["start"] == t


def test_solar_boost_cannot_span_an_unknown_pv_hour():
    hours = [i*H for i in range(4)]
    out = s.plan(hours=hours, now=0, pv_kwh={0:4, 2*H:4, 3*H:4},
                 base_kw=lambda _:0.1, hp_kw={}, store_kwh_k=20,
                 cop=3, hp_max_kw=3, ramp_min=20)
    assert out["ok"] and (out["start"], out["end"]) == (2*H, 4*H)


@pytest.mark.parametrize("day,span", [(dt.date(2026, 3, 29), 23), (dt.date(2026, 10, 25), 25)])
async def test_dynamic_quotes_expire_at_provider_boundaries(hass, monkeypatch, day, span):
    from types import SimpleNamespace
    from homeassistant.helpers import entity_registry as er
    from custom_components.daikin_cycle_ml import plan_builder as pb

    tz = ZoneInfo("Europe/Brussels")
    hours = d.day_hours(day, tz)
    assert len(hours) == span
    t = hours[0]
    reg = er.async_get(hass).async_get_or_create("sensor", "nordpool", "bounded_spot")
    hass.states.async_set(reg.entity_id, 0.05, {"raw_today": [
        {"start": t, "end": t+H, "value": 0.05},
        {"start": t+2*H, "end": t+3*H, "value": 0.05},  # constant quotes still dynamic
    ]})
    c = SimpleNamespace(energy_setup={"lines":{"import_price":{"entity": reg.entity_id}}}, options={})
    async def past(*_):
        return []
    monkeypatch.setattr(pb, "_points", past)
    quoted, kind = await prices(hass, c, t)
    data = {"prices": quoted, "price_kind": kind, "forecast_t": lambda _: 4,
            "dhw":{"reheats":[hours[5]], "cop_at":lambda _:3}}
    r = d.build(day=day,tz=tz,now=t,inp=data)
    assert kind == "dynamic"
    assert [x["v"] for x in r["price"][:5]] == [0.05,None,0.05,None,None]
    # #1555: the scheduled reheat stays where it is; no price may move or value it.
    kept = next(a for a in r["actions"] if a["kind"] == "dhw_reheat")
    assert kept["start"] == hours[5] and not kept["moved"]
    assert kept["saving_cost"] is None and kept["saving_kwh"] is None
    fixed = d.build(day=day,tz=tz,now=t,inp={**data,"prices":[(t,0.05)],"price_kind":"fixed"})
    assert all(x["v"] == 0.05 for x in fixed["price"])
    assert any(a["kind"] == "dhw_reheat" for a in fixed["actions"])


def test_quarter_hour_quotes_never_bridge_missing_quarter():
    q = price_intervals("nordpool", {"raw_today": [
        {"start": i*900, "value": 0.1} for i in (0,1,3,4)]})
    assert [(a,b) for a,b,_ in q] == [(0,900),(900,1800),(2700,3600),(3600,4500)]


def test_dynamic_step_mean_requires_a_quote_for_the_whole_hour():
    assert d.step_mean([(900, 0.1)], 0, H, complete=True) is None
    assert d.step_mean([(0, 0.1), (900, None), (1800, 0.2)], 0, H, complete=True) is None
    assert d.step_mean([(0, 0.1), (900, None)], 0, H, complete=True) is None
    assert d.step_mean([(0, 0.1), (1800, 0.3)], 0, H, complete=True) == pytest.approx(0.2)
    assert price_intervals("nordpool", {"raw_today": [{"start": 900, "end": 0, "value": 0.1}]}) == []
