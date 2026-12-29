"""#1915: the settings of a function on Automatic can be changed and saved without stopping it."""
from __future__ import annotations

import json
import os
import subprocess

import pytest

from tests import test_652_planner_card as card
from tests.test_1474_control import blocked_case
from tests.test_native_cards_responsive import _playwright

SCRIPT = r"""
const fs=require("fs"),{chromium}=require("playwright"),assert=require("node:assert/strict");
const D=JSON.parse(fs.readFileSync(0,"utf8"));
(async()=>{
  const b=await chromium.launch({args:["--no-sandbox"]});
  try {
    const p=await b.newPage({viewport:{width:390,height:900}});
    p.setDefaultTimeout(6000);
    const errors=[]; p.on("pageerror",e=>errors.push(e.message));
    await p.setContent("<style>body{margin:0;font:14px Arial}</style>");
    for(const f of D.files) await p.addScriptTag({content:fs.readFileSync(f,"utf8")});
    for (const lang of ["en","nl","fr","it","de","pl"]) {
      await p.evaluate(({D,lang})=>{
        document.querySelector("daikin-planner-card")?.remove();
        const el=window.el=document.body.appendChild(document.createElement("daikin-planner-card"));
        el.setConfig({default_tab:"control",language:lang});
        window.view={functionAct:1,revision:4,review:{},connections:{},controls:{},profiles:{room_temp_climate_start_stop:{
          fields:{setpoint:{group:"number",choices:[],grid:[15,26,0.5],unit:"°C"},min_on_minutes:{group:"number",choices:[],grid:[0,90,5],unit:"min"},
            night_hours:{group:"text",choices:[],grid:null,unit:null},night_setpoint:{group:"number",choices:[],grid:[15,26,0.5],unit:"°C"},
            day_targets:{group:"text",choices:[],grid:null,unit:null}, follow_day_plan:{group:"boolean",choices:[],grid:null,unit:null},
            backend_order:{group:"select",default:"p1p2,onecta,espaltherma_v2",choices:["p1p2,onecta,espaltherma_v2","onecta,p1p2,espaltherma_v2"]}},
          source:"native",scope:"s",enrolled:true,undo:false,live:D.live,
          eligibility:"verified_settings",mode:"act",effective:"act",
          values:{setpoint:21,min_on_minutes:60,night_hours:"22:00-06:00",night_setpoint:20,day_targets:"off",follow_day_plan:false,backend_order:"onecta,p1p2,espaltherma_v2"},
          function:{state:"idle",backend:"onecta",operation:"climate",targets:["climate.x"],sensors:["binary_sensor.y"],reserve:{state:"on"}}}}};
        window.sent=[];
        el.hass={...D.fixture,connected:true,language:lang,user:{id:"u",is_admin:true},config:{time_zone:"UTC"},callWS:async m=>{
          if(!m.action) return m.type==="frontend/get_user_data"?{value:true}:null;
          if(m.action!=="read_profiles" && m.action!=="planner_status") sent.push(m);
          if(m.action==="save_profile"){ if(window.busy) throw {message:"hot_water_pending"};
            view.revision++; view.profiles.room_temp_climate_start_stop.values=m.values; }
          return structuredClone(view);
        }};
      },{D,lang});
      await p.locator('[data-pc-profile="room_temp_climate_start_stop"]').click();
      const form=p.locator("[data-profile-form]"), field=k=>form.locator(`[data-preference="${k}"]`);
      await form.locator("[data-live-settings]").waitFor();
      const note=await form.locator("[data-live-settings]").innerText();
      assert(!note.includes("{stop}") && note.length>30);
      assert(await field("backend_order").isDisabled(),"the connection still needs a stop");
      assert.equal(await form.locator(".pf-modes button:not(:disabled)").count(),0);
      if(!D.live.length){ // nothing here can change while it runs
        assert(await field("setpoint").isDisabled()); assert.equal(await form.locator('[data-act="save"]').count(),0); continue;
      }
      if(D.out) await form.screenshot({path:`${D.out}/${lang}-live.png`});
      for(const d of await form.locator("details").all()) await d.evaluate(e=>{e.open=true;});
      assert.equal(await form.locator("[data-reserve] button").isDisabled(),false);
      await field("setpoint").fill("20.5"); await field("follow_day_plan").check(); await form.locator("[data-day-targets]").check();
      const line=form.locator("[data-day-targets-list] .pf-row").nth(1).locator("input");
      await line.first().fill("17"); await line.last().fill("21.5"); await line.first().focus();
      await form.locator('[data-night="night_until"]').fill("5"); await field("min_on_minutes").focus();
      await p.evaluate(()=>{window.busy=true;}); await form.locator('[data-act="save"]').click();
      await p.waitForFunction(()=>window.el.shadowRoot.querySelector('[data-profile-status][data-kind="bad"]'));
      assert(!(await form.locator("[data-profile-status]").innerText()).includes("hot_water"));
      assert.equal(await field("min_on_minutes").inputValue(),"60");
      await p.evaluate(()=>{window.busy=false; window.sent.length=0;}); await form.locator('[data-act="save"]').click();
      await p.waitForFunction(()=>window.el.shadowRoot.querySelector('[data-profile-status][data-kind="ok"]'));
      const sent=await p.evaluate(()=>window.sent);
      assert.deepEqual(sent.map(m=>m.action),["save_profile"]);          // no stop and no new permission
      assert.equal(sent[0].mode,"act"); assert.equal(sent[0].revision,4);
      assert.deepEqual(sent[0].values,{setpoint:20.5,min_on_minutes:60,night_hours:"22:00-05:00",night_setpoint:20,day_targets:"17:00=21.5",follow_day_plan:true,backend_order:"onecta,p1p2,espaltherma_v2"});
      assert(await field("setpoint").isEnabled()); assert(await form.locator("[data-reserve=on]").count());
    }
    assert.deepEqual(errors,[]);
  } finally {await b.close();}
})().catch(e=>{console.error(e);process.exit(1)});
"""


@pytest.mark.skipif(not _playwright(), reason="Playwright unavailable")
@pytest.mark.parametrize("live", [["setpoint", "min_on_minutes", "night_hours", "night_setpoint", "day_targets", "follow_day_plan"], []])
def test_ordinary_values_are_open_while_it_runs(live):
    data = {"fixture": blocked_case("missing_or_ambiguous_feedback"), "live": live, "out": os.environ.get("DCM_LIVE_SHOTS"),
            "files": [str(card.FRONT / n) for n in [*card.FILES, "dcm-native-words.js", "dcm-native-commission.js"]]}
    result = subprocess.run(["node", "-e", SCRIPT], input=json.dumps(data), text=True, capture_output=True, timeout=100)
    assert result.returncode == 0, result.stderr[-1800:]
