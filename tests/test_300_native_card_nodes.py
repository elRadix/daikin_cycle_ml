"""Third audit regressions for real native-card methods and render models."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

FRONT = Path(__file__).resolve().parents[1] / "custom_components/daikin_cycle_ml/frontend"
NODE = r"""
const assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path");
const dir=JSON.parse(fs.readFileSync(0,"utf8"));
global.window={};global.HTMLElement=class{};const registry={};global.customElements={get:n=>registry[n],define:(n,c)=>registry[n]=c};
global.document={createElement:()=>({content:{childNodes:[]}})};
for(const kind of ["building","performance","efficiency","reports"]) {
 for(const file of fs.readdirSync(dir).filter(f=>f.startsWith("dcm-"+kind+"-")&&f.endsWith(".js")))require(path.join(dir,file));
 require(path.join(dir,"daikin-"+kind+"-card.js"));
}
require(path.join(dir,"dcm-setup.js"));
(async()=>{
const results={},R=window.DaikinReportsCardParts,E=window.DaikinEfficiencyCardParts,P=window.DaikinPerformanceCardParts,S=window.DcmSetup;
const expect=(name,got,want)=>{try{assert.deepEqual(got,want)}catch{results[name]={got,want}}};
for(const [vals,want] of [[[0,.5],[0,.25,.5]],[[0,5],[0,2.5,5]],[[0,.005],[0,.0025,.005]]]){
 const html=R.charts.chart({title:"ticks",labels:["a","b"],bars:{values:vals,name:"test"},f:(n,d)=>n.toFixed(d||0)});
 expect("ticks-"+vals,[...html.matchAll(/text-anchor="end" class="ax">([^<]+)<\/text>/g)].map(m=>Number(m[1])),want);
}
const states={},entities={};
function add(role,state,attrs={}) {const id=(["compressor_running","buh_active","defrost_active"].includes(role)?"binary_sensor.":"sensor.")+"dc_"+role;states[id]={state,attributes:attrs,last_updated:"2026-11-01T10:00Z"};entities[id]={translation_key:role,platform:"daikin_cycle_ml",device_id:"d",config_entry_id:"entry"};return id}
add("thermal_power_live","4.5",{room_c:21,room_setpoint_c:20,input_cop:3,lwt_c:18,outdoor_c:30,unit_of_measurement:"kW"});add("hp_specs","model",{points:[{t_out:7,t_lwc:35,cop:4,hmax:10}]});add("buh_active","on");add("defrost_active","off");const d=add("defrost_count_today","1",{last_defrost_ts:10600});add("current_cycle","heating",{started_at:1});add("compressor_running","on");
const hass={states,entities,language:"en",user:{id:"a",is_admin:true},config:{unit_system:{temperature:"°C"}}};
let m=E.data.buildModel(hass,{}, {samples:[],spans:{}},10000,"3h");
expect("future defrost",m.live.buhDefrost,false);states[d].attributes.last_defrost_ts=9940;m=E.data.buildModel(hass,{}, {samples:[],spans:{}},10000,"3h");expect("past defrost",m.live.buhDefrost,true);
const hist={"climate.room":[{s:"heat",lu:"1abc",a:{current_temperature:30,temperature_unit:"°C"}},{s:"heat",lu:2},{s:"heat",lu:3,a:{current_temperature:20,temperature_unit:"°C"}},{s:"auto",lu:4}]};
expect("timestamps",E.data.parseHistory(hist,{},"climate.room","°C").room.map(x=>[x.t,x.room]),[[2,null],[3,20],[4,20]]);
states["sensor.dc_current_cycle"].state="cooling";states["sensor.dc_thermal_power_live"].state="-2";const pm=P.model.buildModel(hass,{},10000);expect("cooling", [pm.live.cop,pm.copPct,pm.limits.copSpec],[3,null,null]);
const ph=P.render.render(pm,{},{});expect("cooling bar",ph.includes('class="bar"'),false);
const calls=[];const b=new window.DaikinBuildingCard.Card();b._draw=()=>{};b._ui={};b._m={entryId:"e",lang:"en"};b._hass={user:{is_admin:true},callService:async(...a)=>calls.push(a)};
const bad={getAttribute:()=> "floor_area_m2",value:"",validity:{badInput:true}};b.shadowRoot={querySelectorAll:()=>[bad]};await b._saveProfile();expect("building invalid",calls.length,0);bad.validity.badInput=false;await b._saveProfile();expect("building clear",calls.at(-1)?.[2]?.floor_area_m2,null);expect("building clear service",calls.length,1);
const pc=new window.DaikinPerformanceCard.Card();pc._save=data=>calls.push(data);const input={getAttribute:k=>k==="data-field"?"rps_max":null,value:"",validity:{badInput:true}};let count=calls.length;pc._onChange({target:input});expect("performance invalid",calls.length-count,0);input.validity.badInput=false;pc._onChange({target:input});expect("performance clear",calls.at(-1)?.fields.rps_max,null);expect("performance clear service",calls.length-count,1);
const report=new window.DaikinReportsCard.Card();const root={childNodes:[],setAttribute(){},querySelectorAll(){return[]}};report.shadowRoot={getElementById:()=>root};report._diagDraw=()=>{};report._setup={draw(){}};report._config={};report._ui={key:"2026-10"};
const rs={"sensor.dc_last_month_report":{state:"ok",attributes:{},last_updated:"report0"},"sensor.dc_solar":{state:"yes",attributes:{plan:{forecast_kwh:1}},last_updated:"solar0"}};
const re=Object.fromEntries(Object.keys(rs).map(id=>[id,{platform:"daikin_cycle_ml",device_id:"d",translation_key:id.endsWith("solar")?"solar":"last_month_report",config_entry_id:"entry"}]));report._hass={states:rs,entities:re,language:"en"};
report._resp={key:"2026-10",found:true,mode:"all",data:{cop:5},history:[{key:"2026-07",cop:3},{key:"2026-08",cop:null},{key:"2026-09",cop:4},{key:"2026-10",cop:5}]};report._responseSelection=JSON.stringify(R.model.request("entry",report._config,report._ui,report._hass));report._draw(true);
const spark=R.render.render(report._m,{}).match(/class="spk"[^>]*><path d="([^"]+)"/)?.[1]||"";expect("spark gaps",[(spark.match(/M/g)||[]).length,(spark.match(/L/g)||[]).length],[2,1]);report._hass={...report._hass,states:{...rs,"sensor.dc_solar":{state:"yes",attributes:{plan:{forecast_kwh:9}},last_updated:"solar1"}}};report._draw(false);expect("solar redraw",report._m.so.forecast,9);
const midnight=new window.DaikinReportsCard.Card();midnight._draw=()=>{};midnight._config={period_type:"range"};midnight._ui={};midnight._hass={config:{time_zone:"UTC"},callWS:async()=>{Date.now=()=>Date.parse("2026-11-02T00:01Z");return {response:{key:"2026-10-25..2026-10-31",found:true,mode:"all"}}}};
const orig=Date.now;Date.now=()=>Date.parse("2026-11-01T23:59Z");const selection=R.model.request("entry",midnight._config,midnight._ui,midnight._hass);const request=midnight._request={data:selection};await midnight._fetch(selection,request);expect("midnight request",JSON.parse(midnight._responseSelection),selection);Date.now=orig;
const sd={version:"2.0",checks:[],fields:[{kind:"number",key:"comfort_max_c",min:10,max:30,step:.5,set:true,value:20,default:21,label:"max"}],rules:{}};
const offline=S.render("building","1","en",{data:sd},{connected:false,user:{is_admin:true},states:{}});expect("offline settings",offline.includes('data-ds="save"'),false);
const id="sensor.dcm_savings",sh={states:{[id]:{state:"unavailable",attributes:{periods:{month:{shown:true,saved_pct:40,cop_gain:1}}}}},entities:{[id]:{platform:"daikin_cycle_ml",translation_key:"savings",device_id:"d"}}};expect("unavailable savings",S.svOf(sh,{}),null);sh.states[id].state="40";expect("available savings",S.svOf(sh,{}).pct,40);
if(Object.keys(results).length){console.error(JSON.stringify(results));process.exitCode=1;}
})().catch(err=>{console.error(err);process.exitCode=1});
"""


def test_native_card_models_and_action_guards() -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required")
    result = subprocess.run(
        [node, "-e", NODE], input=json.dumps(str(FRONT)), text=True, capture_output=True, timeout=60, check=False
    )
    assert result.returncode == 0, result.stderr
