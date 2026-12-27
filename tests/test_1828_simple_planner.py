"""#1828: the Planner card as a user opens it: one look per tab, details behind a fold, and undo in one press.

Every other Planner test opens the folds first (tests/fixtures/planner_open_folds.js); here they stay as the card draws them.
"""
from __future__ import annotations

import json
import re
import subprocess
import time

import pytest

from custom_components.daikin_cycle_ml.native_pause import HOURS
from custom_components.daikin_cycle_ml.native_profiles import HOT, ROOM
from tests import test_652_planner_card as card
from tests.test_1474_browser import CONTROL, SENSOR, blocked_case
from tests.test_efficiency_native_card import _playwright

FILES = [str(card.FRONT / name) for name in card.FILES if "open_folds" not in name]
TABS = ["today", "plan", "water", "savings", "advice", "control", "settings"]


def _run(script: str, data: dict) -> dict:
    done = subprocess.run(["node", "-e", script], input=json.dumps(data), text=True, capture_output=True, timeout=100, check=False)
    assert done.returncode == 0, done.stderr[-1800:]
    return json.loads(done.stdout)


def _case() -> dict:
    fixture = blocked_case("missing_or_ambiguous_feedback")
    now = int(time.time())
    fixture["states"][SENSOR]["last_updated"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
    row = {"mode": "act", "feature": ROOM, "command": "confirmed", "by": "onecta", "via": "onecta", "seconds": 30}
    fixture["states"][CONTROL]["attributes"].update(blueprints={}, blueprint_catalog={}, notification_log=[
        {**row, "ts": now - 60, "status": "confirmed", "action": "heating_off"},
        {**row, "ts": now - 90, "status": "private-status", "feature": "private-feature", "action": "private-action"},
        {**row, "ts": now - 7200, "status": "confirmed", "action": "heating_off"},
        *({"mode": "advise", "feature": "damped_lwt_comfort_trim", "status": "repeated", "command": "not_sent", "reason": "room_cold", "proposal": "room_cold",
           "ts": now - age, "facts": {"room_c": 21.0, "room_target_c": 21.5, "flow_target_c": 28.4, "flow_new_c": 29.4}} for age in (100, 101, 102)),
        *({"mode": "plan", "feature": "solar_boost", "status": "rescheduled", "command": "not_sent", "proposal": "plan_solar_boost", "start": now, "end": now + 3600,
           "ts": now - age} for age in (103, 104))], native_control={
        "mode": "off", "phase": "shadow", "planner_api": 1, "requested_modes": {ROOM: "act", HOT: "ask"}, "function_modes": {ROOM: "act", HOT: "ask"},
        "functions": {ROOM: "holding", HOT: "no_opportunity"}, "function_backends": {ROOM: "onecta"}, "native_advice": {"decisions": {}}})
    return fixture


WORDS = r"""
const D = JSON.parse(require("fs").readFileSync(0, "utf8")), vm = require("vm");
global.window = global;
for (const f of D.files) vm.runInThisContext(require("fs").readFileSync(f, "utf8"));
process.stdout.write(JSON.stringify(window.DaikinPlannerCardParts.words.rows));
"""


def test_every_sentence_exists_in_six_languages_and_is_used():
    rows = _run(WORDS, {"files": [f for f in FILES if f.endswith("dcm-planner-words.js")]})
    source = "".join(path.read_text() for path in [*card.FRONT.glob("dcm-planner-*.js"), card.FRONT / "dcm-native-commission.js"])
    unused = []
    for key, row in rows.items():
        assert len(row) == 6 and all(text.strip() for text in row), key
        assert len({frozenset(re.findall(r"\{\w+\}", text)) for text in row}) == 1, key
        if not re.search(rf'\.{key}\b|"{key}"', source) and not key.startswith(("n_", "when_")):
            unused.append(key)
    assert not unused


BROWSER = r"""
const D = JSON.parse(require("fs").readFileSync(0, "utf8")), { chromium } = require("playwright");
(async () => {
  const b = await chromium.launch(), out = { tabs: {}, errors: [] };
  const p = await b.newPage({ viewport: { width: 390, height: 900 } });
  p.on("pageerror", (e) => out.errors.push(e.message));
  await p.setContent("<style>body{margin:0;font-family:Roboto,Arial}ha-card{display:block}</style>");
  for (const f of D.files) await p.addScriptTag({ path: f });
  const mount = (lang, tab, admin = true) => p.evaluate(async ({ D, lang, tab, admin }) => {
    document.body.replaceChildren();
    const el = document.body.appendChild(document.createElement("daikin-planner-card"));
    window.sent = []; window.refuse = false;
    el.setConfig({ default_tab: tab, language: lang });
    el.hass = { ...D.fixture, language: lang, connected: true, user: { id: "a", is_admin: admin }, callWS: async (m) => {
      if (m.action !== "pause_function") return {};
      window.sent.push(m.feature); if (window.refuse) throw new Error("x"); return {}; } };
    await new Promise((r) => setTimeout(r, 60));
    const root = el.shadowRoot;
    return { text: root.querySelector("#root").innerText, html: root.querySelector("#root").innerHTML,
      closed: [...root.querySelectorAll("details[data-dp-fold]")].filter((d) => !d.open).length,
      bar: [...root.querySelectorAll('[role="tab"]')].map((x) => x.dataset.tab), wide: document.documentElement.scrollWidth - innerWidth };
  }, { D, lang, tab, admin });
  const press = (sel) => p.evaluate(async (sel) => {
    const at = () => document.querySelector("daikin-planner-card").shadowRoot.querySelector(sel);
    at().click(); const busy = at()?.disabled ?? null; await new Promise((r) => setTimeout(r, 60));
    return [window.sent.splice(0), busy, at()?.parentElement.innerText || ""];
  }, sel);
  for (const lang of D.langs) for (const tab of D.tabs) out.tabs[lang + "." + tab] = await mount(lang, tab);
  await mount("nl", "advice");
  out.undoCount = await p.evaluate((s) => document.querySelector("daikin-planner-card").shadowRoot.querySelectorAll(s).length, "[data-pc-wait]");
  out.undo = await press("[data-pc-wait]");
  await mount("nl", "control");
  out.all = await press('[data-pc-wait="all"]');
  await mount("nl", "control"); await p.evaluate(() => { window.refuse = true; });
  out.refused = await press('[data-pc-wait="all"]');
  out.reader = [(await mount("nl", "control", false)).html, (await mount("nl", "advice", false)).html].map((h) => h.includes("data-pc-wait"));
  await b.close();
  process.stdout.write(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_one_look_per_tab_and_undo_in_one_press():
    assert {HOT, ROOM} <= set(HOURS)
    out = _run(BROWSER, {"files": [*FILES, str(card.FRONT / "dcm-native-commission.js")], "fixture": _case(), "langs": ["en", "nl", "fr", "it", "de", "pl"], "tabs": TABS})
    assert out["errors"] == []
    for name, got in out["tabs"].items():
        assert not {"plan", "settings"} & set(got["bar"]) and got["bar"][0] == "today", name        # four or five tabs, no more
        assert got["closed"] >= 1 or not name.endswith(("plan", "control")), name                    # details wait behind a fold
        assert got["wide"] <= 0 and not re.search(r"undefined|NaN|\[object|\{\w+\}", got["text"]), name
        assert "private-" not in got["html"], name
        assert re.search(r'class="ic".*class="hs">Daikin Cycle ML', got["html"][:1500], re.S), name     # same header as the other cards
    assert "3×" in out["tabs"]["nl.advice"]["text"] and "Wijzigingen in het plan (2)" in out["tabs"]["nl.advice"]["text"]     # no flood of the same line
    assert out["undoCount"] == 1                                        # only the last change, while it is in force
    assert out["undo"][0] == [ROOM] and out["undo"][1] is True
    assert sorted(out["all"][0]) == sorted([HOT, ROOM])
    assert "niet" in out["refused"][2]                                  # a refusal is said, not hidden
    assert out["reader"] == [False, False]
