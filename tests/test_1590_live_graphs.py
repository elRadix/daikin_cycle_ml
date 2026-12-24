"""#1590: the Live graphs go on after a restart, reach now, and can hide a line.

The rows are what the recorder of a real home has around a restart of Home
Assistant (20:14 to 20:18) and a reload of the integration (20:37:52).
"""
from __future__ import annotations

import json
import subprocess

import pytest

from tests.test_efficiency_native_card import FRONT, ORDER, _case, _playwright

MODULE = str(FRONT / "dcm-efficiency-live-window.js")
KEYS = ["lwt_c", "return_c", "lw_setpoint_c", "input_rps", "input_power_w", "input_flow_lmin", "input_dt_k", "room_c"]
NONE = [None] * 7
ROWS = [(0, "5.39", [29.1, 25.5, 28.5, 41, 1365.83, 22.1, 3.6, 21.5]), (30, "5.39", [29.1, 25.5, 28.5, 41, 1315.53, 22.1, 3.6, 21.5]),
        (60, "5.65", [29.9, 26, 28.5, 41, 1304.2, 21.9, 3.9, 21.5]), (90, "5.65", [29.9, 26, 28.5, 41, 1288.11, 21.9, 3.9, 21.5]),
        (122, "5.03", [30.8, 26.5, 28.5, 39, 1179.92, 17.6, 4.3, 21.5]), (315, "unknown", [*NONE, 21.5]),
        (347, "6.87", [32.1, 26.5, 28.5, 36, 1025.98, 17.6, 5.6, 21.5]), (377, "6.65", [31.8, 26.5, 28.5, 34, 1024.93, 18, 5.3, 21.5]),
        *[(400 + 60 * i, "4.0", [31 - i * .1, 26.4, 28.5, 25, 700 - i, 18, 4.6, 21.6]) for i in range(16)],
        (1518, "0.0", [29.5, 25.5, 28.5, 0, 21.48, 0, 4, 21.7]), (1539, "unavailable", None),
        (1554, "0.0", [29.5, 25.5, 28.5, 0, 21.57, 0, 4, 21.7]), (1584, "0.0", [29.5, 25.5, 28.5, 0, 21.67, 0, 4, 21.7])]
END = ROWS[-1][0] + 120        # "now", two minutes after the last row

BROWSER = r"""
const assert = require("node:assert/strict"), fs = require("node:fs");
const { chromium } = require("playwright");
const D = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch(), out = {};
  try {
    for (const lang of D.langs) {
      const p = await b.newPage({ viewport:{width:480,height:1100}, timezoneId:"UTC", deviceScaleFactor:D.shot ? 2 : 1 });
      const errs = []; p.on("pageerror", e => errs.push(e.message));
      await p.setContent('<style>body{margin:0;font:15px sans-serif}ha-card{display:block}</style>');
      for (const f of D.files) await p.addScriptTag({ content:fs.readFileSync(f,"utf8") });
      await p.evaluate(async ({c,lang,rows,keys,end,broken}) => {
        const N = Date.parse(c.now)/1000, S = structuredClone(c.states), T0 = N-end; Date.now = () => N*1000;
        const roles = Object.fromEntries(Object.entries(c.entities).map(([id,e])=>[e.translation_key,id]));
        const iso = t => new Date(t*1000).toISOString();
        const hist = {[roles.thermal_power_live]:rows.map(([t,s,v]) => ({lu:T0+t,s,a:v ? {...Object.fromEntries(keys.map((k,i)=>[k,v[i]])),outdoor_c:s==="unknown"?null:9.9} : {}}))};
        const put = (role,changes) => { hist[roles[role]] = changes.map(([t,s])=>({lu:T0+t,s})); const [t,s] = changes.at(-1);
          S[roles[role]] = {...S[roles[role]],entity_id:roles[role],state:s,last_changed:iso(T0+t),last_updated:iso(T0+t),attributes:S[roles[role]]?.attributes||{}}; };
        put("dhw_active",[[-9000,"off"],[60,"on"],[315,"unavailable"],[347,"on"],[900,"off"]]);
        put("compressor_running",[[-9000,"on"],[1100,"off"]]); put("defrost_active",[[-9000,"off"]]); put("buh_active",[[-9000,"off"]]); put("source_stale",[[-9000,"off"]]);
        const last = hist[roles.thermal_power_live].at(-1), live = S[roles.thermal_power_live];
        Object.assign(live,{state:broken?"unavailable":last.s,last_changed:iso(broken?N-5:last.lu),last_updated:iso(broken?N-5:last.lu),
          attributes:broken?{}:{...live.attributes,...last.a,hydraulics_source_unavailable:false,unavailable_hydraulic_inputs:[]}});
        const el = window.card = document.body.appendChild(document.createElement("daikin-efficiency-card"));
        el.setConfig({range:"30m",language:lang});
        el.hass = {states:S,entities:c.entities,config:{time_zone:"UTC"},language:lang,locale:{language:lang},callWS:async()=>hist};
        await new Promise(r=>setTimeout(r,120));
      },{c:D.case,lang,rows:D.rows,keys:D.keys,end:D.end,broken:D.broken});
      const read = () => p.evaluate(() => { const R = card.shadowRoot, n = (e,k) => Number(e.getAttribute(k));
        const charts = Object.fromEntries([...R.querySelectorAll("svg.chart")].filter(x=>x.querySelector("[data-live-plot]")).map(x => { const hit = x.querySelector("[data-live-plot]");
          const paths = [...x.querySelectorAll("path.ln")].map(q=>q.getAttribute("d").match(/-?[\d.]+/g).map(Number));
          return [hit.dataset.livePlot,{lines:paths.length,ends:paths.map(d=>Math.round(n(hit,"x")+n(hit,"width")-d.at(-2))),bands:x.querySelectorAll('[data-band="dhw_active"]').length,
            peaks:[...x.querySelectorAll("[data-peak]")].map(g=>g.textContent),units:x.querySelectorAll('.tick[text-anchor="start"]').length,bad:/NaN|Infinity|undefined/.test(x.outerHTML)}]; }));
        const buttons = [...R.querySelectorAll('[data-act="live-line"]')];
        return {charts,buttons:buttons.map(x=>[x.dataset.key,x.getAttribute("aria-pressed"),x.textContent]),low:Math.min(...buttons.map(x=>x.getBoundingClientRect().height)),
          stats:R.querySelectorAll('tr[data-stat="power"]').length,text:R.textContent}; });
      const tap = async k => { await p.evaluate(k => card.shadowRoot.querySelector(`[data-key="${k}"]`).click(), k); return read(); };
      out[lang] = {start:await read()};
      if (D.shot) await p.screenshot({path:`${D.shot}/graphs_${lang}.png`,fullPage:true});
      if (lang === "en" && !D.broken) {
        out.noPower = await tap("compressor:power"); out.noRoom = await tap("comfort:room"); out.noTarget = await tap("water:sp");
        out.back = await tap("compressor:power");
        for (const k of ["water:lwt","water:ret"]) out.none = await tap(k);
      }
      assert.deepEqual(errs,[]); await p.close();
    }
  } finally { await b.close(); }
  process.stdout.write(JSON.stringify(out));
})().catch(e=>{console.error(e);process.exit(1)});
"""


def _browser(langs, broken=False, shot=""):
    done = subprocess.run(["node", "-e", BROWSER], text=True, capture_output=True, timeout=100, input=json.dumps(dict(
        case=_case(), langs=langs, rows=ROWS, keys=KEYS, end=END, broken=broken, shot=shot, files=[str(FRONT / f) for f in ORDER])))
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_a_restart_leaves_no_hole_and_a_line_can_be_hidden():
    out = _browser(["en", "nl", "fr", "it", "de", "pl"])
    for lang, words in {"en": "Tap a line", "nl": "Tik in een legenda", "fr": "Touchez une ligne", "it": "Tocca una linea",
                        "de": "Tippen Sie"}.items():
        got = out[lang]["start"]
        assert words in got["text"] and got["low"] >= 32
        charts = got["charts"]
        assert {k: charts[k]["lines"] for k in ("water", "compressor", "hydraulics")} == {"water": 3, "compressor": 2, "hydraulics": 2}
        for name, chart in charts.items():
            assert chart["bands"] == 1 and not chart["bad"], name         # one hot-water run, not two
            assert set(chart["ends"]) <= {0}, name                        # drawn up to now
    peaks = out["en"]["start"]["charts"]
    assert peaks["water"]["peaks"] == ["max 32.1", "min 29.1"]             # as measured, not as smoothed
    assert peaks["compressor"]["peaks"] == ["max 41", "min 0"]
    assert out["nl"]["start"]["charts"]["water"]["peaks"][0] == "max 32,1"
    comp = out["noPower"]["charts"]["compressor"]
    assert comp["lines"] == 1 and comp["units"] < peaks["compressor"]["units"]          # its scale went too
    assert ["compressor:power", "false"] in [b[:2] for b in out["noPower"]["buttons"]] and out["noPower"]["stats"] == 1
    assert out["noRoom"]["charts"]["comfort"]["lines"] == peaks["comfort"]["lines"] - 1
    assert out["noTarget"]["charts"]["water"]["lines"] == 2 and out["noTarget"]["charts"]["compressor"]["lines"] == 1
    assert out["back"]["charts"]["compressor"] == peaks["compressor"]
    assert out["none"]["charts"]["water"]["lines"] == 0 and not out["none"]["charts"]["water"]["bad"]


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_a_sensor_that_is_gone_is_not_drawn_up_to_now():
    charts = _browser(["en"], broken=True)["en"]["start"]["charts"]
    assert min(charts["water"]["ends"]) > 10 and charts["water"]["lines"] == 3


def test_only_a_reading_with_nothing_in_it_is_skipped():
    js = r"""
const a=require("node:assert/strict");require(process.argv[1]);const W=globalThis.DaikinEfficiencyCardParts.liveWindow;
const s=[{t:0,lwt:30,flow:12},{t:30,lwt:null,flow:12},{t:60,lwt:30,flow:12},{t:90,lwt:null,flow:null,room:21},{t:300,lwt:31,flow:12},{t:2101,lwt:31,flow:12}];
const parts=k=>W.segments(W.drawn(s),p=>p[k],W.maxBridge).map(r=>r.map(p=>p.t));
a.deepEqual(parts("lwt"),[[0],[60,300],[2101]]);          // one missing value stays a gap, and so does over half an hour
a.deepEqual(parts("flow"),[[0,30,60,300],[2101]]);
a.deepEqual(W.drawn(undefined),[]);
const now=100000,L=W.bounds(now),win=W.window(W.goLive({range:"3h"}),L);
const spans=(rows,on)=>W.slice({samples:[],spans:{dhw_active:rows.map(([t,v])=>({t:now+t,on:v}))},on:{dhw_active:on}},win).spans.dhw_active.map(x=>[x.from-now,x.to-now,x.startKnown,x.endKnown]);
a.deepEqual(spans([[-9000,false],[-5000,true],[-4000,null],[-3700,true],[-3000,false]]),[[-5000,-3000,true,true]]);
a.deepEqual(spans([[-9000,false],[-5000,true],[-4000,null],[-3990,null],[-3700,false]]),[[-5000,-4000,true,false]]);      // stopped meanwhile: when is not known
a.deepEqual(spans([[-9000,false],[-8000,true],[-7000,null],[-5000,true],[-3000,false]]),[[-8000,-7000,true,false],[-5000,-3000,false,true]]);
a.deepEqual(spans([[-9000,false],[-5000,true],[-4000,null]]),[[-5000,-4000,true,false]]);
"""
    subprocess.run(["node", "-e", js, MODULE], check=True, timeout=30)
