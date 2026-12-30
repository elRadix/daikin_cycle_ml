"""Candidate-only regressions on #1913, isolated advisory paths, no equipment."""
from datetime import date,timedelta
from types import SimpleNamespace as NS
from dataclasses import replace
import pytest
from custom_components.daikin_cycle_ml import emhass_energy, native_room_plan as own, plan_builder as pb
from custom_components.daikin_cycle_ml.engine import room_plan
from custom_components.daikin_cycle_ml.engine.native_heat_plan import room_advice
from tests.test_1912_room_plan import T, rules_of, item, FRAME
from tests.enterprise_1913_fixtures import new_coord,publish,trajectory,iso

def energy_rows(now, *, step=900, count=192, pv=2000., load=500., chosen=True):
    starts=[now+i*step for i in range(count)]
    rows=[dict(unit_load_cost=-.05 if i<4 else .25,unit_prod_price=.04,P_PV=pv,P_Load=load) for i in range(count)]
    return emhass_energy.rows(rows,{"use_inputs":chosen},starts)


def bind(c,now,rows=None,*,step=900,as_of=None):
    c.emhass_active_bridge=NS(energy=rows if rows is not None else energy_rows(now),step=step,closed=False)
    c.emhass_report={"status":"captured","validation":"matched","as_of": now if as_of is None else as_of}
    c.emhass_active_bridge.energy_report=c.emhass_report


@pytest.mark.parametrize("negative",[-1.,-2000.])
def test_negative_house_load_cannot_invent_spare_pv(negative):
    c=NS();bind(c,T,energy_rows(T,pv=500.,load=negative))
    found=emhass_energy.read(c,T)
    assert found is None or all(0<=kw<=0.5 for kw in found.spare.values())


@pytest.mark.parametrize("own_import,own_export",[(False,True),(True,False)])
async def test_independent_export_source_precedence(hass,tmp_path,monkeypatch,freezer,own_import,own_export):
    c=await new_coord(hass,tmp_path,monkeypatch)
    day=date(2027,1,16);tm=day+timedelta(days=1);rows=trajectory(day);nxt=trajectory(tm);now=rows[0]["ts"]
    freezer.move_to(iso(now))
    publish(hass,c,day,rows,nxt,now,"none")
    bind(c,now)
    lines=c.energy_setup["lines"]
    if not own_import: lines.pop("import_price")
    if own_export: lines["export_price"]={"number":.11}
    else: lines.pop("export_price")
    c.room_rules=rules_of()
    seen={}
    async def spy(_hass,_coordinator,**given):
        seen.update(given)
    monkeypatch.setattr(own,"async_update",spy)
    try:
        res=await pb.async_refresh(hass,c,now=now)
        # Import, export and PV ownership are independent. Shared injection
        # can fill only an absent export source, not a local fixed contract.
        assert seen["export_price"]==(.11 if own_export else .04)
        if own_import:
            assert res["price_evidence"]["status"]=="confirmed"
        else:
            assert res["price_evidence"]["status"]=="unconfirmed"
    finally:
        await c.db.async_close()


def test_room_start_at_tail_of_planned_block_does_not_create_new_short_run():
    plan={"ts":T,"blocks":[{"start":T,"end":T+3600,"on":True}]}
    now=T+2700
    asked=room_plan.asks(plan,now,3600,2700)
    # A fresh 45-minute-old plan has only 15 minutes left, not a full hour.
    assert asked is None
    ordinary=replace(FRAME,room_c=20.8,target_c=21.,running=False,elapsed_minutes=90)
    assert room_advice(replace(ordinary,planned=asked),(item(follow_room_setpoint=True,follow_day_plan=True),),FRAME.observed)=="keep_native"


async def test_15_minute_spare_is_integrated_over_native_half_hour(hass,tmp_path,monkeypatch,freezer):
    c=await new_coord(hass,tmp_path,monkeypatch)
    day=date(2027,1,16);tm=day+timedelta(days=1);rows=trajectory(day);nxt=trajectory(tm);now=rows[0]["ts"]
    freezer.move_to(iso(now));publish(hass,c,day,rows,nxt,now,"none")
    # No DCM PV input: alternating EMHASS 3kW PV and 0, same 0.5kW demand.
    entries=[(now+i*900,(-.05 if i<4 else .25,.04,3000. if i%2==0 else 0.,500.)) for i in range(192)]
    bind(c,now,dict(entries))
    c.energy_setup["lines"].pop("solar")
    c.room_rules=rules_of()
    c._heat_loss={**c._heat_loss,"pmin":{"a_kw":5.}}
    old=room_plan.build
    received={}
    def capture(**kw):
        received["spare"]=kw["spare_at"](now)
        return old(**kw)
    monkeypatch.setattr(room_plan,"build",capture)
    try:
        await pb.async_refresh(hass,c,now=now)
        assert received["spare"]==pytest.approx(1.25) # 2.5kW first quarter + 0 next
    finally:
        await c.db.async_close()


async def test_room_plan_price_revision_during_final_await_is_not_published(hass,tmp_path,monkeypatch,freezer):
    from custom_components.daikin_cycle_ml import defrost_learning_view
    c=await new_coord(hass,tmp_path,monkeypatch)
    day=date(2027,1,16);tm=day+timedelta(days=1);rows=trajectory(day);nxt=trajectory(tm);now=rows[0]["ts"]
    freezer.move_to(iso(now));publish(hass,c,day,rows,nxt,now,"none")
    c.room_rules=rules_of()
    c._heat_loss={**c._heat_loss,"pmin":{"a_kw":5.}}
    old=defrost_learning_view.async_apply
    async def change(*args,**kw):
        await old(*args,**kw)
        hass.states.async_set("sensor.season_price","unavailable")
    monkeypatch.setattr(defrost_learning_view,"async_apply",change)
    try:
        res=await pb.async_refresh(hass,c,now=now)
        assert res["price_evidence"]["status"]=="unconfirmed"
        assert c.room_plan is None
    finally:
        await c.db.async_close()

async def test_source_revision_after_published_advice_withholds_early(hass,tmp_path,monkeypatch,freezer):
    c=await new_coord(hass,tmp_path,monkeypatch)
    day=date(2027,1,16);tm=day+timedelta(days=1);rows=trajectory(day);nxt=trajectory(tm);now=rows[0]["ts"]
    freezer.move_to(iso(now));publish(hass,c,day,rows,nxt,now,"none")
    follow=item(follow_day_plan=True)
    own.room_planned(c,(follow,),now)
    c._heat_loss={**c._heat_loss,"pmin":{"a_kw":5.}}
    try:
        await pb.async_refresh(hass,c,now=now)
        assert c.room_plan is not None
        assert own.room_planned(c,(follow,),now) in ("heat","rest")
        hass.states.async_set("sensor.season_price","unavailable")
        assert own.room_planned(c,(follow,),now) is None
        assert c.room_plan is None
    finally:
        await c.db.async_close()


async def test_quarter_hour_replan_replaces_expired_or_revised_native_receipt(hass,tmp_path,monkeypatch,freezer):
    c=await new_coord(hass,tmp_path,monkeypatch)
    day=date(2027,10,31);tm=day+timedelta(days=1);rows=trajectory(day);nxt=trajectory(tm);now=rows[0]["ts"]
    freezer.move_to(iso(now));publish(hass,c,day,rows,nxt,now,"none")
    follow=item(follow_day_plan=True,day_targets="06:00=19,17:00=22,22:00=18")
    own.room_planned(c,(follow,),now)
    c._heat_loss={**c._heat_loss,"pmin":{"a_kw":5.}}
    try:
        await pb.async_refresh(hass,c,now=now)
        initial=c.room_plan
        assert initial and initial["ts"]==now
        assert room_plan.asks(initial,now+room_plan.MAX_AGE_S+1,3600,2700) is None
        # A genuine provider revision at the next 15-minute planner cadence.
        later=now+900
        rows[10]["import_rate"]+=.2
        freezer.move_to(iso(later));publish(hass,c,day,rows,nxt,later,"none")
        assert own.room_planned(c,(follow,),later) is None
        assert c.room_plan is None
        await pb.async_refresh(hass,c,now=later)
        assert c.room_plan and c.room_plan["ts"]==later
        assert c.room_plan["source_receipt"]!=initial["source_receipt"]
        assert c.room_plan["blocks"][0]["start"]==later
    finally:
        await c.db.async_close()
