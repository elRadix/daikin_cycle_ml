"""#1614: the tank target in the Hot water tab: shown, changed by the user, confirmed by the unit."""
from __future__ import annotations

import json
import os
import subprocess
from typing import Any

import pytest
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import dhw_target

from tests.test_1614_tank_target import OWN
from tests.test_652_planner_card import FILES, FRONT, LANGS, _hot_water, _states
from tests.test_native_cards_responsive import _playwright

BROWSER = r"""
const { chromium } = require("playwright"), fs = require("fs"), assert = require("node:assert/strict");
const D = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch(process.env.DCM_TEST_CHROMIUM ? { executablePath: process.env.DCM_TEST_CHROMIUM } : {});
  const p = await b.newPage({ viewport: { width: 420, height: 900 }, deviceScaleFactor: 2 }), errors = [], out = {};
  p.on("pageerror", (e) => errors.push(e.message));
  await p.setContent("<style>body{margin:0;font:15px sans-serif;--secondary-text-color:#5f6b76;--secondary-background-color:#f2f5f8;--divider-color:#d5dbe1;--card-background-color:#fff;--primary-text-color:#1b2733;--primary-color:#097cb1}daikin-planner-card,ha-card{display:block}</style>");
  await p.addScriptTag({ content: "customElements.define('ha-card',class extends HTMLElement{});" });
  for (const f of [D.setup, ...D.files]) await p.addScriptTag({ content: fs.readFileSync(f, "utf8") });
  await p.clock.install({ time: new Date(D.clock * 1000) });
  await p.evaluate((D) => {
    window.calls = []; window.follows = []; window.at = 1000;
    window.report = (state, patch = {}) => window.push({ request: { at: window.at, state }, ...patch });
    window.mount = (lang) => {
      document.querySelector("daikin-planner-card")?.remove();
      const card = document.createElement("daikin-planner-card");
      card.setConfig({ language: lang, default_tab: "water" });      // #1957: on the first screen
      document.body.append(card);
      window.states = structuredClone(D.base.states);
      window.push = (patch = {}) => {
        const old = window.states[D.sensor];
        window.states = { ...window.states, [D.sensor]: { ...old, last_updated: String(Math.random()),
          attributes: { ...old.attributes, tank_target: { ...old.attributes.tank_target, ...patch } } } };
        card.hass = { ...D.base, states: window.states, language: lang, locale: { language: lang }, connected: true, user: { is_admin: true },
          callService: async () => { throw new Error("DCM checks and sends"); },
          callWS: async (a) => { if (a.type === "daikin_cycle_ml/tank_follow") { window.follows.push(a); if (window.refuse) throw { code: window.refuse }; return { on: a.on }; }
            if (a.type !== "daikin_cycle_ml/tank_target") return {}; window.calls.push(a); if (window.refuse) throw { code: window.refuse }; return { at: ++window.at }; } };
      };
      window.push();
    };
  }, D);
  const goal = p.locator("daikin-planner-card .hw-goal"), act = (name) => goal.locator(`[data-hw-target=${name}]`);
  out.text = {}; out.released = {};
  for (const lang of D.langs) {
    await p.evaluate((l) => window.mount(l), lang);
    out.text[lang] = await goal.innerText();
    assert.ok(await p.evaluate(() => { const c = document.querySelector("daikin-planner-card").shadowRoot.querySelector(".hw-goal"); return c.scrollWidth <= c.clientWidth + 1; }), lang);
    if (D.shots && ["nl", "en", "de"].includes(lang)) await p.screenshot({ path: `${D.shots}/target-${lang}.png`, fullPage: true });
  }
  await p.evaluate(() => window.mount("en"));
  assert.equal(await p.evaluate(() => window.calls.length), 0);
  await act("less").click(); await act("less").click(); await act("less").click();
  assert.match(await act("set").innerText(), /55 °C/);
  await act("set").click();
  assert.match(await goal.innerText(), /Waiting until the unit confirms/);
  await p.evaluate(() => window.push({ target_c: 55 }));                  // an equal number is no confirmation
  assert.match(await goal.innerText(), /Waiting until the unit confirms/);
  await p.evaluate(() => window.push({ target_c: 58, request: { at: 5, state: "done" } }));    // an older request
  assert.match(await goal.innerText(), /Waiting until the unit confirms/);
  await p.evaluate((B) => window.report("done", { target_c: 55, by: "set", curve: null, restore: B }), D.button);
  assert.match(await goal.innerText(), /Confirmed by the unit/);
  await act("restore").click();
  assert.match(await goal.innerText(), /Waiting/);
  await p.evaluate(() => window.report("wait"));
  assert.match(await goal.innerText(), /Waiting/);
  await p.evaluate(() => window.report("late"));
  assert.match(await goal.innerText(), /has not confirmed it yet/);
  await p.evaluate(() => window.report("done", { target_c: 58, by: "curve", restore: null }));
  assert.match(await goal.innerText(), /Confirmed by the unit/);
  for (const [code, said] of [["changed", /Nothing was sent/], ["unauthorized", /may not change this/], ["uncertain", /not certain that this was sent/]]) {
    await p.evaluate((c) => { window.refuse = c; }, code);
    await act("more").click(); await act("set").click();
    assert.match(await goal.innerText(), said);
  }
  await act("advice").click();
  assert.match(await act("set").innerText(), /50 °C/);
  for (let i = 0; i < 5; i++) await act("less").click();
  assert.ok(await act("less").isDisabled());                             // never below the unit's own limit
  out.calls = await p.evaluate(() => window.calls);
  for (const [reason, by] of [["smart", "smart"], ["restoring", "set"], ["no_control", null], ["not_linked", null]]) {
    await p.evaluate(([reason, by]) => window.push({ reason, by, entity: by && "number.x" }), [reason, by]);
    assert.equal(await goal.locator("button").count(), 0);
    out[reason] = await goal.innerText();
  }
  await p.evaluate(() => { window.refuse = ""; window.calls.length = 0; window.push({ reason: null, by: "set", entity: "water_heater.tank", route: "onecta", target_c: 52 }); });
  await act("more").click(); await act("set").click();
  out.onecta = await p.evaluate(() => window.calls);
  for (const lang of D.langs) {                                         // #1623: the target ended by itself
    await p.evaluate(([l, ts]) => { window.mount(l); window.push({ request: { at: window.at, state: "released", value: 51, confirmed: ts, released: ts + 300 } }); }, [lang, D.clock]);
    out.released[lang] = await goal.locator(".is-released").innerText();
    assert.ok(await goal.evaluate((c) => c.scrollWidth <= c.clientWidth + 1), lang);
    if (D.shots) await goal.screenshot({ path: `${D.shots}/released-${lang}.png` });
  }
  const runs = [50, 45, 56, 45, 46, 52, 45].map((c, i) => ({ ts: D.clock + 86400 * (i + 1), c }));          // #1957: one temperature per run
  const follow = (on, more = {}) => ({ on, solar_status: on ? "ready" : "manual", blocked: null, ended: null, runs, next: { ts: runs[0].ts, c: 50, learned: true }, ...more });
  out.auto = {};
  for (const lang of D.langs) {
    await p.evaluate(([l, f]) => { window.mount(l); window.refuse = ""; window.push({ request: null, reason: null, by: "set", entity: "number.x", target_c: 51, follow: f }); }, [lang, follow(true)]);
    out.auto[lang] = await goal.innerText();
    assert.equal(await goal.locator(".hw-goal-days li").count(), 7);
    assert.equal(await goal.locator(".hw-goal-days .is-next b").innerText(), "50°");
    assert.equal(await goal.locator(".hw-goal-pick").count(), 0);
    assert.ok(await goal.evaluate((c) => c.scrollWidth <= c.clientWidth + 1), lang);
    const solar = goal.locator(".hw-goal-solar");
    assert.equal(await solar.getAttribute("data-solar-status"), "ready");
    for (const reason of ["not_automatic", "paused", "blocked", "manual"]) {
      const current = follow(reason !== "manual", { solar_status: reason, blocked: reason === "blocked" ? "smart" : null, next: { ts: runs[0].ts, c: 55, learned: true, sun_k: 5 } });
      await p.evaluate((f) => window.push({ follow: f }), current);
      assert.equal(await solar.getAttribute("data-solar-status"), reason);
      assert.equal(await solar.locator(".is-ready").count(), 0);
      assert.ok(!(await solar.getAttribute("class")).includes("is-ready"));
      assert.ok(!(await solar.innerText()).includes("5 °C"), "blocked status must not render stale uplift");
      assert.notEqual(await goal.locator(".hw-goal-days .is-next b").innerText(), "55°");
      assert.ok(await solar.evaluate((c) => c.scrollWidth <= c.clientWidth + 1), lang);
      assert.ok((await solar.innerText()).length > 20);
    }
    await p.evaluate((f) => window.push({ follow: f }), follow(true, { next: { ts: runs[0].ts, c: 55, learned: true, sun_k: 5 } }));
    assert.equal(await solar.getAttribute("data-solar-status"), "ready");
    if (lang === "nl" && D.shots) {
      await p.setViewportSize({ width: 390, height: 900 });
      await goal.screenshot({ path: `${D.shots}/solar-status-nl-ready.png` });
      await p.evaluate((f) => window.push({ follow: f }), follow(true, { solar_status: "not_automatic" }));
      await goal.screenshot({ path: `${D.shots}/solar-status-nl-blocked.png` });
      await p.setViewportSize({ width: 420, height: 900 });
    }
  }
  await p.evaluate((f) => { window.mount("en"); window.push({ follow: f }); }, follow(false));
  await p.evaluate((f) => window.push({ request: null, reason: null, entity: "number.x", by: "set", target_c: 51, follow: f }), follow(false));
  assert.equal(await goal.locator(".hw-goal-pick").count(), 1);
  await act("mine").click();                                            // already chosen: nothing is sent
  await act("auto").click();
  await p.evaluate((f) => window.push({ follow: f }), follow(true, { next: { ts: runs[0].ts, c: 51, learned: false } }));
  assert.match(await goal.innerText(), /no learned temperature for this run/);
  await p.evaluate((f) => window.push({ follow: f }), follow(true, { runs: [...runs.slice(0, 2), { ...runs[2], own: true }] }));            // #2039
  assert.equal(await goal.locator(".hw-goal-days .is-own").count(), 1);
  assert.match(await goal.innerText(), /day: your own setting\. DCM has no learned temperature for this run/);
  await p.evaluate((f) => window.push({ follow: f }), follow(true, { next: { ts: runs[0].ts, c: 55, learned: true, sun_k: 5 } }));
  assert.match(await goal.innerText(), /Sun to spare: DCM heats the next run 5 °C warmer/);
  assert.equal(await goal.locator(".hw-goal-days .is-next b").innerText(), "55°");
  const pop = p.locator("daikin-planner-card .hw-pop"), on = async (id) => assert.equal(await act("profile-" + id).getAttribute("aria-pressed"), "true");      // #2043
  const sent = () => p.evaluate(() => window.follows.length), before = await sent();
  for (const lang of D.langs) {
    await p.evaluate(([l, f]) => { window.mount(l); window.push({ request: null, reason: null, entity: "number.x", by: "set", target_c: 51, follow: f }); }, [lang, follow(true)]);
    await on("optimal");                                                  // what DCM does without a choice
    await act("profile-saver").click();
    assert.match(await pop.innerText(), /50 °C[^]*47 °C/);
    assert.ok(await pop.evaluate((c) => c.scrollWidth <= c.clientWidth + 1 && c.getBoundingClientRect().right <= innerWidth), lang);
    assert.ok(await goal.evaluate((c) => c.scrollWidth <= c.clientWidth + 1), lang);
  }
  await p.evaluate(([l, f]) => { window.mount(l); window.push({ request: null, reason: null, entity: "number.x", by: "set", target_c: 51, follow: f }); }, ["en", follow(true)]);
  await act("profile-saver").click();
  await p.evaluate((f) => window.push({ follow: f }), follow(true, { profile: "saver", next: { ts: runs[0].ts, c: 47, learned: false } }));
  await on("saver"); await act("profile-saver").click();                  // already chosen: nothing is sent
  assert.match(await goal.innerText(), /start temperature of your profile/);
  await p.clock.runFor(8000); assert.equal(await pop.count(), 1);         // a redraw does not end it
  await pop.hover(); await p.clock.runFor(20000); assert.equal(await pop.count(), 1);
  await p.mouse.move(0, 0); await p.clock.runFor(3000); assert.equal(await pop.count(), 0);
  await act("profile-plenty").click(); await act("profile-optimal").click();
  assert.equal(await pop.count(), 1); assert.match(await pop.innerText(), /^Optimal/);
  await pop.locator("button").click(); assert.equal(await pop.count(), 0);
  await p.evaluate(() => { window.refuse = "changed"; });
  await act("profile-plenty").click();
  assert.equal(await pop.count(), 0); assert.match(await goal.innerText(), /Nothing was sent/);
  await p.evaluate(() => { window.refuse = ""; });
  await act("profile-plenty").click(); await p.evaluate(() => document.querySelector("daikin-planner-card").remove());
  out.profiles = (await p.evaluate((n) => window.follows.splice(n), before)).map((a) => [a.on, a.profile]);
  await p.evaluate((l) => window.mount(l), "en"); assert.equal(await pop.count(), 0);
  await p.evaluate((f) => window.push({ request: null, reason: "smart", entity: "number.x", by: "set", target_c: 51, follow: f }), follow(true, { blocked: "smart", next: null }));
  await act("mine").click();                                            // turning it off always works
  await p.evaluate((f) => window.push({ reason: null, follow: f }), follow(false, { ended: "changed", blocked: "memory", next: null }));
  assert.match(await goal.innerText(), /stopped following/);
  assert.match(await goal.innerText(), /working memory only/);
  assert.ok(await act("auto").isDisabled());
  const own = { en: /more hot water than one tank/, nl: /meer warm water dan één tank/, fr: /plus d'eau chaude/, it: /più acqua calda/, de: /mehr Warmwasser/, pl: /więcej ciepłej wody/ };
  const wait = { en: /Not possible now/, nl: /Nu niet mogelijk/, fr: /Impossible pour/, it: /Ora non possibile/, de: /Derzeit nicht/, pl: /Teraz niemożliwe/ };
  for (const lang of D.langs) {
    await p.evaluate((l) => window.mount(l), lang);
    await p.evaluate((f) => window.push({ follow: f }), follow(true, { solar_status: "waiting", next: { ...follow(true).next, learned: true, short: true } }));
    assert.match(await goal.innerText(), own[lang]);
    assert.match(await goal.locator("[data-solar-status=waiting]").innerText(), wait[lang]);
  }
  await p.evaluate((l) => window.mount(l), "en");
  await p.evaluate((f) => window.push({ follow: f }), follow(true, { runs: [], next: null }));
  assert.match(await goal.innerText(), /still learning/);
  await p.evaluate(() => { window.refuse = "unauthorized"; });
  await act("mine").click();
  assert.match(await goal.innerText(), /may not change this/);
  out.follows = (await p.evaluate(() => window.follows)).map((a) => a.on);
  await p.evaluate(() => window.push({ target_c: null, entity: null }));
  assert.equal(await goal.count(), 0);
  const top = p.locator("daikin-planner-card .note.warn[role=status]"), heads = p.locator("daikin-planner-card h3.dp-h");     // #2030: hot water is off
  const off = { en: /^Hot water is off/, nl: /^Warm water staat uit/, fr: /^L’eau chaude est arrêtée/, it: /^L’acqua calda è spenta/, de: /^Warmwasser ist an/, pl: /^CWU jest wyłączona/ };
  for (const lang of D.langs) {
    await p.evaluate((l) => window.mount(l), lang);
    assert.equal(await top.count(), 0);
    const before = await heads.count();
    await p.evaluate((s) => { window.states[s].attributes.water_off = true; window.push(); }, D.sensor);
    assert.match(await top.innerText(), off[lang]);
    assert.equal(await heads.count(), before - 1, "no next run is promised");
  }
  assert.deepEqual(errors, []);
  await b.close();
  process.stdout.write(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
async def test_the_user_sees_and_changes_the_tank_target(hass: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    number, button = "number.espaltherma_hot_water_target", "button.espaltherma_hot_water_target_restore"

    async def hook(c: Any) -> None:
        mqtt = MockConfigEntry(domain="mqtt")
        mqtt.add_to_hass(hass)
        device = dr.async_get(hass).async_get_or_create(config_entry_id=mqtt.entry_id, identifiers={("mqtt", "esp")})
        er.async_get(hass).async_get_or_create("number", "mqtt", "espaltherma_dhw_target", suggested_object_id="espaltherma_hot_water_target",
                                               config_entry=mqtt, device_id=device.id)
        monkeypatch.setattr(dhw_target, "paired_targets", lambda *_: [number])
        hass.states.async_set(number, "58", OWN)
        monkeypatch.setattr(c.dhw_tank, "setpoint", lambda: (58.0, "espaltherma"))
        await _hot_water(hass, c, monkeypatch)

    base = json.loads(json.dumps(await _states(hass, monkeypatch, savings=False, hook=hook), default=str))
    sensor = next(k for k, v in base["entities"].items() if v["translation_key"] == "dhw_usage")
    attrs = base["states"][sensor]["attributes"]
    assert attrs["tank_target"]["entity"] == number and attrs["tank_target"]["curve"] == [58.0, 60.0]
    attrs["setpoint_advice"] = {"needed_c": 50, "advice": {"kind": "lower", "setpoint_c": 50, "from_c": 58}}
    from tests.test_652_planner_card import _clock
    run = subprocess.run(["node", "-e", BROWSER], capture_output=True, text=True, timeout=100, check=False, input=json.dumps({
        "files": [str(FRONT / f) for f in FILES], "setup": str(FRONT / "dcm-setup.js"), "base": base, "sensor": sensor,
        "button": button, "langs": LANGS, "clock": _clock(base), "shots": os.environ.get("DCM_SHOTS")}))
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout)
    entry = out["calls"][0]["entry_id"]
    seen = {"type": "daikin_cycle_ml/tank_target", "entry_id": entry, "route": "espaltherma", "entity": number}
    assert out["calls"][:2] == [{**seen, "by": "curve", "value": 55}, {**seen, "by": "set", "restore": button}] and len(out["calls"]) == 5 and entry
    assert out["onecta"] == [{**seen, "route": "onecta", "entity": "water_heater.tank", "by": "set", "value": 53}]
    assert "Control tab" in out["not_linked"]
    assert out["profiles"] == [[True, p] for p in ["saver"] * (len(LANGS) + 1) + ["plenty", "optimal", "plenty", "plenty"]]
    assert out["follows"] == [True, False, False] and len(set(out["auto"].values())) == len(LANGS)
    assert not any("{" in t or "undefined" in t for t in out["auto"].values())
    assert len(set(out["released"].values())) == len(LANGS)
    for text in out["released"].values():
        assert "51" in text and "Release a held target after" in text and "{" not in text and "—" not in text
    assert "58 °C" in out["text"]["nl"] and "eigen curve" in out["text"]["nl"]
    assert len(set(out["text"].values())) == len(LANGS) and not any("{" in t or "undefined" in t for t in out["text"].values())
    assert "pause Smart hot water" in out["smart"] and "own curve back" in out["restoring"] and "on the heat pump itself" in out["no_control"]


def test_every_language_has_every_text() -> None:
    code = ("const fs=require('fs'),vm=require('vm'),window={};vm.runInNewContext(fs.readFileSync(process.argv[1],'utf8'),{window,Math,Number});"
            "process.stdout.write(JSON.stringify(window.DaikinPlannerCardParts.target.WORDS))")
    words = json.loads(subprocess.run(["node", "-e", code, str(FRONT / "dcm-planner-target.js")], capture_output=True, text=True, check=True).stdout)
    assert set(words) == set(LANGS)
    for lang in LANGS:
        assert set(words[lang]) == set(words["en"]) and set(words[lang]["by"]) == set(words["en"]["by"]) and set(words[lang]["why"]) == set(words["en"]["why"])


def test_pending_tank_target_does_not_cross_authenticated_context():
    script = r"""
const assert=require('node:assert/strict'); global.window=global; require(process.argv[1]);
const P=global.DaikinPlannerCardParts;const make=(id,entry='a',admin=true)=>({hwEntry:entry,hass:{connected:true,user:{id,is_admin:admin}},hw:{attributes:{tank_target:{entity:'number.target',route:'espaltherma',by:'set',target_c:50,min:40,max:60,step:1}}}});
const button=act=>({disabled:false,getAttribute:key=>key==='data-hw-target'?act:'a'});
(async()=> {
  const calls=[];let resolve;
  const card={_m:make('one'),_ui:{},isConnected:true,_draw(){},_hass:{connected:true,user:{id:'one',is_admin:true},callWS:m=>{calls.push(m);return new Promise(r=>resolve=r)}}};
  P.target.click(card,button('more'));P.target.click(card,button('set'));
  await new Promise(r=>setImmediate(r));assert.equal(calls.length,1);
  card._m=make('two','b');card._hass={...card._hass,user:{id:'two',is_admin:true}};
  P.target.click(card,button('more')); // the other entry may edit its own draft
  assert.equal(card._ui.tankTarget.value,51);
  resolve({at:100});await new Promise(r=>setImmediate(r));
  assert.equal(card._ui.tankTarget.sent,undefined,'old request must not overwrite the new context');
  card._m=make('guest','a',false);card._hass={...card._hass,user:{id:'guest',is_admin:false},callWS:async m=>{calls.push(m);throw {code:'unauthorized'}}};
  P.target.click(card,button('set'));await new Promise(r=>setImmediate(r));assert.equal(calls.length,2,'backend entity permission remains authoritative');
  assert.equal(card._ui.tankTarget.error,'denied');
  card._m=make('one');card._hass={...card._hass,user:{id:'one',is_admin:true}};
  P.target.click(card,button('set'));card._hass={...card._hass,connected:false};
  await new Promise(r=>setImmediate(r));assert.equal(calls.length,2,'queued command must not dispatch offline');
  assert.equal(card._ui.tankTarget,null,'a dropped command must not leave the draft busy');
})().catch(err=>{console.error(err);process.exit(1)});
"""
    run = subprocess.run(["node", "-e", script, str(FRONT / "dcm-planner-target.js")],
                         capture_output=True, text=True, timeout=30, check=False)
    assert run.returncode == 0, run.stderr


def test_solar_status_markup_all_languages() -> None:
    script = r"""
const assert = require("node:assert/strict"), fs = require("fs"), vm = require("vm");
const input = JSON.parse(fs.readFileSync(0, "utf8"));
global.window = global;
for (const f of input.files) vm.runInThisContext(fs.readFileSync(f, "utf8"));
const P = DaikinPlannerCardParts;
for (const lang of input.langs) {
  function render(status, on=true, blocked=null) {
    const d = { target_c:51, route:"espaltherma", by:"set", entity:"number.x", min:45, max:60, step:1,
      follow:{ on, blocked, solar_status:status, runs:[{ts:1798500000,c:45}], next:{ts:1798500000,c:55,learned:true,sun_k:5} } };
    return P.target.render({ hw:{attributes:{tank_target:d}}, lang, hass:{}, hhmm:()=>"12:00" });
  }
  for (const [status,on,blocked,expected] of [
    ["ready",true,null,"ready"], ["not_automatic",true,null,"not_automatic"], ["paused",true,null,"paused"],
    ["ready",false,null,"manual"], ["ready",true,"smart","blocked"], [null,true,null,"not_automatic"]
  ]) {
    const html = render(status,on,blocked);
    assert.ok(html.includes('data-solar-status="'+expected+'"'),lang);
    const card = html.match(/<div class="hw-goal-solar[\s\S]*?<\/div><\/div>/)?.[0];
    assert.ok(card && card.includes("<small>") && card.includes("<strong>"),lang);
    assert.equal(card.includes("5 °C"),expected==="ready",lang);
    assert.equal(html.includes(">55°</b>"),expected==="ready",lang);
  }
}
"""
    result = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30, check=False,
                            input=json.dumps({"files": [str(FRONT / f) for f in (
                                "dcm-planner-model.js", "dcm-planner-look.js", "dcm-planner-target.js")], "langs": LANGS}))
    assert result.returncode == 0, result.stderr
