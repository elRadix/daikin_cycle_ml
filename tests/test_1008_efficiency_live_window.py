"""The Efficiency Live time axis, recorder evidence and exact event jumps."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

MODULE = Path(__file__).resolve().parents[1] / "custom_components/daikin_cycle_ml/frontend/dcm-efficiency-live-window.js"
NODE = shutil.which("node")


@pytest.mark.skipif(NODE is None, reason="Node required")
def test_efficiency_live_window_uses_recorded_epoch_seconds() -> None:
    script = r"""
const assert = require('node:assert/strict');
require(process.argv[1]);
const W = globalThis.DaikinEfficiencyCardParts.liveWindow;
// Renderer and hit testing use the same measured-data predicate.
assert(W.isSelectable("compressor",{t:1,power:0}));
assert(!W.isSelectable("compressor",{t:1,power:"0"}));
assert(!W.isSelectable("water",{t:NaN,lwt:30}));
assert(!W.isSelectable("water",{t:1,lwt:null,ret:null,sp:null}));
assert(W.isSelectable("liquid",{t:1,lwt:30,liquid:30,kw:2}));
assert(!W.isSelectable("liquid",{t:1,lwt:30,liquid:33,kw:0}));
assert(!W.isSelectable("overview",{t:1,power:0}));
const z = subject => Date.parse(subject) / 1000;
const now = z('2026-10-25T05:30:00Z'), B = W.bounds(now);
const state = W.goLive({range:'1h'});
let win = W.window(state,B);
assert.deepEqual([win.from,win.to,win.historical,win.canBack,win.canForward],[now-3600,now,false,true,false]);
const shifted = W.shift(state,-1,B);
assert.equal(shifted.end,now-3600);
assert.deepEqual(W.window(shifted,W.bounds(now+120)).from,now-7200);
assert.equal(W.shift(shifted,1,B).end,now);
assert.equal(W.goLive(shifted).end,null);
assert.equal(W.window(W.goLive({range:'24h'}),B).canBack,false);
const old = {range:'30m',end:B.earliest+1800};
assert.deepEqual(W.shift(old,-1,B),{...old,eventId:null});
assert.equal(W.selectRange(old,'6h',B).end,B.earliest+21600);
assert.equal(W.bounds(undefined),null);
assert.equal(W.window(state,null),null);

// Brussels' 02:15 occurs twice on fall-back day. Epoch identities stay distinct.
const first = z('2026-10-25T02:15:00+02:00'), second = z('2026-10-25T02:15:00+01:00');
assert.equal(second-first,3600);
const changes = [
  {t:first-3600,on:true}, {t:first-120,on:false}, {t:first,on:true}, {t:first+180,on:false},
  {t:second,on:true}, {t:second+120,on:null}, {t:second+200,on:true}, {t:second+240,on:false},
  {t:now+1,on:true},
];
const open = now-117;
const data = {samples: [
  {t:first-2000,v:42}, {t:first-600,v:33}, {t:first,v:33}, {t:first+30,v:36},
  {t:first+60,v:null}, {t:first+90,v:32}, {t:first+120,v:31}, {t:second,v:25},
], spans: {
  defrost_active: changes.slice().reverse(),
  dhw_active: [{t:open-5,on:false},{t:open,on:true}],
  buh_active: [{t:first-5,on:false},{t:first,on:false},{t:first,on:true}],
  compressor_running: [{t:first-5,on:false},{t:first,on:true}],
}};
const events = W.events(data,B);
assert.deepEqual(events, [
  {id:'dhw_active:'+open,role:'dhw_active',from:open,to:null},
  {id:'defrost_active:'+second,role:'defrost_active',from:second,to:second+240},
  {id:'defrost_active:'+first,role:'defrost_active',from:first,to:first+180},
]);
assert.notEqual(events[1].id,events[2].id);
assert.equal(W.jump(state,events[0],B).end,now); // recent event is not centered into the future
assert.equal(W.jump(state,events[0],B).eventId,events[0].id);
assert.equal(W.jump(state,events[2],B).end,first+900);
assert.equal(W.jump(state,{...events[0],from:B.earliest-1},B),state);
assert.equal(W.jump(state,{...events[0],from:B.latest+1},B),state);
assert.equal(W.jump(state,{...events[0],role:'inferred_alert'},B),state);
win = W.slice(data,W.window(W.jump(state,events[2],B),B));
assert.equal(win.from,first-900);
assert.equal(win.samples[0].t,first-600); // no carried point at the zoom edge
assert.deepEqual(win.spans.defrost_active, [
  {from:first-900,to:first-120,startKnown:false,endKnown:true},
  {from:first,to:first+180,startKnown:true,endKnown:true},
]);
assert.deepEqual(W.segments(win.samples,p=>p.v).map(run=>run.map(x=>x.t)), [
  [first-600],[first,first+30],[first+90,first+120],
]);
const secondWin = W.slice(data,W.window(W.jump(state,events[1],B),B));
assert.deepEqual(secondWin.spans.defrost_active, [
  // #1590: 80 seconds without a reading, on before and after: one run.
  {from:second,to:second+240,startKnown:true,endKnown:true},
]);
assert.equal(W.slice(data,W.window(state,B)).spans.dhw_active.length,0); // don't extrapolate an open event
const expired = W.slice(data,W.window(W.jump(state,events[1],B),W.bounds(now+90000)));
assert.equal(expired.expired,true);
assert.equal(expired.to,second+900);
assert.equal(expired.samples.length,0);
assert.deepEqual(expired.spans.defrost_active,[]);
"""
    assert NODE is not None
    subprocess.run([NODE, "-e", script, str(MODULE)], check=True, capture_output=True, text=True)
