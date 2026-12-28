"""Native regressions for #1025, #1051 and #1052. No HA write services."""

import json
import shutil
import subprocess

import pytest

from tests.test_652_planner_card import FILES, FRONT
from tests.test_1006_planner_control_parity import _control_home
from tests.test_native_cards_responsive import _playwright

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="Node required")


def run(script):
    fixture, files = _control_home()
    data = {
        "fixture": fixture,
        "inventory": files,
        "scripts": [str(FRONT / f) for f in ["dcm-blueprint-manager.js", *FILES]],
    }
    proc = subprocess.run(
        ["node", "-e", script],
        input=json.dumps(data),
        text=True,
        capture_output=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


NODE = r"""
const assert = require("node:assert/strict"), fs = require("fs");
const D = JSON.parse(fs.readFileSync(0,"utf8"));
global.window = global;
for (const f of D.scripts.filter((f) => !f.endsWith("daikin-planner-card.js"))) require(f);
const P = DaikinPlannerCardParts;
function inspect(iso, hours, i, extra, language="en") {
  const start = Date.parse(iso)/1000, now = start+i*3600+600;
  const price = Array.from({length:hours}, (_,j)=>({ts:start+j*3600,v:j/100}));
  const attrs = {start,end:start+hours*3600,day:iso.slice(0,10),ts:now,now,price,actions:[],...extra(price[i].ts)};
  const hass = structuredClone(D.fixture);
  hass.config = {time_zone:"Europe/Brussels",currency:"EUR"};
  hass.language = language;
  hass.states["sensor.daikin_cycle_ml_plan"].attributes = attrs;
  const original = structuredClone(attrs);
  const ui = {tab:"plan",hour:i,clock:now};
  const m = P.model.buildModel(hass,{},ui);
  P.plan.prepare(m,attrs,ui);
  const box = P.render.hourBox(m), html = P.plan.render(m);
  const detail = html.match(/class="plan-hour">([\s\S]*?)<\/div>/)[1];
  assert.equal(m.planHour.ts, price[i].ts);
  assert.match(html,new RegExp('value="'+i+'" selected'));
  assert.deepEqual(attrs,original);
  return {box,detail,title:m.hour.title,rows:m.hour.rows.flat().join(" ")};
}
"""


def test_hour_sources():
    run(
        NODE
        + r"""
const hour = (extra,lang) => inspect("2026-12-13T23:00:00Z",24,12,extra,lang);
const mixed = ts => ({
  tank:[{ts:ts+60,v:40},{ts:ts+20,v:39},{ts:ts+3600,v:70}],
  tank_plan:[{ts:ts+1800,v:53}], solar:[{ts,kw:0}],
  input_freshness:{pv:{status:"cached",cached_hours:1,covered_until_ts:ts+3600}}
});
const both = hour(mixed);
for (const view of [both.box,both.detail]) {
  assert.match(view,/40.0 °C/); assert.match(view,/53.0 °C/);
  assert.match(view,/measured/i); assert.match(view,/forecast/i);
  assert.match(view,/saved|cached/i); assert.match(view,/0.0 kW/);
  assert.doesNotMatch(view,/70.0 °C|39.0 °C|undefined/);
}
for (const lang of ["nl","fr","it"]) {
  const h = hour(mixed,lang);
  assert.ok(h.rows.includes(P.i18n[lang].src.measured));
  assert.ok(h.rows.includes(P.i18n[lang].src.forecast));
}
const partial = hour(ts=>({solar:[{ts,kw:2}],input_freshness:{pv:{status:"partial",cached_hours:1}}}));
for (const view of [partial.box,partial.detail]) {
  assert.match(view,/forecast/i);
  assert.ok(view.includes(P.i18n.en.inputFreshness.partlyCached));
  assert.doesNotMatch(view,/measured/i);
}
const actual = hour(ts=>({tank:[{ts,v:43}]})).rows;
assert.match(actual,/measured/i); assert.doesNotMatch(actual,/forecast/i);
const future = hour(ts=>({tank_plan:[{ts,v:42}],solar:[{ts,kw:3}]})).rows;
assert.match(future,/forecast/); assert.doesNotMatch(future,/measured/);
assert.match(future,/3.0 kW/);
const empty = hour(ts=>({solar:[{ts:ts+3600,kw:5}]})).rows;
assert.doesNotMatch(empty,/Tank|Solar|kW\b/);
"""
    )


def test_dst_hour_windows():
    run(
        NODE
        + r"""
const fall = i => inspect("2026-10-24T22:00:00Z",25,i,ts=>{
  const first = ts-(i-2)*3600;
  return {tank:[{ts:first+60,v:41},{ts:first+3600,v:42}],
    tank_plan:[{ts:first+1800,v:51},{ts:first+5400,v:52}],
    solar:[{ts:first,kw:1},{ts:first+3600,kw:2}]};
});
const a=fall(2), b=fall(3);
assert.equal(a.title,"02:00 UTC+2\u201302:00 UTC+1");
assert.equal(b.title,"02:00 UTC+1\u201303:00 UTC+1");
for (const h of [a,b]) assert.ok(h.detail.includes(h.title));
assert.match(a.rows,/41.0 °C/); assert.match(a.rows,/51.0 °C/); assert.match(a.rows,/1.0 kW/);
assert.doesNotMatch(a.rows,/42.0 °C|52.0 °C/);
assert.match(b.rows,/42.0 °C/); assert.match(b.rows,/52.0 °C/); assert.match(b.rows,/2.0 kW/);
assert.doesNotMatch(b.rows,/41.0 °C|51.0 °C/);
assert.equal(inspect("2026-03-28T23:00:00Z",23,1,()=>({})).title,"01:00 UTC+1\u201303:00 UTC+2");
assert.equal(inspect("2026-12-13T23:00:00Z",24,12,()=>({})).title,"12:00\u201313:00");
"""
    )


@pytest.mark.skipif(not _playwright(), reason="Playwright unavailable")
def test_inventory_navigation_and_retry():
    run(r"""
const assert=require("node:assert/strict"), {chromium}=require("playwright"), fs=require("fs");
const D=JSON.parse(fs.readFileSync(0,"utf8"));
(async()=>{
 const browser=await chromium.launch();
 try {
  const page=await browser.newPage({viewport:{width:320,height:820}});
  const errors=[];page.on("pageerror",e=>errors.push(e.message));
  await page.setContent('<body style="margin:0"></body>');
  await page.addScriptTag({content:"customElements.define('ha-card',class extends HTMLElement {})"});
  for(const path of D.scripts) await page.addScriptTag({content:fs.readFileSync(path,"utf8")});
  const result=await page.evaluate(async D=>{
    for(const s of Object.values(D.fixture.states)) delete s.attributes.native_control;      // without built-in control the old list stays
    const el=document.createElement("daikin-planner-card"), reads=[], writes=[], pending=[];
    el.setConfig({default_tab:"control"}); document.body.append(el);
    const hass={...D.fixture,language:"en",user:{id:"a",is_admin:true},callService(...args){writes.push(args)},
      async callWS(msg) {
        if(msg.type!=="blueprint/list") return {};
        reads.push(msg.domain);
        if(reads.length===1) throw Error("offline");
        if(reads.length===2) return D.inventory;
        return new Promise(resolve=>pending.push(resolve));
      }};
    const q=s=>el.shadowRoot.querySelector(s), tab=t=>q('.tab[data-tab="'+t+'"]').click();
    const settle=()=>new Promise(r=>setTimeout(r,60));
    el.hass=hass;await settle();
    tab("today");el.hass={...hass};await settle();
    const hidden=reads.length;
    tab("control");await settle();
    const restored=q(".pc-update-panel .pc-versions").textContent;
    tab("today");tab("control");await settle();
    const cached=reads.length;
    function select(id) {
      const h={...hass,entities:structuredClone(hass.entities)};
      h.entities["sensor.daikin_cycle_ml_cycle_state"].config_entry_id=id;
      el.hass=h; el._draw(true);
    }
    select("two");await settle();
    pending.shift()(null);await settle();
    const retry=q("[data-pc-retry]");
    if(!retry) return {hidden,restored,cached,noRetry:true};
    retry.click();retry.click();await settle();
    const overlap=pending.length, late=pending.shift();
    select("three");await settle();
    pending.shift()(D.inventory);await settle();
    late({});await settle();
    return {hidden,restored,cached,overlap,reads,writes,current:q(".pc-update-panel .pc-versions").textContent};
  },D);
  assert.deepEqual(errors,[]);
  assert.equal(result.hidden,1);assert.match(result.restored,/1\.5\.0/);assert.equal(result.cached,2);
  assert.ok(!result.noRetry,"No manual inventory retry");
  assert.equal(result.overlap,1);assert.equal(result.reads.length,5);
  assert.deepEqual(result.writes,[]);assert.equal(result.current,result.restored);
 } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exit(1)});
""")


def test_partial_inventory():
    run(
        NODE
        + r"""
(async () => {
  const reads = [], hass = {...D.fixture,user:{id:"a",is_admin:true},async callWS(msg) {
    assert.equal(msg.type,"blueprint/list");
    reads.push(msg.domain);
    if(msg.domain==="script" && reads.length===2) throw Error("offline");
    return msg.domain==="script" ? {} : D.inventory;
  }};
  for(const s of Object.values(D.fixture.states)) delete s.attributes.native_control;      // without built-in control the old list stays
  const m = P.model.buildModel(hass,{}, {tab:"control"});
  m.control.attributes.blueprint_catalog.example = {domain:"script"};
  const card = {_m:m,_hass:hass,_draw(){P.control.sync(card,m,"pump")}};
  const settle=()=>new Promise(resolve=>setImmediate(resolve));
  card._draw(); await settle();
  assert.equal(card._pc.inventory.status,"partial");
  card._draw(); await settle();
  m.tab="today"; card._draw(); await settle();
  assert.deepEqual(reads,["automation","script"]);
  m.tab="control"; card._draw(); card._draw(); await settle();
  assert.equal(card._pc.inventory.status,"ready");
  assert.deepEqual(reads,["automation","script","script"]);
  hass.user.is_admin=false;
  card._draw(); await settle();
  assert.equal(card._pc.inventory,null);
  assert.equal(reads.length,3);
})().catch(e=>{console.error(e);process.exit(1)});
"""
    )
