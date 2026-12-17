"""Planner Control settings-gear, entry-scoped preview and read-only handoff."""
from __future__ import annotations

import json
import subprocess

import pytest

from tests import test_652_planner_card as card
from tests.test_native_cards_responsive import _playwright

SENSOR = "sensor.daikin_cycle_ml_cycle_state"
CONTROL = "sensor.daikin_cycle_ml_control"
PLAN = "sensor.daikin_cycle_ml_plan"
LINK = "automation.room_controller"
TRIAL = "cheap_hours_preheat"


def _fixture() -> dict:
    plan = {"start": 1797339600, "end": 1797426000, "now": 1797343200, "ts": 1797343200, "price_kind": "fixed"}
    ctl = {
        "blueprints": {LINK: {"blueprint": "room_temp_climate_start_stop", "enabled": True, "act": {"allowed": False}}},
        "blueprint_catalog": {"room_temp_climate_start_stop": {"domain": "automation"}, "smart_hot_water": {"domain": "automation"}},
        "blueprint_trial": {"candidates": {TRIAL: {"historical_backtest": True, "eligible_days": 10, "scored_days": 2}}},
        "backtest": {"blueprints": {TRIAL: {"kwh_saved": 2.5}}},
    }
    states = {eid: {"state": state, "attributes": attrs, "last_updated": "2026-12-15T12:00:00Z"}
              for eid, state, attrs in [(PLAN, "ok", plan), (CONTROL, "manual", ctl), (SENSOR, "idle", {}),
                                        (LINK, "on", {"friendly_name": "<Room control>"})]}
    entity = {eid: {"platform": "daikin_cycle_ml", "translation_key": role, "device_id": "dcm"}
              for eid, role in [(PLAN, "plan"), (CONTROL, "control"), (SENSOR, "cycle_state")]}
    return {"states": states, "entities": entity, "devices": {"dcm": {"config_entry_id": "dcm-entry"}}}


def test_control_preview_has_no_attachment_dependency_and_localized_tabs():
    cases = card._node({lang: {**_fixture(), "lang": lang} for lang in card.LANGS})["cases"]
    for lang in card.LANGS:
        html = cases[lang]["html"]["control"]
        assert 'data-control-panel' in html and 'data-planner-settings' in html
        assert 'data-tab="settings"' not in html and 'data-tab="control"' in html
        assert 'data-pc-disclosure="candidate-cheap_hours_preheat"' in html
        assert 'data-pc-blueprint=' not in html and '&lt;Room control&gt;' in html
        assert 'data-pc-mode="advise"' in html
    assert "not measured savings" in cases["en"]["html"]["control"]
    assert "10 eligible days" in cases["en"]["html"]["control"]


BROWSER = r"""
const {chromium} = require("playwright"), fs = require("fs");
const D = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch(process.env.DCM_TEST_CHROMIUM ? {executablePath:process.env.DCM_TEST_CHROMIUM} : {});
  const p = await b.newPage({ viewport: {width: 375, height: 900}, colorScheme: "dark" });
  const errors = []; p.on("pageerror", e => errors.push(e.message));
  await p.setContent("<html><body style='margin:0;font:14px Arial,sans-serif;color:#ddd;background:#1a1a1a;--primary-text-color:#eee;--secondary-text-color:#bbb;--divider-color:#444;--card-background-color:#222;--secondary-background-color:#333'><div id='c'></div></body></html>");
  await p.addScriptTag({content:"customElements.define('ha-card', class extends HTMLElement { connectedCallback(){ this.style.display='block'; } });"});
  for (const f of D.files) await p.addScriptTag({content:fs.readFileSync(f,"utf8")});
  const result = await p.evaluate(async (D) => {
    const read = [], writes = [], uiStates = [];
    const el = document.createElement("daikin-planner-card");
    el.setConfig({default_tab:"settings"}); document.getElementById("c").appendChild(el);
    const hass = {...D.base, user:{is_admin:true,id:"tester"}, language:"en",
      callService(...args){writes.push(args);}, callWS:async (msg) => {
        read.push(msg);
        if (msg.type === "daikin_cycle_ml/planner_automation") {
          if (msg.automation) return {kind:"existing", automation:D.link, blueprint:"damped_lwt_comfort_trim", trim_preview:{effective:"off", reason:"binding_pending", version:"1.9.3", total:28, explicit:3, snapshot:"saved"}, editor_url:"/config/automation/edit/linked", inputs:{target:"<not HTML>"}};
          return {kind:"draft", blueprint:msg.blueprint, target:"water_heater.dhw", editor_url:"/config/blueprint/dashboard",
            draft:{alias:"Potential hot water", initial_state:false, use_blueprint:{input:{run_mode:"advise"}}}, yaml:"DO NOT OFFER"};
        }
        return {response:{}};
      }};
    el.hass = hass;
    const q = s => el.shadowRoot.querySelector(s), wait = () => new Promise(r=>setTimeout(r,60));
    await wait();
    uiStates.push(q("[data-planner-settings]").getAttribute("aria-pressed"));
    q("[data-planner-settings]").focus(); q("[data-planner-settings]").click();
    uiStates.push(q(".tab.on").dataset.tab);
    const go = entry => window.dispatchEvent(new CustomEvent("dcm-open-planner-control", {cancelable:true,detail:{entry}}));
    const mismatched = go("sensor.other_cycle_state"), matched = go(D.sensor);
    await wait();
    const focus = el.shadowRoot.activeElement?.hasAttribute("data-control-panel");
    q('[data-pc-disclosure="legacy"] > summary').click(); await wait();
    q('[data-pc-disclosure="' + D.link + '"] summary').click(); await wait();
    q("[data-pc-automation]").click(); await wait();
    const native = q(".pc-native a")?.getAttribute("href");
    const trimStatus = q("[data-trim-preview][role=status]")?.textContent;
    q('[data-pc-disclosure="more"] > summary').click(); await wait();
    q('[data-pc-disclosure="candidate-smart_hot_water"] > summary').click(); await wait();
    q('[data-pc-blueprint="smart_hot_water"]').click(); await wait();
    const draft = q(".pc-native a")?.getAttribute("href");
    const noYAML = !q(".pc-native").textContent.includes("DO NOT OFFER");
    const chosen = q(".tab.on")?.dataset.tab;
    const fits = document.documentElement.scrollWidth <= window.innerWidth + 1;
    q("[data-planner-settings]").click(); q("[data-planner-settings]").click(); await wait();
    const back = q(".tab.on")?.dataset.tab;
    el.hass = {...hass,user:{is_admin:false,id:"read-only"}}; await wait();
    const hidden = !q("[data-pc-automation]") && !q(".pc-native a");
    el.hass = hass; await wait();
    return {read:read.filter(m => m.type === "daikin_cycle_ml/planner_automation"), writes, uiStates, mismatched, matched, focus, native, trimStatus, draft, noYAML, chosen, fits, back, hidden};
  }, D);
  await p.locator("daikin-planner-card").screenshot({path:D.shot});
  await b.close(); process.stdout.write(JSON.stringify({...result,errors}));
})().catch(error => { console.error(error); process.exit(1); });
"""


@pytest.mark.skipif(not _playwright(), reason="Playwright unavailable")
def test_planner_control_entry_path_and_legacy_settings_in_chromium(tmp_path):
    base = _fixture()
    base["states"][LINK]["attributes"]["friendly_name"] = "Room temperature"
    payload = {"base": base, "files": [str(card.FRONT / f) for f in card.FILES],
               "sensor": SENSOR, "link": LINK, "shot": str(tmp_path / "planner-control.png")}
    proc = subprocess.run(["node", "-e", BROWSER], input=json.dumps(payload),
                          capture_output=True, text=True, timeout=30, check=False)
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout)
    assert result["errors"] == [] and result["writes"] == []
    assert result["uiStates"] == ["true", "today"]
    assert result["mismatched"] is True and result["matched"] is False
    assert result["focus"] and result["fits"] and result["hidden"]
    assert result["native"] == "/config/automation/edit/linked"
    assert result["draft"] == "/config/blueprint/dashboard" and result["noYAML"]
    assert "Native control stays off." in result["trimStatus"]
    assert "Current settings match the first private copy. This does not confirm migration." in result["trimStatus"]
    assert "Your Home Assistant automation was not changed." in result["trimStatus"]
    assert result["chosen"] == result["back"] == "control"
    assert result["read"] == [{"type": "daikin_cycle_ml/planner_automation", "entry_id": "dcm-entry",
                               "sensor": SENSOR, "automation": LINK},
                              {"type": "daikin_cycle_ml/planner_automation", "entry_id": "dcm-entry",
                               "sensor": SENSOR, "blueprint": "smart_hot_water"}]


def test_trim_inventory_is_localized_and_never_renders_unverified_values():
    script = r"""
const fs = require("fs"), D = JSON.parse(fs.readFileSync(0, "utf8"));
global.window = global;
for (const file of D.files) require(file);
const key = "automation.trim", blueprint = "damped_lwt_comfort_trim";
const attrs = {blueprints: {[key]: {blueprint, enabled:false}}};
function render(lang, row) {
  const data = {kind:"existing", automation:key, blueprint, trim_preview:row};
  const pc = {admin:true, entry:"E1", sensor:"sensor.dcm", request:{key, data}};
  const html = DaikinPlannerCardParts.control.render({lang, pc, control:{attributes:attrs}});
  return html.match(/data-trim-preview role="status">(.*?)<\/p>/)?.[1] || "";
}
const valid = {effective:"off", reason:"binding_pending", version:"1.9.3", total:28, explicit:3};
const rows = [{...valid, snapshot:"saved"}, {...valid, snapshot:"changed", version:"1.5.3", total:27}, {...valid, reason:"conflicting_instances"},
              {...valid, version:"<script>"}, {...valid, effective:"act"}, undefined, {...valid, snapshot:"unverified"}];
process.stdout.write(JSON.stringify(D.langs.map(lang => rows.map(row => render(lang,row)))));
"""
    payload = {"files": [str(card.FRONT / f) for f in ("dcm-planner-model.js", "dcm-planner-control.js")],
               "langs": card.LANGS}
    proc = subprocess.run(["node", "-e", script], input=json.dumps(payload),
                          capture_output=True, text=True, timeout=15, check=True)
    localized = json.loads(proc.stdout)
    assert len({row[0] for row in localized}) == 4
    for current, older, conflict, invalid, unsafe, missing, unverified in localized:
        assert "1.9.3" in current and "25" in current
        assert "data-trim-copy" in current and "data-trim-copy" in older and "data-trim-copy" not in conflict
        assert "1.5.3" in older and "24" in older
        assert conflict and "1.9.3" not in conflict and conflict != invalid
        assert "<script>" not in invalid and "{" not in current
        for preview in (current, older, conflict, invalid):
            assert "data-trim-unchanged" in preview
        assert "not changed" in localized[0][0]
        assert "migration complete" not in localized[0][0].lower()
        assert not unsafe and not missing
        assert "data-trim-copy" in unverified and unverified != current
    assert "could not be verified" in localized[0][-1]
    assert "does not confirm migration" in localized[0][0]
