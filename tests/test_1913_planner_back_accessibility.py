"""Actual Planner navigation: accessible name includes the visible back-button text."""
from __future__ import annotations

import json
import subprocess

import pytest

from tests.test_652_planner_card import FILES, FRONT
from tests.test_901_planner_input_freshness import MIX, NOW, PLAN, _case
from tests.test_efficiency_native_card import _playwright


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_planner_back_button_carries_visible_label():
    fixture = _case(MIX)
    fixture["entities"][PLAN].update(device_id="dcm", config_entry_id="dcm")
    fixture["devices"] = {"dcm": {"config_entry_id": "dcm"}}
    js = r"""
const {chromium}=require("playwright"),fs=require("fs"),assert=require("node:assert/strict");
const D=JSON.parse(fs.readFileSync(0,"utf8"));
(async()=>{
 const b=await chromium.launch();
 try{
  const p=await b.newPage({viewport:{width:320,height:900},hasTouch:true});
  const errors=[];p.on("pageerror",e=>errors.push(e.message));
  await p.setContent("<html><body style='margin:0'><style>ha-card{display:block}</style></body></html>");
  for(const path of D.files)await p.addScriptTag({path});
  for(const lang of ["en","nl","fr","it","de","pl"]){
   await p.evaluate(({D,lang})=>{
    document.body.replaceChildren();Date.now=()=>D.now*1000;
    const el=document.body.appendChild(document.createElement("daikin-planner-card"));el.setConfig({language:lang});
    el.hass={...D.fixture,language:lang,locale:{language:lang},user:{id:"a",is_admin:true},connected:true,callWS:async()=>({response:{entry_id:"dcm",version:"lab",model:"EPRA12EAV3",fields:[],rules:{},checks:[]}})};
   },{D,lang});
   const card=p.locator("daikin-planner-card");
   const verify=async()=>{
    const back=card.locator(".dp-back").first();await back.waitFor();
    const text=await back.locator("b").innerText(), name=await back.getAttribute("aria-label");
    assert(name.includes(text),JSON.stringify({lang,text,name}));
    assert((await back.ariaSnapshot()).includes(text),lang+" accessible name");
    await back.tap();
   };
   await card.locator('.dp-more[data-tab="plan"]').tap();await verify();
   await card.locator("[data-planner-settings]").first().tap();await verify();
  }
  assert.deepEqual(errors,[]);
  await p.close();
 }finally{await b.close();}
})().catch(err=>{console.error(err);process.exit(1)});
"""
    proc = subprocess.run(["node", "-e", js], text=True, capture_output=True, timeout=100, check=False,
                          input=json.dumps({"files": [str(FRONT / f) for f in FILES], "fixture": fixture, "now": NOW}))
    assert proc.returncode == 0, proc.stderr
