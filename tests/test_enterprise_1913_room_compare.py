"""New #1913 room target expectation: independent cyclic-energy and source receipts."""
from datetime import date,timedelta
from types import SimpleNamespace as NS
import pytest
from custom_components.daikin_cycle_ml.engine import room_compare as rc
from custom_components.daikin_cycle_ml import native_room_plan as own,plan_builder as pb
from tests.test_1912_room_plan import DAY, HOUSE, rules_of, update
from tests.enterprise_1913_fixtures import new_coord,publish,trajectory,iso

HOUSE_INPUT=dict(ua_kw_k=.2,capacity_kwh_k=10.,gains_kw=.3,max_kw=3.,export=.05)


def slots(target=22.,price=.3,spare=0.,cop=4.):
    return [rc.Slot(9.,target,cop,price,spare)]*48


def independent_periodic(rows, targets, house):
    """Independent thermal balance with explicit net stored-energy tolerance."""
    room=targets[-1]
    for _ in range(1000):
        before=room; used=cost=0.
        for s,t in zip(rows,targets,strict=True):
            # exact Euler discrete equation matching documented half-hour thermal twin
            loss=house["ua_kw_k"]*(room-s.outdoor_c)-house["gains_kw"]
            free=room-loss*.5/house["capacity_kwh_k"]
            need=max(0.,(t-free)*house["capacity_kwh_k"])/s.cop
            el=min(house["max_kw"]*.5,need)
            room=free+el*s.cop/house["capacity_kwh_k"]
            self_use=min(el,s.spare_kw*.5)
            cost+=(el-self_use)*s.price+self_use*house["export"]
            used+=el
        if abs(room-before)*house["capacity_kwh_k"]<.000001:
            return used,cost
    return None


def test_inertial_house_must_match_daily_stored_energy_before_comparison():
    # Long but physically plausible heat-storage time constant: 70 kWh/K,
    # 180 W/K. Ten rounds leave the schedule's tank of stored house heat
    # materially changing (not a comparable steady day).
    rows=[rc.Slot(9.,24. if 12<=j<36 else 18.,4.5,.2,0.) for j in range(48)]
    house=dict(ua_kw_k=.18,capacity_kwh_k=70.,gains_kw=.54,max_kw=1.2,export=.05)
    a=independent_periodic(rows,[r.target_c for r in rows],house)
    b=independent_periodic(rows,[21.]*48,house)
    got=rc.compare(rows,21.,**house)
    assert got is None or got["kwh"]==pytest.approx(round(a[0]-b[0],1))
    if got is not None:
        assert got["cost"]==pytest.approx(round(a[1]-b[1],2))


@pytest.mark.parametrize("spare",[.5,9.])
def test_unpriced_injection_cannot_be_free_solar_in_monetary_comparison(spare):
    got=rc.compare(slots(spare=spare),21.,**{**HOUSE_INPUT,"export":None})
    assert got["kwh"]==1.2
    assert got["cost"] is None


@pytest.mark.parametrize("changes",[{"capacity_kwh_k":0.},{"ua_kw_k":float("nan")},{"max_kw":-1.},{"max_kw":float("inf")}])
def test_invalid_thermal_model_is_not_a_comparison(changes):
    assert rc.compare(slots(),21.,**{**HOUSE_INPUT,**changes}) is None


@pytest.mark.parametrize("cop",[0.,float("nan")])
def test_invalid_cop_is_not_a_comparison(cop):
    assert rc.compare(slots(cop=cop),21.,**HOUSE_INPUT) is None


def test_signed_complete_rates_and_missing_interval_are_distinct():
    assert rc.compare(slots(price=-.3),21.,**HOUSE_INPUT)["cost"]==-.36
    assert rc.compare(slots(price=.3,spare=9.),21.,**{**HOUSE_INPUT,"export":-.05})["cost"]==-.06
    incomplete=slots();incomplete[23]=incomplete[23]._replace(price=None)
    assert rc.compare(incomplete,21.,**HOUSE_INPUT)["cost"] is None
    assert rc.compare(incomplete[:-1],21.,**HOUSE_INPUT) is None


async def test_missing_published_capacity_at_real_native_builder_withholds(hass):
    c=NS(room_rules=None,room_targets=rules_of(day_targets=DAY),detector=None,data=None)
    await update(None,c,house={**HOUSE,"cooldown":{"published":True,"capacity_kwh_k":0.}})
    assert c.room_compare is None


async def test_wrong_currency_does_not_publish_room_target_money(hass,tmp_path,monkeypatch,freezer):
    c=await new_coord(hass,tmp_path,monkeypatch)
    day=date(2027,1,16);tm=day+timedelta(days=1);rows=trajectory(day);nxt=trajectory(tm);now=rows[0]["ts"]
    freezer.move_to(iso(now));publish(hass,c,day,rows,nxt,now,"none")
    c.room_targets=rules_of(day_targets=DAY,only_above_turnover=False,frost_guard=-20.)
    state=hass.states.get("sensor.season_price")
    hass.states.async_set(state.entity_id,state.state,{**state.attributes,"unit_of_measurement":"GBP/kWh"})
    try:
        res=await pb.async_refresh(hass,c,now=now)
        assert res["price_evidence"]["status"]!="confirmed"
        assert c.room_compare is None or c.room_compare["cost"] is None
    finally:
        await c.db.async_close()


async def test_comparison_revision_during_final_await_not_published(hass,tmp_path,monkeypatch,freezer):
    from custom_components.daikin_cycle_ml import defrost_learning_view
    c=await new_coord(hass,tmp_path,monkeypatch)
    day=date(2027,1,16);tm=day+timedelta(days=1);rows=trajectory(day);nxt=trajectory(tm);now=rows[0]["ts"]
    freezer.move_to(iso(now));publish(hass,c,day,rows,nxt,now,"none")
    c.room_targets=rules_of(day_targets=DAY,only_above_turnover=False,frost_guard=-20.)
    old=defrost_learning_view.async_apply
    async def change(*args,**kw):
        await old(*args,**kw)
        c.room_targets=rules_of(day_targets="06:00=24,22:00=24")
        hass.states.async_set("sensor.season_price","unavailable")
    monkeypatch.setattr(defrost_learning_view,"async_apply",change)
    try:
        res=await pb.async_refresh(hass,c,now=now)
        assert res["price_evidence"]["status"]=="unconfirmed"
        assert c.room_compare is None
    finally:
        await c.db.async_close()


def test_never_attained_constant_target_is_not_a_savings_comparison():
    # 0.1 kW input cannot maintain either thermostat target in this house.
    assert rc.compare(slots(),21.,**{**HOUSE_INPUT,"max_kw":.1}) is None


async def test_valid_currency_then_target_change_or_expiry_invalidates_comparison(hass,tmp_path,monkeypatch,freezer):
    c=await new_coord(hass,tmp_path,monkeypatch)
    day=date(2027,1,16);tm=day+timedelta(days=1);rows=trajectory(day);nxt=trajectory(tm);now=rows[0]["ts"]
    freezer.move_to(iso(now));publish(hass,c,day,rows,nxt,now,"none")
    # Moderate targets, fully covered rates and verified fixed injection.
    c.room_targets=rules_of(day_targets="06:00=20,17:00=21,22:00=20",only_above_turnover=False,frost_guard=-20.)
    c.energy_setup["lines"]["export_price"]={"number":.05,"price_evidence":{
        "status":"confirmed","currency":"EUR","unit":"EUR/kWh","confirmed_ts":now-60}}
    try:
        res=await pb.async_refresh(hass,c,now=now)
        assert res["rolling"]["price_evidence"]["cost_status"]=="confirmed"
        first=own.comparison(c,now)
        assert first is not None and first["cost"] is not None
        c.room_targets=rules_of(day_targets="06:00=22,22:00=22")
        assert own.comparison(c,now) is None
        c.room_targets=rules_of(day_targets="06:00=20,17:00=21,22:00=20",only_above_turnover=False,frost_guard=-20.)
        await pb.async_refresh(hass,c,now=now)
        assert own.comparison(c,now) is not None
        assert own.comparison(c,now+own.room_plan.MAX_AGE_S+1) is None
    finally:
        await c.db.async_close()


def test_slow_but_feasible_house_matches_independent_periodic_solution():
    # 100 kWh/K building, low UA and limited heat input: fully feasible
    # after warmup, but much longer than ten simulated days to settle.
    rows=[rc.Slot(9.,24. if 12<=j<36 else 20.,4.,.2,0.) for j in range(48)]
    house=dict(ua_kw_k=.08,capacity_kwh_k=100.,gains_kw=.5,max_kw=.5,export=.05)
    a=independent_periodic(rows,[r.target_c for r in rows],house)
    b=independent_periodic(rows,[21.]*48,house)
    assert rc.compare(rows,21.,**house)=={"base_c":21.,"kwh":round(a[0]-b[0],1),"cost":round(a[1]-b[1],2)}


@pytest.mark.parametrize("scope",["currency","zone"])
async def test_display_currency_or_civil_zone_change_revokes_old_comparison(hass,tmp_path,monkeypatch,freezer,scope):
    c=await new_coord(hass,tmp_path,monkeypatch)
    day=date(2027,10,31);tm=day+timedelta(days=1);rows=trajectory(day);nxt=trajectory(tm);now=rows[0]["ts"]
    freezer.move_to(iso(now));publish(hass,c,day,rows,nxt,now,"none")
    c.room_targets=rules_of(day_targets="06:00=20,17:00=21,22:00=20",only_above_turnover=False,frost_guard=-20.)
    c.energy_setup["lines"]["export_price"]={"number":.05,"price_evidence":{
        "status":"confirmed","currency":"EUR","unit":"EUR/kWh","confirmed_ts":now-60}}
    try:
        res=await pb.async_refresh(hass,c,now=now)
        assert len(res["rolling"]["price"])==24
        assert own.comparison(c,now) is not None
        if scope=="currency":
            hass.config.currency="GBP"
        else:
            await hass.config.async_set_time_zone("UTC")
        assert own.comparison(c,now) is None
    finally:
        await c.db.async_close()


def test_bounded_or_overflowing_thermal_model_never_asserts_comparison(monkeypatch):
    assert rc.compare(slots(),10**400,**HOUSE_INPUT) is None
    assert rc.compare(slots(),21.,**{**HOUSE_INPUT,"ua_kw_k":1e308,"capacity_kwh_k":1e-308}) is None
    rows=[rc.Slot(9.,24. if 12<=j<36 else 20.,4.,.2,0.) for j in range(48)]
    house=dict(ua_kw_k=.08,capacity_kwh_k=100.,gains_kw=.5,max_kw=.5,export=.05)
    monkeypatch.setattr(rc,"ROUNDS",1)  # deliberate early bound: not a steady daily stock
    assert rc.compare(rows,21.,**house) is None
