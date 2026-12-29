"""WCAG 2.5.3: the compact COP tab exposes the visible label in its accessible name."""
from __future__ import annotations

import json
import subprocess

import pytest

from tests.test_efficiency_native_card import FRONT, ORDER, _case, _playwright


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_compact_cop_tab_name_contains_visible_label():
    js = r"""
const {chromium}=require("playwright"),fs=require("fs"),assert=require("node:assert/strict");
const D=JSON.parse(fs.readFileSync(0,"utf8"));
(async()=>{
 const b=await chromium.launch();
 try {
  const p=await b.newPage({viewport:{width:320,height:900}});
  const errors=[];p.on("pageerror",e=>errors.push(e.message));
  await p.setContent("<html><body style='margin:0'><style>ha-card{display:block}</style></body></html>");
  for(const path of D.files)await p.addScriptTag({path});
  for(const lang of ["en","nl","fr","it","de","pl"]){
   await p.setViewportSize({width:320,height:900});
   await p.evaluate(({D,lang})=>{
    document.body.replaceChildren();
    Date.now=()=>Date.parse(D.fixture.now);
    const el=document.body.appendChild(document.createElement("daikin-efficiency-card"));
    el.setConfig({language:lang});
    el.hass={...D.fixture,language:lang,locale:{language:lang},connected:true,user:{id:"a",is_admin:false},callWS:async()=>D.fixture.history};
   },{D,lang});
   const card=p.locator("daikin-efficiency-card"),tab=card.locator("[data-tab=eff]");
   assert(await tab.locator(".eff-short-name").isVisible(),lang);
   assert.equal(await tab.locator(".eff-short-name").innerText(),"COP",lang);
   assert.equal(await card.getByRole("tab",{name:/COP/}).count(),1,lang+" visible COP label must match actual accessible name");
   const full=await tab.locator(".eff-long-name").textContent();
   assert((await tab.getAttribute("aria-label")).includes(full),lang+" retain localized full label");
   for(const shortTab of await card.locator('[role="tab"] .eff-short-name').filter({visible:true}).all()){
    const data=await shortTab.evaluate(e=>({label:e.textContent.trim(),name:e.closest("[role=tab]").getAttribute("aria-label")}));
    assert(data.name.toLocaleLowerCase().includes(data.label.toLocaleLowerCase()),JSON.stringify({lang,...data}));
   }
   await p.setViewportSize({width:1280,height:900});
   assert(await tab.locator(".eff-long-name").isVisible(),lang);
   assert((await tab.getAttribute("aria-label")).includes(full),lang);
  }
  assert.deepEqual(errors,[]);
  await p.close();
 }finally{await b.close();}
})().catch(err=>{console.error(err);process.exit(1)});
"""
    proc = subprocess.run(["node", "-e", js], text=True, capture_output=True, timeout=100, check=False,
                          input=json.dumps({"files": [str(FRONT / f) for f in ORDER], "fixture": _case("en")}))
    assert proc.returncode == 0, proc.stderr
