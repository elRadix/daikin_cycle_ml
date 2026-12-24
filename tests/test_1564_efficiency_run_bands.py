"""#1564: a run in progress is coloured on every Live graph and named in the comments.

Prod 1, 23 December 2026: dhw_active went on at 11:01:53 and stayed on. The
recorder had that one point, so at 12:05 the card drew no band.
"""
from __future__ import annotations

import json
import re
import subprocess

import pytest

from tests.test_efficiency_native_card import FRONT, ORDER, _case, _playwright

BROWSER = r"""
const assert = require("node:assert/strict"), fs = require("node:fs");
const { chromium } = require("playwright");
const D = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch(), out = {};
  try {
    for (const mode of ["dhw","stale","heating"]) {
      const p = await b.newPage({ viewport:{width:480,height:1100}, timezoneId:"UTC" });
      const errs = []; p.on("pageerror", e => errs.push(e.message));
      await p.setContent('<style>body{margin:0;font:15px sans-serif}ha-card{display:block}</style>');
      for (const f of D.files) await p.addScriptTag({ content:fs.readFileSync(f,"utf8") });
      out[mode] = await p.evaluate(async ({c,lang,mode}) => {
        const N = Date.parse(c.now)/1000, S = structuredClone(c.states); Date.now = () => N*1000;
        const roles = Object.fromEntries(Object.entries(c.entities).map(([id,e])=>[e.translation_key,id]));
        const at = N-3787, hot = mode !== "heating", hist = {[roles.thermal_power_live]:[]};
        for (let i=360;i>0;i--) {
          const t = N-i*30, dhw = hot && t > at, half = v => Math.round(v*2)/2;
          const lwt = dhw ? (t-at < 300 ? 26.5 : 26.5+(t-at-300)/190) : 30+Math.min(1,(360-i)/200);
          hist[roles.thermal_power_live].push({lu:t,s:"4.1",a:{lwt_c:Math.round(lwt*10)/10,return_c:half(lwt-4.6),lw_setpoint_c:31.1,
            input_power_w:900+(dhw?600:0)+i%7*8,input_rps:dhw?58:31+i%3,input_flow_lmin:dhw?17.5+i%4*.2:14+i%4*.2,input_dt_k:4.6,
            room_c:20.4,room_setpoint_c:21,outdoor_c:3.5,refrigerant_liquid_c:lwt-2}});
        }
        const iso = t => new Date(t*1000).toISOString();
        const set = (role,state,t) => { S[roles[role]] = {...S[roles[role]],entity_id:roles[role],state,last_changed:iso(t),last_updated:iso(t),attributes:S[roles[role]]?.attributes||{}}; };
        hist[roles.dhw_active] = [{lu:N-6576,s:"off"}].concat(hot ? [{lu:at,s:"on"}] : []);
        set("dhw_active",hot?"on":"off",hot?at:N-6576); set("compressor_running","on",N-6576);
        set("defrost_active","off",N-6576); set("buh_active","off",N-6576); set("source_stale",mode==="stale"?"on":"off",N-10);
        S[roles.current_cycle].state = hot ? "dhw" : "heating";
        const live = S[roles.thermal_power_live];
        Object.assign(live,{last_changed:iso(N-5),last_updated:iso(N-5),state:"4.1"});
        Object.assign(live.attributes,hist[roles.thermal_power_live].at(-1).a,{input_operation_mode:hot?"dhw":"heating",hydraulics_source_unavailable:false,unavailable_hydraulic_inputs:[]});
        const el = document.body.appendChild(document.createElement("daikin-efficiency-card"));
        el.setConfig({range:"3h",language:lang});
        el.hass = {states:S,entities:c.entities,config:{time_zone:"UTC"},language:lang,locale:{language:lang},callWS:async()=>hist};
        await new Promise(r=>setTimeout(r,120));
        const charts = [...el.shadowRoot.querySelectorAll("svg.chart")].filter(x=>x.querySelector("[data-live-plot]"));
        return {charts:charts.map(x=>{ const hit=x.querySelector("[data-live-plot]"), band=x.querySelector('[data-band="dhw_active"]');
            const n=(e,k)=>Number(e.getAttribute(k));
            return {name:hit.dataset.livePlot,from:band&&(n(band,"x")-n(hit,"x"))/n(hit,"width"),end:band&&(n(band,"x")+n(band,"width")-n(hit,"x"))/n(hit,"width"),
              lines:x.querySelectorAll("path.ln").length,bad:[...x.querySelectorAll("path")].some(q=>/NaN|Infinity/.test(q.getAttribute("d")))}; }),
          words:[...el.shadowRoot.querySelectorAll(".vd")].map(x=>x.textContent)};
      },{c:D.case,lang:D.lang,mode});
      assert.deepEqual(errs,[]);
      if (D.shot) await p.screenshot({path:D.shot+"/eff_"+D.lang+"_"+mode+".png",fullPage:true});
      await p.close();
    }
  } finally { await b.close(); }
  process.stdout.write(JSON.stringify(out));
})().catch(e=>{console.error(e);process.exit(1)});
"""

SAYS = {"en": "Hot water run", "nl": "Warmwaterrun", "fr": "Cycle eau chaude", "it": "Ciclo acqua calda", "de": "Warmwasserbereitung"}


def render(lang, shot=""):
    done = subprocess.run(["node", "-e", BROWSER], text=True, capture_output=True, timeout=90,
                          input=json.dumps(dict(case=_case(), lang=lang, shot=shot, files=[str(FRONT / f) for f in ORDER])))
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
@pytest.mark.parametrize("lang", SAYS)
def test_the_run_in_progress(lang):
    out = render(lang)
    charts = out["dhw"]["charts"]
    assert {"water", "compressor", "hydraulics", "comfort"} <= {c["name"] for c in charts}
    for chart in charts:
        assert chart["from"] == pytest.approx(1 - 3787 / 10800, abs=.01), chart     # 11:01:53
        assert chart["end"] == pytest.approx(1, abs=.01), chart                       # up to now
        assert chart["lines"] and not chart["bad"], chart
    said = [w for w in out["dhw"]["words"] if SAYS[lang] in w]
    assert len(said) >= 5, out["dhw"]["words"]
    assert not [w for w in out["dhw"]["words"] if re.search(r"\{\w+\}", w)]
    # Unknown is not coloured, and heating has no band.
    assert all(c["end"] is None for mode in ("stale", "heating") for c in out[mode]["charts"])
    assert not [w for w in out["heating"]["words"] if SAYS[lang] in w]


def test_the_curve_keeps_the_ends_and_never_overshoots():
    js = r"""
const a=require("node:assert/strict");require(process.argv[1]);const W=globalThis.DaikinEfficiencyCardParts.liveWindow;
const run=[...Array(360)].map((_,i)=>({t:i*30,v:i<180?31:26}));
const s=W.smooth(run,p=>p.v,10800);
a.deepEqual(s[0],[0,31]);a.deepEqual(s.at(-1),[359*30,26]);
a(s.length<130&&s.every(([t,v],i)=>v>=26&&v<=31&&(!i||t>s[i-1][0])));
a(s.filter(([,v])=>v>26.01&&v<30.99).length<=3);                       // a sudden drop stays a drop
const n=W.curve([[0,0],[10,10],[20,10],[30,0]]).match(/-?[\d.]+/g).map(Number);
a(n.every(v=>v>=0&&v<=30));a(n.filter((_,i)=>i%2).every(y=>y<=10));
a.equal(W.curve([[0,1],[2,3]]),"M0.0,1.0L2.0,3.0");
"""
    subprocess.run(["node", "-e", js, str(FRONT / "dcm-efficiency-live-window.js")], check=True, timeout=30)
