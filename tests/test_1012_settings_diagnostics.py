"""Verify actual Settings navigation, clipboard contents and downloaded JSON on all six cards."""
from __future__ import annotations

import json
import subprocess

import pytest

from tests.test_467_performance_card import FILES as PERF_FILES
from tests.test_467_performance_card import _with_profile
from tests.test_495_building_card import FILES as BUILDING_FILES
from tests.test_495_building_card import _card_case as building_case
from tests.test_508_reports_card import FILES as REPORTS_FILES
from tests.test_508_reports_card import _card_case as reports_case
from tests.test_508_reports_card import reports  # noqa: F401
from tests.test_652_planner_card import FILES as PLANNER_FILES
from tests.test_1006_planner_control import _fixture as planner_fixture
from tests.test_daily_summary_native_card import _fixture as daily_fixture
from tests.test_efficiency_native_card import ORDER as EFF_ORDER
from tests.test_efficiency_native_card import _case as eff_case
from tests.test_native_cards_responsive import FRONT, _playwright

BROWSER = r"""
const assert=require("node:assert/strict"), fs=require("node:fs"), { chromium }=require("playwright");
const D=JSON.parse(fs.readFileSync(0,"utf8"));
(async () => {
  const b=await chromium.launch();
  try {
    for (const c of D) {
      const p=await b.newPage({viewport:{width:390,height:900},timezoneId:"Europe/Brussels",acceptDownloads:true});
      const errors=[]; p.on("pageerror", e=>errors.push(e.message));
      await p.setContent("<html><body></body></html>");
      await p.addScriptTag({content:"customElements.define('ha-card',class extends HTMLElement {connectedCallback(){this.style.display='block';}});customElements.define('ha-form',class extends HTMLElement {});"});
      for (const f of c.files) await p.addScriptTag({content:fs.readFileSync(f,"utf8")});
      await p.evaluate(c=>{
        Date.now=()=>Date.parse("2026-12-15T11:00:00Z");
        window.diagChecks={calls:[],clipboard:null,writes:[]};
        Object.defineProperty(navigator,"clipboard",{value:{writeText:async text=>{window.diagChecks.clipboard=text;}}});
        const entry="fixture_selected";
        const devices={other:{config_entries:["fixture_other"]},chosen:{config_entry_id:entry,config_entries:[entry],model:"EPRA12EAV3"}};
        const entities=Object.fromEntries(Object.entries(c.data.entities||{}).map(([k,v])=>[k,{...v,device_id:"chosen",config_entry_id:entry}]));
        const el=document.createElement(c.tag); el.setConfig(c.data.config||{});document.body.appendChild(el);
        window.el=el;
        el.hass={...c.data,entities,devices,language:"en",locale:{language:"en"},user:{is_admin:true,id:"fixture"},config:{version:"2026.12.1"},
          callWS:async m=>{
            if(m.service==="get_card_setup")return {response:{entry_id:m.service_data.entry_id,fields:[],checks:[],rules:{},version:"2.0.0-beta.4"}};
            if(m.service==="get_report")return {response:{...c.report,mode:m.service_data.mode}};
            if(m.service==="set_card_settings")window.diagChecks.writes.push(m);
            return c.data.history||{};
          },
          callService:(...a)=>window.diagChecks.writes.push(a),
          callApi:async (method,path)=>{
            window.diagChecks.calls.push([method,path]);
            if (window.deferDiag) return new Promise(resolve=>{window.finishDiag=resolve;});
            if (path.endsWith("fixture_other")) return {data:{source:{fixture:"second only"}}};
            return {home_assistant:{version:"2026.12.1"},custom_components:{unrelated:"omit"},integration_manifest:{name:"omit"},setup_times:{omit:1},
              data:{source:{fixture:"selected only"}}};
          }};
      },c);
      const card=p.locator(c.tag), gear=card.locator("[data-card-settings]");
      const save=card.locator('[data-diag="save"]'), copy=card.locator('[data-diag="copy"]');
      await gear.waitFor();
      assert.equal(await save.isVisible(),false,c.tag+" hidden until Settings");
      await gear.press("Enter");
      await copy.waitFor();
      await copy.click();
      await p.waitForFunction(()=>window.diagChecks.clipboard!==null);
      const fileReady=p.waitForEvent("download");
      await save.click();
      const file=await fileReady;
      const str=await file.suggestedFilename();
      assert.equal(str,"daikin_cycle_ml_diagnostics_2026-12-15_1200.json",c.tag);
      const actual=JSON.parse(fs.readFileSync(await file.path(),"utf8"));
      const checked=await p.evaluate(()=>window.diagChecks);
      assert.deepEqual(actual,{home_assistant:{version:"2026.12.1"},data:{source:{fixture:"selected only"}}},c.tag);
      assert.deepEqual(JSON.parse(checked.clipboard),actual,c.tag);
      assert.deepEqual(checked.calls,[["GET","diagnostics/config_entry/fixture_selected"],["GET","diagnostics/config_entry/fixture_selected"]],c.tag);
      assert.deepEqual(checked.writes,[],c.tag);
      // A late response from the previous entry should neither copy data nor leave its status.
      await p.evaluate(()=>{window.deferDiag=true;window.diagChecks.clipboard=null;});
      await copy.click();
      await p.waitForFunction(()=>typeof window.finishDiag==="function");
      await p.evaluate(()=>{
        const h=window.el._hass;
        // Exact entity ownership is authoritative; switch the registry's
        // entity entry too, not only unrelated device-level metadata.
        const entities=Object.fromEntries(Object.entries(h.entities).map(([k,v])=>[k,{...v,config_entry_id:"fixture_other"}]));
        window.el.hass={...h,entities,devices:{...h.devices,chosen:{...h.devices.chosen,config_entry_id:"fixture_other",config_entries:["fixture_other"]}}};
        window.deferDiag=false;
        window.finishDiag({data:{source:{fixture:"late first device"}}});
      });
      // Flush the resume of the click handler before reading its UI/storage side effects.
      await p.evaluate(()=>new Promise(resolve=>setTimeout(resolve,0)));
      assert.equal(await p.evaluate(()=>window.diagChecks.clipboard),null,c.tag+" ignores stale copy");
      assert.doesNotMatch(await copy.evaluate(el=>el.parentElement.parentElement.textContent),/Collecting|Copied/);
      await copy.click();
      await p.waitForFunction(()=>window.diagChecks.clipboard!==null);
      assert.deepEqual(JSON.parse(await p.evaluate(()=>window.diagChecks.clipboard)),{data:{source:{fixture:"second only"}}},c.tag);
      // A registry-only B→A→B round trip invalidates the first B request even when readings did not change.
      await p.evaluate(()=>{window.deferDiag=true;window.finishDiag=null;window.diagChecks.clipboard=null;});
      await copy.click();
      await p.waitForFunction(()=>typeof window.finishDiag==="function");
      await p.evaluate(()=>{
        const h=window.el._hass;
        const entities=Object.fromEntries(Object.entries(h.entities).map(([k,v])=>[k,{...v,config_entry_id:"fixture_selected"}]));
        window.el.hass={...h,entities,devices:{...h.devices,chosen:{...h.devices.chosen,config_entry_id:"fixture_selected",config_entries:["fixture_selected"]}}};
        window.el.hass=h;
        window.deferDiag=false;
        window.finishDiag({data:{source:{fixture:"old second request"}}});
      });
      await p.evaluate(()=>new Promise(resolve=>setTimeout(resolve,0)));
      assert.equal(await p.evaluate(()=>window.diagChecks.clipboard),null,c.tag+" ignores prior scope generation");
      assert.doesNotMatch(await copy.evaluate(el=>el.parentElement.parentElement.textContent),/Collecting|Copied/);
      if (c.tag === "daikin-planner-card") await card.locator('[data-tab="today"]').press("Enter");
      else await gear.press("Enter");
      await save.waitFor({state:"hidden"});
      assert.deepEqual(errors,[],c.tag);
      await p.close();
    }
  } finally { await b.close(); }
})().catch(err=>{console.error(err);process.exit(1);});
"""


@pytest.mark.skipif(not _playwright(), reason="node / playwright not installed")
def test_download_and_copy_from_actual_settings_on_every_native_card(reports):  # noqa: F811 — imported pytest fixture
    specs = [
        ("daily-summary", ["daikin-daily-summary-card.js"], daily_fixture("en")),
        ("efficiency", EFF_ORDER, eff_case("en")),
        ("performance", PERF_FILES, _with_profile(eff_case("en"))),
        ("building", BUILDING_FILES, building_case("en")),
        ("reports", REPORTS_FILES, reports_case("en", reports["summary"])),
        ("planner", ["dcm-blueprint-manager.js", *PLANNER_FILES], planner_fixture()),
    ]
    payload = [{"tag": f"daikin-{name}-card", "files": [str(FRONT / f) for f in ["dcm-setup.js", *files]],
                "data": data, "report": reports["month"] if name == "reports" else None}
               for name, files, data in specs]
    proc = subprocess.run(["node", "-e", BROWSER], input=json.dumps(payload),
                          capture_output=True, text=True, timeout=160, check=False)
    assert proc.returncode == 0, proc.stderr
