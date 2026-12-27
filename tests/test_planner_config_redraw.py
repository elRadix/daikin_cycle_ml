"""Planner tracks time zone and currency without entity updates or false relabels."""
import shutil
import subprocess

import pytest

from tests.test_native_cards_responsive import FRONT, _playwright


_BROWSER = r"""
const assert = require("node:assert/strict"); const fs = require("node:fs");
const path = require("node:path"); const { chromium } = require("playwright");
const FRONT = process.argv[1];
const parts = ["model","i18n","render","water","styles","today","views","settings","control","tour","plan","besttime","advice","target","asks", "week", "health", "battery", "words", "look", "day", "pages"];
(async () => {
  const b = await chromium.launch();
  try {
    const p = await b.newPage({viewport: {width: 390, height: 900}});
    const errors = [];
    p.on("pageerror", e => errors.push(e.message));
    const ts = Date.UTC(2026, 11, 22, 10) / 1000;
    await p.clock.install({time: new Date(ts * 1000)});
    await p.clock.pauseAt(new Date(ts * 1000 + 1000));
    for (const f of [...parts.map(s => "dcm-planner-" + s), "daikin-planner-card"]) {
      await p.addScriptTag({content: fs.readFileSync(path.join(FRONT, f + ".js"), "utf8")});
    }
    await p.evaluate(ts => {
      const id = "sensor.dcm_plan", start = ts - 10 * 3600;
      const price = Array.from({length: 24}, (_, h) => ({ts: start + 3600 * h, v: 0.25}));
      const card = document.createElement("daikin-planner-card");
      card.setConfig({language: "en", default_tab: "plan"});
      document.body.append(card);
      card.hass = {
        states: {[id]: {state: "ready", attributes: {
          start, end: start + 24 * 3600, ts, now: ts, price, price_kind: "fixed", price_evidence:{status:"confirmed",currency:"EUR",verified_price_ts:[ts],cost_status:"confirmed"}, actions: [],
        }, last_updated: "unchanged"}},
        entities: {[id]: {platform: "daikin_cycle_ml", device_id: "pump", translation_key: "plan"}},
        devices: {pump: {config_entry_id: "entry"}}, config: {time_zone: "UTC", currency: "EUR"},
        connected: true, user: {id: "test", is_admin: false},
      };
    }, ts);
    const snapshots = await p.locator("daikin-planner-card").evaluate(el => {
      const M = window.DaikinPlannerCardParts.model, build = M.buildModel;
      let builds = 0;
      M.buildModel = (...args) => { builds += 1; return build(...args); };
      const snapshot = () => ({
        time: el.shadowRoot.querySelector(".plan-page").textContent,
        prices: el.shadowRoot.querySelector(".today-detail-kpis").textContent,
        builds,
      });
      const base = snapshot();
      const push = patch => { const h = el.hass; el.hass = {...h, config: {...h.config, ...patch}}; return snapshot(); };
      const zone = push({time_zone: "Europe/Brussels"}), unchanged = push({});
      const changed = push({currency: "GBP"}), sameCurrency = push({});
      const h = el.hass, id = "sensor.dcm_plan", state = h.states[id];
      el.hass = {...h, states:{...h.states, [id]:{...state, last_updated:"confirmed GBP",
        attributes:{...state.attributes, price_evidence:{status:"confirmed",currency:"GBP",verified_price_ts:[state.attributes.now],cost_status:"confirmed"}}}}};
      const verified = snapshot();
      const pushDynamic = (evidence, stamp) => {
        const h = el.hass, state = h.states[id], a = state.attributes;
        const attrs = {...a, price_kind:"dynamic", price_evidence:evidence};
        el.hass = {...h, states:{...h.states,[id]:{...state,attributes:attrs,last_updated:stamp}}};
        return snapshot();
      };
      const legacy = pushDynamic(undefined, "legacy dynamic");
      const partial = pushDynamic({status:"confirmed",currency:"GBP",verified_price_ts:[],
        cost_status:"unconfirmed",current_status:"unconfirmed"}, "partial dynamic");
      const dynamic = pushDynamic({status:"confirmed",currency:"GBP",verified_price_ts:[state.attributes.now],
        cost_status:"confirmed",current_status:"confirmed"}, "confirmed dynamic");
      const hs = el.hass, row = hs.states[id], ar = row.attributes;
      el.hass = {...hs, states:{...hs.states, [id]:{...row,last_updated:"current scalar only",attributes:{
        ...ar, price_evidence:{status:"confirmed",currency:"GBP",verified_price_ts:[],cost_status:"unconfirmed"},
        rolling:{start:ar.now,end:ar.now+86400,price_kind:"dynamic",price_now:0,price_evidence:{status:"confirmed",currency:"GBP",
          verified_price_ts:[],cost_status:"unconfirmed",current_status:"confirmed",current_rate:0,
          current_valid_from:ar.now,current_valid_until:ar.now+900}}
      }}}};
      const scalar = snapshot();
      const scalarChart = el._m.tl.priceMin;
      return {base, zone, unchanged, changed, sameCurrency, verified, legacy, partial, dynamic, scalar, scalarChart};
    });
    assert.match(snapshots.base.time, /10:00/);
    assert.match(snapshots.base.prices, /€0\.25\/kWh/);
    assert.match(snapshots.zone.time, /11:00/);
    assert.match(snapshots.zone.prices, /€0\.25\/kWh/);
    assert.equal(snapshots.zone.builds, 1);
    assert.deepEqual(snapshots.unchanged, snapshots.zone);
    assert.equal(snapshots.changed.builds, 2);
    assert.doesNotMatch(snapshots.changed.prices, /£0\.25|€0\.25/);
    assert.deepEqual(snapshots.sameCurrency, snapshots.changed);
    assert.match(snapshots.verified.prices, /£0\.25\/kWh/);
    assert.equal(snapshots.verified.builds, 3);
    assert.doesNotMatch(snapshots.legacy.prices, /£0\.25|€0\.25/);
    assert.doesNotMatch(snapshots.partial.prices, /£0\.25|€0\.25/);
    // A verified planning hour is not a verified active provider interval.
    assert.doesNotMatch(snapshots.dynamic.prices, /£0\.25|€0\.25/);
    assert.match(snapshots.scalar.prices, /£0\.00\/kWh/);
    assert.equal(snapshots.scalarChart, null);
    assert.deepEqual(errors, []);
  } finally { await b.close(); }
})().catch(err => { console.error(err); process.exit(1); });
"""


@pytest.mark.skipif(not shutil.which("node") or not _playwright(), reason="Playwright unavailable")
def test_planner_redraws_when_home_assistant_config_changes():
    result = subprocess.run(
        ["node", "-e", _BROWSER, str(FRONT)],
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(not shutil.which("node"), reason="Node unavailable")
def test_planner_withholds_unconfirmed_fixed_plan_money_without_changing_evidence():
    script = r"""
const assert = require("node:assert/strict"); const fs = require("node:fs");
const path = require("node:path"); global.window = {};
for (const part of ["model", "i18n"]) {
  eval(fs.readFileSync(path.join(process.argv[1], "dcm-planner-" + part + ".js"), "utf8"));
}
const M = window.DaikinPlannerCardParts.model;
const id = "sensor.dcm_plan", ts = Date.UTC(2026, 11, 22, 10) / 1000;
const raw = {start:ts, end:ts+7200, now:ts, ts, price_kind:"fixed",
  price:[{ts,v:0},{ts:ts+3600,v:-0.2}], saving_cost:1,
  actions:[{kind:"preheat",start:ts+3600,end:ts+7200,saving_cost:0}],
  next:{kind:"preheat",start:ts+3600,end:ts+7200,saving_cost:1},
  house:{plan_cost:0,flat_cost:1,saving_cost:1,room_c:21},
  estimates:{heating_cost:0,heat_kwh:1,cop:4},
  rolling:{price_now:-.1,price:[{ts,v:1}],estimates:{heating_cost:2,heat_kwh:5}},
  outlook:{price:[{ts:ts+7200,v:1}],solar:[{kw:2}]}};
const hass = {entities:{[id]:{platform:"daikin_cycle_ml",device_id:"pump",translation_key:"plan"}},
  states:{[id]:{state:"ready",attributes:raw}}, config:{currency:"EUR",time_zone:"UTC"}};
const build = evidence => {
  const snapshot = {...raw, price_evidence:evidence};
  return M.buildModel({...hass,states:{[id]:{...hass.states[id],attributes:snapshot}}},
    {language:"en"}, {clock:ts}).planAttributes;
};
let out = build(undefined);
assert.equal(out.price[0].v,null);
assert.equal(out.rolling.price_now,null);
assert.equal(out.outlook.price[0].v,null);
assert.equal(out.estimates.heating_cost,null);
assert.equal(out.house.plan_cost,null);
assert.equal(out.actions[0].saving_cost,null);
assert.equal(out.outlook.solar[0].kw,2);
assert.equal(out.estimates.heat_kwh,1);
assert.equal(raw.price[0].v,0);
out=build({status:"confirmed",currency:"EUR",verified_price_ts:[ts,ts+3600],cost_status:"confirmed"});
assert.equal(out.price[0].v,0);
assert.equal(out.price[1].v,-.2);
assert.equal(out.estimates.heating_cost,0);
assert.equal(out.rolling.price_now,null); // no separate proof for this child
assert.equal(build({status:"confirmed",currency:"GBP"}).saving_cost,null);
out=build({status:"confirmed",currency:"EUR",verified_price_ts:[ts,ts+3600],cost_status:"unconfirmed"});
assert.equal(out.price[1].v,-.2);
assert.equal(out.saving_cost,null);
const d = {...raw,price_kind:"dynamic",price_evidence:{status:"confirmed",currency:"EUR",
  verified_price_ts:[ts],cost_status:"unconfirmed",current_status:"unconfirmed"}};
const dynamic = M.buildModel({...hass,states:{[id]:{state:"ready",attributes:d}}},{language:"en"},{clock:ts}).planAttributes;
assert.equal(dynamic.price[0].v,0);
assert.equal(dynamic.price[1].v,null);
assert.equal(dynamic.saving_cost,null);
assert.equal(dynamic.rolling.price_now,null);
assert.equal(dynamic.outlook.price[0].v,null);
const legacyDynamic = M.buildModel({...hass,states:{[id]:{state:"ready",attributes:{...raw, price_kind:"dynamic"}}}},
  {language:"en"},{clock:ts}).planAttributes;
assert.equal(legacyDynamic.price[0].v,null);
const saved = M.savingsRows({controllers:[{total:{cost_delta:4,kwh_delta:4},week:{cost_delta:-0.5,kwh_delta:1,currency:"EUR"},
  month:{cost_delta:1,kwh_delta:2,currency:"GBP"},season:{cost_delta:0,kwh_delta:0,currency:"EUR"}}]},hass)[0];
assert.deepEqual(saved.total,{cost:null,kwh:4});
assert.deepEqual(saved.week,{cost:-0.5,kwh:1});
assert.deepEqual(saved.month,{cost:null,kwh:2});
assert.deepEqual(saved.season,{cost:0,kwh:0});
"""
    result = subprocess.run(
        ["node", "-e", script, str(FRONT)], capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stderr



@pytest.mark.skipif(not shutil.which("node"), reason="Node unavailable")
def test_planner_reloaded_sensor_unit_does_not_denormalise_carried_costs():
    script = r"""
const assert = require("node:assert/strict"); const fs = require("node:fs");
const path = require("node:path"); global.window = {};
eval(fs.readFileSync(path.join(process.argv[1], "dcm-planner-model.js"), "utf8"));
const M = window.DaikinPlannerCardParts.model;
const id = "sensor.dcm_heat_cost_total", ids={heat_cost_total:id};
const old={periods:{month:{cost:12,days:2}},yesterday:{day:"2026-12-21",cost:6}};
const create=(currency,tariff,unit=currency)=>({
  config:{currency},states:{[id]:{state:"unknown",attributes:{unit_of_measurement:unit,tariff}}}
});
assert.equal(M.measuredTariff(create("EUR",old),ids),null);
assert.equal(M.measuredTariff(create("GBP",old),ids),null);
const proven={...old,currency:"EUR",currency_status:"confirmed"};
assert.equal(M.measuredTariff(create("EUR",proven),ids),proven);
// New config-entry sensor now advertises GBP; the persisted tariff is EUR.
assert.equal(M.measuredTariff(create("GBP",proven),ids),null);
const current={currency:"GBP",currency_status:"confirmed",periods:{month:{cost:-2,days:1}},
  yesterday:{cost:0}};
assert.equal(M.measuredTariff(create("GBP",current),ids),current);
assert.equal(M.measuredTariff(create("GBP",{...current,currency_status:"unverified"}),ids),null);
assert.equal(M.measuredTariff(create("GBP",current,"EUR"),ids),null);
"""
    result = subprocess.run(
        ["node", "-e", script, str(FRONT)], capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stderr
