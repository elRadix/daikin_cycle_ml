"""Validate the aligned native Daily Summary frame and shared footer."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from tests.test_daily_summary_native_card import CARD, _fixture, _playwright

BROWSER = r"""
const {chromium}=require('playwright'),fs=require('fs');
const D=JSON.parse(fs.readFileSync(0,'utf8'));
(async()=>{
  const b=await chromium.launch();
  const out=[];
  for(const [name,width,dark] of [['desktop',930,false],['mobile',400,false],['mobile-dark',320,true]]) {
    const p=await b.newPage({viewport:{width,height:1000},colorScheme:dark?'dark':'light',deviceScaleFactor:1.75});
    const errors=[];
    p.on('pageerror',e=>errors.push(e.message));
    const bg=dark?'#15212a':'#edf2f4', card=dark?'#1f2c34':'#fff', ink=dark?'#eceff2':'#172a34';
    const muted=dark?'#aabdc8':'#4b606c', line=dark?'#40545e':'#d5e0e5';
    await p.setContent(`<!doctype html><html><body style="margin:0;padding:8px;font:15px Arial,sans-serif;background:${bg};color:${ink};--primary-text-color:${ink};
      --secondary-text-color:${muted};--card-background-color:${card};--secondary-background-color:${bg};--divider-color:${line}"></body></html>`);
    await p.addScriptTag({content:"customElements.define('ha-card',class extends HTMLElement {connectedCallback(){"
      + "this.style.cssText='display:block;background:var(--card-background-color);border:1px solid var(--divider-color);border-radius:20px';}});"});
    for (const f of D.files) await p.addScriptTag({content:fs.readFileSync(f,"utf8")});
    const row=await p.evaluate(s=>{
      const el=document.createElement('daikin-daily-summary-card');
      el.setConfig({title:"Dagoverzicht"});
      document.body.appendChild(el);
      const calls=[];
      const devices = Object.fromEntries(Object.values(s.entities).filter(r=>r.device_id).map(r=>[r.device_id,{config_entry_id:"example-entry"}]));
      el.hass={...s, devices, language:"nl",locale:{language:"nl"},user:{id:"example",is_admin:true},callWS:async x=>{
        calls.push(x.type);
        if (x.service !== 'get_card_setup') return {};
        return {response:{entry_id:"example-entry",version:"2.0.0-beta.4",model:"EPRA12EAV3",
          checks:[{key:"source",status:"ok"},{key:"flow",status:"ok"},{key:"power",status:"ok"}],
          rules:{good_run_min:30,target_cycles:8},
          fields:[{key:"target_cycles_per_day",label:"Streefwaarde cycli per dag",kind:"number",value:8,min:1,max:96,step:1}]}};
      }};
      window.card=el;
      const q=p=>el.shadowRoot.querySelector(p);
      const get=()=>({title:q('.ht').textContent, subtitle:q('.hs').textContent, footer:q('.dsb').textContent,
        footerCount:el.shadowRoot.querySelectorAll('.dsb').length, footerSetup:!!q('.dsb [data-ds=toggle]'),
        gearWidth:q('.head-setup').getBoundingClientRect().width, gearHeight:q('.head-setup').getBoundingClientRect().height,
        fits:document.documentElement.scrollWidth <= innerWidth+1});
      const result={...get(), version:window.DaikinDailySummaryCard.version}, setup=q('.head-setup');
      setup.click();
      result.panel=!!q('.dsp') && !!q('[data-diag="save"]').offsetParent && !q('#root > .body').offsetParent;
      result.back=q('[data-card-settings]').getAttribute('aria-expanded')==="true";
      q('[data-card-settings]').click();
      result.returned=!!q('#root > .body').offsetParent && !q('[data-diag="save"]').offsetParent;
      return result;
    }, D.fixture);
    await p.locator('daikin-daily-summary-card').screenshot({path:D.dir+'/'+name+'.png'});
    if (name==='mobile') {
      await p.evaluate(()=>window.card.shadowRoot.querySelector('[data-card-settings]').click());
      await p.locator('daikin-daily-summary-card').locator('[data-sf=target_cycles_per_day]').waitFor();
      await p.locator('daikin-daily-summary-card').screenshot({path:D.dir+'/mobile-settings.png'});
    }
    out.push({...row,errors});
  }
  await b.close(); process.stdout.write(JSON.stringify(out));
})().catch(err=>{console.error(err);process.exit(1)});
"""


@pytest.mark.skipif(not _playwright(), reason="Playwright unavailable")
def test_planner_style_header_shared_setup_and_footer_in_chromium(tmp_path):
    directory = Path(os.environ.get("DCM_DAILY_CHROME_SHOTS", str(tmp_path)))
    directory.mkdir(parents=True, exist_ok=True)
    fixture = _fixture("nl")
    for entity in fixture["entities"].values():
        entity["device_id"] = "example-pump"
    data = {"fixture": fixture, "files": [str(CARD.parent / "dcm-setup.js"), str(CARD)], "dir": str(directory)}
    proc = subprocess.run(["node", "-e", BROWSER], input=json.dumps(data), capture_output=True,
                          text=True, timeout=60, check=False)
    assert proc.returncode == 0, proc.stderr
    for output in json.loads(proc.stdout):
        assert output["errors"] == [] and output["fits"]
        assert output["title"] == "Dagoverzicht"
        assert output["subtitle"].startswith("Daikin Cycle ML")
        assert "EPRA" in output["subtitle"]
        assert output["footerCount"] == 1 and not output["footerSetup"] and f'v{output["version"]}' in output["footer"]
        assert min(output["gearWidth"], output["gearHeight"]) >= 44
        assert output["panel"] and output["back"] and output["returned"]
