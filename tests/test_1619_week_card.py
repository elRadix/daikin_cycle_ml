"""#1619: the hot-water week in the Planner: advice per day, two presses to change it."""
from __future__ import annotations

import json
import os
import subprocess
from typing import Any

import pytest

from tests.test_652_planner_card import FILES, FRONT, LANGS, _clock, _hot_water, _states
from tests.test_native_cards_responsive import _playwright

DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
BROWSER = r"""
const { chromium } = require("playwright"), fs = require("fs"), assert = require("node:assert/strict");
const D = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch(process.env.DCM_TEST_CHROMIUM ? { executablePath: process.env.DCM_TEST_CHROMIUM } : {});
  const p = await b.newPage({ viewport: { width: 390, height: 900 }, deviceScaleFactor: 2, timezoneId: "UTC" }), errors = [], out = { text: {} };
  p.on("pageerror", (e) => errors.push(e.message));
  await p.setContent("<style>body{margin:0;font:15px sans-serif;--secondary-text-color:#5f6b76;--secondary-background-color:#f2f5f8;--divider-color:#d5dbe1;--card-background-color:#fff;--primary-text-color:#1b2733;--primary-color:#097cb1}daikin-planner-card,ha-card{display:block}</style>");
  await p.addScriptTag({ content: "customElements.define('ha-card',class extends HTMLElement{});" });
  for (const f of [D.setup, ...D.files]) await p.addScriptTag({ content: fs.readFileSync(f, "utf8") });
  await p.clock.install({ time: new Date(D.clock * 1000) });
  await p.evaluate((D) => {
    window.calls = []; window.at = D.clock;
    window.mount = (lang) => {
      document.querySelector("daikin-planner-card")?.remove();
      const card = document.createElement("daikin-planner-card");
      card.setConfig({ language: lang, default_tab: "water" });
      document.body.append(card);
      window.states = structuredClone(D.base.states);
      window.push = (patch = {}) => {
        const old = window.states[D.sensor];
        window.states = { ...window.states, [D.sensor]: { ...old, last_updated: String(Math.random()),
          attributes: { ...old.attributes, week_plan: { ...old.attributes.week_plan, ...patch } } } };
        card.hass = { ...D.base, states: window.states, language: lang, locale: { language: lang }, connected: true, user: { is_admin: true },
          callService: async () => { throw new Error("DCM checks and sends"); },
          callWS: async (a) => { if (!["daikin_cycle_ml/hot_water_week", "daikin_cycle_ml/hot_water_once"].includes(a.type)) return {}; window.calls.push(a); if (window.refuse) throw { code: window.refuse }; return { at: D.clock }; } };
      };
      window.push();
    };
  }, D);
  const plan = p.locator("daikin-planner-card .hw-plan7"), day = (n) => plan.locator(".hw-plan7-day").nth(n);
  const act = (name) => plan.locator(`.hw-plan7-panel [data-hw-week=${name}]`), tap = (n) => day(n).locator(".hw-plan7-row").click(), said = () => plan.innerText();
  const level = (v) => plan.locator(`[data-hw-week=level][data-level=${v}]`);
  const also = (n) => plan.locator(`[data-hw-week=also][data-day="${n}"]`);
  await p.clock.setSystemTime(new Date("2026-12-27T23:30:00Z"));
  await p.evaluate(() => window.mount("en"));
  assert.equal(await day(0).locator(".hw-plan7-row").getAttribute("aria-label").then(t=>t.includes("Today")),true);
  assert.equal(await day(0).locator("i.now").getAttribute("style"),"left:2.08%");
  await p.clock.setSystemTime(new Date(D.clock*1000));
  for (const lang of D.langs) {
    await p.evaluate((l) => window.mount(l), lang);
    await tap(5); out.text[lang] = await said();                           // Saturday: DCM watches
    await tap(1); await act("take").click(); await also(3).click(); await level("eco").click();
    out.text[lang] += await said();
    assert.ok(await p.evaluate(() => { const c = document.querySelector("daikin-planner-card").shadowRoot.querySelector(".hw-plan7"); return c.scrollWidth <= c.clientWidth + 1; }), lang);
    if (D.shots && ["nl", "en", "de"].includes(lang)) await plan.screenshot({ path: `${D.shots}/week-${lang}.png` });
  }
  await p.evaluate(() => window.mount("en"));
  await tap(1); await act("take").click(); await also(5).click();
  await p.evaluate(() => {
    for (const s of Object.values(window.states)) if (s.attributes.week_plan) {
      window.push({days:s.attributes.week_plan.days.map((row,i)=>i===1?{...row,runs:[43200,79200]}:row)});
      break;
    }
  });
  assert.match(await said(),/Tuesday, Saturday/);
  await act("send").click();
  assert.equal(await p.evaluate(()=>calls.length),0,'never send only the remaining subset of selected days');
  assert.match(await said(),/no room for a run/);
  await p.evaluate(() => window.mount("en"));
  if (D.shots) await plan.screenshot({ path: `${D.shots}/week-closed.png` });
  assert.equal(await plan.locator("i.is-tip").count(), 2);                 // Tuesday, and the legend
  await tap(1); await act("take").click();
  await act("later").click(); await act("later").click();                  // never later than fits
  assert.match(await plan.locator("output").innerText(), /22:30/);
  for (let i = 0; i < 3; i++) await act("earlier").click();
  await also(5).click(); await also(6).click(); await also(6).click();
  await p.evaluate(() => window.push());                                   // a new state does not lose the choice
  assert.match(await said(), /Add a run at 21:00 every week on: Tuesday, Saturday/);
  assert.equal(await p.evaluate(() => window.calls.length), 0);
  await act("send").click();
  assert.match(await said(), /Waiting until Daikin shows the change/);
  await tap(3);
  assert.equal(await plan.locator(".hw-plan7-panel button").count(), 0);   // one change at a time
  await p.evaluate(() => window.push({ request: { at: window.at, state: "done" } }));
  assert.match(await said(), /Confirmed: Daikin shows/);
  await act("remove").click(); await act("cancel").click(); await tap(3);
  await tap(2); await act("take").click();
  assert.match(await said(), /Remove the run of 12:00 every week on: Wednesday/);
  await act("send").click();
  await p.evaluate(() => window.push({ request: { at: window.at, state: "late" } }));
  assert.match(await said(), /does not show the change yet/);
  await p.evaluate(() => window.push({ request: { at: window.at, state: "refused" } }));
  assert.match(await said(), /did not accept the change. Your schedule is as it was/);
  await p.evaluate(() => { window.push({ request: null }); });
  await tap(0); assert.equal(await act("move").count(), 0); await tap(0);  // still waiting
  await p.clock.fastForward(700000); await p.evaluate(() => window.push());
  await tap(0); await act("move").click();
  assert.equal(await act("send").count(), 0);                              // still the same time
  await level("eco").click();
  assert.match(await said(), /Eco heats to 40 °C, as set on the heat pump. That is less than a shower needs/);
  await act("later").click(); await act("send").click();
  await p.evaluate(() => window.push({ request: { at: window.at, state: "done" } }));
  await tap(0); await act("add").click();
  assert.ok(await also(3).isEnabled());
  await p.evaluate(() => { const D2 = window.states; for (const s of Object.values(D2)) if (s.attributes.week_plan) window.push({ days: s.attributes.week_plan.days.map((r) => ({ ...r, runs: [43200, 79200] })) }); });
  assert.ok(await also(3).isDisabled());                                   // no room there any more
  await act("send").click();
  assert.match(await said(), /no room for a run/);
  for (const [code, text] of [["changed", /has changed in the meantime/], ["quota", /no more requests/], ["full", /no more switching times on this day/], ["odd", /not certain/]]) {
    await p.evaluate((c) => { window.refuse = c; window.mount("en"); }, code);
    await tap(4); await act("add").click(); await act("send").click();
    assert.match(await said(), text);
  }
  await p.evaluate(() => { window.refuse = null; window.mount("en"); window.push({ eco_c: null }); });
  await tap(6); await act("move").click();
  assert.equal(await level("eco").getAttribute("aria-pressed"), "true");
  assert.match(await said(), /DCM cannot read it here/);
  await p.evaluate(() => { window.push({ eco: false }); });
  assert.equal(await level("eco").count(), 0);
  out.calls = await p.evaluate(() => window.calls);
  for (const reason of ["no_schedule", "off", "smart"]) {
    await p.evaluate((r) => window.push({ reason: r }), reason);
    assert.equal(await plan.locator(".hw-plan7-panel button").count(), 0);
    out[reason] = await plan.innerText();
  }
  await p.evaluate((D) => window.push({ reason: null, days: D.days.map((weekday) => ({ weekday, runs: [43200], advice: null })) }), D);
  assert.match(await plan.innerText(), /Every day has the runs it needs/);
  await p.evaluate((D) => window.push({ days: D.days.map((weekday) => ({ weekday, runs: [], advice: null })) }), D);
  assert.equal(await plan.count(), 0);
  /* #1903: one extra run now. */
  out.once = {};
  const extra = p.locator("daikin-planner-card .hw-extra").first(), go = (v) => extra.locator(`[data-hw-once="${v}"]`), shown = () => extra.innerText();
  const open = () => p.locator("daikin-planner-card [data-dp-fold=boost] > summary").click(), before = out.calls.length;
  for (const lang of D.langs) {
    await p.evaluate((l) => window.mount(l), lang); await open();
    assert.ok(await go("eco").isEnabled() && await go("comfort").isEnabled(), lang);
    out.once[lang] = await shown();
    if (D.shots) await p.locator("daikin-planner-card [data-dp-fold=boost]").screenshot({ path: `${D.shots}/once-${lang}.png` });
  }
  await p.clock.setSystemTime(new Date(D.clock * 1000));
  await p.evaluate(() => window.mount("en")); await open();
  assert.match(await shown(), /Start Eco · 40 °C/);
  await go("eco").click();
  assert.match(await shown(), /Waiting until Daikin shows the change/);
  assert.equal(await extra.locator("button").count(), 0);
  await p.evaluate(() => window.push({ request: { at: window.at, change: "once", state: "done" }, once: { start_ts: window.at + 1200, end_ts: window.at + 8400, level: "eco" } }));
  assert.match(await shown(), /Extra run \(Eco · 40 °C\) starts \w+,? \d\d:\d\d\. Then DCM puts your normal schedule back/);
  assert.equal(await extra.locator("button").count(), 0);
  await tap(1); assert.equal(await plan.locator(".hw-plan7-panel button").count(), 0);   // the week waits too
  assert.doesNotMatch(await said(), /Confirmed/);                                         // said once, where it was asked
  await p.evaluate(() => window.push({ once: { start_ts: window.at - 9000, end_ts: window.at - 60, level: null } }));
  assert.match(await shown(), /The extra run is over/);
  await p.evaluate(() => window.push({ once: null, request: { at: window.at, change: "once", state: "refused" } }));
  assert.match(await shown(), /did not accept the change/);
  for (const [code, text] of [["soon", /already starts soon/], ["running", /already on in your schedule/], ["quota", /no more requests/], ["odd", /not certain/]]) {
    await p.evaluate((c) => { window.refuse = c; window.mount("en"); }, code); await open();
    await go("comfort").click(); assert.match(await shown(), text);
  }
  await p.evaluate(() => { window.refuse = null; window.mount("en"); window.push({ eco: false }); }); await open();
  assert.equal(await go("eco").count(), 0); await go("").click();
  await p.evaluate(() => { window.mount("en"); window.push({ reason: "off" }); }); await open();
  assert.equal(await extra.locator("button").count(), 0); assert.match(await shown(), /schedule in Onecta is off/);
  await p.evaluate(() => { window.mount("en"); window.push({ entity: null }); }); await open();
  assert.equal(await p.locator("daikin-planner-card [data-hw-once]").count(), 0);          // nothing to start it with
  out.once.calls = (await p.evaluate(() => window.calls)).slice(before);
  assert.deepEqual(errors, []);
  await b.close();
  process.stdout.write(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
async def test_the_user_plans_the_week(hass: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    async def hook(c: Any) -> None:
        await _hot_water(hass, c, monkeypatch)

    base = json.loads(json.dumps(await _states(hass, monkeypatch, savings=False, hook=hook), default=str))
    base["config"]["time_zone"] = "Europe/Brussels"
    sensor = next(k for k, v in base["entities"].items() if v["translation_key"] == "dhw_usage")
    plan = base["states"][sensor]["attributes"]["week_plan"]                       # as the integration makes it
    assert [d["weekday"] for d in plan["days"]] == DAYS and set(plan) >= {"entity", "reason", "seen", "target_c", "eco", "eco_c", "request"}
    advice = {1: ("add", 22, 3, 4), 2: ("remove", 12, 4, 4), 5: ("watch", 22, 2, 2)}
    plan.update(entity="water_heater.tank", reason=None, seen="abc", target_c=58.0, eco=True, eco_c=40.0, days=[
        {"weekday": d, "runs": [12 * 3600], "eco": [12 * 3600] if i == 6 else [], "advice": dict(zip(("kind", "time_s", "times", "of"), (a[0], a[1] * 3600, a[2], a[3]), strict=True))
         if (a := advice.get(i)) else None} for i, d in enumerate(DAYS)])
    run = subprocess.run(["node", "-e", BROWSER], capture_output=True, text=True, timeout=100, check=False, input=json.dumps({
        "files": [str(FRONT / f) for f in FILES], "setup": str(FRONT / "dcm-setup.js"), "base": base, "sensor": sensor,
        "langs": LANGS, "clock": _clock(base), "shots": os.environ.get("DCM_SHOTS"), "days": DAYS}))
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout)
    same = {"type": "daikin_cycle_ml/hot_water_week", "entry_id": out["calls"][0]["entry_id"], "entity": "water_heater.tank", "seen": "abc"}
    assert out["calls"][:3] == [{**same, "change": "add", "weekdays": ["tuesday", "saturday"], "time": "21:00", "level": "comfort"},
                                {**same, "change": "remove", "weekdays": ["wednesday"], "time": "12:00"},
                                {**same, "change": "move", "weekdays": ["monday"], "time": "12:00", "to": "12:30", "level": "eco"}] and same["entry_id"]
    nl = out["text"]["nl"]
    assert "3 van de laatste 4 keer" in nl and "niet tot 58 °C verwarmd" in nl and "Elke week een run om 22:00 toevoegen op: dinsdag, donderdag" in nl
    assert len(set(out["text"].values())) == len(LANGS) and not any("{" in t or "undefined" in t for t in out["text"].values())
    asked = out["once"].pop("calls")                                               # #1903
    ask = {"type": "daikin_cycle_ml/hot_water_once", "entry_id": same["entry_id"], "entity": "water_heater.tank", "seen": "abc"}
    assert asked[0] == {**ask, "level": "eco"} and asked[1] == {**ask, "level": "comfort"} and asked[-1] == ask
    assert "Start Eco · 40 °C" in out["once"]["nl"] and "GMT" not in out["once"]["nl"]
    assert len(set(out["once"].values())) == len(LANGS) and not any("{" in t or "undefined" in t for t in out["once"].values())
    assert "Daikin Onecta" in out["no_schedule"] and "is off" in out["off"] and "Smart hot water" in out["smart"]


def test_every_language_has_every_text() -> None:
    code = ("const fs=require('fs'),vm=require('vm'),window={};vm.runInNewContext(fs.readFileSync(process.argv[1],'utf8'),{window,Math,Number});"
            "process.stdout.write(JSON.stringify(window.DaikinPlannerCardParts.week.WORDS))")
    words = json.loads(subprocess.run(["node", "-e", code, str(FRONT / "dcm-planner-week.js")], capture_output=True, text=True, check=True).stdout)

    def shape(row: Any) -> Any:
        return {k: shape(v) for k, v in row.items()} if isinstance(row, dict) else sorted(p.split("}")[0] for p in row.split("{")[1:])
    assert set(words) == set(LANGS) and all(shape(words[lang]) == shape(words["en"]) for lang in LANGS)
