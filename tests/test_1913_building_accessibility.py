"""Actual Building keyboard/touch controls expose visible data and minimum hit targets."""
from __future__ import annotations

import json
import subprocess

import pytest

from tests.test_495_building_live import CASES, FILES, FRONT, _playwright


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_building_diagram_accessible_group_labels_and_hit_targets():
    js = r"""
const {chromium}=require("playwright"),fs=require("fs"),assert=require("node:assert/strict");
const D=JSON.parse(fs.readFileSync(0,"utf8"));
(async()=>{
 const b=await chromium.launch();
 try {
  for(const [i,lang] of ["en","nl","fr","it","de","pl"].entries()){
   const width=i%2?1280:320, dark=i%2===0;
   const p=await b.newPage({viewport:{width,height:900},hasTouch:width<500,colorScheme:dark?"dark":"light"});
   const errors=[];p.on("pageerror",e=>errors.push(e.message));
   await p.setContent("<html><body style='margin:0'><style>ha-card{display:block}</style></body></html>");
   await p.addScriptTag({content:"customElements.define('ha-card',class extends HTMLElement{});customElements.define('ha-form',class extends HTMLElement{});"});
   for(const path of D.files)await p.addScriptTag({path});
   await p.evaluate(({D,lang,dark})=>{
    const c=D.fixture,el=document.body.appendChild(document.createElement("daikin-building-card"));
    el.setConfig({...c.config,language:lang});
    el.hass={...c,language:lang,locale:{language:lang},themes:{darkMode:dark},connected:true,user:{id:"a",is_admin:false},callWS:async()=>c.history,callService:async()=>{throw Error("unexpected write");}};
   },{D,lang,dark});
   const card=p.locator("daikin-building-card"),svg=card.locator("svg.lv");
   await svg.waitFor();
   assert.equal(await svg.getAttribute("role"),"group",lang+" interactive scene must not hide focusable children as an image");
   const btns=svg.locator("g[data-pop]");
   assert(await btns.count()>6);
   for(const el of await btns.all()){
    const data=await el.evaluate(g=>({label:g.getAttribute("aria-label"),text:[...g.querySelectorAll("text")].map(t=>t.textContent.trim()).filter(Boolean)}));
    assert(data.text.every(t=>data.label.includes(t)),JSON.stringify({lang,...data}));
    assert((await el.ariaSnapshot()).includes("button"),lang+" actual button role");
   }
   for(const row of await card.locator(".lvr.hot").all()){
    const size=await row.boundingBox();assert(size.width>=24&&size.height>=24,JSON.stringify({lang,size}));
   }
   const room=svg.locator('g[data-pop="room"]');
   await room.focus();await p.keyboard.press("Enter");
   assert(await card.locator(".lvpop").isVisible(),lang+" room keyboard");
   await card.locator(".lvx").click();
   const row=card.locator('.lvr.hot[data-pop="hp"]');
   if(width<500)await row.tap();else await row.click();
   assert(await card.locator(".lvpop").isVisible(),lang+" row pointer");
   assert.deepEqual(errors,[]);await p.close();
  }
 }finally{await b.close();}
})().catch(err=>{console.error(err);process.exit(1)});
"""
    proc = subprocess.run(["node", "-e", js], text=True, capture_output=True, timeout=100, check=False,
                          input=json.dumps({"files": [str(FRONT / f) for f in reversed(FILES)], "fixture": CASES["solar_covers"]}))
    assert proc.returncode == 0, proc.stderr
