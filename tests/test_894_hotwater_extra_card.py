"""One-off hot water preview is localized, scoped and never fakes a queued request."""
import json
import shutil
import subprocess

import pytest

from tests.test_652_planner_card import FILES, FRONT

NODE = r"""
const assert = require("node:assert/strict");
global.window = global;
global.HTMLElement = class {};
const els = new Map();
global.customElements = { get: (name) => els.get(name), define: (name, value) => els.set(name,value) };
global.document = { querySelectorAll: () => [] };
for (const path of JSON.parse(require("fs").readFileSync(0, "utf8"))) require(path);
const {parts: P, Card} = window.DaikinPlannerCard;
const now = Date.parse("2026-12-14T12:00:00Z") / 1000;
const hass = {config: {time_zone: "Europe/Brussels",unit_system: {temperature: "°F"}}};
const live = {state: "ok", attributes: {extra_boost: {state: "idle", can_preview: true}}};
const preview = {state:"preview", reason:"cop", start_ts:now+3600, ready_by_ts:now+7200, target_c:50};
for (const lang of ["en","nl","fr","it"]) {
  const T=P.i18n[lang], labels=T.waterComfort.extraBoost;
  const draw = (b, entry="entry-A") => P.water.render({T, waterComfort:null, waterClock:now,
      extraBoost:b, extraBoostEntry:entry});
  const idle=P.water.extraBoost(live,labels,hass,lang,now);
  assert.match(draw(idle), /data-hw-boost="preview"/);
  assert.match(draw(idle,null), /data-hw-boost="preview" disabled/);
  assert.doesNotMatch(draw(idle), /data-hw-boost="request"/);
  assert.doesNotMatch(draw(null), /data-hw-boost/);
  assert.equal(P.water.extraBoost({...live,state:"unavailable"},labels,hass,lang,now),null);
  const planned=P.water.extraBoost(live,labels,hass,lang,now,preview);
  const html=draw(planned);
  assert.match(html, /14:00/);
  assert.match(html, /15:00/);
  assert.match(html, /122 °F/);
  assert.ok(html.includes(labels.states.preview));
  assert.ok(html.includes(labels.reasons.cop));
  assert.doesNotMatch(html, /data-hw-boost="cancel"/);
  const expired=P.water.extraBoost(live,labels,hass,lang,now+7200,preview);
  assert.equal(expired.state,"expired");
  assert.equal(expired.start,null);
  assert.equal(expired.canPreview,true);
}
(async()=>{
  const card=new Card();
  let resolve;
  const messages=[];
  let directWrites=0;
  card._draw=()=>{};
  card._hass={callWS: req=>(messages.push(req),new Promise(r=>resolve=r)),callService:()=>{directWrites++;}};
  card._m={tab:"water",extraBoost:{canPreview:true},extraBoostEntry:"entry-A",extraBoostEntity:"sensor.tank_a"};
  const pending=card._extraHotWater("preview");
  await card._extraHotWater("preview");
  await card._extraHotWater("request");
  assert.equal(messages.length,1);
  assert.deepEqual(messages[0],{type:"call_service",domain:"daikin_cycle_ml",service:"request_dhw_boost",service_data:{entry_id:"entry-A"},return_response:true});
  resolve({response:preview});
  await pending;
  assert.equal(card._boostResult.answer.state,"preview");
  assert.equal(card._boostResult.entity,"sensor.tank_a");
  assert.equal(directWrites,0);
  card._hass.callWS = async () => ({});
  await card._extraHotWater("preview");
  assert.equal(card._boostFeedback.state,"error");
  card._m.extraBoostEntry=null;
  await card._extraHotWater("preview");
  assert.equal(messages.length,1);
})().catch(err=>{console.error(err);process.exitCode=1;});
"""


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_hotwater_extra_preview_card_contract():
    proc = subprocess.run(
        ["node", "-e", NODE], input=json.dumps([str(FRONT / f) for f in FILES]), capture_output=True,
        text=True, timeout=30, check=False,
    )
    assert proc.returncode == 0, proc.stderr
