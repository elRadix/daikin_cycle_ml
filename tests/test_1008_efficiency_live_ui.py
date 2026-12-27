"""Native Efficiency card: real pointer and keyboard interactions on five plots."""
from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

import pytest

from tests.test_efficiency_native_card import FRONT, ORDER, _case, _playwright

BROWSER = r"""
const assert = require("node:assert/strict"), fs = require("node:fs");
const { chromium } = require("playwright");
const D = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch();
  try {
    for (const [width, dark] of [[390,true],[1000,false]]) {
      const p = await b.newPage({ viewport:{width,height:1100}, colorScheme:dark?"dark":"light", timezoneId:"UTC" });
      p.setDefaultTimeout(5000);
      const errs = []; p.on("pageerror", e => errs.push(e.message));
      await p.setContent('<style>body{margin:0;font:15px sans-serif;background:'+(dark?'#101418':'#f5f7fb')+'}ha-card{display:block}</style>');
      await p.addScriptTag({ content:"customElements.define('ha-card',class extends HTMLElement{connectedCallback(){this.style.background='var(--card-background-color)';}});customElements.define('ha-form',class extends HTMLElement{});" });
      for (const file of D.files) await p.addScriptTag({ content:fs.readFileSync(file,"utf8") });
      await p.evaluate(({c,dark}) => {
        const N = Date.parse(c.now)/1000, S = c.states;
        window.advance = (ms) => { window.browserNow += ms; };
        window.browserNow = N*1000; Date.now = () => window.browserNow;
        const el = document.createElement("daikin-efficiency-card"); el.id = "eff";
        el.style.cssText = dark ? "--card-background-color:#17212b;--primary-text-color:#edf6ff;--secondary-text-color:#a9bccb;--secondary-background-color:#263545;--divider-color:#395065;--primary-color:#5ac8ff"
          : "--card-background-color:#fff;--primary-text-color:#172733;--secondary-text-color:#475866;--secondary-background-color:#edf3fa;--divider-color:#cddbe7;--primary-color:#0068a2";
        document.body.append(el);
        window.calls = [];
        const roles = Object.fromEntries(Object.entries(c.entities).map(([id,e])=>[e.translation_key,id]));
        const hp = roles.thermal_power_live, df = roles.defrost_active;
        const hist = {[hp]:[]};
        for (let i=0;i<240;i++) {
          const ts=N-(240-i)*180;
          const sine=Math.sin(i/15);
          hist[hp].push({lu:ts,s:String(4+sine),a:{lwt_c:33+sine,return_c:27+sine,lw_setpoint_c:34,
            input_power_w:950+50*sine,input_rps:37+2*sine,input_flow_lmin:15,input_dt_k:5.7,
            room_c:20.9+sine/3,room_setpoint_c:21,outdoor_c:6+2*sine,refrigerant_liquid_c:36+sine}});
        }
        hist[df] = [{lu:N-12100,s:"off"},{lu:N-12000,s:"on"},{lu:N-11640,s:"off"},
          {lu:N-5500,s:"unavailable"},{lu:N-5300,s:"on"},{lu:N-5000,s:"off"}];
        el.setConfig({range:"3h"});
        el.hass = {states:S,entities:c.entities,config:{time_zone:"Europe/Brussels"},language:"en",locale:{language:"en"},
          callWS:async req => { window.calls.push(req); return hist; },callService:()=>{throw Error("Read-only timeline called a service");} };
      },{c:D.case,dark});
      const plot = p.locator('[data-live-plot="water"]'), win = () => plot.evaluate(el => [Number(el.dataset.liveFrom),Number(el.dataset.liveTo)]);
      const overview = p.locator('[data-live-plot="overview"]');
      const chartHits = p.locator('svg.chart [data-live-plot]');
      await p.waitForFunction(()=>document.querySelector("#eff")._lastModel?.win?.samples?.length>20);
      assert.equal(await chartHits.count(),5);
      assert.equal(await p.evaluate(()=>window.calls[0].include_start_time_state),false);
      const sync = async () => {
        const spans = await chartHits.evaluateAll(els => els.map(el=>[Number(el.dataset.liveFrom),Number(el.dataset.liveTo)]));
        assert.equal(spans.length,5); assert(spans.every(w=>w[0]===spans[0][0]&&w[1]===spans[0][1]));
        return spans[0];
      };
      assert.equal((await sync())[1]-(await win())[0],10800);
      assert.equal(await plot.evaluate(el=>getComputedStyle(el).touchAction),"pan-y");
      await p.locator('[data-range="1h"]').click();
      let [first,last] = await sync(); assert.equal(last-first,3600);
      await p.locator('[data-act="live-back"]').click();
      assert.equal((await sync())[1],last-3600);
      await p.locator('[data-act="live-forward"]').click();
      await plot.scrollIntoViewIfNeeded();
      let rect = await plot.boundingBox();
      await p.mouse.click(rect.x+rect.width*.55,rect.y+rect.height*.5);
      const picked = await p.evaluate(()=>document.querySelector("#eff")._ui.liveSample);
      assert.equal((Date.parse(D.case.now)/1000-picked)%180,0);
      assert.equal(await p.locator(".live-cursor").count(),5);
      await p.locator('[data-live-plot="comfort"]').press("ArrowLeft");
      assert.equal(await p.evaluate(()=>document.querySelector("#eff")._ui.liveSample),picked-180);
      await plot.scrollIntoViewIfNeeded(); rect=await plot.boundingBox();
      const before = (await win())[1];
      await p.mouse.move(rect.x+rect.width*.25,rect.y+20); await p.mouse.down();
      await p.mouse.move(rect.x+rect.width*.6,rect.y+21,{steps:5}); await p.mouse.up();
      assert((await sync())[1] < before-1000);
      assert.equal(await p.evaluate(()=>document.querySelector("#eff")._ui.liveSample),null);
      await p.evaluate(()=>advance(600));
      // A touch-oriented vertical gesture and cancellation never shift the axis.
      const fixed = await win();
      await plot.dispatchEvent("pointerdown",{pointerId:55,pointerType:"touch",isPrimary:true,clientX:40,clientY:100});
      await plot.dispatchEvent("pointermove",{pointerId:55,pointerType:"touch",isPrimary:true,clientX:40,clientY:140});
      await plot.dispatchEvent("pointercancel",{pointerId:55,pointerType:"touch",isPrimary:true,clientX:40,clientY:140});
      assert.deepEqual(await win(),fixed);
      await overview.scrollIntoViewIfNeeded(); rect=await overview.boundingBox();
      await p.mouse.move(rect.x+rect.width*.75,rect.y+12); await p.mouse.down();
      await p.mouse.move(rect.x+rect.width*.60,rect.y+12,{steps:5}); await p.mouse.up();
      assert((await sync())[1] < fixed[1]-2000);
      await p.locator(".live-events summary").click();
      assert.equal(await p.locator('[data-act="live-event"]').count(),1);
      await p.locator('[data-act="live-event"]').click();
      if (dark) await p.setViewportSize({width:320,height:1100});
      const contrast = await p.locator('[data-live-plot="liquid"]').evaluate(hit => {
        const chart = hit.closest("svg");
        const line = chart.querySelector("path.ln");
        const eventBand = chart.querySelector('rect[data-band]');
        const rgb = color => color.match(/\d+(?:\.\d+)?/g).map(Number);
        const lum = color => color.reduce((sum, channel, i) => {
          const s = channel / 255;
          return sum + [.2126,.7152,.0722][i] * (s <= .04045 ? s / 12.92 : ((s + .055) / 1.055) ** 2.4);
        }, 0);
        const ratio = (a,b) => (Math.max(lum(a),lum(b))+.05)/(Math.min(lum(a),lum(b))+.05);
        const surface = rgb(getComputedStyle(chart.getRootNode().querySelector("ha-card")).backgroundColor);
        const band = getComputedStyle(eventBand);
        const highlight = rgb(band.fill).map((c,i) => c * Number(band.opacity) + surface[i] * (1-Number(band.opacity)));
        const stroke = rgb(getComputedStyle(line).stroke);
        return {normal:ratio(stroke,surface),event:ratio(stroke,highlight),
          solid: getComputedStyle(line).strokeDasharray === "none",
          threshold:!!chart.querySelector('line[stroke-dasharray="5 3"]')};
      });
      assert(contrast.normal >= 3 && contrast.event >= 3, JSON.stringify(contrast));
      assert(contrast.solid && contrast.threshold, "measured line and reference keep different patterns");
      if (dark) {
        await p.screenshot({path:D.dir+"/liquid-320-contrast.png",fullPage:true});
        await p.setViewportSize({width,height:1100});
      }
      const comfort = p.locator('svg[aria-label="Comfort"]');
      assert.equal(await comfort.count(),1);
      const effectiveStats = await p.locator(".stats td").first().evaluate(el => getComputedStyle(el).color);
      assert.equal(effectiveStats,dark?"rgb(237, 246, 255)":"rgb(23, 39, 51)");
      const zoom = await sync(), event = Date.parse(D.case.now)/1000-12000;
      assert.equal(zoom[1]-zoom[0],1800); assert(zoom[0]<=event&&event<=zoom[1]);
      await p.screenshot({path:D.dir+"/live-"+width+"-event.png",fullPage:true});
      // A newer event must not silently retarget a keyboard-focused row.
      const eventList = p.locator(".live-events");
      const eventRows = eventList.locator('[data-act="live-event"]');
      await p.waitForFunction(()=>document.querySelector("#eff")._ui.open["live-events"]===true);
      const focusedKey = await eventRows.first().getAttribute("data-key");
      await eventRows.first().focus();
      const focusedEvent = () => p.evaluate(() => {
        const node = document.querySelector("#eff").shadowRoot.activeElement;
        return node?.dataset.key || node?.localName;
      });
      assert.equal(await focusedEvent(),focusedKey);
      await p.evaluate(now => {
        const card = document.querySelector("#eff");
        card._buf.spans.defrost_active.push({t:now-2500,on:true},{t:now-2400,on:false});
        card._sig = null; card._draw();
      }, Date.parse(D.case.now)/1000);
      assert.equal(await eventRows.count(),2);
      assert.notEqual(await eventRows.first().getAttribute("data-key"),focusedKey);
      assert.equal(await focusedEvent(),focusedKey);
      assert.equal(await eventRows.nth(1).getAttribute("aria-pressed"),"true");
      assert.deepEqual(await win(),zoom);
      await p.evaluate(start => {
        const card = document.querySelector("#eff");
        card._buf.spans.defrost_active = card._buf.spans.defrost_active.filter(event=>event.t!==start);
        card._sig = null; card._draw();
      }, event);
      assert.equal(await eventRows.count(),1);
      assert.equal(await focusedEvent(),"summary");
      assert(await eventList.locator("summary").evaluate(el=>el.getRootNode().activeElement===el));
      assert.deepEqual(await win(),zoom);
      await p.locator('[data-act="live-now"]').click();
      assert.equal((await sync())[1],Date.parse(D.case.now)/1000+.6);
      assert.equal(await p.locator('[data-act="live-now"]').isDisabled(),true);
      assert(await p.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth));
      await p.screenshot({path:D.dir+"/live-"+width+"-timeline.png",fullPage:true});
      await p.locator('[data-tab="curve"]').click();
      const pane = p.locator(".cwrap").first();
      const popup = pane.locator(".pop");
      assert.equal(await popup.count(),0);          // #1572: closed until a dot is chosen
      await p.locator('.pt[data-key="now"]').press("Enter");
      assert.equal(await popup.count(),1);
      await popup.getByRole("button",{name:"Close point details"}).press("Enter");
      const measured = p.locator('.pt[data-key^="r"]').first();
      assert(await measured.count());
      // Even if a live dot overlaps a stored point, the stored point
      // remains reachable individually with the keyboard.
      const key = await measured.getAttribute("data-key");
      await measured.press("Enter");
      assert.equal(await popup.getAttribute("data-key"),key);
      assert(await measured.evaluate(el=>el.getRootNode().activeElement===el));
      assert.match(await popup.innerText(), /Heating hour|Hourly summary/);
      const frame = await pane.boundingBox(), detail = await popup.boundingBox();
      assert(detail.x >= frame.x-1 && detail.x+detail.width <= frame.x+frame.width+1);
      await p.screenshot({path:D.dir+"/curve-"+width+"-point.png",fullPage:true,animations:"disabled"});
      await popup.getByRole("button",{name:"Close point details"}).press("Enter");
      assert.equal(await p.locator(".pop").count(),0);
      await p.locator('[data-tab="live"]').click();
      await plot.focus();
      // This chart becomes empty, but other plots keep their measurements.
      await p.evaluate(() => {
        const card = document.querySelector("#eff");
        window.liveBeforeEmpty = card._buf.samples;
        card._buf.samples = card._buf.samples.map(sample=>({...sample,lwt:null,ret:null,sp:null}));
        card._ui.adv = true; // keep the now-empty optional liquid plot visible
        card._sig = null; card._draw();
      });
      assert.equal(await plot.getAttribute("tabindex"),null);
      assert.equal(await plot.getAttribute("role"),null);
      assert.equal(await plot.getAttribute("data-act"),null);
      assert.equal(await plot.getAttribute("aria-label"),null);
      assert.equal(await plot.getAttribute("aria-keyshortcuts"),null);
      const consumesSpace = await plot.evaluate(el => !el.dispatchEvent(
        new KeyboardEvent("keydown",{key:" ",bubbles:true,cancelable:true,composed:true})
      ));
      assert.equal(consumesSpace,false);
      assert.equal(await p.evaluate(()=>document.querySelector("#eff")._ui.liveSample),null);
      const compressor = p.locator('[data-live-plot="compressor"]');
      assert.equal(await compressor.getAttribute("role"),"button");
      assert.equal(await compressor.getAttribute("tabindex"),"0");
      assert.equal(await p.locator('[data-live-plot="liquid"]').getAttribute("role"),null);
      await p.locator(".live-events summary").focus();
      let firstPlot;
      for(let k=0;k<8&&!firstPlot;k++){
        await p.keyboard.press("Tab");
        firstPlot = await p.evaluate(()=>document.querySelector("#eff").shadowRoot.activeElement?.dataset.livePlot);
      }
      assert.equal(firstPlot,"compressor");
      await p.keyboard.press("Enter");
      assert(Number.isFinite(await p.evaluate(()=>document.querySelector("#eff")._ui.liveSample)));
      await p.locator('[data-act="live-now"]').click();
      const beforeEmptyDrag = (await win())[1];
      await plot.scrollIntoViewIfNeeded();
      rect = await plot.boundingBox();
      await p.mouse.move(rect.x+rect.width*.25,rect.y+20); await p.mouse.down();
      await p.mouse.move(rect.x+rect.width*.6,rect.y+21,{steps:5}); await p.mouse.up();
      assert((await sync())[1] < beforeEmptyDrag-100);
      await p.locator('[data-act="live-now"]').click();
      await p.evaluate(() => {
        const card = document.querySelector("#eff");
        card._buf.samples = window.liveBeforeEmpty;
        card._sig = null; card._draw();
      });
      // A click in missing history must not freeze the window on a distant reading.
      await p.evaluate(()=>advance(500));  // finish the earlier drag's click-suppression period
      await p.locator('[data-tab="live"]').click();
      const epoch = Date.parse(D.case.now)/1000;
      await p.evaluate(epoch => {
        const card = document.querySelector("#eff");
        card._buf.samples = card._buf.samples.filter(sample => [1620,1440,360,180].includes(epoch-sample.t));
        card._sig = null;
        card._draw();
      }, epoch);
      await p.locator('[data-range="30m"]').click();
      const pickedAt = () => p.evaluate(()=>document.querySelector("#eff")._ui.liveSample);
      const clickAt = async (target) => {
        await plot.scrollIntoViewIfNeeded();
        const [from,to] = await win(), area = await plot.boundingBox();
        await p.mouse.click(area.x+area.width*(target-from)/(to-from),area.y+area.height/2);
      };
      await clickAt(epoch-900);
      assert.equal(await pickedAt(),null);
      assert.equal(await p.locator('[data-act="live-now"]').isDisabled(),true);
      await clickAt(epoch-1440);
      assert.equal(await pickedAt(),epoch-1440);
      assert.equal(await p.locator(".live-cursor").count(),5);
      const inspected = await win();
      await clickAt(epoch-900);
      assert.equal(await pickedAt(),epoch-1440);
      assert.deepEqual(await win(),inspected);
      await plot.press("ArrowRight");
      assert.equal(await pickedAt(),epoch-360);
      await plot.press("ArrowLeft");
      assert.equal(await pickedAt(),epoch-1440);
      await p.locator('[data-act="live-now"]').click();
      await plot.press("Enter");
      assert.equal(await pickedAt(),epoch-180);
      if (width === 390) {
        // At a narrow 24h scale, one CSS pixel can represent several
        // minutes. A tap inside the drawn singleton must still hit it.
        await p.setViewportSize({width:320,height:1100});
        await p.locator('[data-act="live-now"]').click();
        await p.locator('[data-range="24h"]').click();
        const [dayFrom,dayTo] = await win();
        const isolated = dayFrom + (dayTo-dayFrom)*.4;
        await p.evaluate(ts => {
          const card = document.querySelector("#eff");
          card._buf.samples = [{...card._buf.samples[0], t:ts}];
          card._sig = null; card._draw();
        }, isolated);
        await clickAt(dayFrom + (dayTo-dayFrom)*.65);
        assert.equal(await pickedAt(),null);
        assert.equal(await p.locator('[data-act="live-now"]').isDisabled(),true);
        await plot.scrollIntoViewIfNeeded();
        const d = await plot.locator("..").locator("circle").last().boundingBox();
        const x = Math.ceil(d.x+d.width/2+.9);
        await p.mouse.click(x,d.y+d.height/2);
        assert.equal(await pickedAt(),isolated);
      }
      // Switching authenticated caller or owner with identical entity IDs must
      // discard old history and read the Recorder again in the new context.
      await p.evaluate(()=>{
        const el=document.querySelector('#eff'), h=el.hass;
        window.oldGeneration=el._historyGeneration;
        el.hass={...h,user:{id:'guest',is_admin:false},callWS:req=>{
          window.calls.push(req);return new Promise(resolve=>window.finishGuest=resolve);
        }};
      });
      assert.equal(await p.evaluate(()=>document.querySelector('#eff')._historyGeneration),await p.evaluate(()=>window.oldGeneration+1));
      assert.ok(await p.evaluate(()=>document.querySelector('#eff')._buf.samples.length<=1),'old cached samples must be removed immediately');
      await p.evaluate(()=>{
        const el=document.querySelector('#eff'), h=el.hass;
        window.guestGeneration=el._historyGeneration;
        el.hass={...h,entities:Object.fromEntries(Object.entries(h.entities).map(([id,e])=>[id,{...e,config_entry_id:'another-entry'}])),
          callWS:req=>{window.calls.push(req);return Promise.resolve({})}};
        if(window.finishGuest)window.finishGuest({});
      });
      assert.equal(await p.evaluate(()=>document.querySelector('#eff')._historyGeneration),await p.evaluate(()=>window.guestGeneration+1));
      assert.ok(await p.evaluate(()=>document.querySelector('#eff')._buf.samples.length<=1));
      assert.deepEqual(errs,[]);
      await p.close();
    }
  } finally { await b.close(); }
})().catch(err=>{console.error(err);process.exit(1);});
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_every_live_plot_selects_and_moves_the_same_window():
    shots = Path(tempfile.gettempdir()) / "1008-efficiency-live-real"
    shots.mkdir(exist_ok=True)
    proc = subprocess.run(
        ["node", "-e", BROWSER],
        input=json.dumps({"files": [str(FRONT / f) for f in ORDER], "case": _case(), "dir": str(shots)}),
        capture_output=True, text=True, timeout=110, check=False,
    )
    assert proc.returncode == 0, proc.stderr
