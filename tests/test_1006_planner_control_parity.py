"""Approved Planner Control layout using live-card rendering and synthetic data."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests import test_652_planner_card as card
from tests.test_1006_planner_control import CONTROL, LINK, PLAN, SENSOR, _fixture
from tests.test_native_cards_responsive import _playwright


def _control_home() -> tuple[dict, dict]:
    fixture = _fixture()
    ctl = fixture["states"][CONTROL]
    ctl["state"] = "blueprint"
    fixture["states"][SENSOR]["attributes"]["configured_entry_id"] = "dcm-entry"
    trim = "damped_lwt_comfort_trim"
    ctl["attributes"]["native_control"] = {"mode": "off", "phase": "shadow", "features": [trim],
                                           "qualification": "unverified", "recovery_pending": False}

    fixture["devices"]["dcm"]["model"] = "EPRA12EAV3"
    fixture["states"][PLAN]["attributes"]["day"] = "2026-12-15"
    # Add a published savings sensor, advice and a tank to exercise all six tabs.
    ctl["attributes"]["advice_log"] = [{"id": "a", "action": "Preheat", "blueprint": "cheap_hours_preheat",
                                    "status": "suggested", "ts": 1797343200}]
    for role, state, attrs in [
        ("savings", "4", {"controllers": {"test": {"name": "Kamerregeling", "week": {"cost": 1.4}}}}),
        ("dhw_usage", "4", {"reason": "learning", "tank_installed": True, "tank_c": 47.5}),
    ]:
        eid = f"sensor.daikin_cycle_ml_{role}"
        fixture["entities"][eid] = {"platform": "daikin_cycle_ml", "translation_key": role, "device_id": "dcm"}
        fixture["states"][eid] = {"state": state, "attributes": attrs, "last_updated": "2026-12-15T12:00:00Z"}
    ctl["attributes"]["blueprints"].update({
        "automation.smart_water": {"blueprint": "smart_hot_water", "mode": "act", "enabled": True},
        "automation.solar": {"blueprint": "solar_boost", "enabled": False},
    })
    for aid, friendly in [(LINK, "Kamerregeling"), ("automation.smart_water", "Slim warm water"), ("automation.solar", "Zonneboost")]:
        fixture["states"].setdefault(aid, {"state": "on" if aid != "automation.solar" else "off", "attributes": {}})
        fixture["states"][aid]["attributes"]["friendly_name"] = friendly
    catalog = {}
    files = {}
    for key, local, available in [("room_temp_climate_start_stop", "1.5.0", "1.5.1"),
                                  ("smart_hot_water", "1.1.1", "1.1.2"),
                                  ("solar_boost", "1.0.1", "1.0.1"),
                                  ("cheap_hours_preheat", None, "1.0.2"),
                                  ("damped_lwt_comfort_trim", None, "1.9.2")]:
        path = f"daikin_cycle_ml/{key}.yaml"
        url = f"https://raw.githubusercontent.com/elRadix/daikin_cycle_ml/beta/blueprints/automation/{path}"
        catalog[key] = {"domain": "automation", "url": url, "version": available}
        if local is not None:
            files[path] = {"metadata": {"source_url": url, "name": key, "description": f"Version {local}."}}
    ctl["attributes"]["blueprint_catalog"] = catalog
    return fixture, files


RENDER = r"""
const assert = require("node:assert/strict"), fs = require("fs"), {chromium} = require("playwright");
const D = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch();
  const result = {};
  const locales = process.env.DCM_PLANNER_PARITY_SHOTS ? ["nl","en"] : ["nl"];
  for (const lang of locales) for (const [width, dark] of [[420,false],[320,true]]) {
    const name=dark ? "narrow-"+lang+"-dark" : "mobile-"+lang;
    const p = await b.newPage({viewport:{width,height:1000},colorScheme:dark?"dark":"light",deviceScaleFactor:1.75});
    const foreground = dark ? "#e1ebef" : "#142730", muted = dark ? "#a4b9c3" : "#4b606c",
      secondary = dark ? "#293a43" : "#edf2f4", surface = dark ? "#1b2a34" : "#fff";
    const errors = []; p.on("pageerror", e => errors.push(e.message));
    await p.setContent(`<!doctype html><html lang="${lang}"><body style="margin:0;padding:10px;font:15px Arial,sans-serif;background:${secondary};
      color:${foreground};--primary-text-color:${foreground};--secondary-text-color:${muted};--card-background-color:${surface};
      --secondary-background-color:${secondary};--divider-color:${dark ? "#40545e" : "#d5e0e5"}"><div id="mount"></div></body></html>`);
    await p.addScriptTag({content:"customElements.define('ha-card',class extends HTMLElement {connectedCallback(){this.style.display='block';"
      + "this.style.background='var(--card-background-color)';this.style.borderRadius='20px';this.style.border='1px solid var(--divider-color)';}});"});
    for (const f of D.files) await p.addScriptTag({content:fs.readFileSync(f,"utf8")});
    const capture=async suffix=>{
      if(lang!=="en") return;
      assert.equal(await p.evaluate(()=>hub.el._m.lang),"en");
      await p.locator("daikin-planner-card").screenshot({path:D.out+"/"+suffix+".png"});
    };
    result[name] = await p.evaluate(async ({D,lang}) => {
      if(lang==="en"){
        const labels={"Kamerregeling":"Room control","Slim warm water":"Smart hot water","Zonneboost":"Solar boost"};
        for(const state of Object.values(D.fixture.states)){
          const attrs=state.attributes;
          if(labels[attrs?.friendly_name]) attrs.friendly_name=labels[attrs.friendly_name];
          if(attrs?.controllers?.test) attrs.controllers.test.name="Room control";
        }
      }
      const reads=[], writes=[], el=document.createElement("daikin-planner-card");
      el.setConfig({default_tab:"control"}); document.getElementById("mount").appendChild(el);
      el.hass={...D.fixture,language:lang,user:{id:"synthetic",is_admin:true},callWS:async (m) => {
        reads.push(m.type);
        if(m.type==="blueprint/list") return D.inventory;
        if(m.service==="get_card_setup") return {response:{entry_id:m.service_data.entry_id,
          checks:[],fields:[],rules:{},version:"2.0.0-beta.4",model:"EPRA12EAV3"}};
        return {kind:"existing",automation:D.link,mode:"advise",editor_url:"/config/automation/edit/linked",
          inputs:{room_sensor:lang==="nl"?"Woonkamer":"Living room",room_down_k:.3,min_room_c:21.5}};
      },callService:(...a)=>writes.push(a)};
      window.hub={el,reads,writes};
      const root=el.shadowRoot, q=s=>root.querySelector(s);
      await new Promise(r=>setTimeout(r,90));
      return {tabs:[...root.querySelectorAll(".tab .tn")].map(e=>e.textContent),
        heading:q(".dp-hd .ht").textContent, updates:q(".pc-update summary")?.textContent,
        mode:q("[data-pc-native-status] [data-native-mode]")?.dataset.nativeMode,
        guide:q("[data-pc-native-status] a")?.getAttribute("href"),
        nativeButtons:q("[data-pc-native-status]").querySelectorAll("button").length,
        legacyClosed:!q('[data-pc-disclosure="legacy"]').open,

        chips:[...root.querySelectorAll(".pc-row summary [data-pc-mode]")].map(e=>e.textContent),
        icons:root.querySelectorAll(".pc-row summary .pc-glyph").length,
        noDiagFooter: !q("[data-diag=copy]").offsetParent && !q(".dsb [data-ds=toggle]"),
        fits:document.documentElement.scrollWidth <= innerWidth+1};
    },{D,lang});
    await capture(name);
    if (!dark) {
      const r=await p.evaluate(async (D) => {
        const {el,reads,writes}=window.hub, q=s=>el.shadowRoot.querySelector(s), wait=()=>new Promise(r=>setTimeout(r,60));
        q('[data-pc-disclosure="legacy"] > summary').click(); await wait();
        q(".pc-update > summary").click(); await wait();
        const updateText=q(".pc-update-panel")?.textContent;
        const apply=el.shadowRoot.querySelectorAll(".pc-update-panel button,.pc-update-panel a").length;
        return {updateText,apply,reads,writes};
      },D);
      Object.assign(result[name],r);
      await capture("updates-en");
      await p.evaluate(async (D) => {
        const {el}=window.hub,q=s=>el.shadowRoot.querySelector(s);
        q(".pc-update > summary").click();
        q('[data-pc-disclosure="'+D.link+'"] > summary').click();
        q('[data-pc-automation="'+D.link+'"]').click();
        await new Promise(r=>setTimeout(r,60));
      },D);
      result[name].editor = await p.evaluate(() => window.hub.el.shadowRoot.querySelector(".pc-native a")?.getAttribute("href"));
      await capture("settings-en");
    }
    const keys = ["today", "plan", "water", "savings", "advice", "control", "settings"];
    result[name].screens = [];
    for (const key of keys) {
      const row = await p.evaluate(async (key) => {
        const {el}=window.hub, root=el.shadowRoot, q=s=>root.querySelector(s);
        // #1828: the plan is the details page of Today and settings open with the gear.
        if (key==="plan") q('.tab[data-tab="today"]').click();
        q(({plan:'.dp-more[data-tab="plan"]',settings:".dp-gear"})[key]||'.tab[data-tab="'+key+'"]').click();
        await new Promise(r=>setTimeout(r,140));
        return {
          key, rendered:(panel => panel.getAttribute("aria-label")
            || root.getElementById(panel.getAttribute("aria-labelledby"))?.textContent)(q("[role=tabpanel]")),
          header:q(".dp-hd .ht").textContent, mode:q("[data-planner-native-mode]").dataset.plannerNativeMode,
          fits:document.documentElement.scrollWidth <= innerWidth+1,
          guide:Boolean(q("[data-dp-fold=s-links] a[href*='NC_COMMISSIONING.md']")),
        };
      },key);
      result[name].screens.push(row);
      await capture(name+"-"+key);
    }
    assert.deepEqual(errors,[]);
    if (lang==="nl") result[name].errors=errors;
    else delete result[name];
    await p.close();
  }
  await b.close(); process.stdout.write(JSON.stringify(result));
})().catch(err=>{console.error(err);process.exit(1)});
"""


@pytest.mark.skipif(not _playwright(), reason="Playwright unavailable")
def test_planner_control_approved_layout_and_read_only_updates(tmp_path):
    fixture, inventory = _control_home()
    out = Path(os.environ.get("DCM_PLANNER_PARITY_SHOTS", str(tmp_path)))
    out.mkdir(exist_ok=True, parents=True)
    names = ["dcm-setup.js", "dcm-blueprint-manager.js", *card.FILES]
    data = {"fixture": fixture, "inventory": inventory, "link": LINK, "out": str(out),
            "files": [str(card.FRONT / n) for n in names]}
    process = subprocess.run(["node", "-e", RENDER], input=json.dumps(data), timeout=80,
                             text=True, capture_output=True, check=False)
    assert process.returncode == 0, process.stderr
    result = json.loads(process.stdout)
    for screen in result.values():
        assert screen["errors"] == [] and screen["fits"] and screen["noDiagFooter"]
        assert screen["heading"] == "Planner & regeling"
        assert screen["tabs"] == ["Vandaag", "Warm water", "Besparing", "Logboek", "Regeling"]
        assert "Alle updates bekijken (2)" in screen["updates"]
        assert screen["mode"] == "off" and screen["legacyClosed"] and screen["nativeButtons"] == 0
        assert "guide" not in screen      # the setup guide is in the Settings tab (#1578)

        assert screen["chips"][:4] == ["Advies", "Automatisch", "Uit", "Voorbeeld"]
        assert screen["icons"] >= 4
        assert [row["rendered"] for row in screen["screens"]] == ["Vandaag", *screen["tabs"], "Instellingen"]
        assert all(row["fits"] and row["mode"] == "off" and row["header"] == screen["heading"]
                   for row in screen["screens"])
        assert screen["screens"][-1]["guide"]
    light = result["mobile-nl"]
    assert "Alleen versiegegevens" in light["updateText"] and "1.5.0" in light["updateText"]
    assert light["apply"] == 0 and light["reads"].count("blueprint/list") == 1 and light["writes"] == []
    assert not light.get("editor")


def test_native_mode_requires_verified_matching_installation_and_active_phase():
    script = r"""
const assert = require("node:assert/strict"), fs = require("fs");
const D = JSON.parse(fs.readFileSync(0, "utf8"));
global.window = global;
for (const file of D.files) require(file);
const P = DaikinPlannerCardParts;
const results = {};
const copy = () => structuredClone(D.fixture);
const status = c => c.states[D.control].attributes.native_control;
const render = (c, lang) => {
  const model = P.model.buildModel({...c, language:lang}, {}, {tab:"control"});
  return P.control.render(model);
};
const match = (html, mode) => assert.match(html, new RegExp(`<h3 data-native-mode="${mode}">`));
for (const lang of D.langs) {
  const linked = copy();
  Object.assign(status(linked), {mode:"off", phase:"monitoring", function_modes:{smart_hot_water:"advise",learning_phase_guard:"advise"},
    function_connections:{smart_hot_water:["Onecta-invalid","onecta"], learning_phase_guard:["ha"]}});
  const disclosed = render(linked, lang);
  assert.match(disclosed, /data-pc-feature="smart_hot_water"(?:(?!data-pc-feature).)*?data-native-mode="advise"(?:(?!data-pc-feature).)*?Onecta/s);
  assert.match(disclosed, /data-pc-feature="learning_phase_guard"(?:(?!data-pc-feature).)*?data-native-mode="advise"(?:(?!data-pc-feature).)*?Home Assistant/s);
  assert.doesNotMatch(disclosed,/Onecta-invalid/);
  const review = copy();
  Object.assign(status(review), {mode:"ask", phase:"active", function_modes:{smart_hot_water:"advise",learning_phase_guard:"advise"},
    requested_modes:{smart_hot_water:"act",learning_phase_guard:"advise",solar_boost:"off",p1p2_curve_sync:"act",cheap_hours_preheat:"ask"},
    functions:{smart_hot_water:"readiness_required"}, unsuitable_functions:{p1p2_curve_sync:"all_electric"},
    preferences:{deferred:{cheap_hours_preheat:"binding_changed"}},
    function_progress:{smart_hot_water:{advise_days:2,need_days:7,progress:{ready:false,backtest:true}}}});
  const detail = render(review, lang);
  const feature = id => detail.match(new RegExp('data-pc-feature="'+id+'"[^]*?</li>'))?.[0] || "";
  assert.match(feature("smart_hot_water"), /data-pc-requested="act"/);
  assert.match(feature("smart_hot_water"), /data-pc-effective="advise"/);
  assert.match(feature("smart_hot_water"), /data-pc-blocked/);
  assert.match(feature("smart_hot_water"), /data-pc-learning-progress[^>]*>[^<]*2 \D+ 7\b/);
  assert.match(feature("learning_phase_guard"), /data-pc-requested="advise"/);
  assert.match(feature("learning_phase_guard"), /data-pc-effective="advise"/);
  assert.doesNotMatch(feature("learning_phase_guard"), /data-pc-blocked/);
  assert.match(feature("solar_boost"), /data-native-mode="off"/);
  assert.match(feature("p1p2_curve_sync"), /data-pc-requested="act"/);
  assert.match(feature("p1p2_curve_sync"), /data-pc-effective="off"/);
  assert.match(feature("p1p2_curve_sync"), /data-pc-blocked/);
  assert.match(feature("cheap_hours_preheat"), /data-pc-reason="binding_changed"/);
  assert.doesNotMatch(feature("cheap_hours_preheat"), /data-native-mode="ask"/);
  const own = copy();
  Object.assign(status(own), {mode:"ask", phase:"held", recovery_pending:true,
    qualification:"requires_current_evidence", features:["damped_lwt_comfort_trim", "solar_boost", "constructor"],
    approved_count:99, configured_mode:"act", raw:"NOT_PUBLIC"});
  const initial = render(own, lang);
  match(initial, "ask");
  assert.doesNotMatch(initial, /data-native-mode="act"|NOT_PUBLIC|99|data-pc-feature="constructor"/);
  assert.match(initial, /data-native-qualification/);
  const primary = initial.split('data-pc-disclosure="legacy"')[0];
  assert.doesNotMatch(primary, /<button/);
  assert.match(initial,
    /data-pc-feature="damped_lwt_comfort_trim"(?:(?!data-pc-feature).)*?data-native-mode="ask"/s);
  assert.match(initial,
    /data-pc-feature="solar_boost"(?:(?!data-pc-feature).)*?data-native-mode="unknown"/s);
  results[lang] = P.control.render(P.model.buildModel({...D.fixture, language:lang}, {}, {tab:"control"}))
    .match(/<h3 data-native-mode="off">(.*?)<\/h3>/)[1];
  match(render({...own, devices:{dcm:{config_entries:["dcm-entry","other"]}}}, lang), "unknown");
  const direct = {...own, devices:{dcm:{config_entries:["dcm-entry","other"]}}};
  direct.entities[D.cycle].config_entry_id = direct.entities[D.control].config_entry_id = "dcm-entry";
  match(render(direct, lang), "ask");
  direct.entities[D.control].config_entry_id = "other";
  match(render(direct, lang), "unknown");
  delete own.entities[D.control].config_entry_id;
  status(own).phase = "shadow";
  match(render(own, lang), "unknown");
  status(own).phase = "active";
  own.states[D.cycle].attributes.configured_entry_id = "other";
  match(render(own, lang), "unknown");
  own.states[D.cycle].attributes.configured_entry_id = "dcm-entry";
  own.states[D.control].state = "unavailable";
  match(render(own, lang), "unknown");
}
process.stdout.write(JSON.stringify(results));
"""
    fixture, _ = _control_home()
    data = {"fixture": fixture, "cycle": SENSOR, "control": CONTROL, "langs": card.LANGS,
            "files": [str(card.FRONT / n) for n in card.FILES if n != "daikin-planner-card.js"]}
    process = subprocess.run(["node", "-e", script], input=json.dumps(data), timeout=15,
                             text=True, capture_output=True, check=False)
    assert process.returncode == 0, process.stderr
    assert json.loads(process.stdout) == {"en": "Off", "nl": "Uit", "fr": "Désactivé", "it": "Disattivato", "de": "Aus", "pl": "Wyłączone"}


@pytest.mark.skipif(not _playwright(), reason="Playwright unavailable")
def test_background_check_and_planner_choices(tmp_path):
    fixture, _ = _control_home()
    recorded = json.loads((Path(__file__).parent / "fixtures/card_states_427.json").read_text())
    for entity in (CONTROL, SENSOR):
        fixture["states"][entity]["attributes"] = {**recorded["states"][entity]["attributes"],
                                                     **fixture["states"][entity]["attributes"]}
    fixture["states"] = {**recorded["states"], **fixture["states"]}
    data = {"fixture": fixture, "control": CONTROL, "out": os.environ.get("DCM_BG_SHOTS", str(tmp_path)),
            "files": [str(card.FRONT / n) for n in card.FILES]}
    script = r"""
const {chromium} = require("playwright"), fs = require("fs"), assert = require("node:assert/strict");
const D = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch();
  for (const language of ["en", "nl", "fr", "it", "de", "pl"]) {
    const p = await b.newPage({viewport:{width:360,height:900}});
    await p.setContent('<body style="font:15px Arial"><daikin-planner-card></daikin-planner-card></body>');
    for (const f of D.files) await p.addScriptTag({content:fs.readFileSync(f,"utf8")});
    await p.evaluate(async ({D, language}) => {
      const el = document.querySelector("daikin-planner-card"), calls = [];
      el.setConfig({default_tab:"control"});
      const refresh = async (check, admin=true) => {
        const h = structuredClone(D.fixture);
        h.states[D.control].attributes.native_control.commissioning = check;
        el.hass = {...h, language, user:{is_admin:admin,id:"u"}, callWS:async m=>{
          if(m.type==="daikin_cycle_ml/native_commission") calls.push(m);
          return {};
        }};
        el._draw(true);
        await new Promise(resolve=>setTimeout(resolve,70));
      };
      window.bg={refresh,calls};
      await refresh({state:"ready",configured:"act",baseline:0,unit:"kelvin_delta",ticket:"a".repeat(32)});
    },{D,language});
    const area = p.locator("[data-pc-check]"), action = area.locator("button");
    await area.waitFor({timeout:4000});
    assert.equal(await p.evaluate(()=>bg.calls.length),0);
    assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth <= innerWidth+1));
    if(language==="en") await area.screenshot({path:D.out+"/"+language+".png"});
    await action.click({timeout:3000});
    assert.equal(await p.evaluate(()=>bg.calls[0].action),"select_act");
    for (const [mode, state, enrolled, admin, expected] of [
        ["ask","ready",false,true,"select_ask"], ["ask","verified",true,true,"ask_return"],
        ["act","monitoring",true,true,"stop_unattended"], ["act","ready",false,false,null],
        ["advise","ready",false,true,null], ["act","blocked",false,true,null]]) {
      await p.evaluate(([configured,state,enrolled,admin])=>bg.refresh({configured,state,enrolled,
        requested:1,baseline:0,unit:"kelvin_delta",ticket:"b".repeat(32),reason:"uncertain_command"},admin),
        [mode,state,enrolled,admin]);
      assert.equal(await action.count(),expected?1:0);
      if (expected) {
        await action.click({timeout:3000});
        const m = await p.evaluate(()=>bg.calls.at(-1));
        assert.deepEqual([m.action,m.entry_id],[expected,"dcm-entry"]);
      }
    }
    assert.equal(await p.evaluate(()=>bg.calls.length),4);
    await p.evaluate(()=>bg.refresh({state:"blocked",configured:"advise",reason:"unverified_source"}));
    assert.doesNotMatch(await area.innerText(),/undefined/);
    if(language==="en") await area.screenshot({path:D.out+"/blocked-"+language+".png"});
    assert.equal(await p.evaluate(()=>bg.calls.length),4);
    await p.close();
  }
  await b.close();
})().catch(err=>{console.error(err);process.exit(1)});
"""
    proc = subprocess.run(["node", "-e", script], input=json.dumps(data), timeout=80,
                          text=True, capture_output=True, check=False)
    assert proc.returncode == 0, proc.stderr


@pytest.mark.skipif(not _playwright(), reason="Playwright unavailable")
def test_planner_only_sessions(tmp_path):
    fixture, _ = _control_home()
    recorded = json.loads((Path(__file__).parent / "fixtures/card_states_427.json").read_text())
    for entity in (CONTROL, SENSOR):
        fixture["states"][entity]["attributes"] = {**recorded["states"][entity]["attributes"],
                                                    **fixture["states"][entity]["attributes"]}
    fixture["states"] = {**recorded["states"], **fixture["states"]}
    fixture["states"][CONTROL]["attributes"]["native_control"].update(planner_api=1, field_api=1)
    data = {"fixture": fixture, "cycle": SENSOR, "out": os.environ.get("DCM_BG_SHOTS", str(tmp_path)),
            "files": [str(card.FRONT / n) for n in [*card.FILES, "dcm-native-commission.js"]]}
    script = r"""
const {chromium} = require("playwright"), fs = require("fs"), assert = require("node:assert/strict");
const D = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch();
  for (const language of ["en","nl","fr","it"]) for (const width of [360,1040]) {
    const p = await b.newPage({viewport:{width,height:960}});
    p.setDefaultTimeout(4000);
    const errors=[];
    p.on("pageerror", e=>errors.push(e.message));
    for (const f of D.files) await p.addScriptTag({content:fs.readFileSync(f,"utf8")});
    await p.evaluate(({D,language})=>{
      const el = document.body.appendChild(document.createElement("daikin-planner-card"));
      el.setConfig({default_tab:"control"});
      const ctx = window.ctx={el,mode:"off",calls:[],stage:"ready"};
      ctx.render = (entry,connected=true,admin=true) => {
        const h=structuredClone(D.fixture);
        h.config={...h.config,time_zone:"Pacific/Auckland",currency:"EUR"};
        h.devices.dcm.config_entry_id=h.states[D.cycle].attributes.configured_entry_id=entry;
        el.hass={...h,language,connected,user:{id:"a",is_admin:admin},callWS:async m=>{
          if(m.type!=="daikin_cycle_ml/native_commission") return {};
          ctx.calls.push(m);
          if(m.action==="field_status") {
            const unlinked={supervised:{status:"NO-GO",missing:["route"]},
              autonomous:{status:"NO-GO",missing:["route"]},removal:{status:"NO-GO",missing:["owner"]},originals:{}};
            return {entry,checked:100,backends:{espaltherma_v2:unlinked,onecta:unlinked,p1p2:{
            trials:{solar_boost:{mode:"act",cycles:2,expires:220,missing:["stale"],equipment:false},
              smart_hot_water:{mode:"ask",cycles:9,expires:99,missing:[],equipment:true}},
            attribution:{solar_boost:{matched:1,comparisons:[{
              baseline_start:1796913600,applied_at:1797000000,restored_at:1797000900,window_end:1797001800,
              // Explicitly denominated synthetic comparison; not legacy money.
              currency:"EUR",currency_status:"confirmed",
              actual_room_mean_c:21,baseline_room_mean_c:20.9,actual_cost:1.75,baseline_cost:1,
              actual:{heat_kwh:6,electricity_kwh:3,gas_kwh:0,solar_kwh:.25},
              baseline:{heat_kwh:6,electricity_kwh:2,gas_kwh:0,solar_kwh:.1}
            }],estimated_cost_saved:-.75,currency:"EUR",currency_status:"confirmed"},
              smart_hot_water:{matched:0,comparisons:[],estimated_cost_saved:null}},
            supervised:{status:"GO",missing:[],expires:220,measured:100,reserve:20},
            autonomous:{status:"NO-GO",missing:["stop"],events:[],drills:{restart:98},cycles:1},
            removal:{status:"GO",missing:[],expires:99},originals:{solar_boost:{restored:98}}}}};
          }
          if(m.action==="planner_status") return {entry,mode:"off",state:ctx.stage,configured:"ask",
            feedback:"sensor.report_"+entry,target:"number.target_"+entry,baseline:0,requested:1,
            room:19,setpoint:21,ticket:"a".repeat(32),unit:"kelvin_delta",
            ...(ctx.stage==="verified"?{enrolled:true,mode:"ask"}:{}),
            ...(ctx.stage==="blocked"?{enrolled:true,reason:"uncertain_command",pending:true,stopping:true,recovery:"b".repeat(32)}:{})};
          if(m.action==="save_profile") ctx.mode=m.mode;
          if(m.action==="select_ask") ctx.stage="verified";
          if(m.action==="ask_return") ctx.stage="blocked";
          return {revision:1,profiles:{solar_boost:{mode:ctx.mode,effective:ctx.mode,
            source:"native",scope:"solar",fields:{},values:{}}},review:{}};
        }};
        el._draw(true);
      };
      ctx.render("first");
    },{D,language});
    const editor=p.locator("dcm-native-preferences"), check=p.locator("[data-pc-check]");
    await p.locator('[data-pc-native="decline"]').waitFor();
    assert.match(await check.innerText(),/number.target_first/);
    const field=p.locator('[data-pc-disclosure="field"]');
    await field.locator(":scope > summary").click();
    const [available, unavailable, notVerified, safeStop, unused] = {
      en:["Available","Not available yet","Not verified yet","Safe stop not verified","Not in use here"],
      nl:["Beschikbaar","Nog niet beschikbaar","Nog niet bevestigd","Veilig stoppen nog niet bevestigd","Hier niet in gebruik"],
      fr:["Disponible","Pas encore disponible","Pas encore vérifiée","Arrêt sûr non vérifié","Non utilisée ici"],
      it:["Disponibile","Non ancora disponibile","Non ancora verificato","Arresto sicuro non verificato","Non in uso qui"]
    }[language];
    const gate = k => field.locator('[data-field-gate="'+k+'"]');
    await gate("supervised").waitFor();
    const trial=field.locator('[data-pc-trial="solar_boost"]');
    assert.match(await trial.innerText(),/· 2/);
    assert.doesNotMatch(await trial.innerText(),/undefined|NO-GO|stale/);
    assert.doesNotMatch(await field.locator('[data-pc-trial="smart_hot_water"]').innerText(),/· 9/);
    assert.match(await field.locator('[data-pc-outcome="solar_boost"]').innerText(), /-0[.,]75/);
    assert.doesNotMatch(await field.locator('[data-pc-outcome="smart_hot_water"]').innerText(), /null|NaN|0[.,]00/);
    const outcome=field.locator('[data-pc-outcome="solar_boost"]');
    await outcome.locator("summary").press("Enter");
    await outcome.locator("table").waitFor();
    assert.equal(await outcome.locator("tbody tr").count(),6);
    const ranges=await outcome.locator("small").innerText();
    const [reference, actual, returnTime]=ranges.split("\n");
    const format = ts => new Date(ts*1000).toLocaleString(language,
      {timeZone:"Pacific/Auckland",hourCycle:"h23",timeZoneName:"shortOffset"});
    assert(reference.endsWith(format(1796913600)+" → "+format(1796915400)), ranges);
    assert(actual.endsWith(format(1797000000)+" → "+format(1797001800)), ranges);
    assert(returnTime.endsWith(format(1797000900)), ranges);
    assert.match(await outcome.innerText(),/1[.,]75/);
    assert.match(await outcome.innerText(),/0 kWh/);
    // Loss of aggregate denomination does not discard measured windows.
    await p.evaluate(()=>{const row=ctx.el._pc.field.backends.p1p2.attribution.solar_boost;
      delete row.currency_status; ctx.el._draw(true);});
    assert.doesNotMatch(await outcome.innerText(),/-0[.,]75/);
    assert.match(await outcome.innerText(),/1[.,]75/);
    assert.match(await outcome.innerText(),/0 kWh/);
    assert.equal(await outcome.locator("tbody tr").count(),6);
    await p.evaluate(()=>{const row=ctx.el._pc.field.backends.p1p2.attribution.solar_boost;
      row.currency_status="confirmed"; ctx.el._draw(true);});
    assert.match(await outcome.innerText(),/-0[.,]75/);
    assert.equal(await field.locator('[data-pc-outcome="smart_hot_water"] table').count(),0);
    assert(await field.evaluate(e=>e.scrollWidth<=e.clientWidth+1));
    if(language==="en" && process.env.DCM_PROFILE_SHOTS)
      await outcome.screenshot({path:process.env.DCM_PROFILE_SHOTS+"/meter-"+language+"-"+width+".png"});
    await outcome.locator("summary").press("Enter");
    assert.doesNotMatch(await field.innerText(),/\b(?:NO-)?GO\b|\d\/9/);
    assert.equal(await field.locator("[data-field-gate]").count(),3);
    assert.equal(await gate("supervised").locator("strong").innerText(),available);
    assert.equal(await gate("autonomous").locator("strong").innerText(),unavailable);
    assert.ok((await gate("autonomous").innerText()).includes(safeStop));
    assert.equal(await gate("removal").locator("strong").innerText(),notVerified);
    const pairing=field.locator('[data-pc-disclosure="pairing"]');
    await pairing.locator("summary").press("Enter");
    assert.equal(await pairing.locator("li").count(),3);
    assert(await pairing.locator("a").isVisible());
    await pairing.locator("summary").press("Enter");
    const others=field.locator('[data-pc-disclosure="field-other"]');
    assert.equal(await others.locator("li").first().isVisible(),false);
    await others.locator("summary").click();
    assert.deepEqual(await others.locator("li").allInnerTexts(),["ESPAltherma v2 · "+unused,"Onecta · "+unused]);
    assert.equal(await field.evaluate(e=>e.scrollWidth<=e.clientWidth+1),true);
    await field.locator(":scope > summary").click();
    // #1828: the functions are set in Control only, one page per function.
    await p.locator('[data-pc-profile="solar_boost"]').click();
    await editor.locator(".pf-modes button").nth(1).click();
    await editor.locator(".pf-bar button").first().click();
    await editor.locator('[role="status"]').waitFor();
    await p.evaluate(()=>ctx.el._draw(true));
    assert.equal(await editor.locator(".pf-modes button").nth(1).getAttribute("aria-pressed"),"true");
    await editor.locator(".pf-back").click();
    await p.locator('[data-pc-native="decline"]').waitFor();
    if(width===360 && language==="en") await check.screenshot({path:D.out+"/planner-"+language+".png"});
    await p.evaluate(()=>ctx.render("first",false));
    assert.equal(await check.count(),0);
    await p.evaluate(()=>ctx.render("second",true,false));
    assert.equal(await p.locator("[data-pc-native]").count(),0);
    assert.equal(await field.count(),0);
    await p.evaluate(()=>ctx.render("second"));
    await p.locator('[data-pc-native="select_ask"]').waitFor();
    assert.doesNotMatch(await check.innerText(),/number.target_first/);
    for(const action of ["select_ask","ask_return"]) await p.locator('[data-pc-native="'+action+'"]').click();
    await p.locator('[data-pc-native="reconcile_stopped"]').waitFor();
    assert.deepEqual(await p.evaluate(()=>ctx.calls.filter(c=>!["planner_status","read_profiles","field_status"].includes(c.action))
      .map(c=>[c.action,c.entry_id])),[["save_profile","first"],["select_ask","second"],["ask_return","second"]]);
    assert.deepEqual(errors,[]);
    await p.close();
  }
  await b.close();
})().catch(err=>{console.error(err);process.exit(1)});
"""
    proc = subprocess.run(["node", "-e", script], input=json.dumps(data), timeout=100,
                          text=True, capture_output=True, check=False)
    assert proc.returncode == 0, proc.stderr


def test_field_expiry_during_stalled_refresh():
    script = r"""
const assert = require("node:assert/strict");
global.window = {};
require(process.argv[1]);
const {mount} = window.DaikinPlannerCardParts.control;
let now = 0, polls = 0;
const timers = [];
global.performance = {now: () => now};
global.setTimeout = (fn, ms) => timers.push({fn, ms});
const pc = {admin:true, entry:"e", key:"k"};
const control = {state:"blueprint", attributes:{native_control:{mode:"off",planner_api:1,field_api:1}}};
const ids = {cycle_state:"cycle_state",control:"control"};
const entities = Object.fromEntries(Object.keys(ids).map(k => [k, {
  device_id:"d",translation_key:k,platform:"daikin_cycle_ml",config_entry_id:"e"
}]));
const hass = {entities,states:{control,cycle_state:{state:"running",attributes:{configured_entry_id:"e"}}},
  callWS:async ({action}) => {
    if (action === "field_status") polls++;
    if (polls > 1) return new Promise(()=>{});
    return {entry:"e",checked:100,backends:{onecta:{supervised:{status:"GO",expires:120,missing:[]}}}};
  }};
let displayed;
const card = {_hass:hass, _m:{pc,hass,control,tab:"control",lang:"en",ids}, _pc:pc, isConnected:true,
  _draw(){displayed = pc.field; mount(card);}};
card._draw();
setImmediate(()=>{
  assert.equal(displayed.backends.onecta.supervised.status, "GO");
  now = 15000;
  timers.find(t=>t.ms===now).fn();
  assert.equal(polls, 2);
  now = 20000;
  timers.find(t=>t.ms===now).fn();
  assert.equal(displayed, null);
});
"""
    subprocess.run(["node", "-e", script, str((card.FRONT / "dcm-planner-control.js").resolve())],
                   check=True, timeout=15)


@pytest.mark.skipif(not shutil.which("node"), reason="Node unavailable")
def test_native_attribution_cost_requires_aggregate_and_every_pair_currency():
    script = r"""
const assert = require("node:assert/strict"); const fs = require("node:fs");
const path = require("node:path"); global.window = {};
for (const part of ["model", "control"]) {
  eval(fs.readFileSync(path.join(process.argv[1], "dcm-planner-" + part + ".js"), "utf8"));
}
const cost = window.DaikinPlannerCardParts.control.attributionCost;
const hass = {config:{currency:"EUR"}};
const pair = {currency:"EUR",currency_status:"confirmed",baseline_cost:1,actual_cost:1.75};
const proved = {currency:"EUR",currency_status:"confirmed",matched:1,comparisons:[pair],estimated_cost_saved:-.75};
assert.equal(cost(proved,hass),-.75);
assert.equal(cost({...proved,currency_status:undefined},hass),null);
assert.equal(cost({...proved,currency:"GBP"},hass),null);
assert.equal(cost(proved,{config:{currency:"GBP"}}),null);
assert.equal(cost({...proved,comparisons:[{...pair,currency_status:undefined}]},hass),null);
assert.equal(cost({...proved,comparisons:[{...pair,currency:"GBP"}]},hass),null);
assert.equal(cost({...proved,comparisons:[{...pair,actual_cost:null}]},hass),null);
assert.equal(cost({...proved,estimated_cost_saved:0},hass),null);
assert.equal(cost({...proved,matched:2},hass),null);
assert.equal(cost({...proved,comparisons:[{...pair,actual_cost:1}],estimated_cost_saved:0},hass),0);
assert.equal(cost({...proved,matched:2,comparisons:[pair,{...pair,currency:"GBP"}],estimated_cost_saved:-1.5},hass),null);
"""
    result = subprocess.run(
        ["node", "-e", script, str(card.FRONT)],
        text=True, capture_output=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stderr
