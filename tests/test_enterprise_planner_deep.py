"""Reproducible enterprise lab follow-up defects, pinned merged beta 7355e1a."""
from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import energy_statistics as es
from custom_components.daikin_cycle_ml import plan_builder as pb
from custom_components.daikin_cycle_ml import tariff_cache as tc
from custom_components.daikin_cycle_ml import tariff_preview as tp
from custom_components.daikin_cycle_ml.engine import day_plan as dp
from custom_components.daikin_cycle_ml.engine import energy_detect as ed
from homeassistant.helpers import entity_registry as er
from tests.test_652_day_plan import HOURS, _moves
from tests.test_652_plan_builder import NOON, PRICE, _wire, _with_history
from tests.test_882_tariff_preview import NOW, _rows

H=3600.
def stamp(t):
    return datetime.fromtimestamp(t,UTC).isoformat()


@pytest.mark.parametrize("credit",[-.3,-.03])
def test_negative_dhw_cost_uses_same_three_percent_improvement_threshold(credit):
    # One earlier slot improves the baseline credit by 0.1%; the configured
    # 3% threshold should be symmetric for negative and positive cost.
    rates=[(h, credit*(1.001 if i==18 else 1.)) for i,h in enumerate(HOURS)]
    plan=_moves([HOURS[19]], HOURS[9], prices=rates, solar_wh={}, loss_kw=0., export_price=None)
    assert plan[0]["moved"] is False
    # Material improvement is still eligible (not rejecting negative tariffs).
    rates=[(h, credit*(1.10 if i==18 else 1.)) for i,h in enumerate(HOURS)]
    assert _moves([HOURS[19]],HOURS[9],prices=rates,solar_wh={},loss_kw=0.,export_price=None)[0]["moved"] is True


@pytest.mark.parametrize("platform,rows_key,tkey,pkey",[
 ("nordpool","raw_today","start","value"),
 ("energyzero","prices","timestamp","price"),
 ("tibber","today","startsAt","total"),
])
def test_explicit_quarter_duration_prevents_gap_becoming_halfhour(platform,rows_key,tkey,pkey):
    start=NOW
    # Provider publishes valid explicit 15-min intervals but one incomplete
    # row has no end, and every adjacent start happens to be 30 min apart.
    rows=[
      {tkey:stamp(start),"end":stamp(start+900),pkey:.2},
      {tkey:stamp(start+1800),pkey:-.1},
      {tkey:stamp(start+3600),"end":stamp(start+4500),pkey:.3},
    ]
    got=ed.price_intervals(platform,{rows_key:rows})
    assert got==[(start,start+900,.2),(start+1800,start+2700,-.1),(start+3600,start+4500,.3)]
    steps=pb._quote_steps(got)
    steps=sorted(steps.items())
    # No fabricated 00:45..01:00 price or complete hour.
    assert dp.step_mean(steps,start+2700,start+3600,complete=True) is None
    assert dp.price_row([start], steps,complete=True)[0]["v"] is None


async def test_last_await_cannot_publish_old_price_proof(hass, monkeypatch):
    await hass.config.async_set_time_zone("Europe/Brussels")
    c=await _with_history(hass)
    await _wire(hass,c,NOON,monkeypatch)
    original=pb.defrost_learning_view.async_apply
    async def replaced(*args):
        await original(*args)
        # Simulate provider's tariff revision while the actual Planner has
        # yielded to the final executor. Entity identity itself is unchanged.
        attrs=dict(hass.states.get(PRICE).attributes)
        new=[{**r,"value":r["value"]+.1} for r in attrs["raw_today"]]
        hass.states.async_set(PRICE,str(float(hass.states.get(PRICE).state)+.1),{**attrs,"raw_today":new})
    monkeypatch.setattr(pb.defrost_learning_view,"async_apply",replaced)
    plan=await pb.async_refresh(hass,c,now=NOON)
    assert c.day_plan is plan
    for view in (plan,plan["rolling"],plan["outlook"]):
        proof=view["price_evidence"]
        assert proof["status"]!="confirmed"
        assert not proof["verified_price_ts"]
        assert proof["cost_status"]=="unconfirmed"


@pytest.mark.parametrize("change",["unavailable","updated_forecast"])
async def test_preview_does_not_certify_state_changed_during_cache_write(hass,monkeypatch,change):
    hass.config.country="BE";hass.config.currency="EUR"
    entry=MockConfigEntry(domain="nordpool",data={"areas":["BE"]})
    entry.add_to_hass(hass)
    entity=er.async_get(hass).async_get_or_create("sensor","nordpool","contract",config_entry=entry).entity_id
    rows=[dict(r,value=r["price"]) for r in _rows(900)]
    attrs={"unit_of_measurement":"EUR/kWh","raw_today":rows}
    hass.states.async_set(entity,"0.2",attrs)
    c=SimpleNamespace(entry=MockConfigEntry(),energy_setup={"lines":{"import_price":{"entity":entity}}})
    original=tc.merge
    async def changed(*args,**kwargs):
        result=await original(*args,**kwargs)
        if change=="unavailable":
            hass.states.async_set(entity,"unavailable")
        else:
            hass.states.async_set(entity,"0.4",{**attrs,"raw_today":[{**r,"value":r["value"]+.2} for r in rows]})
        return result
    monkeypatch.setattr(tc,"merge",changed)
    assert await tp.async_configured_preview(hass,c,NOW)=={}


@pytest.mark.parametrize("duplicate",["solar","export"])
async def test_same_meter_referenced_twice_is_not_double_counted_in_green_energy(hass,monkeypatch,duplicate):
    start=datetime(2026,12,29,tzinfo=UTC).timestamp()
    day="2026-12-29"
    meter={"heat_pump":"sensor.hp","solar":["sensor.pv"],"export":["sensor.out"]}
    data={"sensor.hp":{start-H:0.,start:2.},"sensor.pv":{start:1.5},"sensor.out":{start:.5}}
    monkeypatch.setattr(es,"_hourly",AsyncMock(return_value=data))
    one=await es.green_by_day(hass,meter,[day],UTC)
    meter[duplicate].append(meter[duplicate][0])
    two=await es.green_by_day(hass,meter,[day],UTC)
    assert one==two=={day:1.}


@pytest.mark.parametrize("change",["price","pv","currency","zone"])
async def test_cumulative_watermark_waits_when_meter_or_price_scope_changes_during_read(hass, monkeypatch, change):
    """The lifetime total is irreversible after the through-day watermark."""
    from custom_components.daikin_cycle_ml.engine import energy_totals as et
    day="2026-12-29"
    hass.config.time_zone="UTC"
    hass.config.currency="EUR"
    saved={es.TOTALS_KEY:et.empty()}
    async def get(key): return saved.get(key)
    async def put(key,value): saved[key]=value
    db=SimpleNamespace(async_get_model_state=get,async_set_model_state=AsyncMock(side_effect=put))
    c=SimpleNamespace(db=db,entry=SimpleNamespace(entry_id="test"),
      energy_setup={"lines":{"import_price":{"number":.25},"heat_pump_meter":{"entity":"sensor.hp"},
                             "solar":{"entities":["sensor.pv_a"]}}},options={})
    changed=False
    async def read(*args):
        nonlocal changed
        if changed:
            return {day:4.}
        changed=True
        if change=="price":
            c.energy_setup["lines"]["import_price"]={"number":.5}
        elif change=="pv":
            c.energy_setup["lines"]["solar"]["entities"]=["sensor.pv_b"]
        elif change=="currency":
            hass.config.currency="GBP"
        else:
            hass.config.time_zone="Europe/Brussels"
        return {day:1.}
    monkeypatch.setattr(es,"_green_for_totals",read)
    async def update():
        return await es.async_update(hass,c,final=[day],by_day={day:{"all":{"data":{"el_kwh":10.}}}},
                    blocks={day:{"saved_kwh":2.}},tz=ZoneInfo(hass.config.time_zone))
    first=await update()
    assert first["through"] is None and first["days_green_kwh"]==0 and first["days_heat_cost"]==0
    assert saved[es.TOTALS_KEY]==et.empty()
    db.async_set_model_state.assert_not_awaited()
    # Idempotent retry uses newly selected coherent scope once, never the
    # obsolete read or a previously advanced watermark.
    second=await update()
    assert second["through"]==day and second["days_green_kwh"]==1 and second["green_kwh"]==4.
    assert second["days_heat_cost"]==1
    assert second["heat_cost"]==(5. if change=="price" else 2.5)
