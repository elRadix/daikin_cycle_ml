"""Keyboard focus stays visible above the native profile’s sticky status bar."""
from __future__ import annotations

import json
import subprocess

import pytest
from homeassistant.util import dt as dt_util

from custom_components.daikin_cycle_ml import native_profiles as profiles
from custom_components.daikin_cycle_ml.native_profiles import ROOM
from tests import test_652_planner_card as card
from tests.test_1474_browser import CONTROL, PRELUDE, SENSOR, blocked_case
from tests.test_1535_room_stop import home
from tests.test_efficiency_native_card import _playwright


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
async def test_native_profile_keyboard_focus_is_not_hidden_by_sticky_bars(hass, tmp_path):
    s = home(hass)
    source = profiles.Source(s.entry.entry_id, s.cycle.entity_id, "scope", None)
    row = profiles.present({ROOM: source}, dict(profiles={}, revision=1))[0]["profiles"][ROOM]
    fixture = blocked_case("missing_or_ambiguous_feedback")
    fixture["states"][SENSOR]["last_updated"] = dt_util.utcnow().isoformat()
    fixture["states"][CONTROL]["attributes"].update(blueprints={}, blueprint_catalog={}, native_control=dict(
        mode="off", phase="shadow", planner_api=1, requested_modes={ROOM: "act"}, function_modes={ROOM: "act"},
        functions={ROOM: "idle"}, function_backends={ROOM: "onecta"}, native_advice={"decisions": {ROOM: "no_opportunity"}}))
    js = PRELUDE + r"""
    await p.addStyleTag({content:"body{margin:8px;font:14px/1.35 Arial,sans-serif}"});
    for (const [width,height,lang,dark] of [[320,640,"nl",true],[320,640,"en",false],[390,780,"en",true],[390,780,"nl",false]]) {
      await p.setViewportSize({width,height});
      await p.evaluate(({D,lang,dark})=>{
        document.querySelectorAll("daikin-planner-card").forEach(e=>e.remove());
        const el=document.body.appendChild(document.createElement("daikin-planner-card"));
        el.setConfig({default_tab:"control",language:lang});
        const values={...D.values,day_targets:"06:00=19.5,17:00=21"};
        const response={revision:4,profiles:{room_temp_climate_start_stop:{fields:D.fields,values,source:"native",scope:"s",
          eligibility:"verified_settings",mode:"advise",effective:"advise"}},review:{}};
        window.hub={el,writes:0};
        el.hass={...D.fixture,config:{time_zone:"Europe/Brussels",currency:"EUR"},language:lang,locale:{language:lang},
          themes:{darkMode:dark},connected:true,user:{id:"a",is_admin:true},callWS:async m=>{
            if(m.action==="save_profile")hub.writes++;
            return structuredClone(response);
          }};
      },{D,lang,dark});
      await p.locator('[data-pc-profile="room_temp_climate_start_stop"]').first().click();
      const f=p.locator("dcm-native-preferences [data-profile-form]");
      await f.waitFor();
      await f.evaluate(e=>{for(const d of e.querySelectorAll("details"))d.open=true;});
      await f.locator('input:not([disabled]),select:not([disabled]),button:not([disabled]),summary').filter({visible:true}).first().focus();
      const seen=new Set(), invisible=[];
      for(let i=0;i<80;i++){
        await p.waitForTimeout(45);
        const result=await f.evaluate(async form=>{
          const el=hub.el,root=el.shadowRoot,a=root.activeElement;
          if(!a||!form.contains(a))return null;
          const key=a.outerHTML.slice(0,230);
          function visibility(){
            const r=a.getBoundingClientRect(), l=Math.max(0,r.left),t=Math.max(0,r.top),
              x=Math.min(innerWidth,r.right),y=Math.min(innerHeight,r.bottom);
            let visible=false;const blocked=new Set();
            if(x>l&&y>t)for(const fx of [.1,.3,.5,.7,.9])for(const fy of [.1,.3,.5,.7,.9]){
              const hit=root.elementFromPoint(l+(x-l)*fx,t+(y-t)*fy);
              if(hit===a||a.contains(hit))visible=true;
              else if(hit?.closest(".pf-bar,.pf-top"))blocked.add(hit.closest(".pf-bar,.pf-top").className);
            }
            return {visible,blocked:[...blocked],focused:root.activeElement===a};
          }
          const before=visibility(),value=a.value,selection=[a.selectionStart,a.selectionEnd];
          const h=el.hass,id=Object.keys(h.states).find(k=>h.states[k].attributes?.native_control),old=h.states[id];
          el.hass={...h, states:{...h.states,[id]:{...old,last_updated:new Date(Date.now()+1).toISOString(),
                attributes:{...old.attributes,automation:{...old.attributes.automation,room_setpoint_c:20.01,room_setpoint_source:"entity"}}}}};
          await new Promise(r=>setTimeout(r,45));
          return {key,before,after:visibility(),valuePreserved:a.value===value,
            selectionPreserved:a.selectionStart===selection[0]&&a.selectionEnd===selection[1]};
        });
        if(!result||seen.has(result.key))break;
        seen.add(result.key);
        assert(result.after.focused&&result.valuePreserved&&result.selectionPreserved,JSON.stringify(result));
        for(const phase of ["before","after"]) if(!result[phase].visible)invisible.push({phase,...result});
        await p.keyboard.press("Tab");
      }
      assert(seen.size>=20,"keyboard must traverse all expanded native settings including advanced controls");
      assert.deepEqual(invisible,[],JSON.stringify({width,height,lang,invisible}));
      assert.equal(await p.evaluate(()=>hub.writes),0);
    }
    assert.deepEqual(errors,[]);
  } finally {await browser.close();}
})().catch(err=>{console.error(err);process.exit(1)});
"""
    data = {"fixture": fixture, "files": [str(card.FRONT / n) for n in [*card.FILES, "dcm-native-words.js", "dcm-native-commission.js"]],
            "fields": row["fields"], "values": row["values"], "out": str(tmp_path)}
    result = await hass.async_add_executor_job(lambda: subprocess.run(
        ["node", "-e", js], text=True, capture_output=True, timeout=100, check=False, input=json.dumps(data, default=str)))
    assert result.returncode == 0, result.stderr
