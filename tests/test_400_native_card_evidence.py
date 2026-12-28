"""Regression contracts for live card evidence and transport availability."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

FRONT = Path(__file__).resolve().parents[1] / "custom_components/daikin_cycle_ml/frontend"
NODE = r"""
const assert=require("node:assert/strict"), fs=require("node:fs"), path=require("node:path");
const dir=JSON.parse(fs.readFileSync(0,"utf8"));
global.window={}; global.HTMLElement=class{}; const registry={};
global.customElements={get:n=>registry[n],define:(n,c)=>registry[n]=c};
global.document={createElement:()=>({content:{childNodes:[]}})};
for(const kind of ["performance","reports"]){
 for(const file of fs.readdirSync(dir).filter(f=>f.startsWith("dcm-"+kind+"-")&&f.endsWith(".js")))require(path.join(dir,file));
 require(path.join(dir,"daikin-"+kind+"-card.js"));
}
require(path.join(dir,"daikin-daily-summary-card.js"));
const D=window.DaikinDailySummaryCard, P=window.DaikinPerformanceCardParts.model,R=window.DaikinReportsCardParts.model;
const t=Date.parse("2026-12-28T10:00:00Z");
const states={},entities={};
function add(role,state,attributes={},device="d"){
 const id=(["compressor_running","buh_active","dhw_active","defrost_active"].includes(role)?"binary_sensor.":"sensor.")+device+"_"+role;
 states[id]={state,attributes,last_updated:"same"};
 entities[id]={platform:"daikin_cycle_ml",translation_key:role,device_id:device,config_entry_id:device};return id;
}
add("daily_summary_recent","1",{days:[]});
const cycle=add("current_cycle","heating",{started_at:t/1000-60,duration_min:1});
add("quality_today","80",{live_score:88});
add("cycles_today","7",{non_transient_cycles_today:4});
add("runtime_compressor_today","2",{unit_of_measurement:"h"});
const alerts=add("alerts_today","0",{alerts:[]});
const solar=add("solar","1",{ts:t/1000,today:{green_kwh:2,hp_kwh:5,green_pct:40},plan:{forecast_kwh:9}});
const savings=add("savings","1",{baseline:{},days:[{day:"2026-12-27",saved_pct:10,saved_kwh:2}]});
const defrost=add("defrost_count_today","3",{defrost_learning:{test:1},native_count:3,computed_count:2});
const heat=add("thermal_power_live","4",{input_power_w:1000,input_cop:4,input_rps:30,lwt_c:35,outdoor_c:0});
add("hp_specs","model",{model:"model",points:[{t_out:0,t_lwc:35,hmax:6,cop:4}]});
add("compressor_running","on");add("buh_active","off");add("dhw_active","off");add("defrost_active","off");
add("last_month_report","1");
const forecast=add("heat_forecast","1",{weather_entity:"weather.home",weather_error:true});
const hybrid=add("heat_source_cost","1",{now:{currency:"EUR",cheaper:"heat_pump"}});
const hass={states,entities,language:"en",connected:true,config:{time_zone:"UTC",currency:"EUR"}};
const daily=()=>D.buildModel(hass,{},t);
const performance=()=>P.buildModel(hass,{},t/1000);
const reports=()=>R.buildModel(hass,{}, {},{found:true,key:"2026-11",data:{}});
let errors=[];
function check(n,got,want){try{assert.deepEqual(got,want)}catch(e){errors.push([n,got,want])}}
function unavailable(id,fn){const old=states[id].state;states[id].state="unavailable";fn();states[id].state=old}
check("R341 connected daily running",daily().today.running,true);
const card = new registry["daikin-daily-summary-card"]();
card._config={};card._ui={};card._hass=hass;
const connectedSignature=card._signature();
hass.connected=false;
check("R342 disconnected daily running",daily().today.running,false);
check("R342 disconnected signature redraw",card._signature()===connectedSignature,false);
check("R343 disconnected daily live score",daily().today.live_score,null);
check("R344 disconnected daily cycle count",daily().today.cycles,null);
check("R345 disconnected daily alerts no false all-clear",D.render(daily(),{}, {tab:"today",win:7}).includes("No alerts today"),false);
check("R346 disconnected performance live heat",performance().live.heat,null);
check("R347 disconnected performance running",performance().live.running,null);
for(const lang of ["en","nl","fr","it","de","pl"]){
 const m=D.buildModel({...hass,language:lang},{},t), words=D.I18N[lang];
 check("R345 translated alert status "+lang, D.render(m,{}, {tab:"today",win:7}).includes(words.alerts_unavailable),true);
}
hass.connected=true;
check("R348 Daily reconnect signature",card._signature(),connectedSignature);
check("R348 reconnect restores measured heat",performance().live.heat,4);
unavailable(solar,()=>{check("R349 unavailable daily solar",daily().today.green,null);check("R350 unavailable reports solar forecast",reports().so.forecast,null)});
unavailable(savings,()=>{check("R351 unavailable daily savings",daily().today.sv,null);check("R352 unavailable reports saving baseline",reports().sv.base,null)});
unavailable(defrost,()=>{check("R353 unavailable defrost learning",daily().today.defrostLearning,undefined);check("R354 unavailable native/computed counts",daily().today.defrosts,{value:null})});
unavailable(alerts,()=>check("R355 unavailable alerts no false all-clear",D.render(daily(),{}, {tab:"today",win:7}).includes("No alerts today"),false));
unavailable(forecast,()=>check("R356 unavailable reports forecast warning",reports().wx,null));
unavailable(hybrid,()=>check("R357 unavailable reports live hybrid advice",reports().hs,null));
check("R358 duration converted",daily().today.runtime_s,7200);
check("R359 transient starts excluded",daily().today.cycles,4);
add("current_cycle","dhw",{},"e");
check("R360 explicit second device",D.resolveEntities(hass,{device_id:"e"}).current_cycle,"sensor.e_current_cycle");
if(errors.length){console.error(JSON.stringify(errors));process.exitCode=1}
"""


def test_card_live_and_archived_evidence() -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required")
    result = subprocess.run(
        [node, "-e", NODE], input=json.dumps(str(FRONT)), text=True,
        capture_output=True, timeout=60, check=False,
    )
    assert result.returncode == 0, result.stderr
