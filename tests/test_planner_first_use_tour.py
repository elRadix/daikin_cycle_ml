"""Mount the Planner tour with Home Assistant's per-user frontend store shape."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from tests import test_652_planner_card as card
from tests.test_672_planner_card import _base
from tests.test_native_cards_responsive import _playwright

_BROWSER = r"""
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { chromium } = require("playwright");
const D = JSON.parse(fs.readFileSync(0, "utf8"));
const key = "daikin_cycle_ml/planner_tour_seen";
const memory = new Map(), calls = [], errors = [];
const gates = new Map();
const tabs = ["today", "plan", "water", "savings", "advice", "control", "settings"];
const selector = action => `[data-tour-action="${action}"]`;
const button = (p, action) => p.locator(selector(action));
const panel = p => p.locator(".dcm-planner-tour");
const isSettingsRead = q => q.type === "call_service" &&
  q.domain === "daikin_cycle_ml" && q.service === "get_card_setup";
const capture = async (p, filename) => {
  if (process.env.DCM_PLANNER_TOUR_SHOTS) {
    await p.locator("daikin-planner-card").screenshot({
      path:`${process.env.DCM_PLANNER_TOUR_SHOTS}/${filename}.png`, animations:"disabled"
    });
  }
};
const ready = (p, action) => button(p, action).waitFor({timeout: 3000});
const missing = (p, action) => button(p, action).waitFor({state:"detached", timeout: 3000});
const waitForRequest = async (user, type) => {
  for (let i=0; i<100 && !calls.some(x=>x.user===user && x.request.type===type); i++) {
    await new Promise(resolve=>setTimeout(resolve,20));
  }
  assert.ok(calls.some(x=>x.user===user && x.request.type===type), user+" "+type);
};
// #1828: Settings is the gear and the plan page belongs to Today: neither is a tab.
const current = (p, tab) => p.locator(tab === "settings" ? '[data-planner-settings][aria-expanded="true"]'
  : tab === "plan" ? '.plan-page' : `[role="tab"][data-tab="${tab}"][aria-selected="true"]`).first().waitFor({timeout: 3000});
// #1828: a tour can be started again from Settings -> Help.
const settled = p => p.waitForFunction(() => window.getCompleted === true).then(() => missing(p,"start"));
const replay = async p => { if (!await p.locator('[data-planner-settings][aria-expanded="true"]').count()) await p.locator("[data-planner-settings]").click();
  await button(p,"replay").click(); };
const leave = p => p.context().close();

(async () => {
  const b = await chromium.launch();
  try {
    async function open(server, user, width = 320, language = "nl", preview = false, reduced = false, belowFold = false) {
      // Each page gets a separate browser context: neither cookies nor localStorage can explain a pass.
      const p = await b.newPage({viewport: {width, height: 900}});
      p.on("pageerror", e => errors.push(e.message));
      await p.clock.setFixedTime(new Date(D.clock * 1000));
      await p.setContent("<!doctype html><html><head><style>" +
        ":root{--card-background-color:#fff;--primary-text-color:#152637;" +
        "--secondary-text-color:#526779;--secondary-background-color:#f4f7fa;" +
        "--divider-color:#dbe5ed;--primary-color:#087eb4;--accent-color:#087eb4}" +
        "body{margin:0;font-family:Roboto,Arial,sans-serif}</style></head><body></body></html>");
      await p.addScriptTag({content:
        "customElements.define('ha-card',class extends HTMLElement {" +
        "connectedCallback(){this.style.display='block';}});"});
      await p.exposeFunction("haRequest", async (request, changedUser) => {
        const authenticated = changedUser || user;
        calls.push({server, user:authenticated, request});
        await gates.get(JSON.stringify([authenticated,request.type]));
        const owner = JSON.stringify([server, authenticated]);
        if (request.type === "frontend/get_user_data") {
          assert.deepEqual(request, {type:"frontend/get_user_data", key});
          return {value: memory.get(owner) ?? null};
        }
        if (request.type === "frontend/set_user_data") {
          assert.deepEqual(request, {type:"frontend/set_user_data", key, value:true});
          memory.set(owner, true);
          return null; // HA sends an empty result acknowledgement.
        }
        // The Settings tab normally loads its read-only view. No mutation is accepted.
        if (isSettingsRead(request)) return {response:{}};
        throw new Error(`The tour must not call: ${JSON.stringify(request)}`);
      });
      for (const f of D.files) await p.addScriptTag({content:fs.readFileSync(f,"utf8")});
      await p.evaluate(({base, server, user, language, preview, belowFold}) => {
        if (belowFold) document.body.style.paddingTop = "1600px";
        const el = document.createElement("daikin-planner-card");
        el.style.display = "block";
        el.preview = preview;
        el.setConfig({default_tab:"water"});
        document.body.append(el);
        el.hass = {...base, connected:true, connection:{},
          auth:{data:{hassUrl:server}}, user:{id:user, is_admin:false}, language, locale:{language},
          callWS:async q=>{
            const response = await window.haRequest(q);
            if (q.type==="frontend/get_user_data") {
              requestAnimationFrame(() => {window.getCompleted = true;});
            }
            return response;
          },
          callService:(...q)=>window.haRequest({type:"call_service", q})
        };
      }, {base:reduced ? D.reduced : D.base, server, user, language, preview, belowFold});
      return p;
    }
    const server = "https://first.example", other = "https://second.example";
    const p = await open(server,"alice",390);
    await current(p,"water");
    await ready(p,"start");
    assert.equal(await button(p,"skip").count(),1);
    // A visible offer is persisted even without pressing Start or Skip.
    await waitForRequest("alice","frontend/set_user_data");
    assert.equal(memory.get(JSON.stringify([server,"alice"])),true);
    await capture(p,"01-Rondleiding-start");
    await p.evaluate(() => {
      const first = document.querySelector("daikin-planner-card");
      const second = document.createElement("daikin-planner-card");
      second.setConfig({default_tab:"water"});
      document.body.append(second);
      second.hass = first.hass;
    });
    assert.equal(await button(p,"start").count(),1);
    await p.locator("daikin-planner-card").last().evaluate(el=>el.remove());
    const secondary = await open(server,"alice");
    await settled(secondary);
    await secondary.waitForFunction(() => window.getCompleted === true);
    assert.equal(await button(secondary,"start").count(),0);
    await leave(secondary);
    await button(p,"skip").click();
    await missing(p,"start");
    assert.ok(await p.locator("[data-planner-settings]").evaluate(el=>el.getRootNode().activeElement===el));
    await settled(p);
    await current(p,"water");
    await replay(p);
    await button(p,"next").click();
    await button(p,"next").click();
    await current(p,"water");
    await capture(p,"02-Rondleiding-warm-water");
    await p.locator('[role="tab"][data-tab="savings"]').click();
    await current(p,"savings");
    await missing(p,"stop");
    await leave(p);
    assert.equal(memory.get(JSON.stringify([server,"alice"])),true);

    const otherDevice = await open(server,"alice");
    await settled(otherDevice);
    await otherDevice.waitForFunction(() => window.getCompleted === true);
    assert.equal(await button(otherDevice,"start").count(),0);
    await replay(otherDevice);
    for (const [i, tab] of tabs.entries()) {
      await current(otherDevice,tab);
      const step = otherDevice.locator(`[data-tour-step="${i}"]`);
      await step.waitFor({timeout: 3000});
      assert.ok((await panel(otherDevice).innerText()).trim().length > 20);
      assert.equal(await otherDevice.evaluate(() => {
        const el = document.querySelector("daikin-planner-card");
        const area = el.shadowRoot.querySelector(".dcm-planner-tour");
        return area.scrollWidth <= area.clientWidth + 1 &&
          document.documentElement.scrollWidth <= innerWidth + 1 &&
          area.getBoundingClientRect().right <= innerWidth + 1;
      }),true,tab);
      if (i === 0 || i === 3) {
        assert.equal(await otherDevice.evaluate(() => {
          const root = document.querySelector("daikin-planner-card").shadowRoot;
          const el = root.activeElement;
          return el && !!el.closest(".dcm-planner-tour");
        }),true,tab);
      }
      if (i === 3) {
        await button(otherDevice,"prev").click();
        await current(otherDevice,"water");
        await button(otherDevice,"next").click();
        await current(otherDevice,"savings");
      }
      if (i < tabs.length - 1) await button(otherDevice,"next").click();
    }
    await button(otherDevice,"finish").click();
    await missing(otherDevice,"finish");
    await settled(otherDevice);
    await replay(otherDevice);
    await current(otherDevice,"today");
    await otherDevice.keyboard.press("Escape");
    await missing(otherDevice,"stop");
    await current(otherDevice,"settings");                      // back where the tour was started
    assert.equal(await button(otherDevice,"replay").evaluate(el=>
      el.getRootNode().activeElement===el),true);
    await settled(otherDevice);
    const roleTab = tab => otherDevice.locator(`[role="tab"][data-tab="${tab}"]`);
    await roleTab("water").press("End");
    await current(otherDevice,"control");
    assert.equal(await roleTab("control").getAttribute("tabindex"),"0");
    assert.equal(await roleTab("control").evaluate(el=>el.getRootNode().activeElement===el),true);
    assert.equal(await otherDevice.locator('#planner-tabpanel').getAttribute('aria-labelledby'),'planner-tab-control');
    await roleTab("control").press("ArrowRight");
    await current(otherDevice,"today");
    await roleTab("today").press("End");
    await current(otherDevice,"control");
    await roleTab("control").press("Home");
    await current(otherDevice,"today");
    await leave(otherDevice);

    const bob = await open(server,"bob",390,"fr");
    await ready(bob,"start");
    await button(bob,"start").click();
    await current(bob,"today");
    await button(bob,"stop").click();
    await missing(bob,"stop");
    await leave(bob);
    assert.equal(memory.get(JSON.stringify([server,"bob"])),true);

    const otherServer = await open(other,"alice",1024,"it");
    await ready(otherServer,"start");
    await button(otherServer,"skip").click();
    await leave(otherServer);

    for (const [oldUser, pendingType] of [["pending-read","frontend/get_user_data"],
        ["pending-write","frontend/set_user_data"]]) {
      let release;
      gates.set(JSON.stringify([oldUser,pendingType]),new Promise(resolve=>{ release=resolve; }));
      const changing = await open(server,oldUser,390,"en");
      await waitForRequest(oldUser,pendingType);
      await changing.evaluate(() => {
        const el = document.querySelector("daikin-planner-card");
        el.hass = {...el.hass, user:{id:"alice",is_admin:false}, connection:{},
          callWS:q=>window.haRequest(q,"alice")};
      });
      // Alice already saw the tour. A late old-account reply must not offer it.
      release();
      await settled(changing);
      await changing.evaluate(() => new Promise(resolve=>requestAnimationFrame(
        ()=>requestAnimationFrame(resolve))));
      assert.equal(await button(changing,"start").count(),0);
      if (oldUser==="pending-read") {
        assert.equal(calls.some(x=>x.user===oldUser && x.request.type==="frontend/set_user_data"),false);
      }
      await leave(changing);
    }

    // Slow user-data storage must not consume an offer hidden behind its acknowledgement.
    let finishSaving;
    const slowUser = "slow-offer";
    gates.set(JSON.stringify([slowUser,"frontend/set_user_data"]),
      new Promise(resolve=>{ finishSaving = resolve; }));
    const slow = await open(server,slowUser,390,"en");
    await ready(slow,"start");
    await waitForRequest(slowUser,"frontend/set_user_data");
    assert.equal(memory.get(JSON.stringify([server,slowUser])),undefined);
    await leave(slow);
    finishSaving();
    await new Promise(resolve=>setTimeout(resolve,30));
    assert.equal(memory.get(JSON.stringify([server,slowUser])),true);

    const unseenUser = "below-the-fold";
    const hidden = await open(server,unseenUser,390,"en",false,false,true);
    await ready(hidden,"start"); // mounted, but never intersecting the viewport
    await hidden.waitForFunction(() => window.getCompleted === true);
    await leave(hidden);
    assert.equal(calls.some(x=>x.user===unseenUser && x.request.type==="frontend/set_user_data"),false);
    const fresh = await open(server,unseenUser,390,"en");
    await ready(fresh,"start");
    await button(fresh,"skip").click();
    await waitForRequest(unseenUser,"frontend/set_user_data");
    await leave(fresh);

    const reduced = await open(server,"reduced",390,"nl",false,true);
    await ready(reduced,"start");
    assert.equal(await reduced.locator('[data-tab="advice"]').count(),0);
    await button(reduced,"start").click();
    for (const [i, tab] of tabs.filter(t=>t!=="advice").entries()) {
      await current(reduced,tab);
      await reduced.locator(`[data-tour-step="${i}"]`).waitFor({timeout:3000});
      if (tab!=="settings") await button(reduced,"next").click();
    }
    await button(reduced,"finish").click();
    await leave(reduced);

    const preview = await open(server,"preview",390,"en",true);
    await current(preview,"water");
    assert.equal(await button(preview,"start").count(),0);
    await leave(preview);
    assert.equal(calls.some(({user,request}) => user === "preview" &&
      request.type === "frontend/set_user_data"),false);
    assert.equal(calls.some(({request}) => !["frontend/get_user_data","frontend/set_user_data"]
      .includes(request.type) && !isSettingsRead(request)),false,JSON.stringify(calls));
    assert.deepEqual(errors,[]);
  } finally { await b.close(); }
})().catch(err => { console.error(err); process.exit(1); });
"""


@pytest.mark.skipif(not _playwright(), reason="Playwright unavailable")
async def test_mounted_planner_tour_navigation_and_persistence(
    hass, monkeypatch: pytest.MonkeyPatch,
) -> None:
    shots = os.environ.get("DCM_PLANNER_TOUR_SHOTS")
    if shots:
        Path(shots).mkdir(parents=True, exist_ok=True)
    base = await _base(hass, monkeypatch)
    clock = card._clock(base)
    reduced = json.loads(json.dumps(base))
    control = next(eid for eid, row in base["entities"].items()
                   if row["translation_key"] == "control")
    base["states"][control].update(state="manual")
    base["states"][control]["attributes"]["advice_log"] = [
        {"ts": clock, "action": "Trim flow", "blueprint": "damped_lwt_comfort_trim",
         "status": "approved"},
    ]
    result = subprocess.run(
        ["node", "-e", _BROWSER],
        input=json.dumps({
            "files": [str(card.FRONT / filename) for filename in card.FILES],
            "base": base,
            "reduced": reduced,
            "clock": clock,
        }),
        capture_output=True,
        text=True,
        # A cold browser can take longer to launch the many isolated tour pages
        # under xdist; individual navigation and persistence assertions are unchanged.
        timeout=90,
        check=False,
    )
    assert result.returncode == 0, result.stderr
