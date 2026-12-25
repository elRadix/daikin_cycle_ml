"""#1662: one main room target. Room start/stop and Comfort trim follow it unless the user chose an own target."""
from __future__ import annotations

import json
import os
import subprocess
from types import SimpleNamespace

import pytest

from custom_components.daikin_cycle_ml import native_observation, native_profiles as profiles
from custom_components.daikin_cycle_ml.engine.native_trim_advice import room_target
from custom_components.daikin_cycle_ml.native_autonomy import Autonomous
from custom_components.daikin_cycle_ml.native_profiles import ROOM, TRIM
from tests.test_1653_trim_self_checked import home  # noqa: F401  (fixture)
from tests.test_1653_trim_self_checked import blueprint, real_reload  # noqa: F401
from tests import test_652_planner_card as card
from tests.test_1006_planner_control import SENSOR
from tests.test_1474_control import blocked_case
from tests.test_native_cards_responsive import _playwright

SOURCE = profiles.Source("one", "sensor.cycle", "scope", None)


def rows(saved):
    return profiles.present({ROOM: SOURCE, TRIM: SOURCE}, dict(profiles=saved, revision=1))[0]["profiles"]


def test_a_new_profile_follows_and_a_saved_one_stays_as_it_is():
    fresh = rows({})
    assert [fresh[name]["values"]["follow_room_setpoint"] for name in (ROOM, TRIM)] == [True, True]
    saved = {}
    for name in (ROOM, TRIM):
        saved[name] = profiles.initial(name, SOURCE)
        saved[name]["current"]["values"]["follow_room_setpoint"] = False
    del saved[ROOM]["current"]["values"]["follow_room_setpoint"]           # saved before the field existed
    old = rows(saved)
    assert [old[name]["values"]["follow_room_setpoint"] for name in (ROOM, TRIM)] == [False, False]
    assert "follow_room_setpoint" not in dict(profiles.materialize(ROOM, SOURCE, saved[ROOM]["current"]).inputs)


@pytest.mark.parametrize("auto,expected", [
    ({"room_setpoint_c": 22, "room_setpoint_source": "entity"}, 22), ({"room_setpoint_c": 20.5, "room_setpoint_source": "controller"}, 20.5),
    ({"room_setpoint_c": 20, "room_setpoint_source": "profile"}, None), ({"room_setpoint_c": 40, "room_setpoint_source": "entity"}, None), ({}, None)])
def test_which_target_counts(auto, expected):
    follow = {"follow_room_setpoint": True, "target_temp": 21, "deadband": .3}
    assert room_target(follow, auto) == expected
    assert room_target({**follow, "follow_room_setpoint": False}, auto) == 21
    hour = {"room": 21.0, "t_out": 5}
    way = native_observation._direction(TRIM, hour, follow, room_target(follow, auto))
    assert way == (0 if expected is None else 1 if expected > 21 else -1)
    ready = dict(auto, room_c=21.0, safe_to_adjust=True, heating=True, defrost=False, curve_learning=False)
    tracker = SimpleNamespace(state={"changes": []})
    assert native_observation.trim_sample(tracker, ready, follow) == ((0, False) if expected is None else (expected - 21, True))


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_comfort_trim_acts_on_the_main_target(home):  # noqa: F811
    h = await home(follow_room_setpoint=True)
    before, room = h.offset, h.auto["room_c"]
    h.set_auto(room_setpoint_c=room + 1, room_setpoint_source="entity")
    await h.later(30)
    await h.allow()
    assert h.sent() == [before + 1], h.runtime.status
    assert json.loads((await h.row()).original)["inputs"]["follow_room_setpoint"] is True
    await h.later(30, before + 1)
    h.set_auto(room_setpoint_c=None, room_setpoint_source=None)
    await h.later(30)
    assert len(h.writes) == 1                                 # a target that is away decides nothing
    h.set_auto(room_setpoint_c=room, room_setpoint_source="entity")
    await h.later(30)
    assert h.sent() == [before + 1, before]                   # the user lowered the main target: back at once
    await h.later(30, before)
    h.set_auto(room_setpoint_c=None, room_setpoint_source=None)
    await h.later(3600)
    assert len(h.writes) == 2 and h.runtime.status["reason"] == "settings_unresolved"


def test_a_target_that_disappears_stops_a_proposal():
    site = SimpleNamespace(room_target=lambda: None, plan=SimpleNamespace(limits=[]),
                           runtime=SimpleNamespace(tracker=SimpleNamespace(coordinator=None)))
    assert Autonomous.veto(site) == "settings_unresolved"


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_nothing_starts_without_a_target(home):  # noqa: F811
    h = await home(follow_room_setpoint=True)
    h.set_auto(room_setpoint_c=20, room_setpoint_source="profile")            # an assumption, not a target
    await h.later(30)
    await h.allow()
    await h.later(60)
    assert not h.writes and h.runtime.status["reason"] == "settings_unresolved"
    assert (await h.row()).autonomy                           # allowed, and waiting for a target


FORM = r"""
const fs=require("fs"),{chromium}=require("playwright"),assert=require("node:assert/strict");
const D=JSON.parse(fs.readFileSync(0,"utf8"));
(async()=>{
  const b=await chromium.launch({args:["--no-sandbox"]});
  try {
    const p=await b.newPage({viewport:{width:390,height:900}});
    p.setDefaultTimeout(6000);
    for (const [feature,own] of [["room_temp_climate_start_stop","setpoint"],["damped_lwt_comfort_trim","target_temp"]]) for (const lang of D.langs) {
      await p.goto("about:blank");
      await p.setContent("<style>body{margin:0;font:14px Arial}</style>");
      for(const f of D.files) await p.addScriptTag({content:fs.readFileSync(f,"utf8")});
      await p.evaluate(({D,lang})=>{
        const el=window.el=document.body.appendChild(document.createElement("daikin-planner-card"));
        window.writes=[];
        window.view={functionAct:1,revision:1,review:{},connections:{},controls:{},profiles:D.profiles};
        el.setConfig({default_tab:"control",language:lang});
        window.target=(value,source)=>{const old=el.hass.states[D.control];el.hass={...el.hass,states:{...el.hass.states,[D.control]:{...old,
          last_updated:String(Math.random()),attributes:{...old.attributes,automation:{room_setpoint_c:value,room_setpoint_source:source}}}}};};
        el.hass={...D.fixture,connected:true,language:lang,user:{id:"u",is_admin:true},config:{time_zone:"UTC"},callWS:async m=>{
          if(m.action==="save_profile"){writes.push(m);view.profiles[m.feature]={...view.profiles[m.feature],values:m.values};view.revision++;}
          return /profile/.test(m.action||"")?structuredClone(view):null;}};
        target(21.5,"entity");
      },{D,lang});
      await p.locator('[data-pc-profile="'+feature+'"]').first().click();
      const e=p.locator("dcm-native-preferences"), field=e.locator('[data-preference="'+own+'"]'), where=e.locator("[data-room-target]");
      const buttons=e.locator(".pf-choices button");
      await where.waitFor();
      assert.equal(await field.isVisible(),false,"no second target to fill in");
      assert.match(await e.innerText(),lang==="pl"||lang==="en"?/21[.,]5 °C · /:/21,5 °C · /);
      const known=await where.innerText();
      if(D.shots) await e.screenshot({path:D.shots+"/"+own+"-"+lang+".png"});
      await p.evaluate(()=>target(20,"profile"));
      await e.locator("[data-room-target]",{hasNotText:known}).waitFor();      // says that it is missing and where to set it
      if(D.shots) await e.screenshot({path:D.shots+"/"+own+"-"+lang+"-missing.png"});
      await buttons.nth(1).click();
      assert(await field.isVisible()); assert.equal(await where.isVisible(),false);
      assert.equal(await e.evaluate(n=>n.scrollWidth<=n.clientWidth+1),true,lang);
      await field.fill("22");
      await e.locator('[data-act="save"]').click();
      await p.waitForFunction(()=>writes.length===1);
      const values=await p.evaluate(()=>writes[0].values);
      assert.deepEqual([values.follow_room_setpoint,values[own]],[false,22]);
    }
  } finally {await b.close();}
})().catch(e=>{console.error(e);process.exit(1)});
"""


@pytest.mark.skipif(not _playwright(), reason="Playwright unavailable")
def test_the_form_shows_one_target():
    fixture = blocked_case("missing_or_ambiguous_feedback")
    shown = json.loads(json.dumps(rows({}), default=str))
    done = subprocess.run(["node", "-e", FORM], text=True, capture_output=True, timeout=110, check=False, input=json.dumps(dict(
        files=[str(card.FRONT / n) for n in [*card.FILES, "dcm-native-words.js", "dcm-native-commission.js"]], fixture=fixture, control=SENSOR, profiles=shown,
        shots=os.environ.get("DCML_SHOTS"), langs=["en", "nl", "fr", "de", "it", "pl"])))
    assert done.returncode == 0, done.stderr[-3000:]
