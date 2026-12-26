"""First-launch settings remain available without a usable native plan."""
from __future__ import annotations

import json
import subprocess

import pytest

from homeassistant.core import HomeAssistant
from tests.test_652_planner_card import FILES, FRONT, LANGS, _states
from tests.test_native_cards_responsive import _playwright

_RUN = """
const fs = require('fs'), vm = require('vm');
const d = JSON.parse(fs.readFileSync(0, 'utf8'));
const w = {};
const ctx = vm.createContext({window:w, Intl, Date, clearTimeout, console:{info(){}},
  HTMLElement:class {}, customElements:{get(){},define(){}}});
for(const f of d.files) vm.runInContext(fs.readFileSync(f,'utf8'),ctx);
const p = w.DaikinPlannerCardParts;
const out = {};
for(const lang of d.langs) {
  for (const [k,base] of Object.entries(d.cases)) {
    let calls=0;
    const hass={...base,user:{id:'fixture',is_admin:true},callWS(){calls++;throw Error('Unexpected native request');}};
    const m = p.model.buildModel(hass,{language:lang},{tab:'settings',clock:d.clock});
    const card={_hass:hass,_m:m,shadowRoot:{querySelector(){return null;}}};
    const entry=hass.states[m.ids.cycle_state]?.attributes?.configured_entry_id;
    p.control.sync(card,m,entry);
    p.control.mount(card);
    out[lang+k] = {tab:m.tab,status:m.status,html:p.render.render(m),calls};
  }
}
process.stdout.write(JSON.stringify(out));
"""


async def test_settings_access_during_plan_initialization(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = await _states(hass, monkeypatch)
    plan_id = next(k for k, v in base["entities"].items() if v["translation_key"] == "plan")
    clock = base["states"][plan_id]["attributes"]["ts"] + 60
    blank = {**base, "states": {**base["states"], plan_id: {"state": "unknown", "attributes": {}}}}
    unavailable = {**base, "states": {**base["states"], plan_id: {
        **base["states"][plan_id], "state": "unavailable",
    }}}
    missing = {**base, "states": {k: v for k, v in base["states"].items() if k != plan_id}}
    unrelated = {"states": {}, "entities": {}, "devices": {}}
    result = subprocess.run(
        ["node", "-e", _RUN], input=json.dumps({
            "files": [str(FRONT / f) for f in FILES], "langs": LANGS, "clock": clock,
            "cases": {"blank": blank, "unavailable": unavailable, "missing": missing, "unrelated": unrelated},
        }), capture_output=True, text=True, timeout=120, check=False,
    )
    assert result.returncode == 0, result.stderr
    rows = json.loads(result.stdout)
    for lang in LANGS:
        for case in ("blank", "unavailable", "missing"):
            row = rows[lang + case]
            assert row["status"] in {"waiting", "no_entity"}
            assert row["tab"] == "settings", (lang, case)
            assert 'data-tab="settings"' in row["html"]
            assert 'id="planner-tabpanel"' in row["html"]
            assert 'data-native-action' not in row["html"]
            assert row["calls"] == 0
        row = rows[lang + "unrelated"]
        assert row["tab"] == "today"
        assert 'data-tab="settings"' not in row["html"]


_BROWSER = """
const fs = require('fs'), {chromium} = require('playwright');
const D = JSON.parse(fs.readFileSync(0,'utf8'));
(async () => {
  const b = await chromium.launch(), out = [];
  for (const [width, dark, lang, admin] of [[320,false,'nl',true],[390,true,'de',false],[1100,false,'en',true]]) {
    const p = await b.newPage({viewport:{width,height:900},colorScheme:dark?'dark':'light'});
    const errors = [];
    p.on('pageerror', e => errors.push(e.message));
    await p.clock.setFixedTime(new Date(D.clock*1000));
    await p.setContent('<html><body style="margin:0;padding:8px"><div id="mount"></div></body></html>');
    await p.addScriptTag({content:"customElements.define('ha-card',class extends HTMLElement{connectedCallback(){this.style.display='block';}});customElements.define('ha-form',class extends HTMLElement{});"});
    for (const f of D.files) await p.addScriptTag({content:fs.readFileSync(f,'utf8')});
    const result = await p.evaluate(async ({D,lang,admin}) => {
      const calls = [], el = document.createElement('daikin-planner-card');
      el.setConfig({language:lang});
      document.getElementById('mount').appendChild(el);
      const states = {...D.base.states,[D.plan_id]:{state:'unknown',attributes:{},last_updated:'2026-12-06T12:00:00Z'}};
      const h = {...D.base,states,language:lang,user:{id:'fixture',is_admin:admin},
        callWS:async req => {calls.push(req);return req.service==='get_card_setup'?{response:D.setup[lang]}:{response:null};}};
      el.hass=h;
      const r=el.shadowRoot, q=s=>r.querySelector(s), wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
      const waiting = q('.tab.on')?.dataset.tab;
      q('.tab[data-tab="settings"]').focus();
      q('.tab[data-tab="settings"]').click();
      for(let i=0;i<60&&!q('[data-sf]');i++) await wait(25);
      const data = [...r.querySelectorAll('[data-sf]')];
      const settings = {tab:q('.tab.on')?.dataset.tab,fields:data.length,enabled:data.filter(f=>!f.disabled).length,
        save:!!q('[data-st="save"]'),noControl:!q('[data-tab="control"]'),fits:document.documentElement.scrollWidth<=innerWidth+1};
      const tab=q('.tab[data-tab="settings"]');
      tab.dispatchEvent(new KeyboardEvent('keydown',{key:'Home',bubbles:true,composed:true}));
      await wait(20);
      const back = q('.tab.on')?.dataset.tab, focus = r.activeElement?.dataset.tab;
      el.hass = {...h,states:D.base.states};
      await wait(25);
      return {waiting,settings,back,focus,restored:!!q('.tab[data-tab="control"]'),calls};
    },{D,lang,admin});
    out.push({...result,errors,lang,admin});
    await p.close();
  }
  await b.close();process.stdout.write(JSON.stringify(out));
})().catch(err=>{console.error(err);process.exit(1)});
"""


@pytest.mark.skipif(
    not _playwright(),
    reason="playwright (node) not installed",
)
async def test_settings_access_during_plan_initialization_in_chromium(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tests.test_672_planner_settings_tab import _base

    base, setup = await _base(hass, monkeypatch)
    plan_id = next(k for k, v in base["entities"].items() if v["translation_key"] == "plan")
    clock = base["states"][plan_id]["attributes"]["ts"] + 60
    result = subprocess.run(
        ["node", "-e", _BROWSER], input=json.dumps({
            "files": [str(FRONT / f) for f in FILES], "base": base,
            "setup": setup, "plan_id": plan_id, "clock": clock,
        }), capture_output=True, text=True, timeout=120, check=False,
    )
    assert result.returncode == 0, result.stderr
    for row in json.loads(result.stdout):
        assert row["errors"] == [] and row["waiting"] == "today", row
        settings = row["settings"]
        assert settings["tab"] == "settings" and settings["fields"] > 0, row
        assert settings["save"] is row["admin"] and settings["noControl"] and settings["fits"], row
        assert settings["enabled"] == (settings["fields"] if row["admin"] else 0), row
        assert row["back"] == row["focus"] == "today" and row["restored"], row
        setup_calls = [c for c in row["calls"] if c.get("service") == "get_card_setup"]
        assert setup_calls and all(c["service_data"]["entry_id"] == setup[row["lang"]]["entry_id"] for c in setup_calls)
        assert not any(c.get("service") in {"set_card_settings", "request_dhw_boost", "set_native_mode"} for c in row["calls"])


def test_today_links_to_provisional_steady_estimate_only_with_qualified_payload() -> None:
    from copy import deepcopy

    from tests.test_652_planner_card import _node
    from tests.test_1712_planner_tariff_display import _case

    cases = {}
    for lang in LANGS:
        case = _case(lang, house=None)
        a = case["states"]["sensor.daikin_cycle_ml_plan"]["attributes"]
        a["house_waiting"] = "cooldown_learning"
        a["house_demand"] = {
            "basis": "steady_heat_advice_only", "solar_gains_included": False,
            "start": a["now"], "end": a["end"], "hours": (a["end"] - a["now"]) / 3600,
            "heat_kwh": 12.4, "heating_cost": None, "complete": True,
        }
        cases[lang] = case
    stale = deepcopy(cases["en"])
    stale["clock"] = stale["states"]["sensor.daikin_cycle_ml_plan"]["attributes"]["ts"] + 7200
    wrong = deepcopy(cases["en"])
    wrong["states"]["sensor.daikin_cycle_ml_plan"]["attributes"]["house_demand"]["basis"] = "not_verified"
    invalid = deepcopy(cases["en"])
    invalid["states"]["sensor.daikin_cycle_ml_plan"]["attributes"]["house_demand"]["hours"] = 99
    elapsed = deepcopy(cases["en"])
    a = elapsed["states"]["sensor.daikin_cycle_ml_plan"]["attributes"]
    d = a["house_demand"]
    d.update({"end": d["start"] + 600, "hours": 600 / 3600, "complete": False})
    elapsed["clock"] = d["end"] + 100
    a["input_freshness"] = {"weather": {"status": "fresh", "covered_until_ts": d["end"]}}
    gap = deepcopy(cases["en"])
    a = gap["states"]["sensor.daikin_cycle_ml_plan"]["attributes"]
    a["input_freshness"] = {"weather": {"status": "partial", "covered_until_ts": a["house_demand"]["end"] - 600}}
    rows = _node({**cases, "stale": stale, "wrong": wrong, "invalid": invalid, "elapsed": elapsed, "gap": gap})["cases"]
    for lang in LANGS:
        html = rows[lang]["html"]["today"]
        assert "data-today-steady-heat" in html
        assert 'data-tab="plan" data-plan-day="today"' in html
        assert "steady_heat_advice_only" not in html
    for case in ("stale", "wrong", "invalid", "elapsed", "gap"):
        assert "data-today-steady-heat" not in rows[case]["html"]["today"]
