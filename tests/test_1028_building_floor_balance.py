"""Building Live and the floor details use the same neutral heat balance."""

import json
import subprocess

import pytest

from tests.test_495_building_card import FILES, FRONT, _card_case, _run, _text
from tests.test_native_cards_responsive import _playwright


def _floor_case(lang, balance):
    base = _card_case("en" if lang == "it" else lang)
    base.update(lang=lang, pop="floor")
    eid = next(k for k, item in base["entities"].items() if item["translation_key"] == "building_heat_balance")
    base["states"][eid].update(state="unavailable" if balance is None else str(balance))
    base["states"][eid]["attributes"].update(stored_kwh=6, capacity_kwh=12, level_pct=50)
    return base


def test_floor_balance_in_live_and_details_for_all_locales():
    samples = [(None, None), (0, "s"), (0.1, "s"), (-0.1, "s"),
               (0.2, "s"), (-0.2, "s"), (0.3, "c"), (-0.3, "d")]
    languages = ("en", "nl", "fr", "it")
    result = _run({f"{lang}_{i}": _floor_case(lang, balance)
                   for lang in languages for i, (balance, _) in enumerate(samples)})
    for lang in languages:
        t = result["liveTexts"][lang]
        for i, (value, state) in enumerate(samples):
            live = result["cases"][f"{lang}_{i}"]["live"]
            summary = _text(live.split('class="lvbal"', 1)[1].split('class="muted"', 1)[1].split("</div>", 1)[0])
            details = _text(live.split('class="lvpop"', 1)[1])
            key = t["p_floor"].replace("{stored}", "6.0" if lang == "en" else "6,0").replace(
                "{cap}", "12.0" if lang == "en" else "12,0").replace("{lvl}", "50")
            assert key in details, (lang, value, details)
            if value is not None:
                shown = f"{value:+.1f}" if value != 0 else "0.0"
                if lang != "en":
                    shown = shown.replace(".", ",")
                assert f"{shown} kW" in summary, (lang, value, summary)
                assert t[f"bal_{state}"] in summary, (lang, value, summary)
            else:
                assert " kW" not in summary and not any(t[f"bal_{k}"] in summary for k in ("s", "c", "d"))
            for other in ("s", "c", "d"):
                text = t.get(f"p_floor_{other}")
                if text or other == state:
                    assert text and (text.strip() in details) == (other == state), (lang, value, summary, details)


BROWSER = r"""
const assert = require("node:assert/strict"); const fs = require("node:fs");
const D = JSON.parse(fs.readFileSync(0, "utf8")); const {chromium} = require("playwright");
(async () => {
  const b = await chromium.launch();
  try {
    const p = await b.newPage({viewport:{width:390,height:900}});
    await p.setContent("<html><body></body></html>");
    await p.addScriptTag({content:"customElements.define('ha-card',class extends HTMLElement {})"});
    for (const f of D.files) await p.addScriptTag({content:fs.readFileSync(f,"utf8")});
    await p.evaluate(c => {
      const el = document.createElement("daikin-building-card");
      el.setConfig({}); document.body.append(el);
      el.hass = {...c, language:c.lang};
    }, D.case);
    const card = p.locator("daikin-building-card");
    assert.match(await card.locator(".lvbal").textContent(), /In balance · 0\.0 kW/);
    await card.locator('.tile[data-pop="floor"]').press("Enter");
    const popup = await card.locator(".lvpop").textContent();
    assert.match(popup, /Stored 6\.0 of 12\.0 kWh \(50 %\)/);
    assert.doesNotMatch(popup, /floor gives back|floor charges/);
    assert.match(popup, /in balance/i);
  } finally { await b.close(); }
})().catch(err => {console.error(err); process.exitCode = 1});
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_neutral_floor_popup_opens_with_keyboard_in_chromium():
    result = subprocess.run(
        ["node", "-e", BROWSER],
        input=json.dumps({"files": [str(FRONT / f) for f in FILES], "case": _floor_case("en", 0)}),
        capture_output=True, text=True, timeout=60, check=False,
    )
    assert result.returncode == 0, result.stderr
