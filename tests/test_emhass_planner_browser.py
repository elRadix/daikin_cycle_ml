"""Mounted regression for gaps, zero values and live refresh in the EMHASS tab."""
import subprocess

import pytest

from tests.test_native_cards_responsive import FRONT, _playwright


BROWSER = r"""
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright");
const front = process.argv[1];
const parts = ["dcm-setup", ...["model", "i18n", "render", "water", "styles", "today", "views",
  "settings", "control", "tour", "plan", "besttime", "advice", "target", "asks", "week", "health", "battery", "words", "look", "day", "pages"].map(s => "dcm-planner-" + s), "daikin-planner-card"];
(async () => {
  const b = await chromium.launch(process.env.DCM_TEST_CHROMIUM
    ? {executablePath: process.env.DCM_TEST_CHROMIUM} : {});
  try {
    const p = await b.newPage({viewport: {width: 390, height: 900}});
    const errors = [];
    p.on("pageerror", e => errors.push(e.message));
    await p.setContent("<style>daikin-planner-card,ha-card{display:block}</style><div id='fixture'></div>");
    await p.addScriptTag({content: "customElements.define('ha-card',class extends HTMLElement{});"
      + "customElements.define('ha-form',class extends HTMLElement{});"});
    for (const part of parts) await p.addScriptTag({content: fs.readFileSync(path.join(front, part + ".js"), "utf8")});
    const now = Date.parse("2026-12-18T18:00:00Z");
    await p.clock.install({time: new Date(now-1000)});
    await p.clock.pauseAt(new Date(now));
    await p.evaluate(now => {
      const t = now / 1000, activation = "sensor.dcm_emhass";
      const plan = {start: t-20*3600, end: t+4*3600, actions: []};
      const bridge = {
        status: "captured", mapping: {entry_id: "a", revision: "r", step_seconds: 900}, generated: t-3600,
        series: [
          {start: t-3600, plan: 0, meter: null, exact: false, reference: null},
          {start: t-2700, plan: 0.6, meter: 0, exact: true, reference: 0.4},
          {start: t-900, plan: 0.5, meter: 0.3, exact: true, reference: 0.4},
        ],
        plan: [{start_utc: t, end_utc: t+900, watts: 900}],
      };
      const entry = {platform: "daikin_cycle_ml", device_id: "a", config_entry_id: "a"};
      const card = document.createElement("daikin-planner-card");
      card.setConfig({language: "en", default_tab: "emhass"});
      document.getElementById("fixture").append(card);
      card.hass = {
        states: {"sensor.dcm_plan": {state: "ready", attributes: plan},
          [activation]: {state: "captured", attributes: {bridge}, last_updated: "first"}},
        entities: {"sensor.dcm_plan": {...entry, translation_key: "plan"}, [activation]: {...entry, translation_key: "emhass"}},
        devices: {a: {config_entry_id: "a"}}, config: {time_zone: "UTC", currency: "EUR"},
        connected: true, user: {id: "review", is_admin: false}, callWS: async () => ({value: true}),
      };
    }, now);
    const card = p.locator("daikin-planner-card");
    const slots = card.locator(".em-slot");
    assert.equal(await slots.count(), 3);
    const graph = await slots.evaluateAll(nodes => nodes.map(n => ({
      x: n.offsetLeft, width: n.offsetWidth,
      name: n.getAttribute("aria-label"),
      zero: n.querySelectorAll("i.em-zero").length,
      positive: n.querySelectorAll("i[style]").length,
      meter: n.querySelectorAll("i.em-meter,i.em-est").length,
    })));
    assert.equal(graph[0].zero, 1);
    assert.equal(graph[0].positive, 0);
    assert.equal(graph[0].meter, 0);
    assert.match(graph[0].name, /Planned 0 kWh/);
    assert.equal(graph[1].zero, 1);
    assert.equal(graph[1].positive, 1);
    assert.ok(Math.abs(graph[1].x - graph[0].x - graph[0].width) <= 1, JSON.stringify(graph));
    assert.ok(Math.abs(graph[2].x - graph[1].x - 2*graph[1].width) <= 1, JSON.stringify(graph));
    const details = card.locator("details[data-emhass-disclosure]");
    await details.nth(0).locator("summary").click();
    await details.nth(1).locator("summary").click();
    assert.equal(await card.locator("details[open][data-emhass-disclosure]").count(), 2);

    await card.evaluate(el => {
      const h = el.hass, key = "sensor.dcm_emhass", old = h.states[key];
      const bridge = {...old.attributes.bridge, series: old.attributes.bridge.series.map(
        (row, i) => i === 2 ? {...row, meter: 0.777} : row)};
      el.hass = {...h, states: {...h.states,
        [key]: {...old, attributes: {bridge}, last_updated: "refreshed"}}};
    });
    assert.equal(await card.locator("details[open][data-emhass-disclosure]").count(), 2);
    assert.match(await card.locator("[data-emhass-disclosure=intervals] tbody").innerText(), /0\.777/);

    /* A registry reassignment can use the same entity IDs and state timestamps. */
    await card.evaluate(el => {
      const h = el.hass;
      const entities = Object.fromEntries(Object.entries(h.entities).map(([id, entity]) => [
        id, {...entity, config_entry_id: "b", device_id: "b"},
      ]));
      el.hass = {...h, entities, devices: {b: {config_entry_id: "b"}}};
    });
    assert.equal(await card.locator('.em-section').count(),0,"old mapping must not show for reassigned entry");
    assert.equal(await card.locator('[role="tab"][data-tab="emhass"]').count(),0);
    const patch = async data => card.evaluate((el, data) => {
      const h = el.hass, key = "sensor.dcm_emhass", old = h.states[key];
      const bridge = {...old.attributes.bridge, ...data};
      el.hass = {...h, states: {...h.states,
        [key]: {...old, attributes: {bridge}, last_updated: JSON.stringify(data)}}};
    }, data);
    const t = now/1000;
    await patch({shared_mode:"enrich", validation:"matched", action:"dayahead-optim", as_of:t,
      control:{proactive:true,execute_dhw:true}, feedback:{power:"sensor.hp_watts",watts:500,step:1},
      forecast_cost:{original:4.32, proposed:4.16}, planned_paired_kwh:1.1, observed_paired_kwh:1.13,
      paired_slots:2, planned_slots:3, setup:{other_loads:[3], tank:true, profile:false, restricted:true},
      mapping:{entry_id:"b",load_index:2, meter:"sensor.<img src=x>", step_seconds:900},
      plan:[{start_utc:t-900,end_utc:t,watts:999}, {start_utc:t,end_utc:t+900,watts:900,heating_watts:700}]});
    await card.locator('[role="tab"][data-tab="emhass"]').click();
    assert.equal(await card.locator("details[open][data-emhass-disclosure]").count(),0);
    assert.equal(await card.locator(".em-strip i").count(), 1);
    assert.match(await card.locator("[data-em-effect]").innerText(), /Fresh power request/);
    assert.match(await card.locator(".em-feedback").innerText(), /500 W[\s\S]*Increase requested/);
    assert.match(await card.locator(".em-future").innerText(), /700 W/);
    assert.match(await card.locator(".em-cost").innerText(), /4.32 → 4.16/);
    assert.match(await card.locator(".em-totals").innerText(), /\+0.03 kWh/);
    const liveSections = card.locator(".em-future,.em-cost,.em-feedback");
    for (const [language, heading] of [["en","Home Assistant disconnected"],["nl","Verbinding met Home Assistant verbroken"],
      ["fr","Home Assistant déconnecté"],["it","Home Assistant disconnesso"],["de","Home Assistant getrennt"]]) {
      await card.evaluate((el,language) => {
        el.setConfig({language,default_tab:"emhass"});
        el.hass = {...el.hass,connected:false};
      }, language);
      assert.equal(await liveSections.count(),0);
      assert.equal(await card.locator("[data-em-effect]").count(),0);
      assert.equal(await card.locator(".em-slot").count(),3);
      assert.equal(await card.locator("[data-emhass-disclosure=setup]").count(),1);
      assert.equal(await card.locator(".em-section [role=status]").innerText(),heading);
    }
    await card.evaluate(el => {
      el.setConfig({language:"en",default_tab:"emhass"});
      el.hass = {...el.hass,connected:true};
    });
    assert.equal(await liveSections.count(),3);
    await card.evaluate(el => {
      const h = {...el.hass};
      delete h.connected;
      el.hass = h;
    });
    assert.equal(await liveSections.count(),3);
    await card.locator("[data-emhass-disclosure=setup] summary").click();
    assert.match(await card.locator(".em-footer").innerText(), /sensor.<img src=x>/);
    assert.match(await card.locator(".em-footer").innerText(), /Preheat option[\s\S]*Tank control option/i);
    await patch({plan:[{start_utc:t,end_utc:t+900,watts:634,heating_watts:0,tank_watts:634}]});
    assert.match(await card.locator(".em-future").innerText(), /Tank plan · 634 W/i);
    assert.equal(await card.locator(".em-footer img").count(), 0);
    await p.setViewportSize({width:320,height:820});
    await p.addStyleTag({content:":root{--primary-text-color:white;--card-background-color:#222;background:#222}"});
    for (const language of ["nl","fr","it","en"]) {
      await card.evaluate((el,language) => {
        el.setConfig({language,default_tab:"emhass"});
        el.hass = {...el.hass,language};
      }, language);
      assert.equal(await card.locator(".em-section").evaluate(n => n.scrollWidth <= n.clientWidth), true);
      assert.doesNotMatch(await card.locator(".em-section").innerText(), /undefined|NaN/);
    }
    for (const [shared_mode,title] of [["append","Append"],["legacy","Thermal battery"],["monitor","Monitor"]]) {
      await patch({shared_mode,validation:shared_mode==="monitor"?"monitored":"matched"});
      assert.ok((await card.locator(".em-section").innerText()).includes(title));
    }
    assert.equal(await card.locator(".em-cost").count(), 0);
    for (const [data, hint] of [
      [{shared_mode:"enrich",validation:"rollback"}, /paused/],
      [{validation:"pending"}, /live run/],
      [{validation:"matched",status:"unavailable",api_connected:false}, /certificate/],
      [{shared_status:"changed"}, /mapping/],
    ]) {
      await patch(data);
      assert.match(await card.locator(".em-hint").innerText(), hint);
      assert.doesNotMatch(await card.locator(".em-feedback").innerText(), /Increase requested|500 W/);
      assert.equal(await card.locator(".em-cost,.em-future").count(), 0);
      assert.equal(await card.locator(".em-bars").count(), 1);
    }
    /* Drop ended slots without another hass state, including reports without as_of. */
    await patch({status:"captured",api_connected:true,shared_status:"unchanged",validation:"matched",
      as_of:null,plan:[{start_utc:t-900,end_utc:t,watts:999},
        {start_utc:t,end_utc:t+900,watts:900},{start_utc:t+900,end_utc:t+1800,watts:800}]});
    assert.equal(await card.locator(".em-strip i").count(), 2);
    assert.match(await card.locator(".em-future .em-watts").innerText(), /900 W/);
    await card.locator("[data-emhass-disclosure=upcoming] summary").click();
    await p.clock.fastForward(900_100);
    assert.equal(await card.locator(".em-strip i").count(), 1);
    assert.match(await card.locator(".em-future .em-watts").innerText(), /800 W/);
    assert.equal(await card.locator("details[open][data-emhass-disclosure=upcoming]").count(), 1);
    await p.clock.fastForward(900_100);
    assert.equal(await card.locator(".em-future,.em-cost").count(), 0);
    assert.equal(await card.locator(".em-bars").count(), 1);
    await patch({as_of:t+1800, feedback:{power:"sensor.hp_watts",watts:500,step:1},
      plan:[{start_utc:t+1800,end_utc:t+2700,watts:691}]});
    await p.clock.fastForward(1_000);
    assert.match(await card.locator(".em-feedback").innerText(), /500 W[\s\S]*Increase requested/);
    await p.clock.fastForward(122_000);
    assert.doesNotMatch(await card.locator(".em-feedback").innerText(), /500 W|Increase requested/);
    assert.match(await card.locator(".em-future .em-watts").innerText(), /691 W/);
    assert.equal(await card.locator(".em-bars").count(), 1);
    await patch({as_of:t+1923, feedback:{power:"sensor.hp_watts",watts:420,step:-1},
      plan:[{start_utc:t+1800,end_utc:t+3300,watts:702}]});
    await p.clock.fastForward(1_000);
    assert.match(await card.locator(".em-feedback").innerText(), /420 W[\s\S]*Decrease requested/);
    await p.clock.fastForward(122_000);
    assert.doesNotMatch(await card.locator(".em-feedback").innerText(), /420 W|Decrease requested/);
    assert.match(await card.locator(".em-future .em-watts").innerText(), /702 W/);

    /* Distinguish the repeated Brussels fall-back time in history without renaming normal slots. */
    await card.evaluate(el => {el.hass={...el.hass,config:{...el.hass.config,time_zone:"Europe/Brussels"}}});
    const fold = Date.parse("2026-10-25T00:30:00Z") / 1000;
    await patch({series:[
      {start:fold,plan:0.31,meter:0.333,exact:true},
      {start:fold+3600,plan:0.76,meter:0.771,exact:true},
      {start:fold+4500,plan:0.18,meter:0.177,exact:true},
    ]});
    await card.locator("[data-emhass-disclosure=intervals] summary").click();
    const historyRows = card.locator("[data-emhass-disclosure=intervals] tbody tr");
    assert.match(await historyRows.nth(0).innerText(), /02:30 UTC\+2[\s\S]*0\.333/);
    assert.match(await historyRows.nth(1).innerText(), /02:30 UTC\+1[\s\S]*0\.771/);
    assert.equal(await historyRows.nth(2).locator("td").first().innerText(), "02:45");
    for (const attr of ["aria-label","title"]) {
      assert.match(await slots.nth(0).getAttribute(attr), /02:30 UTC\+2[\s\S]*0\.333/);
      assert.match(await slots.nth(1).getAttribute(attr), /02:30 UTC\+1[\s\S]*0\.771/);
      assert.match(await slots.nth(2).getAttribute(attr), /^02:45 · /);
    }
    const emTab = card.locator('[role="tab"][data-tab="emhass"]');
    assert.equal(await emTab.count(), 1);
    // A disconnected bridge must not be inferred from a retained snapshot.
    await card.evaluate(el => {
      const h = el.hass, key = "sensor.dcm_emhass", old = h.states[key];
      const gone = {...old, state: "not_configured", last_updated: "disconnected",
        attributes: {...old.attributes, bridge_configured: false, status: "partial"}};
      el.hass = {...h, states: {...h.states, [key]: gone}};
    });
    assert.equal(await emTab.count(), 0);
    assert.equal(await card.locator('[role="tab"][data-tab="today"]').count(), 1);
    assert.doesNotMatch(await card.innerText(), /Connection broken|900 W/);
    await card.evaluate(el => {
      const h = el.hass, key = "sensor.dcm_emhass";
      const {[key]: _disabled, ...states} = h.states;
      el.hass = {...h, states};
    });
    assert.equal(await emTab.count(), 0);
    await card.locator('[role="tab"][data-tab="today"]').click();
    assert.equal(await card.locator('[role="tab"][data-tab="today"][aria-selected="true"]').count(), 1);
    assert.deepEqual(errors, []);
  } finally { await b.close(); }
})().catch(err => { console.error(err); process.exit(1); });
"""


@pytest.mark.skipif(not _playwright(), reason="Playwright unavailable")
def test_mounted_emhass_timeline_and_disclosures() -> None:
    result = subprocess.run(
        ["node", "-e", BROWSER, str(FRONT)], capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stderr
