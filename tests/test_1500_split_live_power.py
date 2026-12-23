"""Fresh split-meter display works without modifying legacy COP or accounting."""
from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
import re
import subprocess
import time

import pytest
import yaml
from homeassistant.core import State
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.const import ATTR_INV_FREQUENCY_RPS, DOMAIN
from custom_components.daikin_cycle_ml.diagnostics import _entities_registry
from custom_components.daikin_cycle_ml.split_power_display import observe
from tests.test_1269_entity_reporting import _full_attrs

MAIN, BACKUP, COP = "sensor.primary", "sensor.auxiliary", "sensor.reported_cop"
SOURCE = "sensor.althermasensors"
POWER = {"unit_of_measurement": "W", "device_class": "power"}
AT = datetime(2026, 12, 22, 12, tzinfo=UTC)
T = AT.timestamp()


def _meter(entity, value, age=0, attrs=POWER):
    return State(entity, value, attrs, last_reported=AT-timedelta(seconds=age))


@pytest.mark.parametrize("value,age,expected", [
    ("2400", 0, (3300,900,2400,"split_complete")),
    ("0", 0, (900,900,0,"split_complete")),
    ("2400", 121, (None,900,None,"primary_only")),
    ("unavailable",0,(None,900,None,"primary_only")),
    ("2400", -1, (None,900,None,"primary_only")),
    ("-1.93", 0, (900,900,0,"split_complete")),   # #1568: a meter without load reads just below zero
    ("-250", 0, (900,900,0,"split_complete")),    # #1570: whatever the value
    ("nan", 0, (None,900,None,"primary_only")),
])
def test_exact_state_receipts(value, age, expected):
    main=_meter(MAIN,"0.9",attrs={"unit_of_measurement":"kW","device_class":"power"})
    backup=_meter(BACKUP,value,age)
    live=observe(now=T,primary=main,backup=backup)
    assert (live.total_w,live.primary_w,live.backup_w,live.payload()["scope"])==expected


def test_zero_duplicate_bad_units_and_missing_main():
    zero_main,zero_backup=_meter(MAIN,"0"),_meter(BACKUP,"0")
    assert observe(now=T,primary=zero_main,backup=zero_backup).total_w==0
    assert observe(now=T,primary=zero_main,backup=zero_main).payload()["scope"]=="primary_only"
    assert observe(now=T,primary=None,backup=zero_backup).payload()["scope"]=="backup_only"
    assert observe(now=T,primary=None,backup=None).payload()["scope"]=="unknown"
    bad=_meter(MAIN,"900",attrs={"unit_of_measurement":"W","device_class":"energy"})
    assert observe(now=T,primary=bad,backup=zero_backup).total_w is None
    bad=_meter(MAIN,"900",attrs={"unit_of_measurement":"kWh"})
    assert observe(now=T,primary=bad,backup=zero_backup).total_w is None
    bad=_meter(MAIN,"1e308")
    assert observe(now=T,primary=bad,backup=_meter(BACKUP,"1e308")).total_w is None


@pytest.mark.parametrize("source,power_source,w,heat_age,backup_age,same_tick,result", [
    ("computed_power_meter","power_meter",3300,0,0,True,1.47),
    ("espaltherma_heat_output","power_meter",3300,0,0,True,1.47),
    ("espaltherma_heat_output","power_meter",3300,0,121,True,None),
    ("espaltherma_heat_output","power_meter",3300,0,0,False,None),
    ("espaltherma_heat_output","power_meter",900,0,0,True,None),
    ("espaltherma_heat_output","espaltherma_v2_stats",3300,0,0,True,None),
    ("computed_inverter_estimated_v1","power_meter",3300,0,0,True,None),
    ("espaltherma_heat_output","power_meter",3300,121,0,True,None),
])
def test_derived_cop_requires_complete_same_tick_pair(source,power_source,w,heat_age,backup_age,same_tick,result):
    live=observe(now=T,primary=_meter(MAIN,"900"),backup=_meter(BACKUP,"2400",backup_age),
                 cop=1.47,cop_source=source,computed_watts=w,computed_source=power_source,
                 source_report=T-heat_age,same_tick=same_tick)
    assert live.cop==result


@pytest.mark.parametrize("value,age,state_ts_delta,expected", [
    ("3.2",0,0,3.2),(None,0,0,None),("3.2",121,0,None),("3.2",0,-1,None),("3.3",0,0,None),("unknown",0,0,None),
])
def test_external_cop_requires_actual_receipt(value,age,state_ts_delta,expected):
    ext=_meter(COP,value,age) if value is not None else None
    r=observe(now=T,primary=_meter(MAIN,"900"),backup=None,external=ext,
              external_report=T-age+state_ts_delta,cop=3.2,cop_source="cop_sensor")
    assert r.cop==expected
    assert (r.total_w,r.primary_w,r.backup_w)==(None,900,None)


async def test_registered_entities_hide_aggregate_and_leave_legacy_scalar(hass, freezer):
    freezer.move_to(AT)
    frame={**_full_attrs(),ATTR_INV_FREQUENCY_RPS:25,"Stats: Heat output (kW)":4.85,
           "BUH Step1":"OFF","BUH Step2":"OFF"}
    hass.states.async_set(BACKUP,"2400",POWER,force_update=True)
    hass.states.async_set(MAIN,"900",POWER,force_update=True)
    hass.states.async_set(SOURCE,"Online",frame,force_update=True)
    entry=MockConfigEntry(domain=DOMAIN,data={"model":"ETVX12S23EJ6V","source_sensor":SOURCE,
                        "source_type":"monolithic"},
                         options={"power_sensor_entity":MAIN,"buh_power_sensor_entity":BACKUP,"cop_sensor_entity":COP})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    try:
        await hass.async_block_till_done()
        c=entry.runtime_data

        def registered(key):
            row=next(row for row in _entities_registry(hass,entry)["entries"] if row["unique_id"].endswith("_"+key))
            return hass.states.get(row["entity_id"])

        async def tick(seconds=30):
            freezer.tick(seconds)
            hass.states.async_set(MAIN,"900",POWER,force_update=True)
            hass.states.async_set(SOURCE,"Online",frame,force_update=True)
            await c.async_refresh()
            await hass.async_block_till_done()

        await tick()
        assert float(registered("electrical_power_estimated").state)==3300
        assert registered("thermal_power_live").attributes["split_power"]["cop"]==pytest.approx(4.85/3.3,abs=.005)
        for _ in range(4):
            await tick()
        electric=registered("electrical_power_estimated")
        assert electric.state=="unknown"
        assert electric.attributes["buh_meter_w"]==2400  # valid standalone, too old for paired display
        assert electric.attributes["split_power"]["backup_w"] is None
        for _ in range(6):
            await tick()
        electric=registered("electrical_power_estimated")
        thermal=registered("thermal_power_live")
        assert electric.state=="unknown"
        assert electric.attributes["source"]=="none"
        assert electric.attributes["buh_meter_w"] is None
        assert electric.attributes["split_power"]==thermal.attributes["split_power"]=={
            "scope":"primary_only","primary_w":900,"backup_w":None,
            "total_w":None,"total_until":None,"cop":None,"cop_until":None,"cop_scope":None,
        }
        assert c.data.electrical_power_w==3300 and c.data.power_w==900
        assert c.data.cop==pytest.approx(4.85/3.3,abs=.005)
        # A separate, recent and matched independent COP is still displayable.
        hass.states.async_set(COP,"3.2",{},force_update=True)
        await tick()
        assert c.data.cop_source=="cop_sensor" and c.data.cop==3.2
        assert registered("electrical_power_estimated").state=="unknown"
        assert registered("thermal_power_live").attributes["split_power"]["cop"]==3.2
        # A fresh zero is not read as a missing BUH meter.
        hass.states.async_set(BACKUP,"0",POWER,force_update=True)
        await tick()
        assert float(registered("electrical_power_estimated").state)==900
        assert registered("thermal_power_live").attributes["split_power"]["backup_w"]==0
        hass.states.async_set(BACKUP,"100",{},force_update=True)
        await tick()
        electric=registered("electrical_power_estimated")
        assert electric.state=="unknown"
        assert electric.attributes["buh_meter_w"]==100  # legacy standalone unitless watts
        assert electric.attributes["split_power"]["backup_w"] is None
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


def test_yaml_card_uses_typed_payload_never_legacy_split_fallback():
    doc=yaml.safe_load(Path("dashboard/cards/cop-energy/cop-energy.yaml").read_text())
    js=next(card["custom_fields"]["content"].strip()[3:-3]
            for card in doc["cards"] if card.get("custom_fields")
            and "var thS=" in card["custom_fields"]["content"])

    def render(total,cop):
        end=time.time()+120
        split={"scope":"primary_only" if total is None else "split_complete",
               "primary_w":900,"backup_w":None,"total_w":total,"total_until":end if total is not None else None,
               "cop":cop,"cop_until":end if cop is not None else None,"cop_scope":"external" if cop is not None else None}
        states={
            "sensor.daikin_cycle_ml_electrical_power_estimated":{
                "state":"unknown" if total is None else str(total), "attributes":{"split_power":split}},
            "sensor.daikin_cycle_ml_thermal_power_live":{"state":"4.85",
                "attributes":{"input_power_w":900,"input_cop":1.4697, "input_rps":25,"calculation_source":"power_cop"}},
            "sensor.daikin_cycle_ml_cycle_state":{"state":"running","attributes":{}},
            "sensor.daikin_cycle_ml_current_cycle":{"state":"heating","attributes":{"duration_min":12}},
        }
        code="const s="+json.dumps(states)+";const f=new Function('states','hass','variables',"+json.dumps(js)+");console.log(f(s,{language:'en',states:s},{}));"
        return subprocess.check_output(["node","-e",code],text=True)

    guarded=render(None,None)
    assert re.search(r">—<span[^>]*>W",guarded)
    assert ">1.47</span>" not in guarded and ">5.39</span>" not in guarded
    assert "IN (" not in guarded and "OUT (" not in guarded
    assert ">3.20</span>" in render(None,3.2)
    assert re.search(r">0<span[^>]*>W",render(0,None))


def test_native_cards_keep_unknown_total_distinct_from_primary_and_zero():
    from tests import test_467_performance_card as perf
    from tests.test_495_building_live import FILES, FRONT, KEYS, RUNNER, _live
    from tests.test_efficiency_native_card import _case, _run as efficiency, _set

    def wire(value,end,cop,cop_end):
        return {"scope":"primary_only" if value is None else "split_complete",
                "primary_w":900,"backup_w":None,"total_w":value,"total_until":end,
                "cop":cop,"cop_until":cop_end,
                "cop_scope":("external" if value is None else "paired_total") if cop is not None else None}

    base=_case(history={})
    now=datetime.fromisoformat(base["now"]).timestamp()
    expected={
        "incomplete": (None,None,None),
        "external_cop": (None,3.2,None),
        "complete": (3300,1.47,3300*1.47/1000),
        "expired": (None,None,None),
        "zero": (0,None,None),
    }
    packets={
        "incomplete": wire(None,None,None,None),
        "external_cop": wire(None,None,3.2,now+120),
        "complete": wire(3300,now+120,1.47,now+120),
        "expired": wire(3300,now-1,1.47,now-1),
        "zero": wire(0,now+120,None,None),
    }
    cases={
        k:_set(_case(history={}),"thermal_power_live","4.85",input_power_w=900,input_cop=1.4697,
               split_power=value,calculation_source="power_cop") for k,value in packets.items()
    }
    eout=efficiency(cases)["cases"]
    perf_runner=perf.RUNNER.replace("lang: m.lang, ok: m.ok", "live: m.live, lang: m.lang, ok: m.ok")
    pout=json.loads(subprocess.check_output(
        ["node","-e",perf_runner],text=True,
        input=json.dumps({"files":[str(perf.FRONT/f) for f in perf.FILES],"cases":cases}),
    ))["cases"]
    for k,(watts,cop,heat) in expected.items():
        live=eout[k]["live"]
        assert (live["power"],live["cop"],live["kw"])==(watts,cop,heat)
        live=pout[k]["live"]
        assert (live["power"],live["cop"],live["heat"])==(watts,cop,heat)

    stale=wire(None,None,None,None)
    good=wire(3300,time.time()+120,1.47,time.time()+120)
    buildings={
        key:_set(_live(pv=1000),"thermal_power_live","4.85",input_power_w=900,input_cop=1.4697,
                 split_power=packet,calculation_source="power_cop")
        for key,packet in (("primary_only",stale),("complete",good))
    }
    output=subprocess.check_output(
        ["node","-e",RUNNER],text=True,
        input=json.dumps({"files":[str(FRONT/f) for f in reversed(FILES)],"cases":buildings,"keys":KEYS}),
    )
    views=json.loads(output)["cases"]
    assert views["primary_only"]["live"]["el"] is None
    assert views["primary_only"]["live"]["grid"] is None
    assert views["primary_only"]["live"]["share"] is None
    assert views["primary_only"]["live"]["solarCovers"] is False
    assert views["complete"]["live"]["el"]==3.3
    assert views["complete"]["live"]["grid"]==pytest.approx(2.3)
    assert views["complete"]["live"]["solarCovers"] is False


def test_yaml_heating_curve_only_pairs_cop_with_qualified_total():
    def templates(tree):
        if isinstance(tree, dict):
            for value in tree.values():
                yield from templates(value)
        elif isinstance(tree, list):
            for value in tree:
                yield from templates(value)
        elif isinstance(tree, str) and "var inSplit =" in tree:
            yield tree

    tmpl=next(templates(yaml.safe_load(Path("dashboard/cards/heating-curve/heating-curve.yaml").read_text())))
    wire=tmpl.split("var inFlow =",1)[1].split("var defEvtCount",1)[0]
    end=time.time()+120
    complete={"total_w":3300,"total_until":end,"cop":1.47,"cop_until":end,"cop_scope":"paired_total"}
    cases=[None,{"total_w":None,"total_until":None,"cop":None,"cop_until":None,"cop_scope":None},
           complete,{**complete,"cop":3.2,"cop_scope":"external"},{**complete,"total_until":0}]
    env="""const x={input_flow_lmin:15,input_dt_k:4,input_power_w:900,input_cop:1.47,split_power:split};
        const S_THERM='sensor.thermal'; const attr=(_,k,d)=>x[k]??d;
        const aN=(_,k,d)=>x[k]??d; """
    code="const run=(split)=>{"+env+"var inFlow ="+wire+" return balSupply; }; console.log(JSON.stringify("+json.dumps(cases)+".map(run)));"
    actual=json.loads(subprocess.check_output(["node","-e",code],text=True))
    assert actual==[pytest.approx(.9*1.47),None,pytest.approx(3.3*1.47),None,None]
