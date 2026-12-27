"""Mounted native cards reject ambiguous entry writes and obsolete offline replies."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

FRONT = Path(__file__).resolve().parents[1] / "custom_components/daikin_cycle_ml/frontend"

BROWSER = r"""
const assert = require("node:assert/strict"), fs = require("node:fs");
const path = require("node:path"), { chromium } = require("playwright");
const dir = JSON.parse(fs.readFileSync(0, "utf8"));
const all = fs.readdirSync(dir);
const issues = {};
(async () => {
  const b = await chromium.launch({args:["--disable-dev-shm-usage"]});
  try {
    const p = await b.newPage();
    await p.setContent("<main></main>");
    for (const kind of ["building","performance","reports","efficiency"]) {
      await p.addScriptTag({path:path.join(dir, "daikin-" + kind + "-card.js")});
      for (const file of all.filter(f => f.startsWith("dcm-" + kind + "-") && f.endsWith(".js")))
        await p.addScriptTag({path:path.join(dir, file)});
    }
    const result = await p.evaluate(async () => {
      const now = new Date().toISOString();
      const sensors = {building_heat_loss:{state:"200",attributes:{}},building_peak_load:{state:"4",attributes:{profile:{floor_area_m2:144}}},
        hp_specs:{state:"model",attributes:{model:"model",points:[]}},heating_curve_advice:{state:"ok",attributes:{curve_2pt:{current_source:"manual"}}},
        recommended_lwt_trim:{state:"0",attributes:{enabled:false}},thermal_power_live:{state:"2",attributes:{input_power_w:500,input_cop:4}},
        last_month_report:{state:"ok",attributes:{}},compressor_running:{state:"on",attributes:{}}};
      const makeHass = (other={}) => {
        const states = {}, entities = {};
        for (const [role, st] of Object.entries(sensors)) {
          const id = (role === "compressor_running" ? "binary_sensor" : "sensor") + ".test_" + role;
          states[id] = {...st,entity_id:id,last_updated:now,last_changed:now};
          entities[id] = {device_id:"dev",platform:"daikin_cycle_ml",translation_key:role,config_entry_id:"dcm-entry"};
        }
        states["number.test_lwt"] = {state:"30",attributes:{min:20,max:40,step:1,unit_of_measurement:"°C"},last_updated:now};
        return {states,entities,devices:{dev:{config_entries:["other-entry","dcm-entry"]}},
          language:"en",user:{id:"alice",is_admin:true},connected:true,config:{unit_system:{temperature:"°C"},time_zone:"Europe/Brussels"},
          ...other};
      };
      const mount = (kind,hass,config={}) => {
        const card = document.createElement("daikin-"+kind+"-card"); document.querySelector("main").append(card);
        card.setConfig({device_id:"dev",...config}); card.hass=hass;
        return card;
      };
      const tick = () => new Promise(r=>setTimeout(r,10));
      const out = {};
      {
        const h=makeHass();
        const B=DaikinBuildingCardParts.model, P=DaikinPerformanceCardParts.model, R=DaikinReportsCardParts.model;
        const buildIds={building_heat_loss:"sensor.test_building_heat_loss",building_peak_load:"sensor.test_building_peak_load"};
        const reportIds={last_month_report:"sensor.test_last_month_report"};
        const specs="sensor.test_hp_specs";
        const selected=()=>[B.entryOf(h,buildIds),P.entryOf(h,specs),R.entryOf(h,reportIds)];
        out.entryExplicit=selected();
        for(const e of Object.values(h.entities)) delete e.config_entry_id;
        out.entryAmbiguous=selected();
        h.devices={dev:{config_entries:["legacy-entry"]}};
        out.entryLegacy=selected();
        h.devices={dev:{config_entry_id:"current-entry"}};
        out.entryCurrent=selected();
        h.devices={};
        out.entryAbsent=selected();
        h.entities[buildIds.building_heat_loss].config_entry_id="one";
        h.entities[buildIds.building_peak_load].config_entry_id="two";
        out.entryConflict=B.entryOf(h,buildIds);
      }
      {
        const calls=[];
        const h=makeHass({callService:(d,s,data)=>new Promise(resolve=>calls.push({data,resolve}))});
        const card=mount("building",h,{default_tab:"profile"});
        const q=s=>card.shadowRoot.querySelector(s), save=()=>q('[data-act="save-profile"]');
        q('[data-pf="floor_area_m2"]').value="199"; save().click();
        out.buildingEntry=calls[0]?.data.entry_id;
        card.hass={...h,connected:false};
        out.buildingOfflineDisabled=save().disabled;
        out.buildingOfflinePending=card._ui.form?.busy===true;
        card.hass=h;
        calls[0].resolve(); await tick();
        out.buildingLate=!!card._ui.form?.msg;
        const ambiguous=makeHass({callService:h.callService});
        for(const e of Object.values(ambiguous.entities)) delete e.config_entry_id;
        card.hass=ambiguous;
        out.buildingUnresolved=save().disabled;
        card.hass={...ambiguous,callService:async(d,s,data)=>{calls.push({data});}};
        await card._saveProfile();
        out.buildingCalls=calls.length;
        card.remove();
      }
      {
        const calls=[];
        const h=makeHass({callService:(d,s,data)=>new Promise(resolve=>calls.push({data,resolve}))});
        const card=mount("performance",h);
        card.shadowRoot.querySelector('[data-act="prof"]').click();
        const q=s=>card.shadowRoot.querySelector(s);
        q("#new-t").value="7"; q("#new-w").value="35"; q("#new-hc").value="6";
        q('[data-act="add-point"]').click();
        out.performanceEntry=calls[0]?.data.entry_id;
        card.hass={...h,connected:false};
        out.performanceOfflineDisabled=q('[data-act="add-point"]').matches(":disabled");
        card.hass=h;
        calls[0].resolve(); await tick();
        out.performanceLate=!!card._ui.msg;
        const ambiguous=makeHass({callService:h.callService});
        for(const e of Object.values(ambiguous.entities)) delete e.config_entry_id;
        card.hass=ambiguous;
        out.performanceUnresolved=q('[data-act="add-point"]').matches(":disabled");
        // Resolve unexpected writes rather than hanging the regression.
        card.hass={...ambiguous,callService:async(d,s,data)=>{calls.push({data});}};
        await card._save({fields:{rps_min:13}});
        out.performanceCalls=calls.length;
        card.hass=h;
        // An unknown profile source is external data, never markup.
        const badMeta=makeHass();
        badMeta.states["sensor.test_hp_specs"].attributes={...badMeta.states["sensor.test_hp_specs"].attributes,
          value_sources:{rps_min:'manual" data-untrusted="1'}};
        badMeta.states["sensor.test_hp_specs"].last_updated=new Date(Date.parse(now)+1000).toISOString();
        card.hass=badMeta;
        out.performanceEscaped=card.shadowRoot.querySelector('[data-untrusted]')===null;
        card.remove();
      }
      {
        const calls=[];
        const h=makeHass({callWS:req=>new Promise(resolve=>calls.push({req,resolve}))});
        const card=mount("reports",h);
        out.reportsEntry=calls[0]?.req.service_data.entry_id;
        calls[0].resolve({response:{found:true,marker:"first"}}); await tick();
        const ambiguous=makeHass({callWS:h.callWS});
        for(const e of Object.values(ambiguous.entities)) delete e.config_entry_id;
        card.hass=ambiguous;
        out.reportsAmbiguous=[calls.length,card._resp?.marker??null];
        card.hass=h;
        card.setConfig({device_id:"dev",period_type:"week"});
        out.reportsConfigRefresh=calls.at(-1)?.req.service_data.period_type;
        card.remove();
      }
      {
        const calls=[];
        const h=makeHass({callWS:req=>new Promise(resolve=>calls.push({req,resolve}))});
        const card=mount("efficiency",{...h,connected:false},{climate_entity:"number.test_lwt",default_tab:"advice"});
        out.effOfflineCalls=calls.length;
        out.effOfflinePhase=Object.keys(card._buf.on||{}).length;
        out.effOfflineDisabled=[...card.shadowRoot.querySelectorAll('[data-act="set-lwt"]')].every(x=>x.disabled);
        card.hass=h;
        out.effConnectCalls=calls.length;
        card.hass={...h,connected:false};
        const before=card._historyGeneration;
        calls[0]?.resolve({}); await tick();
        out.effOfflineHistory=[card._histAsked,card._historyGeneration===before, Object.keys(card._buf.on||{}).length];
        card.hass=h;
        out.effReconnectCalls=calls.length;
        calls[1]?.resolve({}); await tick();
        card.remove();
      }
      {
        const calls=[];
        const h=makeHass({callWS:async()=>({}), callService:(d,s,data)=>new Promise((resolve,reject)=>calls.push({data,resolve,reject}))});
        const card=mount("efficiency",h,{default_tab:"curve"});
        const q=s=>card.shadowRoot.querySelector(s);
        const keys=["low_ambient_c","low_lwt_c","high_ambient_c","high_lwt_c"];
        const vals=["-10","38","15","28"];
        for(let i=0;i<keys.length;i++) q("#uc-"+keys[i]).value=vals[i];
        q('[data-act="uc-save"]').click();
        card.hass={...h,user:{id:"bob",is_admin:true}};
        out.curveDraftRetired=keys.every(k=>q("#uc-"+k).value==="");
        out.curvePendingRetired=card._ui.uc?.k!=="busy";
        calls[0].resolve(); await tick();
        out.curveOldReplyRetired=!card._ui.uc?.k;
        card.hass={...h,user:{id:"bob",is_admin:false}};
        out.curveRoleDisabled=q('[data-act="uc-save"]').disabled;
        out.curveRoleInputsDisabled=q("#uc-low_lwt_c").matches(":disabled");
        await DaikinEfficiencyCardParts.curve2.click(card,"uc-save","dcm-entry");
        card.hass={...h,connected:false};
        out.curveOfflineDisabled=q('[data-act="uc-save"]').disabled;
        await DaikinEfficiencyCardParts.curve2.click(card,"uc-save","dcm-entry");
        out.curveDeniedCalls=calls.length;
        card.hass=h;
        q('[data-act="tab"][data-tab="control"]').click();
        const fc=q('[data-act="fc-on"]');
        fc.click();
        DaikinEfficiencyCardParts.control.click(card,fc,"fc-on");
        out.forecastDuplicateCalls=calls.length;
        card.hass={...h,user:{id:"bob",is_admin:true}};
        out.forecastPendingRetired=!card._ui.fcBusy;
        calls[1].reject(new Error("old actor service error")); await tick();
        out.forecastOldReplyRetired=!card._ui.fcMsg;
        card.hass={...h,connected:false};
        out.forecastOfflineDisabled=q('[data-act="fc-on"]').disabled;
        DaikinEfficiencyCardParts.control.click(card,fc,"fc-on");
        out.forecastDeniedCalls=calls.length;
        card.hass=h; await tick();
        card.hass={...h,config:{...h.config,time_zone:"Pacific/Auckland"}};
        out.effTimezone=card._lastModel.timeZone;
        card.remove();
      }
      return out;
    });
    const expected = {
      entryExplicit:["dcm-entry","dcm-entry","dcm-entry"],entryAmbiguous:[null,null,null],
      entryLegacy:["legacy-entry","legacy-entry","legacy-entry"],entryCurrent:["current-entry","current-entry","current-entry"],
      entryAbsent:[null,null,null],entryConflict:null,
      buildingEntry:"dcm-entry",buildingOfflineDisabled:true,buildingOfflinePending:false,buildingLate:false,buildingUnresolved:true,buildingCalls:1,
      performanceEntry:"dcm-entry",performanceOfflineDisabled:true,performanceLate:false,performanceUnresolved:true,performanceCalls:1,
      reportsEntry:"dcm-entry",reportsAmbiguous:[1,null],reportsConfigRefresh:"week",performanceEscaped:true,
      curveDraftRetired:true,curvePendingRetired:true,curveOldReplyRetired:true,curveRoleDisabled:true,curveRoleInputsDisabled:true,curveOfflineDisabled:true,curveDeniedCalls:1,
      forecastPendingRetired:true,forecastOldReplyRetired:true,forecastOfflineDisabled:true,forecastDuplicateCalls:2,forecastDeniedCalls:2,effTimezone:"Pacific/Auckland",
      effOfflineCalls:0,effOfflinePhase:0,effOfflineDisabled:true,effConnectCalls:1,effOfflineHistory:[false,true,0],effReconnectCalls:2,
    };
    for (const [key,value] of Object.entries(expected)) {
      try { assert.deepEqual(result[key],value); }
      catch (err) { issues[key]={actual:result[key],expected:value}; }
    }
  } finally { await b.close(); }
  if(Object.keys(issues).length) { console.error(JSON.stringify(issues));process.exitCode=1; }
})().catch(err=>{console.error(err);process.exitCode=1;});
"""


def test_native_cards_retire_offline_and_unbound_actions() -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required")
    if subprocess.run([node, "-e", "require('playwright')"], capture_output=True, check=False).returncode:
        pytest.skip("Playwright is required")
    result = subprocess.run(
        [node, "-e", BROWSER], input=json.dumps(str(FRONT)), text=True,
        capture_output=True, timeout=60, check=False,
    )
    assert result.returncode == 0, result.stderr
