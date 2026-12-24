"""#1614: the tank target in the Hot water tab: shown, changed by the user, confirmed by the unit."""
from __future__ import annotations

import json
import os
import subprocess
from typing import Any

import pytest
from homeassistant.helpers import entity_registry as er

from tests.test_1614_tank_target import OWN
from tests.test_652_planner_card import FILES, FRONT, LANGS, _hot_water, _states
from tests.test_native_cards_responsive import _playwright

BROWSER = r"""
const { chromium } = require("playwright"), fs = require("fs"), assert = require("node:assert/strict");
const D = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch(process.env.DCM_TEST_CHROMIUM ? { executablePath: process.env.DCM_TEST_CHROMIUM } : {});
  const p = await b.newPage({ viewport: { width: 420, height: 900 }, deviceScaleFactor: 2 }), errors = [], out = {};
  p.on("pageerror", (e) => errors.push(e.message));
  await p.setContent("<style>body{margin:0;font:15px sans-serif;--secondary-text-color:#5f6b76;--secondary-background-color:#f2f5f8;--divider-color:#d5dbe1;--card-background-color:#fff;--primary-text-color:#1b2733;--primary-color:#097cb1}daikin-planner-card,ha-card{display:block}</style>");
  await p.addScriptTag({ content: "customElements.define('ha-card',class extends HTMLElement{});" });
  for (const f of [D.setup, ...D.files]) await p.addScriptTag({ content: fs.readFileSync(f, "utf8") });
  await p.clock.install({ time: new Date(D.clock * 1000) });
  await p.evaluate((D) => {
    window.calls = [];
    window.mount = (lang) => {
      document.querySelector("daikin-planner-card")?.remove();
      const card = document.createElement("daikin-planner-card");
      card.setConfig({ language: lang, default_tab: "water" });
      document.body.append(card);
      window.states = structuredClone(D.base.states);
      window.push = (patch = {}) => {
        const old = window.states[D.sensor];
        window.states = { ...window.states, [D.sensor]: { ...old, last_updated: String(Math.random()),
          attributes: { ...old.attributes, tank_target: { ...old.attributes.tank_target, ...patch } } } };
        card.hass = { ...D.base, states: window.states, language: lang, locale: { language: lang }, connected: true, user: { is_admin: true },
          callWS: async () => ({}), callService: async (...a) => { window.calls.push(a); if (window.refuse) throw new Error("no"); } };
      };
      window.push();
    };
  }, D);
  const goal = p.locator("daikin-planner-card .hw-goal"), act = (name) => goal.locator(`[data-hw-target=${name}]`);
  out.text = {};
  for (const lang of D.langs) {
    await p.evaluate((l) => window.mount(l), lang);
    await goal.locator("summary").click();
    out.text[lang] = await goal.innerText();
    assert.ok(await p.evaluate(() => { const c = document.querySelector("daikin-planner-card").shadowRoot.querySelector(".hw-goal"); return c.scrollWidth <= c.clientWidth + 1; }), lang);
    if (D.shots && ["nl", "en", "de"].includes(lang)) await p.screenshot({ path: `${D.shots}/target-${lang}.png`, fullPage: true });
  }
  await p.evaluate(() => window.mount("en"));
  await goal.locator("summary").click();
  assert.equal(await p.evaluate(() => window.calls.length), 0);
  await act("less").click(); await act("less").click(); await act("less").click();
  assert.match(await act("set").innerText(), /55 °C/);
  assert.equal(await goal.locator("details[open]").count(), 1);          // stays open while choosing
  await act("set").click();
  assert.match(await goal.innerText(), /Waiting until the unit confirms/);
  await p.evaluate((B) => window.push({ target_c: 55, by: "set", curve: null, restore: B }), D.button);
  assert.match(await goal.innerText(), /Confirmed by the unit/);
  await act("restore").click();
  assert.match(await goal.innerText(), /Waiting/);
  await p.clock.runFor(181000);
  assert.match(await goal.innerText(), /has not confirmed it yet/);
  await p.evaluate(() => window.push({ target_c: 58, by: "curve", restore: null }));
  assert.match(await goal.innerText(), /Confirmed by the unit/);
  await p.evaluate(() => { window.refuse = true; });
  await act("more").click(); await act("set").click();
  assert.match(await goal.innerText(), /could not be sent/);
  await act("advice").click();
  assert.match(await act("set").innerText(), /50 °C/);
  for (let i = 0; i < 5; i++) await act("less").click();
  assert.ok(await act("less").isDisabled());                             // never below the unit's own limit
  out.calls = await p.evaluate(() => window.calls);
  for (const [reason, by] of [["smart", "smart"], ["restoring", "set"], ["no_control", null]]) {
    await p.evaluate(([reason, by]) => window.push({ reason, by, entity: by && "number.x" }), [reason, by]);
    assert.equal(await goal.locator("button").count(), 0);
    out[reason] = await goal.innerText();
  }
  await p.evaluate(() => { window.refuse = false; window.calls.length = 0; window.push({ reason: null, by: "set", entity: "water_heater.tank", route: "onecta", target_c: 52 }); });
  await goal.locator("summary").click();
  await act("more").click(); await act("set").click();
  out.onecta = await p.evaluate(() => window.calls);
  await p.evaluate(() => window.push({ target_c: null, entity: null }));
  assert.equal(await goal.count(), 0);
  assert.deepEqual(errors, []);
  await b.close();
  process.stdout.write(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
async def test_the_user_sees_and_changes_the_tank_target(hass: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    number, button = "number.espaltherma_hot_water_target", "button.espaltherma_hot_water_target_restore"

    async def hook(c: Any) -> None:
        er.async_get(hass).async_get_or_create("number", "mqtt", "espaltherma_hot_water_target", suggested_object_id="espaltherma_hot_water_target")
        hass.states.async_set(number, "58", OWN)
        monkeypatch.setattr(c.dhw_tank, "setpoint", lambda: (58.0, "espaltherma"))
        await _hot_water(hass, c, monkeypatch)

    base = json.loads(json.dumps(await _states(hass, monkeypatch, savings=False, hook=hook), default=str))
    sensor = next(k for k, v in base["entities"].items() if v["translation_key"] == "dhw_usage")
    attrs = base["states"][sensor]["attributes"]
    assert attrs["tank_target"]["entity"] == number and attrs["tank_target"]["curve"] == [58.0, 60.0]
    attrs["setpoint_advice"] = {"needed_c": 50, "advice": {"kind": "lower", "setpoint_c": 50, "from_c": 58}}
    from tests.test_652_planner_card import _clock
    run = subprocess.run(["node", "-e", BROWSER], capture_output=True, text=True, timeout=100, check=False, input=json.dumps({
        "files": [str(FRONT / f) for f in FILES], "setup": str(FRONT / "dcm-setup.js"), "base": base, "sensor": sensor,
        "button": button, "langs": LANGS, "clock": _clock(base), "shots": os.environ.get("DCM_SHOTS")}))
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout)
    assert out["calls"] == [["number", "set_value", {"value": 55, "entity_id": number}], ["button", "press", {"entity_id": button}],
                            ["number", "set_value", {"value": out["calls"][2][2]["value"], "entity_id": number}]]
    assert out["onecta"] == [["water_heater", "set_temperature", {"temperature": 53, "entity_id": "water_heater.tank"}]]
    assert "58 °C" in out["text"]["nl"] and "eigen curve" in out["text"]["nl"] and "Zelf aanpassen" in out["text"]["nl"]
    assert len(set(out["text"].values())) == len(LANGS) and not any("{" in t or "undefined" in t for t in out["text"].values())
    assert "pause Smart hot water" in out["smart"] and "own curve back" in out["restoring"] and "on the heat pump itself" in out["no_control"]


def test_every_language_has_every_text() -> None:
    code = ("const fs=require('fs'),vm=require('vm'),window={};vm.runInNewContext(fs.readFileSync(process.argv[1],'utf8'),{window,Math,Number});"
            "process.stdout.write(JSON.stringify(window.DaikinPlannerCardParts.target.WORDS))")
    words = json.loads(subprocess.run(["node", "-e", code, str(FRONT / "dcm-planner-target.js")], capture_output=True, text=True, check=True).stdout)
    assert set(words) == set(LANGS)
    for lang in LANGS:
        assert set(words[lang]) == set(words["en"]) and set(words[lang]["by"]) == set(words["en"]["by"]) and set(words[lang]["why"]) == set(words["en"]["why"])
