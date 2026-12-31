"""Shared Planner Hot Water advice projection, independently of final layout."""
import json
import re
import shutil
import subprocess
from html import unescape

import pytest

from tests.test_652_planner_card import FRONT

FILES = [str(FRONT / f"dcm-planner-{name}.js") for name in ("model", "i18n", "water")]
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")

OLDER_REPORTS = {
    "en": ("Second probe last reported", "Older second-probe reading"),
    "nl": ("Tweede sensor voor het laatst gemeld", "Oudere meting van tweede sensor"),
    "fr": ("Dernier relevé de la seconde sonde", "Relevé ancien de la seconde sonde"),
    "it": ("Ultima lettura della seconda sonda", "Lettura precedente della seconda sonda"),
}

CHECK = r"""
() => {
  const P = window.DaikinPlannerCardParts;
  const now = Date.parse("2026-10-25T00:00:00Z") / 1000;
  const allParts = (m) => Object.values(P.water.parts(m)).filter((x) => typeof x === "string").join("");   // #1828: the tab is built from parts
  const before = Date.now; Date.now = () => now * 1000;
  const model = (lang, plan, options = {}) => {
    const usage = "sensor.test_hotwater", other = "sensor.other_hotwater";
    const st = {state: options.state || "0", attributes: {
      ...(options.withTank ? {tank_c: 45, schedule: {reason: "no_schedule"}} : {}),
      ...(plan ? {comfort_plan: plan} : {}),
      ...(options.weekly ? {tank_c:46, hp_max_tank_c:56, profile:{ready:true,weekdays:{monday:{days:4}}},
        setpoint_advice:{needed_c:46, days:[{weekday:"monday",events:[
          {time:"07:00",reheat_day:"monday",reheat:"05:00",needed_c:45.5,p:1,kwh:1.2},
          {time:"19:00",reheat_day:"monday",reheat:"15:00",needed_c:48,p:1,kwh:1.1}]}]}} : {}),
      ...(options.emptyCache ? {reason:"no_tank",tank_installed:options.emptyCache === "installed"} : {})
    }};
    const hass = {
      language: lang, config: {time_zone: "Europe/Brussels", unit_system: {temperature: options.unit || "°C"}},
      states: { "sensor.plan": {state:"ok",attributes:{start:now-3600,end:now+23*3600}},
        [usage]: st, [other]: {state: "1", attributes: {comfort_plan: {
        status: "low", mode: "advice", estimated: true, as_of: now
      }}} },
      entities: {
        "sensor.plan": {platform:"daikin_cycle_ml",translation_key:"plan",device_id:"right"},
        [usage]: {platform: "daikin_cycle_ml", translation_key: "dhw_usage", device_id: "right"},
        [other]: {platform: "daikin_cycle_ml", translation_key: "dhw_usage", device_id: "wrong"}
      }
    };
    const card = P.model.buildModel(hass, {device_id: "right"}, {});
    if (options.renderRail) {
      const html = allParts(card);
      return {display: card.waterComfort.next.time, html};
    }
    if (options.renderTank) return { comfort: card.waterComfort,
      html: allParts(card).match(/<section class="hw-summary hw-tank-panel".*?<\/section>/s)?.[0] };
    if (options.renderTarget) return {target:card.waterComfort.next.target,
      text:card.waterComfort.next.targetText, html:allParts(card)};
    return options.emptyCache ? card.tabs : card.waterComfort;
  };
  const mk = (changes = {}) => ({
    mode: "advice", estimated: true, status: "enough", as_of: now - 20,
    until_ts: now + 5400, reason: "reserve_sufficient", tank_sample_ts: now-20, tank_c: 47.3, reserve_level: "high",
    next: {start_ts: now + 1800, target_c: 48.5, reason: "solar"},
    ...changes
  });
  const result = {};
  for (const lang of ["en", "nl", "fr", "it"]) {
    result[lang] = {
      normal: model(lang, mk()),
      learned: model(lang, mk({learned_week: [
        {reheat_ts:now+5400,draw_ts:now+7200,target_c:50},
        {reheat_ts:now+90000,draw_ts:now+97200,target_c:54,reheat_day:"monday",reheat:"15:00"},
        {reheat_ts:now+176400,target_c:null},
        {reheat_ts:now+262800,target_c:59}],
        learned_window: {reheat_ts:now+5400, as_of: now, start_ts: now + 3600, target_c: 51,
        reheat_day:"monday", reheat:"05:00", later_block: {start_ts: now + 5400, target_c: 52}, reason: "cop", draw_ts: now + 7200, demand_kwh: 1.5, reserve_kwh: 1, compared: 3,
        solar_kwh: 0.4, estimated_kwh: 0.6, cop: 3.2}}), {renderTarget:true, weekly:true}),
      laterFold: model(lang, mk({next:{start_ts:now+5400,target_c:null,reason:"price"}})),
      earlyRail: model(lang, mk(), {renderRail:true}),
      laterRail: model(lang, mk({next:{start_ts:now+5400,target_c:null,reason:"price"}}), {renderRail:true}),
      tomorrowRail: model(lang, mk({next:{start_ts:now+25*3600,target_c:null,reason:"price"}}), {renderRail:true}),
      immediateRail: model(lang, mk({status:"low",next:{start_ts:now-20,target_c:null,reason:"reserve"}}), {renderRail:true}),
      learning: model(lang, mk({status:"learning", reason:"learning_pattern"})),
      fallback: model(lang, mk({status:"learning", next:{start_ts:now+1800,target_c:null,reason:"fallback"}})),
      stale: model(lang, mk({tank_sample_ts:now-301})),
      offline: model(lang, mk({second_probe_display:{temp_c:52,reported_ts:now-5}}), {state:"unavailable"}),
      unknown: model(lang, mk({second_probe_display:{temp_c:52,reported_ts:now-5}}), {state:"unknown"}),
      dualFresh: model(lang, mk({second_probe_display:{temp_c:52,reported_ts:now-290}})),
      dualExpired: model(lang, mk({second_probe_display:{temp_c:52,reported_ts:now-301}})),
      secondFreshPrimaryStale: model(lang,mk({tank_sample_ts:now-301,
        second_probe_display:{temp_c:52,reported_ts:now-290}})),
      secondInvalid: model(lang,mk({second_probe_display:{temp_c:400,reported_ts:now-290}})),
      secondExpiredPrimaryStale: model(lang,mk({tank_sample_ts:now-301,
        second_probe_display:{temp_c:52,reported_ts:now-301}})),
      probeLabels: [false, true].flatMap(layout => [300, 301].map(age => model(lang, mk({
        tank_layout_r8t_upper:layout, second_probe_display:{temp_c:52,reported_ts:now-age},
      }), {renderTank:true}))),
      old: model(lang, null, {withTank:true}),
      installedEmpty: model(lang, mk({status:"unavailable",tank_c:null,tank_sample_ts:null}), {emptyCache:"installed"}),
      uninstalledEmpty: model(lang, mk({status:"unavailable",tank_c:null,tank_sample_ts:null}), {emptyCache:"unknown"}),
      command: model(lang, mk({mode:"act"})),
      incomplete: model(lang, mk({reason:"<malicious>",until_ts:"invalid",
        next:{start_ts:now+5400,target_c:null,reason:"__proto__"}})),
      expired: model(lang, mk({until_ts:now-1,next:{start_ts:now-1,reason:"solar"}})),
      oldAdvice: model(lang, mk({as_of:now-301})),
      staleWithSchedule: model(lang, mk({status:"unavailable",tank_c:null,tank_sample_ts:now-1400,
        next:{start_ts:now+5,target_c:60,reason:"warmer"},
        last_observation:{ts:now-1400,temp_c:27.3,reserve_level:"low"},
        scheduled_reheat:{as_of:now-7000,start_ts:now+5400,target_c:52}})),
      expiredSchedule: model(lang, mk({scheduled_reheat:{as_of:now-21601,start_ts:now+7200,target_c:52}})),
      unknownLevel: model(lang,mk({reserve_level:"42%"})),
      badTemperature: model(lang,mk({tank_c:"47.3"})),
      missingSample: model(lang,mk({tank_sample_ts:null})),
      shorterFreshness: model(lang,mk({freshness_s:10})),
      fahrenheit: model(lang,mk(),{unit:"°F"}),
      targetC: model(lang,mk({next:{start_ts:now+1800,target_c:50,reason:"solar"}}),{renderTarget:true}),
      targetF: model(lang,mk({next:{start_ts:now+1800,target_c:50,reason:"solar"}}),{renderTarget:true,unit:"°F"}),
      cold: model(lang,mk({tank_c:10})),
      colder: model(lang,mk({tank_c:4})),
      warm: model(lang,mk({tank_c:35})),
      hot: model(lang,mk({tank_c:60})),
      hotter: model(lang,mk({tank_c:80})),
    };
  }
  Date.now = before;
  return result;
}
"""

NODE_LOADER = """
const fs = require("node:fs"), vm = require("node:vm");
const cfg = JSON.parse(fs.readFileSync(0, "utf8"));
global.window = global;
for (const f of cfg.files) vm.runInThisContext(fs.readFileSync(f,"utf8"), {filename:f});
process.stdout.write(JSON.stringify(vm.runInThisContext("(" + cfg.check + ")")()));
"""

BROWSER_LOADER = """
const fs = require("node:fs");
const { chromium } = require("playwright");
const cfg = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const browser = await chromium.launch({args:["--no-sandbox"]});
  try {
    const page = await browser.newPage({viewport:{width:320,height:640}});
    for (const path of cfg.files) await page.addScriptTag({path});
    process.stdout.write(JSON.stringify(await page.evaluate("(" + cfg.check + ")()")));
  } finally { await browser.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
"""


def _run(script):
    proc = subprocess.run(["node", "-e", script], input=json.dumps({"files": FILES, "check": CHECK}),
                          capture_output=True, text=True, timeout=60, check=False)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def _assert_output(result):
    assert len({v["normal"]["title"] for v in result.values()}) == 4
    for lang, v in result.items():
        # A 230 L tank and 1.2 kWh draw used to show 46 °C beside the 51 °C live target.
        html = v["learned"]["html"]
        outlook = html.split('data-hw-disclosure="reheats"', 1)[1].split("</details>", 1)[0]
        assert "51 °C" in outlook and "54 °C" in outlook and "50 °C" not in outlook
        assert "59 °C" not in outlook and "undefined" not in outlook and outlook.count("<tr>") == 5
        draws = html.split('data-hw-disclosure="weekly"', 1)[1].split("</details>", 1)[0]
        assert "<td>51 °C</td>" in draws and "<td>54 °C</td>" in draws
        assert "<td>46 °C</td>" not in draws and "<td>48 °C</td>" not in draws
        assert "Onecta" in v["learned"]["html"] and "52 °C" in v["learned"]["html"]
        assert v["learned"]["target"] == 51 and "COP" in v["learned"]["html"]
        assert ("1.5 kWh" if lang == "en" else "1,5 kWh") in v["learned"]["html"]
        normal = v["normal"]
        assert normal["status"] == "enough" and normal["mode"] == "advice" and normal["estimated"]
        assert normal["until"] is not None
        assert normal["reserveLevel"] == "high"
        assert normal["tankTemperature"] == ("47.3 °C" if lang == "en" else "47,3 °C")
        assert v["fahrenheit"]["tankTemperature"] == ("117.1 °F" if lang == "en" else "117,1 °F")
        assert v["unknownLevel"]["reserveLevel"] is None
        assert v["fahrenheit"]["thermalColor"] == normal["thermalColor"]
        assert v["cold"]["thermalColor"] == v["colder"]["thermalColor"] == "rgb(38, 117, 246)"
        assert v["hot"]["thermalColor"] == v["hotter"]["thermalColor"] == "rgb(224, 56, 70)"
        assert v["warm"]["thermalColor"] == "rgb(139, 156, 95)"
        for unverified in ("badTemperature", "missingSample", "shorterFreshness", "stale", "offline"):
            assert v[unverified]["tankTemperature"] is None and v[unverified]["reserveLevel"] is None
            assert v[unverified]["thermalColor"] is None
        assert normal["next"]["target"] == 48.5
        for key, display in (("targetC", "50 °C"), ("targetF", "122 °F")):
            target = v[key]
            assert target["target"] == 50 and target["text"].endswith(display), (lang, key, target["text"])
            assert display in target["html"]
            unwanted = "50 °C" if key == "targetF" else "122 °F"
            assert unwanted not in target["html"]
        assert ("48.5" if lang == "en" else "48,5") in normal["next"]["targetText"]
        assert "02:30" in normal["next"]["time"] and "02:30" in v["laterFold"]["next"]["time"]
        assert normal["next"]["time"] != v["laterFold"]["next"]["time"]
        for name in ("earlyRail", "laterRail", "tomorrowRail", "immediateRail"):
            rail = v[name]
            assert rail["display"] + "</time>" in rail["html"], (lang, name, rail)
        stale = v["staleWithSchedule"]
        assert stale["history"]["temperature"] == ("27.3 °C" if lang == "en" else "27,3 °C")
        assert stale["history"]["reserveLevel"] == "low"
        assert stale["tankTemperature"] is stale["reserveLevel"] is stale["next"] is None
        assert stale["normal"]["target"] == ("52.0 °C" if lang == "en" else "52,0 °C")
        assert v["expiredSchedule"]["normal"] is None
        assert v["learning"]["next"] is None
        assert v["fallback"]["next"]["fallback"] and v["fallback"]["next"]["target"] is None
        for stale in ("stale", "offline", "unknown", "oldAdvice"):
            assert v[stale]["status"] == "unavailable"
            assert v[stale]["next"] is None and v[stale]["until"] is None
        for name in ("offline", "unknown"):
            case = v[name]
            assert case["tankTemperature"] is case["secondProbe"]["temperature"] is case["expires"] is None
            assert case["history"]["temperature"] == normal["tankTemperature"]
            assert case["secondProbe"]["current"] is False
            assert case["secondProbe"]["time"] is None
        assert normal["secondProbe"] is None
        assert v["dualFresh"]["secondProbe"]["current"] is True
        assert v["dualFresh"]["expires"] == normal["expires"] - 270
        assert v["dualExpired"]["secondProbe"]["temperature"] == v["dualFresh"]["secondProbe"]["temperature"]
        assert v["dualExpired"]["secondProbe"]["current"] is False
        assert v["dualExpired"]["expires"] == normal["expires"]
        assert v["secondFreshPrimaryStale"]["secondProbe"]["current"] is True
        assert v["secondFreshPrimaryStale"]["expires"] == v["dualFresh"]["expires"]
        assert v["secondFreshPrimaryStale"]["next"] is None
        assert v["secondInvalid"]["expires"] == normal["expires"]
        both_expired = v["secondExpiredPrimaryStale"]
        assert both_expired["expires"] is None and both_expired["next"] is None
        for ix, rendered in enumerate(v["probeLabels"]):
            current = ix % 2 == 0
            c = rendered["comfort"]
            assert c["secondProbe"]["current"] is current
            assert c["next"]["target"] == 48.5
            text = unescape(rendered["html"])
            report = re.findall(r'<div class="hw-measure">([^<]+)</div>', text)[-1]
            aria = re.search(r'<svg class="hw-tank[^>]+aria-label="([^"]+)"', text).group(1)
            assert c["secondProbe"]["time"] in report and report in aria
            assert c["secondProbe"]["temperature"] in aria
            labels = OLDER_REPORTS[lang]
            assert labels[0 if current else 1] in report
            if not current:
                pos = "top" if ix >= 2 else "lower"
                assert f'class="probe-band probe-older" data-tank-probe="{pos}"' in text
        assert v["expired"]["next"] is None and v["expired"]["until"] is None
        assert v["old"] is None and v["command"] is None
        assert "water" in v["installedEmpty"] and "water" not in v["uninstalledEmpty"]
        assert v["incomplete"]["reason"] is None and v["incomplete"]["next"] is None


def test_hot_water_advice_projection():
    _assert_output(_run(NODE_LOADER))


def test_hot_water_advice_in_chromium():
    probe = subprocess.run(
        ["node", "-e", "const fs=require('node:fs'); process.exit(fs.existsSync(require('playwright').chromium.executablePath().replace('chromium-', 'chromium_headless_shell-').replace('chrome-linux64/chrome','chrome-headless-shell-linux64/chrome-headless-shell')) ? 0 : 1)"],
        capture_output=True, timeout=20, check=False,
    )
    if probe.returncode:
        pytest.skip("Playwright Chromium not provisioned")
    _assert_output(_run(BROWSER_LOADER))


CARD_BROWSER = r"""
const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright");
const cfg = JSON.parse(fs.readFileSync(0, "utf8"));
const assert = require("node:assert/strict");
(async () => {
  const b = await chromium.launch({args:["--no-sandbox"]});
  try {
    const mobile = cfg.mobile;
    const width = mobile ? 320 : 1000;
    const page = await b.newPage({
      viewport:{width,height:900}, hasTouch:mobile, isMobile:mobile,
      reducedMotion:mobile ? "no-preference" : "reduce", colorScheme:mobile ? "light" : "dark"
    });
    const NOW = "2026-12-14T11:00:00Z";
    await page.clock.install({time: new Date(NOW)});
    await page.setContent(`<meta name="viewport" content="width=device-width, initial-scale=1">
      <style>body{margin:0;padding:8px;font:14px/1.35 system-ui;color:var(--primary-text-color);
      background:var(--primary-background-color);--primary-text-color:${mobile ? "#17242d" : "#f1f5f8"};
      --secondary-text-color:${mobile ? "#44535e" : "#bdcbd5"};
      --primary-background-color:${mobile ? "#f8fafc" : "#172027"};
      --secondary-background-color:${mobile ? "#edf4f9" : "#24343f"};
      --divider-color:${mobile ? "#aabfcf" : "#526775"};--dcm-accent:#0097e0}
      daikin-planner-card,ha-card{display:block;max-width:100%}</style>`);
    for (const f of cfg.files) await page.addScriptTag({path:f});
    await page.evaluate(({mobile, NOW, learning}) => {
      const now = new Date(NOW).getTime() / 1000;
      const planId = "sensor.test_plan", waterId = "sensor.test_water";
      const flags = {status:"enough", estimated:true, mode:"advice", reason:"reserve_sufficient",
        as_of:now-10, tank_sample_ts:now-20, until_ts:now+3600, heating:false,
        learned_week:Array.from({length:7},(_,i)=>({reheat_ts:now+3600+i*86400,
          draw_ts:now+10800+i*86400,target_c:i===4 ? null : i<5 ? 50 : 53})),
        tank_c:47.3, reserve_level:mobile ? "high" : "medium",
        next:{start_ts:now+3600,target_c:49.5,reason:"warmer"},
        scheduled_reheat:{as_of:now-5200,start_ts:now+24*3600,target_c:52}};
      const hass = {
        language: mobile ? "en" : "fr", config:{time_zone:"Europe/Brussels"},
        states:{
          [planId]:{state:"ok",last_updated:NOW,attributes:{now:now-20,start:now-39600,end:now+46800,
            tank:[{ts:now-4*3600,v:52},{ts:now-3*3600,v:49},{ts:now-3600,v:45},{ts:now-20,v:47}],
            actions:[{kind:"dhw_reheat",start:now+3600,end:now+5400}],
            tank_plan:[{ts:now,v:47},{ts:now+1800,v:45},{ts:now+3600,v:51}]}},
          [waterId]:{state:"2.4",last_updated:NOW,attributes:{tank_c:47, learning_v2:learning, hp_max_tank_c:56, profile:{ready:true,weekdays:{}}, draws_today:2,standing_loss_kwh_day:1.1,
            draws:[{onset_ts:now-10800,kwh:.8},{onset_ts:now-3600,kwh:1.6}],comfort_plan:flags}}
        },
        entities:{[planId]:{platform:"daikin_cycle_ml",translation_key:"plan",device_id:"hp"},
          [waterId]:{platform:"daikin_cycle_ml",translation_key:"dhw_usage",device_id:"hp"}},
        callService() { throw new Error("Advice view must not call services"); }
      };
      const card = document.createElement("daikin-planner-card");
      card.setConfig({device_id:"hp", default_tab:"water"}); card.hass=hass;
      document.body.append(card);
      window.setConnection = connected => { hass.connected = connected; card.hass = {...hass}; };
      window.setSecondProbe = (enabled) => {
        // The Playwright clock continues advancing during preceding UI actions.
        // Anchor this newly arriving report to the clock at receipt, not setup.
        if (enabled) flags.second_probe_display = {temp_c:52,reported_ts:Date.now()/1000-290};
        else delete flags.second_probe_display;
        hass.states[waterId].last_updated = "second probe " + enabled;
        card.hass = hass;
      };
      window.changeDisplayUnit = (unit) => {
        hass.config.unit_system = {temperature:unit};
        flags.next.target_c = 50;
        hass.states[waterId].last_updated = "display unit " + unit;
        card.hass = hass;
      };
      window.shiftLegacyPlan = (seconds) => {
        hass.states[planId].attributes.actions[0].start = now + 3600 + seconds;
        hass.states[planId].last_updated = "legacy shift " + seconds;
        card.hass = hass;
      };
      window.setReserve = (level, temp, status = "enough") => {
        flags.reserve_level = level;
        flags.tank_c = temp;
        flags.status = status;
        flags.reason = status === "low" ? "reserve_low" : "reserve_sufficient";
        hass.states[waterId].last_updated = "reserve " + level + " " + temp;
        card.hass = hass;
      };
      window.setShowerDay = () => {
        const a = hass.states[waterId].attributes;
        a.draws_today = 5;
        a.litres_40_today = 240;
        a.draws = [5400,4800,4200,3600,2400].map((s, i) => ({onset_ts:now-s,kwh:i === 4 ? 6.71 : .41}));
        flags.last_observation = {ts:now-1200,temp_c:27.3,reserve_level:"low"};
        flags.tank_sample_ts = now-1200;
        flags.tank_c = null;
        hass.states[waterId].last_updated = "shower-day fixture";
        card.hass = hass;
      };
      window.boostCalls = [];
      window.enableBoostPreview = (admin = true) => {
        hass.user = {is_admin:admin};
        // The request is tied to the tank entity, not a different sensor on the card.
        hass.entities[planId].config_entry_id = "other_entry";
        hass.entities[waterId].config_entry_id = "tank_entry";
        hass.states[waterId].attributes.extra_boost = {state:"idle",can_preview:true};
        hass.states[waterId].last_updated = "boost ready " + admin;
        hass.callWS = async (msg) => {
          window.boostCalls.push(msg);
          return {response:{state:"preview",reason:"solar",start_ts:now+3600,ready_by_ts:now+7200,target_c:49.5}};
        };
        card.hass = hass;
      };
      window.setVerifiedHeat = () => {
        flags.heating = true;
        hass.states[waterId].last_updated = "source change";
        card.hass = hass;
      };
    }, {mobile, NOW, learning:cfg.learning});
    const card = page.locator("daikin-planner-card");
    await card.locator('[data-dp-page="details"]').click();     // #1828: the measurements are on the details page
    await card.locator(".hw-tank").waitFor();
    assert.equal(await card.locator(".hw-tank.heating").count(),0);
    const geometry = await card.locator(".dp-old.hw-design, .hw-design").first().evaluate(el=>({
      scroll:el.scrollWidth, client:el.clientWidth
    }));
    assert.ok(geometry.scroll <= geometry.client + 1);
    assert.equal(await card.locator(".hw-stats dd").count(),3);
    assert.equal(await card.locator(".hw-rail time").count(),3);
    const setupLink = card.locator('.hw-blueprint button[data-tab="control"]');
    assert.equal(await card.locator('a[href*="blueprint_import"]').count(), 0);
    assert.match(await setupLink.innerText(), mobile ? /Open Control/ : /Ouvrir Pilotage/);
    assert.match(await card.locator(".hw-blueprint p").innerText(), mobile ? /Advise/ : /mode Conseil/);
    assert.ok((await setupLink.boundingBox()).height >= 44);
    const readout = card.locator(".hw-tank .readout");
    const tank = card.locator(".hw-tank");
    assert.equal(await readout.textContent(), mobile ? "47.3 °C" : "47,3 °C");
    assert.match(await tank.getAttribute("aria-label"), mobile ? /Measured.*47\.3 °C/ : /mesurée.*47,3 °C/);
    await page.evaluate(() => window.changeDisplayUnit("°F"));
    assert.match(await card.locator(".hw-reason").innerText(),/122 °F/);
    assert.doesNotMatch(await card.locator(".hw-reason").innerText(),/50 °C/);
    await page.evaluate(() => window.changeDisplayUnit("°C"));
    assert.match(await card.locator(".hw-reason").innerText(),/50 °C/);
    const initialReserve = mobile ? "high" : "medium";
    assert.match(await tank.getAttribute("class"), new RegExp("reserve-" + initialReserve));
    const artworkGeometry = await tank.locator(".temp-zone-alone").getAttribute("height");
    const color = () => tank.evaluate(el=>getComputedStyle(el).color);
    const paint = () => tank.locator(".temp-zone-alone").evaluate(el=>getComputedStyle(el).fill);
    let coldPaint;
    for (const [t, expected] of [[4,"rgb(38, 117, 246)"],[10,"rgb(38, 117, 246)"],
             [35,"rgb(139, 156, 95)"],[60,"rgb(224, 56, 70)"],[80,"rgb(224, 56, 70)"]]) {
      await page.evaluate(({level,t}) => window.setReserve(level,t), {level:initialReserve,t});
      assert.equal(await color(),expected);
      assert.equal(await tank.locator(".temp-zone-alone").getAttribute("height"),artworkGeometry);
      if (t===10) coldPaint=await paint();
      if (t===60) assert.notEqual(await paint(),coldPaint);
    }
    await page.evaluate(() => window.setReserve("low", 36.2));
    assert.match(await tank.getAttribute("class"), /reserve-low/);
    assert.equal(await readout.textContent(), mobile ? "36.2 °C" : "36,2 °C");
    assert.equal(await tank.locator(".temp-zone-alone").getAttribute("height"),artworkGeometry);
    assert.match(await card.locator(".hw-reserve-label").innerText(), mobile ? /Estimated reserve.*low/ : /Réserve estimée.*basse/);
    await page.evaluate(() => window.setReserve(null, 47.3));
    assert.match(await tank.getAttribute("class"), /reserve-unknown/);
    assert.equal(await tank.locator(".band").count(),0);
    assert.match(await tank.getAttribute("class"), /thermal/);
    assert.equal(await readout.textContent(), mobile ? "47.3 °C" : "47,3 °C");
    await page.evaluate((level) => window.setReserve(level, 47.3), initialReserve);
    assert.equal(await card.locator(".hw-timeline svg").count(),0);
    const stopTimes = await card.locator(".hw-stop-time").allTextContents();
    assert.deepEqual(stopTimes.slice(0, 2), ["11:00","12:00"]);
    assert.match(stopTimes[2], /(?:Tue|mar\.).*12:00/i);
    assert.match(await card.locator(".hw-reason").innerText(), /13:00/);
    await card.locator(".hw-activity-detail summary").click();
    for (const stop of await card.locator(".hw-stop").all()) {
      assert.ok(await stop.evaluate(el=>el.scrollWidth <= el.clientWidth + 1));
    }
    await card.locator(".hw-activity-detail summary").click();
    const artwork = await tank.evaluate(el=>{
      const body=el.querySelector(".shell").getBoundingClientRect();
      const svg=el.getBoundingClientRect();
      const text=el.querySelector(".readout");
      const plate=el.querySelector(".readout-bg");
      const t=text.getBoundingClientRect(), p=plate.getBoundingClientRect();
      const lum = element => getComputedStyle(element).fill.replace("srgb","").match(/[\d.]+/g).slice(0,3)
        .map((val,_,a)=>Number(val)/(a.some(n=>Number(n)>1) ? 255 : 1)).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4)
        .reduce((sum,v,i)=>sum+[.2126,.7152,.0722][i]*v,0);
      const l1=lum(text), l2=lum(plate.parentElement.querySelector(".temp-zone-alone"));
      return { w:body.width, h:body.height, svgW:svg.width, font:parseFloat(getComputedStyle(text).fontSize),
        inside:t.left>=p.left&&t.right<=p.right&&t.top>=p.top&&t.bottom<=p.bottom,
        contrast:(Math.max(l1,l2)+.05)/(Math.min(l1,l2)+.05) };
    });
    assert.ok(artwork.w >= (mobile ? 110 : 130) && artwork.h >= (mobile ? 125 : 170), JSON.stringify(artwork));
    assert.ok(artwork.w / artwork.svgW > .9, "actual tank body should use the viewBox");
    assert.ok(artwork.inside && artwork.font >= 18 && artwork.contrast >= 4.5, JSON.stringify(artwork));
    assert.ok(await card.locator(".hw-week").isVisible());
    const more = card.locator(".hw-details summary").first();
    if (mobile) await more.tap();
    else { await more.focus(); await page.keyboard.press("Space"); }
    assert.ok(await card.locator(".hw-details").evaluate(el=>el.open));
    assert.match(await card.locator(".hw-week").innerText(), mobile ? /weekly pattern/i : /profil|hebdomadaire/i);
    const outlook = card.locator('[data-hw-disclosure="reheats"]');
    await outlook.locator("summary").click();
    assert.equal(await outlook.locator("tbody tr").count(),7);
    assert.match(await outlook.innerText(), /53 °C/);
    assert.ok(await outlook.evaluate(el=>el.scrollWidth <= el.clientWidth + 1));
    if (cfg.shots) {
      fs.mkdirSync(cfg.shots,{recursive:true});
      await outlook.screenshot({path:path.join(cfg.shots,mobile?"week-mobile.png":"week-desktop.png")});
    }
    await outlook.locator("summary").click();
    const report = card.locator(".hw-learning");
    await report.locator("summary").click();
    assert.equal(await report.locator("table:not(.hw-ordered-models) tbody tr").count(),4);
    assert.equal(await report.locator(".hw-ordered-models tbody tr").count(),2);
    assert.equal(await report.locator(".hw-learning-policy").count(),1);
    assert.equal(await report.locator(".hw-learning-models").count(),1);
    assert.match(await report.innerText(), /±30 min/);
    assert.doesNotMatch(await report.innerText(),/undefined|NaN|Infinity/);
    assert.ok(await report.evaluate(el=>el.scrollWidth <= el.clientWidth + 1));
    if (cfg.shots) await report.screenshot({path:path.join(cfg.shots,mobile?"learning-mobile.png":"learning-desktop.png")});
    const forecast = card.locator('.hw-temperature svg path[stroke-dasharray]');
    const measured = card.locator('.hw-temperature .tank-recorded');
    assert.equal(await forecast.count(),1);
    assert.match(await measured.getAttribute("d"),/M.*M/);
    await page.evaluate(() => window.setConnection(false));
    assert.deepEqual(await card.evaluate(el=>[el._m.waterComfort.tankTemperature,el._m.waterComfort.activity,
      el._m.waterComfort.next,el._m.waterComfort.status,el._m.waterComfort.normal]),[null,null,null,"unavailable",null]);
    assert.equal(await forecast.count(),0,"offline forecast line is withheld");
    assert.match(await tank.getAttribute("class"),/historical/);
    await page.evaluate(() => window.setConnection(true));
    assert.doesNotMatch(await tank.getAttribute("class"),/historical/);
    await page.evaluate(() => window.setSecondProbe(true));
    const companion = card.locator('[data-tank-probe="lower"]');
    assert.doesNotMatch(await companion.getAttribute("class"), /probe-older/);
    assert.match(await card.locator('[data-tank-probe="top"] .readout').textContent(), /52[.,]0 °C/);
    const caption = card.locator(".hw-status .hw-measure").last();
    const before = await caption.innerText();
    assert.match(before, mobile ? /Second probe last reported/ : /Dernier relevé de la seconde sonde/);
    const reportTime = before.match(/\d{2}:\d{2}/)[0];
    await page.clock.fastForward(10100);
    assert.match(await companion.getAttribute("class"), /probe-older/);
    const after = await caption.innerText();
    assert.match(after, mobile ? /Older second-probe reading/ : /Relevé ancien de la seconde sonde/);
    assert.ok(after.includes(reportTime));
    assert.ok((await tank.getAttribute("aria-label")).includes(after));
    assert.match(await companion.locator(".readout").textContent(), /52[.,]0 °C/);
    assert.doesNotMatch(await tank.getAttribute("class"), /historical/);
    assert.match(await card.locator(".hw-reason").innerText(), mobile ? /Next/ : /Prochaine/);
    await page.evaluate(() => window.setSecondProbe(false));
    await page.evaluate(() => window.shiftLegacyPlan(900));
    assert.equal(await forecast.count(),0);
    assert.equal(await measured.count(),1);
    assert.equal(await card.locator(".hw-rail time").count(),3);
    assert.doesNotMatch(await card.locator(".hw-legend").innerText(),/Dashed|Pointillés/);
    await page.evaluate(() => window.shiftLegacyPlan(0));
    assert.equal(await forecast.count(),1);
    const event = card.locator(".hw-event-details summary").first();
    if (mobile) await event.tap();
    else { await event.focus(); await page.keyboard.press("Enter"); }
    assert.equal(await card.locator(".hw-event-details details[open]").count(),1);
    await page.evaluate(() => window.setVerifiedHeat());
    assert.equal(await card.locator(".hw-tank.heating").count(),1);
    const animation = await card.locator(".hw-tank .steam").evaluate(el=>getComputedStyle(el).animationName);
    assert.equal(animation,mobile ? "hw-steam" : "none");
    assert.ok(await card.locator(".hw-details").evaluate(el=>el.open));
    // Capture the closed, uncluttered first screen for review.
    await card.locator(".hw-details summary").first().click();
    if (cfg.shots) {
      fs.mkdirSync(cfg.shots,{recursive:true});
      const shape = mobile ? "mobile-light" : "desktop-dark";
      await page.evaluate(() => window.setReserve("low",10,"low"));
      assert.match(await readout.textContent(), /10[.,]0 °C/);
      await card.screenshot({path:path.join(cfg.shots,"hot-water-cold-" + shape + ".png")});
      await page.evaluate(() => window.setReserve("high",60));
      assert.match(await readout.textContent(), /60[.,]0 °C/);
      await card.screenshot({path:path.join(cfg.shots,"hot-water-hot-" + shape + ".png")});
      await page.evaluate(() => window.setReserve("high",47.3));
    }
    await page.clock.fastForward(302000);
    assert.equal(await outlook.count(),0);
    assert.equal(await report.locator("dl").count(),1);
    assert.equal(await card.locator(".hw-tank.heating").count(),0);
    assert.equal(await readout.textContent(), mobile ? "47.3 °C" : "47,3 °C");
    assert.match(await tank.getAttribute("class"), /historical/);
    assert.doesNotMatch(await tank.getAttribute("class"), /thermal/);
    assert.equal(await tank.getAttribute("style"),null);
    assert.match(await tank.getAttribute("aria-label"),mobile ? /Last measured/ : /Dernière mesure/);
    assert.match(await card.locator(".hw-reserve-label").innerText(), mobile ? /last reading/ : /dernière mesure/);
    assert.match(await card.locator(".hw-native-schedule").textContent(), mobile ? /Scheduled reheat.*12:00/s : /Chauffe programmée.*12:00/s);
    assert.equal(await card.locator(".hw-rail time").count(),3);
    await page.evaluate(() => window.setShowerDay());
    assert.match(await readout.textContent(), /27[.,]3 °C/);
    assert.match(await tank.getAttribute("class"), /reserve-low historical/);
    await card.locator(".hw-details summary").first().click();
    assert.equal(await card.locator(".hw-event-details time").count(),5);
    assert.match(await card.locator(".hw-details").innerText(), /240 L.*40 °C/);
    assert.equal(await card.locator("button[data-action='boost']").count(),0);
    assert.equal(await card.locator("[data-hw-boost]").count(),0);
    await card.locator(".dp-back").click();                      // asking for extra hot water is on the first page
    await page.evaluate(() => window.enableBoostPreview(false));
    await card.locator(".dp-boost > summary").click();
    const extra = card.locator(".hw-extra");
    const button = extra.locator('[data-hw-boost="preview"]');
    assert.ok(await button.isDisabled());
    await page.evaluate(() => window.enableBoostPreview(true));
    assert.ok(await button.isEnabled());
    if (mobile) await button.tap();
    else { await button.focus(); await page.keyboard.press("Enter"); }
    await extra.getByRole("status").getByText(mobile ? /Preview only/ : /Aperçu uniquement/).waitFor();
    assert.match(await extra.innerText(), /13:00/);
    assert.match(await extra.innerText(), /14:00/);
    assert.match(await extra.innerText(), /49[.,]5 °C/);
    assert.equal(await extra.locator('[data-hw-boost="cancel"]').count(),0);
    assert.deepEqual(await page.evaluate(() => window.boostCalls), [{type:"call_service",domain:"daikin_cycle_ml",
      service:"request_dhw_boost",service_data:{entry_id:"tank_entry"},return_response:true}]);
    assert.ok(await extra.evaluate(el=>el.scrollWidth <= el.clientWidth + 1));
  } finally { await b.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
"""


@pytest.mark.parametrize("mobile", [True, False])
def test_deployed_hot_water_card_responsive(mobile):
    import os

    from tests.test_652_planner_card import FILES as CARD_FILES

    probe = subprocess.run(["node", "-e", "require('playwright')"], capture_output=True, timeout=20, check=False)
    if probe.returncode:
        pytest.skip("Playwright not installed")
    from tests.test_1453_water_learning import panel_report

    cfg = {"files": [str(FRONT / f) for f in CARD_FILES], "mobile": mobile, "learning": panel_report(),
           "shots": os.environ.get("DCM_HOTWATER_SCREENSHOTS")}
    proc = subprocess.run(["node", "-e", CARD_BROWSER], input=json.dumps(cfg), capture_output=True,
                          text=True, timeout=90, check=False)
    assert proc.returncode == 0, proc.stderr
