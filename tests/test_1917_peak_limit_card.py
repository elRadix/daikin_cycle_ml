"""Actual Planner editor workflow for a peak setting whose controller still owns a hold."""

from __future__ import annotations

import json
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
    for (const [feature,lang] of D.cases) {
      await p.evaluate(({D,lang,feature})=>{
        document.querySelector("daikin-planner-card")?.remove();
        const el=window.el=document.body.appendChild(document.createElement("daikin-planner-card"));
        el.setConfig({default_tab:"control",language:lang});
        const isHot=feature==="smart_hot_water";
        const key=isHot?"boost_k":"max_room_c";
        const fields={
          [key]:{group:"number",choices:[],grid:isHot?[1,10,1]:[18,26,.5],unit:"°C"},
          peak_limit_kw:{group:"number",choices:[],grid:[0,20,.1],unit:"kW"}};
        if(isHot) fields.strategy={group:"select",choices:["extra","move","learned"],grid:null,unit:null};
        const row=window.testRow={fields,source:"native",scope:"s",enrolled:true,stopping:false,undo:false,live:[key],
          eligibility:"verified_settings",mode:"act",effective:"act",
          values:{[key]:isHot?5:22,peak_limit_kw:0,...(isHot?{strategy:"extra"}:{})},
          function:{state:"holding",backend:"onecta",operation:isHot?"performance":"offset",
                    targets:["number.fixture"],sensors:["sensor.fixture"]}};
        window.view={functionAct:1,revision:4,review:{},connections:{},controls:{},profiles:{[feature]:row}};
        window.sent=[];
        el.hass={...D.fixture,connected:true,language:lang,user:{id:"u",is_admin:true},config:{time_zone:"UTC"},callWS:async m=>{
          if(!m.action) return m.type==="frontend/get_user_data"?{value:true}:null;
          if(m.action!=="read_profiles"&&m.action!=="planner_status") sent.push(m);
          if(m.action==="stop_function"){row.stopping=true; row.function.state="returning"; view.revision++;}
          if(m.action==="save_profile"){
            if(row.enrolled||m.mode!=="advise")throw {message:"peak_limit_advice_only"};
            row.values=m.values; view.revision++;
          }
          return structuredClone(view);
        }};
      },{D,lang,feature});
      await p.locator('[data-pc-profile="'+feature+'"]').click();
      const form=p.locator("[data-profile-form]"), field=form.locator('[data-preference="peak_limit_kw"]');
      const note=form.locator('[data-peak-limit-guidance]'), stop=form.locator('[data-act="stop-peak"]');
      const reveal=async()=>{for(const d of await form.locator("details").all()) await d.evaluate(e=>{e.open=true;});};
      await note.waitFor({state:"attached"}); await reveal();
      assert(await field.isDisabled(),"held cap cannot change");
      assert.equal(await note.getAttribute("data-peak-limit-guidance"),"locked");
      const guidance=await note.innerText();
      const words={en:["Per-function peak","Stop this function"],nl:["Pieklimieten","Stop deze regeling"],
        fr:["Les limites","Arrêtez cette fonction"],it:["I limiti","Ferma la funzione"],
        de:["Funktionsbezogene Spitzenlimits","Stoppe die Funktion"],pl:["Limity szczytowe","Zatrzymaj tę funkcję"]};
      assert(words[lang].every(word=>guidance.includes(word))&&!guidance.includes("peak_limit_kw"));
      if(feature==="smart_hot_water"&&lang==="en"){
        const ordinary=form.locator('[data-preference="boost_k"]');
        await ordinary.fill("6");
        p.once("dialog", dialog=>dialog.dismiss());
        await stop.click();
        assert.equal(await ordinary.inputValue(),"6");
        assert.deepEqual(await p.evaluate(()=>sent),[]);
        await ordinary.fill("5");
      }
      await stop.click();
      await form.locator('[data-peak-limit-guidance="returning"]').waitFor({state:"attached"}); await reveal();
      assert(await field.isDisabled(),"return pending is still locked");
      assert.equal(await stop.count(),0,"cannot repeat Stop from the peak field");
      assert.deepEqual(await p.evaluate(()=>sent.map(m=>m.action)),["stop_function"]);
      // Only a new backend read confirming release unlocks the draft.
      await p.evaluate(()=>{testRow.stopping=false;testRow.enrolled=false;
        testRow.mode=testRow.effective="advise";testRow.function.state="stopped";view.revision++;});
      await form.locator('[data-act="refresh"]').click();
      await form.locator('[data-peak-limit-guidance="advice"]').waitFor({state:"attached"}); await reveal();
      assert(await field.isEnabled());
      await field.fill("3");
      await form.locator('[data-act="save"]').click();
      await form.locator('[data-profile-status][data-kind="ok"]').waitFor();
      const sent=await p.evaluate(()=>window.sent);
      assert.deepEqual(sent.map(m=>m.action),["stop_function","save_profile"]);
      assert.equal(sent[1].mode,"advise");assert.equal(sent[1].values.peak_limit_kw,3);
      assert.equal(await stop.count(),0);
    }
    assert.deepEqual(errors,[]);
  } finally {await b.close();}
})().catch(e=>{console.error(e);process.exit(1)});
"""


@pytest.mark.skipif(not _playwright(), reason="Playwright unavailable")
def test_peak_limit_editor_stops_only_on_explicit_request():
    data = {
        "fixture": blocked_case("missing_or_ambiguous_feedback"),
        "cases": [
            (feature, language)
            for feature in ("smart_hot_water", "solar_boost", "cheap_hours_preheat")
            for language in ("en", "nl", "fr", "it", "de", "pl")
        ],
        "files": [
            str(card.FRONT / n)
            for n in [*card.FILES, "dcm-native-words.js", "dcm-native-commission.js"]
        ],
    }
    result = subprocess.run(
        ["node", "-e", SCRIPT], input=json.dumps(data), text=True, capture_output=True, timeout=100
    )
    assert result.returncode == 0, result.stderr[-2500:]
