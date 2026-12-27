"""Building Profile units are visible, accessible, and purely presentational."""

import json
import re
import subprocess
from html import unescape

import pytest

from tests.test_495_building_card import FILES, FRONT
from tests.test_571_building_profile_form import LANGS, _case, _run, _value
from tests.test_native_cards_responsive import _playwright

UNITS = {
    "floor_area_m2": "m²", "screed_thickness_cm": "cm", "floor_heating_area_m2": "m²",
    "design_temp_c": "°C", "ref_indoor_c": "°C", "calc_heat_loss_w": "W",
}
VALUES = {
    "floor_area_m2": 142, "screed_thickness_cm": 7.5, "floor_heating_area_m2": 120,
    "design_temp_c": -8.5, "ref_indoor_c": 20.5, "calc_heat_loss_w": 6400,
}


def test_populated_and_blank_numbers_show_bound_unit_labels_in_all_locales():
    cases = {f"{lang}_{kind}": _case(lang, values) for lang in LANGS
             for kind, values in (("saved", VALUES), ("blank", {}))}
    result = _run(cases)
    for lang in LANGS:
        strings = result["i18n"][lang]["p"]
        for kind in ("saved", "blank"):
            html = unescape(result["cases"][f"{lang}_{kind}"])
            for key, unit in UNITS.items():
                label = f'<label class="pf" for="pf-{key}"><span>{strings[key]} ({unit})</span>'
                assert label in html, (lang, kind, key)
                assert re.search(fr'{re.escape(label)}<input id="pf-{key}" data-pf="{key}"', html)
                assert _value(html, key) == (str(VALUES[key]) if kind == "saved" else "")


BROWSER = r"""
const assert = require("node:assert/strict"); const fs = require("node:fs");
const D = JSON.parse(fs.readFileSync(0, "utf8")); const {chromium} = require("playwright");
(async () => {
  const b = await chromium.launch();
  try {
    for (const [lang, c] of Object.entries(D.cases)) {
      const p = await b.newPage({viewport:{width:390,height:900}});
      await p.setContent("<html><body></body></html>");
      await p.addScriptTag({content:"customElements.define('ha-card',class extends HTMLElement {})"});
      for (const f of D.files) await p.addScriptTag({content:fs.readFileSync(f,"utf8")});
      await p.evaluate(c => {
        const el = document.createElement("daikin-building-card");
        el.setConfig({default_tab:"profile"}); document.body.append(el);
        window.calls = [];
        el.hass = {...c, language:c.lang, user:{id:"admin",is_admin:true}, callService:async (...args)=>window.calls.push(args)};
      }, c);
      const card = p.locator("daikin-building-card");
      const labels = await p.evaluate(lang => window.DaikinBuildingCardParts.i18n[lang].p, lang);
      for (const [key, unit] of Object.entries(D.units)) {
        const label = `${labels[key]} (${unit})`;
        const field = card.getByRole("spinbutton", {name:label, exact:true});
        assert.equal(await field.count(), 1, label);
        assert.equal(await field.inputValue(), String(D.values[key]));
        assert.equal(await card.locator(`label[for="pf-${key}"] > span`).textContent(), label);
      }
      const area = card.getByRole("spinbutton", {name:`${labels.floor_area_m2} (m²)`,exact:true});
      await card.locator('label[for="pf-floor_area_m2"] > span').click();
      assert(await area.evaluate(el=>el.getRootNode().activeElement===el), "label must focus its own input");
      await area.press("ArrowUp");
      await card.locator('[data-act="save-profile"]').press("Enter");
      const calls = await p.evaluate(()=>window.calls);
      assert.equal(calls.length, 1);
      const [domain, service, data] = calls[0];
      assert.deepEqual([domain,service,data.entry_id],["daikin_cycle_ml","set_home_profile","entry_9"]);
      for (const [key, value] of Object.entries(D.values)) {
        assert.equal(data[key], value + (key === "floor_area_m2" ? 1 : 0));
      }
      await p.close();
    }
  } finally { await b.close(); }
})().catch(err => {console.error(err); process.exitCode = 1});
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_labels_and_numeric_save_at_390px_in_chromium():
    result = subprocess.run(
        ["node", "-e", BROWSER],
        input=json.dumps({"files": [str(FRONT / f) for f in FILES],
                          "cases": {lang: _case(lang, VALUES) for lang in LANGS}, "units": UNITS, "values": VALUES}),
        capture_output=True, text=True, timeout=60, check=False,
    )
    assert result.returncode == 0, result.stderr
