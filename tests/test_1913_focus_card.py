"""Actual browser editing focus and partial schedule drafts through live refresh."""
from __future__ import annotations

import json
import subprocess

import pytest

from custom_components.daikin_cycle_ml import native_profiles as profiles
from custom_components.daikin_cycle_ml.native_profiles import ROOM
from homeassistant.util import dt as dt_util
from tests import test_652_planner_card as card
from tests.test_1474_browser import CONTROL, PRELUDE, SENSOR, blocked_case
from tests.test_1535_room_stop import home
from tests.test_efficiency_native_card import _playwright


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
async def test_partial_day_target_survives_updates_and_async_profile_refresh(hass, tmp_path):
    s = home(hass)
    source = profiles.Source(s.entry.entry_id, s.cycle.entity_id, "scope", None)
    row = profiles.present({ROOM: source}, dict(profiles={}, revision=1))[0]["profiles"][ROOM]
    fixture = blocked_case("missing_or_ambiguous_feedback")
    fixture["states"][SENSOR]["last_updated"] = dt_util.utcnow().isoformat()
    fixture["states"][CONTROL]["attributes"].update(blueprints={}, blueprint_catalog={}, native_control=dict(
        mode="off", phase="shadow", planner_api=1, requested_modes={ROOM: "act"}, function_modes={ROOM: "act"},
        functions={ROOM: "idle"}, function_backends={ROOM: "onecta"}, native_advice={"decisions": {ROOM: "no_opportunity"}}))
    js = PRELUDE + r"""
    await p.setViewportSize({width:320,height:900});
    await p.evaluate(D=>{
      const el=document.body.appendChild(document.createElement("daikin-planner-card"));
      el.setConfig({default_tab:"control",language:"nl"});
      const values={...D.values,day_targets:"07:00=21"};
      const response={revision:4,profiles:{room_temp_climate_start_stop:{fields:D.fields,values,source:"native",scope:"s",
        eligibility:"verified_settings",mode:"advise",effective:"advise"}},review:{}};
      window.hub={el,reads:0,writes:0,confirm:0};
      window.confirm=()=>{hub.confirm++;return false;};
      el.hass={...D.fixture,language:"nl",connected:true,user:{id:"a",is_admin:true},callWS:async m=>{
        if(m.action==="save_profile"){hub.writes++;return response;}
        if(m.action==="read_profiles" && ++hub.reads>1)await new Promise(r=>window.release=r);
        return structuredClone(response);
      }};
    },D);
    await p.locator('[data-pc-profile="room_temp_climate_start_stop"]').click();
    const f=p.locator("dcm-native-preferences [data-profile-form]");
    const times=f.locator("[data-day-targets-list] input[type=text]");
    await times.nth(1).fill("08");
    await times.nth(1).evaluate(e=>e.setSelectionRange(0,1));
    const proof=await times.nth(1).evaluate(async e=>{
      let redraw=0;
      for(let i=0;i<30;i++){
        const el=hub.el,h=el.hass, id=Object.keys(h.states).find(k=>h.states[k].attributes?.native_control), old=h.states[id];
        const sig=el._sig;
        el.hass={...h, states:{...h.states,[id]:{...old,last_updated:new Date(Date.now()+i*1000).toISOString(),
          attributes:{...old.attributes,automation:{...old.attributes.automation,room_setpoint_c:20+i/100,room_setpoint_source:"entity"}}}}};
        if(sig!==el._sig)redraw++;
        await new Promise(r=>setTimeout(r,5));
        if(e.getRootNode().activeElement!==e||e.value!=="08"||e.selectionStart!==0||e.selectionEnd!==1)break;
      }
      return {same:e===hub.el.shadowRoot.querySelectorAll("[data-day-targets-list] input[type=text]")[1],
        focused:e.getRootNode().activeElement===e,value:e.value,start:e.selectionStart,end:e.selectionEnd,redraw};
    });
    assert(proof.redraw>0,JSON.stringify(proof));
    assert.deepEqual({...proof,redraw:0},{same:true,focused:true,value:"08",start:0,end:1,redraw:0});
    // A read beginning while the input is focused must restore the exact raw text and cursor.
    await p.evaluate(()=>{hub.el.shadowRoot.querySelector("dcm-native-preferences").load();});
    await p.waitForFunction(()=>typeof window.release==="function");
    await p.evaluate(()=>{const release=window.release;delete window.release;release();});
    await p.waitForFunction(()=>!hub.el.shadowRoot.querySelector("dcm-native-preferences").request);
    assert.deepEqual(await times.nth(1).evaluate(e=>({value:e.value,focus:e.getRootNode().activeElement===e,start:e.selectionStart,end:e.selectionEnd})),
      {value:"08",focus:true,start:0,end:1});
    const refresh=f.locator('[data-act="refresh"]');
    await refresh.click();
    await p.waitForFunction(()=>typeof window.release==="function");
    await p.evaluate(()=>{const release=window.release;delete window.release;release();});
    await p.waitForFunction(()=>!hub.el.shadowRoot.querySelector("dcm-native-preferences").request);
    assert.equal(await times.nth(1).inputValue(),"08:00","partial row must survive a read-only refresh");
    assert.equal(await p.evaluate(()=>hub.writes),0);
    assert(await refresh.evaluate(e=>e.getRootNode().activeElement===e));
    await p.locator('[data-tab="today"]').first().click();
    assert.equal(await p.evaluate(()=>hub.confirm),1,"partial edit must prompt before navigation");
    assert(await times.nth(1).isVisible());
    assert.equal(await p.evaluate(()=>hub.writes),0);
    assert.deepEqual(errors,[]);
  } finally {await browser.close();}
})().catch(err=>{console.error(err);process.exit(1)});
"""
    data = {"fixture": fixture, "files": [str(card.FRONT / n) for n in [*card.FILES, "dcm-native-words.js", "dcm-native-commission.js"]],
            "fields": row["fields"], "values": row["values"], "out": str(tmp_path)}
    result = await hass.async_add_executor_job(lambda: subprocess.run(
        ["node", "-e", js], text=True, capture_output=True, timeout=100, check=False, input=json.dumps(data, default=str)))
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
async def test_same_user_locale_preserves_partial_native_draft_and_focus(hass, tmp_path):
    """#1930: localization must not change draft ownership or issue a write."""
    s = home(hass)
    source = profiles.Source(s.entry.entry_id, s.cycle.entity_id, "scope", None)
    row = profiles.present({ROOM: source}, dict(profiles={}, revision=1))[0]["profiles"][ROOM]
    fixture = blocked_case("missing_or_ambiguous_feedback")
    fixture["states"][SENSOR]["last_updated"] = dt_util.utcnow().isoformat()
    fixture["states"][CONTROL]["attributes"].update(blueprints={}, blueprint_catalog={}, native_control=dict(
        mode="off", phase="shadow", planner_api=1, requested_modes={ROOM: "act"}, function_modes={ROOM: "act"},
        functions={ROOM: "idle"}, function_backends={ROOM: "onecta"}, native_advice={"decisions": {ROOM: "no_opportunity"}}))
    js = PRELUDE + r"""
    await p.setViewportSize({width:320,height:900});
    await p.evaluate(D=>{
      const el=document.body.appendChild(document.createElement("daikin-planner-card"));
      el.setConfig({default_tab:"control"});
      const values={...D.values,day_targets:"06:00=19.5,17:00=21"};
      const response={revision:4,profiles:{room_temp_climate_start_stop:{fields:D.fields,values,source:"native",scope:"s",
        eligibility:"verified_settings",mode:"advise",effective:"advise"}},review:{}};
      window.hub={el,writes:0,confirm:0};
      window.confirm=()=>{hub.confirm++;return false;};
      el.hass={...D.fixture,language:"en",locale:{language:"en"},connected:true,user:{id:"a",is_admin:true},callWS:async m=>{
        if(m.action==="save_profile")hub.writes++;
        return structuredClone(response);
      }};
    },D);
    await p.locator('[data-pc-profile="room_temp_climate_start_stop"]').click();
    const f=p.locator("dcm-native-preferences [data-profile-form]");
    const time=f.locator('[data-clock-focus="day-time-1"]');
    await time.fill("08"); await time.evaluate(e=>e.setSelectionRange(0,1));
    for(const lang of ["nl","fr","it","de","pl","en"]){
      await p.evaluate(lang=>{const el=hub.el;el.hass={...el.hass,language:lang,locale:{language:lang}};},lang);
      assert.deepEqual(await time.evaluate(e=>({value:e.value,focused:e.getRootNode().activeElement===e,
        start:e.selectionStart,end:e.selectionEnd,dirty:e.closest("dcm-native-preferences").dirty})),
        {value:"08",focused:true,start:0,end:1,dirty:true},lang);
      assert.equal(await p.evaluate(()=>hub.el._m.lang),lang);
    }
    // A real account change is different: do not carry the draft across identities.
    await p.evaluate(()=>{const el=hub.el;el.hass={...el.hass,user:{id:"reader",is_admin:false}};});
    assert(!(await f.count()));
    assert.deepEqual(await p.evaluate(()=>({writes:hub.writes,confirm:hub.confirm})),{writes:0,confirm:0});
    assert.deepEqual(errors,[]);
  } finally {await browser.close();}
})().catch(err=>{console.error(err);process.exit(1)});
"""
    data = {"fixture": fixture, "files": [str(card.FRONT / n) for n in [*card.FILES, "dcm-native-words.js", "dcm-native-commission.js"]],
            "fields": row["fields"], "values": row["values"], "out": str(tmp_path)}
    result = await hass.async_add_executor_job(lambda: subprocess.run(
        ["node", "-e", js], text=True, capture_output=True, timeout=100, check=False, input=json.dumps(data, default=str)))
    assert result.returncode == 0, result.stderr
