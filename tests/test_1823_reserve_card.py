"""#1823: the reserve permission in the settings of a function, and its line in the log."""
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
          fields:{min_on_minutes:{group:"number",choices:[],grid:[0,90,5],unit:"min"}},source:"native",scope:"s",enrolled:true,
          eligibility:"verified_settings",mode:"act",effective:"act",values:{min_on_minutes:60},
          function:{state:"idle",backend:"onecta",operation:"climate",targets:["climate.x"],sensors:["binary_sensor.y"],
            reserve:{state:"off",ticket:"t".repeat(32)}}}}};
        window.sent=[];
        el.hass={...D.fixture,connected:true,language:lang,user:{id:"u",is_admin:true},config:{time_zone:"UTC"},callWS:async m=>{
          if(!m.action) return m.type==="frontend/get_user_data"?{value:true}:null;
          const f=view.profiles.room_temp_climate_start_stop.function;
          if(/reserve/.test(m.action)){sent.push(m); f.reserve=m.action==="stop_reserve"?{state:"off",reason:"target_offline"}:{state:"active"};}
          return structuredClone(view);
        }};
      },{D,lang});
      await p.locator('[data-pc-profile="room_temp_climate_start_stop"]').click();
      const box=p.locator("[data-reserve]"), button=box.locator("button"), tick=box.locator("input");
      await box.waitFor();
      assert.equal(await button.getAttribute("class"),"btn");
      assert(await button.isDisabled(),"nothing is allowed without the confirmation");
      if(D.out) await box.screenshot({path:`${D.out}/${lang}-off.png`});
      await tick.check(); await button.click();
      await p.locator('[data-reserve="active"]').waitFor();
      assert.equal(await tick.count(),0);
      if(D.out) await box.screenshot({path:`${D.out}/${lang}-active.png`});
      await button.click();
      await p.locator('[data-reserve="off"]').waitFor();
      assert.equal(await button.count(),0);
      assert(!(await box.innerText()).match(/target.offline/),"no raw code");
      if(D.out) await box.screenshot({path:`${D.out}/${lang}-blocked.png`});
      const sent=await p.evaluate(()=>window.sent.map(({action,revision,scope,ticket,same_physical_pump})=>({action,revision,scope,ticket,same_physical_pump})));
      assert.equal(sent[0].action,"authorize_reserve");
      assert.equal(sent[0].ticket,"t".repeat(32)); assert.equal(sent[0].same_physical_pump,true);
      assert.equal(sent[0].revision,4);
      assert.equal(sent[1].action,"stop_reserve"); assert(!sent[1].same_physical_pump);
    }
    assert.deepEqual(errors,[]);
  } finally {await b.close();}
})().catch(e=>{console.error(e);process.exit(1)});
"""


@pytest.mark.skipif(not _playwright(), reason="Playwright unavailable")
def test_the_reserve_asks_its_own_confirmation():
    data = {"fixture": blocked_case("missing_or_ambiguous_feedback"), "out": os.environ.get("DCM_RESERVE_SHOTS"),
            "files": [str(card.FRONT / n) for n in [*card.FILES, "dcm-native-words.js", "dcm-native-commission.js"]]}
    result = subprocess.run(["node", "-e", SCRIPT], input=json.dumps(data), text=True, capture_output=True, timeout=100)
    assert result.returncode == 0, result.stderr[-1800:]


def test_the_log_and_the_message_use_the_same_words():
    from custom_components.daikin_cycle_ml.engine.native_action_words import ACTIONS, CONNECTION, WORDS

    source = (card.FRONT / "dcm-planner-views.js").read_text(encoding="utf-8")
    keys = source.split("const ACTION_KEYS = ")[1].split(";")[0]
    assert tuple(json.loads(keys)) == ACTIONS
    for language, words in WORDS.items():
        shown = source.split("const ACTION_WORDS = ")[1].split(f"    {language}: ")[1].split("],\n")[0] + "]"
        assert json.loads(shown)[len(ACTIONS) - 2:len(ACTIONS)] == [words[code] for code in CONNECTION], language
