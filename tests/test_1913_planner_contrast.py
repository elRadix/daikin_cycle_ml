"""Actual Planner browser contrast for health statuses and EMHASS text."""
from __future__ import annotations

import json
import subprocess

import pytest

from tests.test_652_planner_card import FILES, FRONT
from tests.test_901_planner_input_freshness import MIX, NOW, PLAN, _case
from tests.test_efficiency_native_card import _playwright


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_planner_status_and_guide_contrast_in_both_themes(tmp_path):
    fixture = _case(MIX)
    entry = {"platform": "daikin_cycle_ml", "device_id": "dcm", "config_entry_id": "dcm"}
    fixture["entities"][PLAN].update(entry)
    fixture["devices"] = {"dcm": {"config_entry_id": "dcm"}}
    fixture["states"][PLAN]["attributes"]["planner_health"] = {
        "learning": {"heat_loss_ready": True, "capacity_ready": False},
    }
    fixture["entities"]["sensor.dcm_emhass"] = {**entry, "translation_key": "emhass"}
    fixture["states"]["sensor.dcm_emhass"] = {
        "state": "captured", "last_updated": "first", "attributes": {"bridge": {
            "status": "captured", "mapping": {"entry_id": "dcm", "revision": "r", "step_seconds": 900},
            "generated": NOW - 3600, "series": [{"start": NOW - 3600, "plan": 0.6, "meter": 0, "exact": True}],
            "plan": [{"start_utc": NOW, "end_utc": NOW + 900, "watts": 900}],
        }},
    }
    js = r"""
const {chromium}=require("playwright"),fs=require("fs"),assert=require("node:assert/strict");
const D=JSON.parse(fs.readFileSync(0,"utf8"));
(async()=>{
const browser=await chromium.launch();
const result=[];
try{
 for(const dark of [false,true]){
  const p=await browser.newPage({viewport:{width:320,height:900},colorScheme:dark?"dark":"light"});
  const errors=[];p.on("pageerror",e=>errors.push(e.message));
  const css=dark?"--card-background-color:#20252a;--primary-text-color:#f1f3f5;--secondary-text-color:#b4bbc3;--secondary-background-color:#2b3038;--divider-color:#3e4853;background:#15191e":"--card-background-color:#fff;--primary-text-color:#18232c;--secondary-text-color:#4e5e6b;--secondary-background-color:#f2f6f9;--divider-color:#dbe4eb;background:#f1f5f8";
  await p.setContent('<html style="'+css+'"><body style="margin:0;color:var(--primary-text-color)"></body></html>');
  await p.addScriptTag({content:"customElements.define('ha-card',class extends HTMLElement{connectedCallback(){this.style.cssText='display:block;background:var(--card-background-color);color:var(--primary-text-color)';}});customElements.define('ha-form',class extends HTMLElement{});"});
  for(const f of D.files)await p.addScriptTag({path:f});
  await p.evaluate(({D,dark})=>{
    Date.now=()=>D.now*1000;
    const el=document.body.appendChild(document.createElement("daikin-planner-card"));el.setConfig({default_tab:"emhass",language:"nl"});
    el.hass={...D.fixture,language:"nl",locale:{language:"nl"},themes:{darkMode:dark},connected:true,user:{id:"a",is_admin:false},callWS:async()=>({})};
  },{D,dark});
  const host=p.locator("daikin-planner-card");
  async function measure(sel){
    const l=host.locator(sel).filter({visible:true});await l.first().waitFor();
    return l.evaluateAll(nodes=>{
      const canvas=document.createElement("canvas");canvas.width=canvas.height=1;
      const ctx=canvas.getContext("2d",{willReadFrequently:true});
      const rgba=s=>{ctx.clearRect(0,0,1,1);ctx.fillStyle=s;ctx.fillRect(0,0,1,1);return [...ctx.getImageData(0,0,1,1).data];};
      const lum=c=>c.slice(0,3).map(v=>{v/=255;return v<=.04045?v/12.92:((v+.055)/1.055)**2.4}).reduce((a,v,i)=>a+v*[.2126,.7152,.0722][i],0);
      return nodes.map(e=>{
        const fg=rgba(getComputedStyle(e).color), layers=[];
        for(let n=e;n;n=n.parentElement||n.getRootNode()?.host){
          const c=rgba(getComputedStyle(n).backgroundColor);layers.push(c);if(c[3]===255)break;
        }
        let bg=[255,255,255];for(const c of layers.reverse()){const a=c[3]/255;bg=bg.map((v,i)=>c[i]*a+v*(1-a));}
        const a=lum(fg),b=lum(bg);
        return {text:e.textContent.trim(),ratio:(Math.max(a,b)+.05)/(Math.min(a,b)+.05)};
      });
    });
  }
  for(const sel of [".em-footer a",".em-ok"])for(const r of await measure(sel))result.push({dark,sel,...r});
  await host.locator('[role="tab"][data-tab="today"]').click();
  await host.locator('.dp-more[data-tab="plan"]').click();
  await host.evaluate(el=>{for(const d of el.shadowRoot.querySelectorAll("details"))d.open=true;});
  for(const sel of [".ph-missing",".ph-available",".ph-learning"])for(const r of await measure(sel))result.push({dark,sel,...r});
  assert.deepEqual(errors,[]);await p.close();
 }
}finally{await browser.close();}
process.stdout.write(JSON.stringify(result));
})().catch(err=>{console.error(err);process.exit(1)});
"""
    proc = subprocess.run(["node", "-e", js], text=True, capture_output=True, timeout=80, check=False,
                          input=json.dumps({"files": [str(FRONT / f) for f in FILES], "fixture": fixture, "now": NOW}))
    assert proc.returncode == 0, proc.stderr
    rows = json.loads(proc.stdout)
    (tmp_path / "contrast-results.json").write_text(json.dumps(rows, indent=2))
    assert all(r["ratio"] >= 4.5 for r in rows), rows
