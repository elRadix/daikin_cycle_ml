"""#1912: the form and the card of the own day plan and of several targets a day, and the way through the integration."""
from __future__ import annotations

import json
import re
import subprocess
import time

import pytest
from homeassistant.util import dt as dt_util

from custom_components.daikin_cycle_ml import native_profiles as profiles
from custom_components.daikin_cycle_ml.native_profiles import ROOM
from custom_components.daikin_cycle_ml.native_room_plan import Candidate, commit, source_receipt
from tests import loop_clock, test_652_planner_card as card
from tests.test_1086_live_provider import blueprint, call, pilot, real_reload  # noqa: F401
from tests.test_1086_profiles import edit
from tests.test_1474_browser import CONTROL, PRELUDE, SENSOR, blocked_case
from tests.test_1535_room_stop import home, room
from tests.test_efficiency_native_card import _playwright

BROWSER = PRELUDE + r"""
    const out={line:{},labels:{}};
    await p.setViewportSize({width:390,height:1024});
    for (const lang of D.langs) out.line[lang]=await p.evaluate(({D,lang})=>D.steps.map(stop=>{
      document.body.replaceChildren();
      const el=document.body.appendChild(document.createElement("daikin-planner-card")), fixture=structuredClone(D.fixture);
      el.setConfig({default_tab:"control",language:lang});
      fixture.states[D.control].attributes.native_control.native_advice.room_stop=stop;
      el.hass={...fixture,language:lang,connected:true,user:{id:"a",is_admin:false},callWS:async()=>({})};
      const row=el.shadowRoot.querySelector('[data-pc-feature="room_temp_climate_start_stop"]');
      return (row.querySelector("[data-pc-compared]")||row.querySelector("[data-pc-room-wait]"))?.textContent||"";
    }),{D,lang});
    const open=async(lang,values)=>{
      await p.evaluate(({D,lang,values})=>{
        document.body.replaceChildren();
        window.calls=[];
        const el=document.body.appendChild(document.createElement("daikin-planner-card"));
        el.setConfig({default_tab:"control",language:lang});
        el.hass={...D.fixture,language:lang,connected:true,user:{id:"a",is_admin:true},callWS:async m=>{
          if(m.action==="save_profile"){window.calls.push(m.values);values=m.values;}
          return {revision:4,profiles:{room_temp_climate_start_stop:{fields:D.fields,values,source:"native",scope:"s",
            eligibility:"verified_settings",mode:"advise",effective:"advise"}},review:{}};
        }};
      },{D,lang,values});
      await p.locator('[data-pc-profile="room_temp_climate_start_stop"]').click();
      const form=p.locator("dcm-native-preferences [data-profile-form]");
      await form.waitFor();
      return form;
    };
    const parts=f=>({on:f.locator("[data-day-targets]"),times:f.locator("[data-day-targets-list] input[type=text]"),temps:f.locator("[data-day-targets-list] input[type=number]")});
    for (const lang of D.langs) {
      const f=await open(lang,D.values), {on,times}=parts(f);
      assert(!await on.isChecked() && !await times.first().isVisible());
      await on.check();
      assert(await times.nth(3).isVisible());
      await times.nth(0).fill("07:00"); await parts(f).temps.nth(0).fill("21");
      await times.nth(1).fill("24:10"); await times.nth(1).blur();
      const invalid = {en:"Enter a valid time from 00:00 to 23:59.",pl:"Wpisz prawidłową godzinę od 00:00 do 23:59.",nl:"Voer een geldige tijd in van 00:00 tot 23:59.",fr:"Saisissez une heure valide de 00:00 à 23:59.",it:"Inserisci un orario valido da 00:00 a 23:59.",de:"Geben Sie eine gültige Uhrzeit von 00:00 bis 23:59 ein."};
      assert.equal(await times.nth(1).evaluate(e=>e.validationMessage), invalid[lang]);
      assert.equal(await times.nth(1).inputValue(),"24:10");
      await f.locator('[data-act="save"]').click();
      assert.equal(await p.evaluate(()=>window.calls.length),0);
      await on.uncheck(); await f.locator('[data-act="save"]').click();
      await p.waitForFunction(()=>window.calls.length===1);
      assert.equal(await p.evaluate(()=>window.calls[0].day_targets),"off");
      await on.check();
      assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
      out.labels[lang]=await f.evaluate(el=>[el.querySelector("[data-day-targets]").parentElement.innerText.trim(),
        el.querySelector("[data-preference=follow_day_plan]").parentElement.innerText.trim(),el.querySelector("[data-day-targets-list] small").innerText]);
      if(["nl","de"].includes(lang)) await f.screenshot({path:D.out+"/1912-form-"+lang+".png"});
    }
    const f=await open("nl",D.values), {on,times,temps}=parts(f), save=f.locator('[data-act="save"]');
    const sent=async n=>{await p.waitForFunction(n=>window.calls.length===n,n);return p.evaluate(()=>window.calls.at(-1));};
    await on.check();
    await save.click();
    await times.nth(0).fill("1700"); await temps.nth(0).fill("22");
    assert.equal(await times.nth(0).inputValue(),"17:00");
    await times.nth(1).fill("17:00"); await temps.nth(1).fill("19"); await temps.nth(1).blur();
    await save.click();
    await times.nth(1).fill("24:10"); await temps.nth(1).fill("");
    assert.equal(await times.nth(1).inputValue(),"24:10");    // retain invalid text, block the save
    await save.click();
    assert.equal(await p.evaluate(()=>window.calls.length),0);
    await times.nth(1).fill("6"); await temps.nth(1).fill(""); await temps.nth(1).blur();
    await save.click();
    assert.equal(await p.evaluate(()=>window.calls.length),0);      // no line, the same time twice, half a line
    await temps.nth(1).fill("19.5"); await temps.nth(1).blur();
    await f.locator('[data-preference="follow_day_plan"]').check();
    await save.click();
    out.saved=await sent(1);
    assert(!await f.locator(".pf-choices").isVisible() && !await f.locator("[data-preference=setpoint]").isVisible());
    assert.deepEqual([await times.nth(0).inputValue(),await temps.nth(1).inputValue(),await times.nth(2).inputValue()],["06:00","22",""]);
    await f.screenshot({path:D.out+"/1912-form-saved.png"});
    await on.uncheck();
    await save.click();
    out.off=await sent(2);
    assert(await f.locator(".pf-choices").isVisible());
    process.stdout.write(JSON.stringify(out));
    assert.deepEqual(errors,[]);
  } finally {await browser.close();}
})().catch(err=>{console.error(err);process.exit(1)});
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
async def test_the_form_and_the_line_in_every_language(hass):
    s = home(hass)
    source = profiles.Source(s.entry.entry_id, s.cycle.entity_id, "scope", None)
    row = profiles.present({ROOM: source}, dict(profiles={}, revision=1))[0]["profiles"][ROOM]
    fixture = blocked_case("missing_or_ambiguous_feedback")
    fixture["states"][SENSOR]["last_updated"] = dt_util.utcnow().isoformat()
    fixture["states"][CONTROL]["attributes"].update(blueprints={}, blueprint_catalog={}, native_control=dict(
        mode="off", phase="shadow", planner_api=1, requested_modes={ROOM: "act"}, function_modes={ROOM: "act"},
        functions={ROOM: "idle"}, function_backends={ROOM: "onecta"}, native_advice={"decisions": {ROOM: "no_opportunity"}}))
    stop = dict(wait=None, on_below_c=20.5, stop_c=21.0, target_c=21.2, rest_min=45, run_min=60)
    mine = stop | {"own_plan": True, "until": time.time() + 7200}
    shots = card.SHOTS / "v2"
    shots.mkdir(parents=True, exist_ok=True)
    data = json.dumps({"fixture": fixture, "files": [str(card.FRONT / n) for n in [*card.FILES, "dcm-native-words.js", "dcm-native-commission.js"]],
                       "langs": card.LANGS, "control": CONTROL, "out": str(shots), "fields": row["fields"], "values": row["values"],
                       "steps": [stop, stop | {"planned": "rest"}, mine | {"planned": "rest"}, mine | {"planned": "heat"},
                                 *(stop | {"compared": {"base_c": 21.0, "kwh": kwh, "cost": cost}}
                                   for kwh, cost in ((-1.4, -0.42), (0.8, 1.9), (0.1, 0.02), (-0.8, None), (0.0, 0.6), (0.0, -0.6), (None, 0.6)))]}, default=str)
    result = await hass.async_add_executor_job(lambda: subprocess.run(
        ["node", "-e", BROWSER], text=True, capture_output=True, timeout=110, check=False, input=data))
    assert result.returncode == 0, result.stderr[-1800:]
    out = json.loads(result.stdout.replace("\xa0", " "))
    for lang, (none, emhass, rest, heat, less, more, same, unpriced, same_cost_more, same_cost_less, unknown) in out["line"].items():
        point = "." if lang == "en" else ","
        assert none == emhass == "" and "DCM" in rest and f"21{point}0 °C" in rest and "DCM" in heat and f"21{point}2 °C" in heat, lang
        assert ":" in rest and "{" not in rest + heat + less + more + same + unpriced
        assert f"1{point}4 kWh" in less and f"0{point}42" in less and f"0{point}8 kWh" in more and f"1{point}90" in more
        assert "kWh" not in same and f"21{point}0 °C" in same and f"0{point}8 kWh" in unpriced and "€" not in unpriced
        assert "kWh" not in same_cost_more + same_cost_less and f"0{point}60" in same_cost_more and f"0{point}60" in same_cost_less
        assert same_cost_more != same_cost_less and not unknown
        assert less.replace(f"1{point}4", "").replace(f"0{point}42", "") != more.replace(f"0{point}8", "").replace(f"1{point}90", "")
    assert len({text for texts in out["labels"].values() for text in texts}) == 3 * len(card.LANGS)
    assert (out["saved"]["day_targets"], out["saved"]["follow_day_plan"]) == ("06:00=19.5,17:00=22", True)
    assert out["off"] == {**out["saved"], "day_targets": "off"}
    assert room(s, **{k: v for k, v in out["saved"].items() if k != "backend_order"})        # DCM accepts what the form sends


def test_every_card_shows_24_hours():
    for path in card.FRONT.glob("*.js"):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"""type ?= ?["']time["']|hour12""", text), path.name
        for found in re.finditer(r'hour: ?"2-digit"', text):
            assert "hourCycle" in text[max(0, found.start() - 90):found.end() + 90], (path.name, text.count("\n", 0, found.start()) + 1)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_through_the_integration(hass, tmp_path, monkeypatch, freezer, hass_admin_user):
    """Saved in the form, used by the plan of DCM and shown in the control sensor."""
    monkeypatch.setattr(hass.loop, "time", loop_clock.moving())
    entry, runtime, *_ = await pilot(hass, tmp_path, monkeypatch, freezer, "onecta", "act", standalone=True)
    c, user = entry.runtime_data, hass_admin_user.id
    try:
        assert c.room_rules is None
        change = edit(await call(hass, entry, "read_profiles", user=user), ROOM)
        change["values"] = {**change["values"], "day_targets": "00:00=19.5", "follow_day_plan": True}
        await call(hass, entry, "save_profile", user=user, **dict(change, mode="advise"))
        await runtime.scan()
        # Advice still displays the schedule without granting a shared actuator target.
        assert c.room_rules["day_targets"] == "00:00=19.5"
        assert c.room_targets["day_targets"] == "00:00=19.5" and c.room_day_target is None
        now = time.time()
        compared = {"base_c": 21.0, "kwh": -0.8, "cost": None}
        commit(c, Candidate(None, compared, c.room_rules, c.room_targets),
               source_receipt(hass, c, now), hass, now, {})
        assert c.room_compare == compared
        c.room_plan = {"ts": now, "rules": c.room_rules, "blocks": [{"start": now - 60, "end": now + 7200, "on": False}]}
        found = (await runtime.scan())["native_advice"]["room_stop"]
        assert (found["planned"], found["own_plan"], found["until"], found["target_c"]) == ("rest", True, now + 7200, 19.5)
        assert found["compared"] == compared and c.room_targets["day_targets"] == "00:00=19.5"
        # The next advisory must revoke even a previously displayed comparison
        # if the configured currency changes.
        hass.config.currency = "GBP"
        revoked = (await runtime.scan())["native_advice"]["room_stop"]
        assert "compared" not in revoked and c.room_compare is None
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_own_day_plan_row_expires_without_a_new_ha_state(tmp_path):
    """The Control row must not describe a finished block as the current plan."""
    fixture = blocked_case("missing_or_ambiguous_feedback")
    fixture["states"][SENSOR]["last_updated"] = dt_util.utcnow().isoformat()
    fixture["states"][CONTROL]["attributes"].update(blueprints={}, blueprint_catalog={}, native_control=dict(
        mode="off", phase="shadow", planner_api=1, requested_modes={ROOM: "act"}, function_modes={ROOM: "act"},
        functions={ROOM: "idle"}, function_backends={ROOM: "onecta"}, native_advice={"decisions": {ROOM: "no_opportunity"}}))
    js = PRELUDE + r"""
    const mount=async offset=>p.evaluate(({D,offset})=>{
      document.body.replaceChildren();
      const el=document.body.appendChild(document.createElement("daikin-planner-card")), fixture=structuredClone(D.fixture);
      el.setConfig({default_tab:"control",language:"en"});
      fixture.states[D.control].attributes.native_control.native_advice.room_stop={
        wait:null,on_below_c:20.5,stop_c:21.0,target_c:21.2,rest_min:45,run_min:60,
        own_plan:true,planned:"rest",until:Date.now()/1000+offset
      };
      el.hass={...fixture,language:"en",connected:true,user:{id:"a",is_admin:false},callWS:async()=>({})};
      window.expiryCard=el;
      return el.shadowRoot.querySelector('[data-pc-feature="room_temp_climate_start_stop"] [data-pc-room-wait]')?.textContent||"";
    },{D,offset});
    assert.match(await mount(7200),/DCM plans a rest until/);
    assert.equal(await mount(-60),"");
    assert.match(await mount(2.5),/DCM plans a rest until/);
    // No new HA event: the display deadline itself must retire the label.
    await p.waitForFunction(()=>!window.expiryCard.shadowRoot.querySelector(
      '[data-pc-feature="room_temp_climate_start_stop"] [data-pc-room-wait]')?.textContent,{},{timeout:8000});
    assert.deepEqual(errors,[]);
  } finally {await browser.close();}
})().catch(err=>{console.error(err);process.exit(1)});
"""
    data = {"fixture": fixture, "files": [str(card.FRONT / n) for n in card.FILES],
            "control": CONTROL, "out": str(tmp_path)}
    result = subprocess.run(["node", "-e", js], text=True, capture_output=True, timeout=40,
                            check=False, input=json.dumps(data, default=str))
    assert result.returncode == 0, result.stderr
