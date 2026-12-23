"""The Planner's comparison of start times for the hot-water run (#1581)."""
from __future__ import annotations

import copy
import html
import json
import re
import shutil
import subprocess

import pytest

from tests.test_1581_best_time import DAY, H, plan
from tests.test_652_planner_card import FILES, FRONT, LANGS

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
RUNNER = """
const vm = require('vm'), fs = require('fs'), D = JSON.parse(fs.readFileSync(0, 'utf8')), win = {};
const ctx = vm.createContext({ window: win, Intl, Date, Math, JSON, Object, Array, String, Number, Set, isFinite, parseFloat, parseInt, RegExp, Error,
  console: { info() {} }, HTMLElement: class {}, CustomEvent: class {}, document: {}, customElements: { get() {}, define() {} } });
for (const f of D.files) vm.runInContext(fs.readFileSync(f, 'utf8'), ctx, { filename: f });
const B = win.DaikinPlannerCardParts.besttime;
process.stdout.write(JSON.stringify({ words: B.WORDS, html: D.cases.map(([p, lang, narrow]) => B.render(p, lang, { config: { currency: 'EUR' } }, narrow)) }));
"""


def render(*cases):
    run = subprocess.run(["node", "-e", RUNNER], input=json.dumps({"files": [str(FRONT / f) for f in FILES], "cases": cases}),
                         capture_output=True, text=True, timeout=60, check=False)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


def text(markup):
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<style>.*?</style>|<[^>]+>", " ", markup, flags=re.S)))


def test_the_usual_and_the_best_time_side_by_side():
    out = render(*[(plan(), lang, i % 2 == 1) for i, lang in enumerate(LANGS)])
    for lang in LANGS:
        assert set(out["words"][lang]) == set(out["words"]["en"]) and set(out["words"][lang]["why"]) == set(out["words"]["en"]["why"])
    for markup, lang in zip(out["html"], LANGS, strict=True):
        seen = text(markup)
        assert "12:00" in seen and "11:00" in seen and "undefined" not in seen and "NaN" not in seen and not re.search(r"\{\w+\}", seen), lang
        assert markup.count('class="bt-mark"') == 2 and markup.count("<title>") == 12
    nl = text(out["html"][1])
    assert "Het best om 12:00 in plaats van 11:00" in nl and "Maandag" in nl and "1 h 51" in nl
    assert "kWh meer eigen zon" in nl and "goedkoper" not in nl and "terugleverprijs" in nl      # no discount is claimed
    assert "past niet in het Daikin-schema" in nl                                             # 20:00 with a 4 h block


def test_when_the_usual_time_is_best_the_card_says_why():
    grey, blind, cheap = render((plan(solar={h * H: .01 for h in range(24)}), "nl", False), (plan(solar={}, price=lambda _: None), "nl", False),
                                (plan(price=lambda ts: .1 if ts >= 14 * H else .4), "en", False))["html"]
    assert "11:00 is al de beste tijd" in text(grey) and "bijna geen zon over" in text(grey) and grey.count('class="bt-mark"') == 1
    assert "nog geen bruikbare zonverwachting" in text(blind) and "prijs van deze uren is niet bekend" in text(blind) and "€" not in text(blind)
    assert "cheaper" in text(cheap)


def test_missing_or_damaged_data_shows_nothing():
    good = plan()
    no_usual = copy.deepcopy(good)
    no_usual["compare"]["usual_ts"] = DAY * 9
    junk = copy.deepcopy(good)
    junk["compare"]["starts"] = "x"
    short = plan(tank={"tank_c": 45.0, "target_c": 53.0, "kwh_k": .2675}, loss_k_per_h=0)
    out = render((None, "nl", False), ({"compare": None}, "nl", False), (no_usual, "nl", False), (junk, "nl", False), (short, "xx", False))["html"]
    assert out[:4] == [""] * 4 and "21 min" in text(out[4])
