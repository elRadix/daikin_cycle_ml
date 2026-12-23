"""#1559: editing a control function says what happened and keeps what was typed."""
from __future__ import annotations

import json
import subprocess

import pytest

from tests import test_652_planner_card as card
from tests.test_1006_planner_control import CONTROL, SENSOR
from tests.test_1474_control import blocked_case
from tests.test_native_cards_responsive import _playwright

SCRIPT = r"""
const fs=require("fs"),{chromium}=require("playwright"),assert=require("node:assert/strict");
const D=JSON.parse(fs.readFileSync(0,"utf8"));
(async()=>{
  const b=await chromium.launch({args:["--no-sandbox"]});
  try {
    const p=await b.newPage({viewport:{width:390,height:700}});
    p.setDefaultTimeout(6000);
    const errors=[]; let leave=false, asked=0;
    p.on("pageerror",e=>errors.push(e.message));
    p.on("dialog",d=>{asked++;return leave?d.accept():d.dismiss();});
    await p.setContent("<style>body{margin:0;font:14px Arial}</style>");
    for(const f of D.files) await p.addScriptTag({content:fs.readFileSync(f,"utf8")});
    await p.evaluate(({D})=>{
      const el=window.el=document.body.appendChild(document.createElement("daikin-planner-card"));
      el.setConfig({default_tab:"control",language:"en"});
      const num=(unit)=>({group:"number",choices:[],grid:[0,40,.5],unit});
      const fields=Object.fromEntries(["max_room_c","offset_up_k","peak_limit_kw","room_up_k","spare_a","spare_b","spare_c"].map(k=>[k,num("")]));
      window.view={functionAct:1,revision:1,review:{},connections:{},controls:{},profiles:{solar_boost:{fields,source:"native",
        scope:"s",eligibility:"verified_settings",mode:"advise",effective:"advise",undo:true,
        values:Object.fromEntries(Object.keys(fields).map(k=>[k,5]))}}};
      window.fail=null; window.writes=[];
      el.hass={...D.fixture,connected:true,language:"en",user:{id:"u",is_admin:true},config:{time_zone:"UTC"},callWS:async m=>{
        if(!/profile/.test(m.action||"")) return m.type==="frontend/get_user_data"?{value:true}:null;
        await new Promise(r=>setTimeout(r,120));
        if(window.fail) throw {message:window.fail};
        if(m.action==="save_profile"){window.writes.push(m);Object.assign(view.profiles.solar_boost,{values:m.values,mode:m.mode});view.revision++;}
        return structuredClone(view);
      }};
    },{D});
    const row=p.locator('[data-pc-profile="solar_boost"]'), e=p.locator("dcm-native-preferences");
    const room=e.locator('[data-preference="max_room_c"]'), more=e.locator('[data-preference="spare_c"]');
    const line=e.locator("[data-profile-status]"), save=e.locator('[data-act="save"]'), back=p.locator(".pc-setup-back");
    const seen=async(text,kind)=>{
      await line.filter({hasText:text}).waitFor();
      assert.equal(await line.getAttribute("data-kind"),kind);
      assert(await line.evaluate(n=>{const r=n.getBoundingClientRect();return r.top>=0&&r.bottom<=innerHeight;}),"status in view: "+text);
    };
    const place=()=>p.evaluate(()=>scrollY);
    await row.click();
    await room.waitFor();
    await e.locator("summary",{hasText:"Advanced"}).click();
    await more.fill("7"); await room.fill("9");
    await seen("Not saved yet","dirty");
    await p.evaluate(()=>scrollTo(0,250));
    const y=await place(); assert(y>100);
    assert(await back.evaluate(n=>{const r=n.getBoundingClientRect();return r.top>=0&&r.bottom<=innerHeight;}),"back stays in view");

    await save.click();
    await line.filter({hasText:"Saving"}).waitFor();
    await seen("Settings saved","ok");
    assert.equal(await place(),y,"the page must not jump on save");
    assert(await more.isVisible(),"the open section stays open");
    assert(await save.evaluate(n=>n.getRootNode().activeElement===n),"focus stays on Save");
    assert.equal(await p.evaluate(()=>writes[0].values.spare_c),7);

    await p.evaluate(()=>{fail="internal_code_x";});
    await room.fill("11"); await save.click();
    await seen("Not saved. Your changes are still here.","bad");
    assert.equal(await room.inputValue(),"11");
    assert(!(await e.innerText()).includes("internal_code_x"),"no raw code");
    await p.evaluate(()=>{fail=null; view.profiles.solar_boost.values.offset_up_k=3; view.revision=9;});
    await e.locator('[data-act="refresh"]').click();
    await seen("Your changes are not saved yet","dirty");
    assert.equal(await room.inputValue(),"11","a refresh keeps the draft");
    assert.equal(await e.locator('[data-preference="offset_up_k"]').inputValue(),"3","and shows new values elsewhere");

    // a short outage: Home Assistant drops, or the sensor is briefly unavailable
    for (const lose of [h=>({...h,connected:false}),(h,id)=>({...h,states:{...h.states,[id]:{state:"unavailable",attributes:{}}}})]) {
      const good=await p.evaluateHandle(()=>el.hass);
      await p.evaluate(([src,id])=>{el.hass=eval("("+src+")")(el.hass,id);},[lose.toString(),D.control]);
      await seen("Connection lost","bad");
      assert.equal(await room.inputValue(),"11");
      assert(await e.evaluate(n=>n.inert));
      await p.evaluate(h=>{el.hass={...h};},good);
      await seen("Connected again","ok");
      assert.equal(await room.inputValue(),"11");
      assert(!await e.evaluate(n=>n.inert));
    }
    await back.click();
    assert.equal(asked,1); assert(await room.isVisible(),"unsaved changes are not dropped without asking");
    await save.click(); await seen("Settings saved","ok");
    assert.equal(await p.evaluate(()=>writes.at(-1).revision),9);
    await back.click();
    assert.equal(asked,1); assert.equal(await e.count(),0);
    assert(await row.evaluate(n=>{const r=n.getBoundingClientRect();return r.top>=0&&r.bottom<=innerHeight;}),"back lands on the same function");

    await row.click(); await room.waitFor();
    await p.locator('.tab[data-tab="control"]').click();
    assert.equal(await e.count(),0,"the Control tab leaves the editor too");
    // another user never inherits the open editor
    await row.click(); await room.waitFor();
    await p.evaluate(()=>{el.hass={...el.hass,user:{id:"v",is_admin:false}};});
    assert.equal(await e.count(),0);
    assert(!/blueprint/i.test(await p.locator("ha-card").first().innerText()));
    assert.deepEqual(errors,[]);
  } finally {await b.close();}
})().catch(e=>{console.error(e);process.exit(1)});
"""


@pytest.mark.skipif(not _playwright(), reason="Playwright unavailable")
def test_editing_a_function_gives_feedback_and_keeps_the_draft():
    data = {"fixture": blocked_case("missing_or_ambiguous_feedback"), "control": CONTROL, "sensor": SENSOR,
            "files": [str(card.FRONT / n) for n in [*card.FILES, "dcm-native-commission.js"]]}
    result = subprocess.run(["node", "-e", SCRIPT], input=json.dumps(data), text=True, capture_output=True, timeout=100)
    assert result.returncode == 0, result.stderr[-1800:]
