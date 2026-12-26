"""Quiet HA streams must retire stale Planner predictions and advice."""
from __future__ import annotations

import json
import subprocess

import pytest

from tests.test_652_planner_card import FILES, FRONT
from tests.test_native_cards_responsive import _playwright


def test_planner_schedules_expiry_even_without_rolling_or_live_data() -> None:
    # Execute the actual timer block with a minimal card/clock harness. The
    # mounted-browser regression exercises the same callback end to end.
    js = """
const fs=require('fs'), assert=require('node:assert/strict');
const code=fs.readFileSync(process.argv[1],'utf8');
const start=code.indexOf('        clearTimeout(this._displayExpiry);',code.indexOf('_draw(force)'));
const end=code.indexOf('        dcmPatch(root, R.render(this._m));',start);
assert.ok(start>=0&&end>start);
const block=code.slice(start,end);
const base=1800000000;
let now=base+1, delays=[];
const M={num:v=>typeof v==='number'&&Number.isFinite(v)?v:null};
const Date={now:()=>now*1000};
const clearTimeout=()=>{};
const setTimeout=(fn,delay)=>{delays.push(delay);return 1;};
const P={today:{STALE_S:3600}};
const run=new Function('M','P','Date','clearTimeout','setTimeout','st',block);
const attrs={ts:base,now:base,start:base-36000,end:base+20000,price:[]};
for(const tab of ['today','plan']){
  const card={_m:{tab,status:'ok',today:{},planAttributes:attrs},isConnected:true,_draw(){}};
  delays=[];run.call(card,M,P,Date,clearTimeout,setTimeout,{attributes:attrs});
  assert.equal(delays.length,1,tab+' must schedule stale expiry with no HA event');
  assert.equal(delays[0],3599050);
  // The earlier local-day boundary wins; expired data must not loop.
  card._m.planAttributes={...attrs,end:base+90};
  delays=[];run.call(card,M,P,Date,clearTimeout,setTimeout,{attributes:card._m.planAttributes});
  assert.equal(delays[0],89050);
  now=base+4000;delays=[];
  run.call(card,M,P,Date,clearTimeout,setTimeout,{attributes:card._m.planAttributes});
  assert.equal(delays.length,0);
  now=base+1;card._m.planAttributes=attrs;

}
"""
    result = subprocess.run(
        ["node", "-e", js, str(FRONT / "daikin-planner-card.js")],
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stderr


def test_today_marks_disconnected_plan_stale() -> None:
    from tests.test_1712_planner_tariff_display import _case

    # _node's legacy harness does not pass HA connection flags; invoke the
    # actual model with the connection flag directly in a small Node harness.

    c = _case("en")
    js = """
const fs=require('fs'),vm=require('vm'),D=JSON.parse(fs.readFileSync(0,'utf8'));
const w={},ctx=vm.createContext({window:w,HTMLElement:class{},customElements:{get(){},define(){}}});
for(const f of D.files)vm.runInContext(fs.readFileSync(f,'utf8'),ctx);
const p=w.DaikinPlannerCardParts;
const offline=p.model.buildModel({...D.c,connected:false},{language:'en'},{clock:D.c.clock});
const online=p.model.buildModel({...D.c,connected:true},{language:'en'},{clock:D.c.clock});
process.stdout.write(JSON.stringify([offline.today.stale,online.today.stale]));
"""
    result = subprocess.run(
        ["node", "-e", js], input=json.dumps({"files": [str(FRONT / f) for f in FILES], "c": c}),
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == [True, False]


_BROWSER = """
const assert=require('node:assert/strict'),fs=require('fs'),{chromium}=require('playwright');
const D=JSON.parse(fs.readFileSync(0,'utf8'));
(async()=>{
  const b=await chromium.launch();
  try{
    const p=await b.newPage({viewport:{width:390,height:900}});
    const errors=[];p.on('pageerror',e=>errors.push(e.message));
    await p.clock.install({time:new Date(D.c.clock*1000)});
    await p.clock.pauseAt(new Date(D.c.clock*1000+1000));
    for(const f of D.files)await p.addScriptTag({content:fs.readFileSync(f,'utf8')});
    await p.evaluate(c=>{
      const el=document.createElement('daikin-planner-card');el.setConfig({language:'en'});
      document.body.append(el);
      el.hass={...c,connected:true,user:{is_admin:false,id:'fixture'}};
    },D.c);
    const card=p.locator('daikin-planner-card');
    const before=await card.evaluate(e=>e._m.today.stale);
    assert.equal(before,false);
    // No HA entity update, only the user's browser clock advances.
    await p.clock.fastForward(3601*1000);
    const after=await card.evaluate(e=>({stale:e._m.today.stale,text:e.shadowRoot.textContent}));
    assert.equal(after.stale,true);assert.match(after.text,/not updated|stale|old/i);
    assert.deepEqual(errors,[]);
  }finally{await b.close();}
})().catch(err=>{console.error(err);process.exit(1)});
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_planner_expires_snapshot_without_hass_events_in_chromium() -> None:
    from tests.test_1712_planner_tariff_display import _case

    result = subprocess.run(["node", "-e", _BROWSER],
        input=json.dumps({"files": [str(FRONT / f) for f in FILES], "c": _case("en")}),
        capture_output=True, text=True, timeout=30, check=False)
    assert result.returncode == 0, result.stderr
