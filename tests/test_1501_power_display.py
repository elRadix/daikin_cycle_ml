"""Actual live card renderers keep missing electrical input distinct from zero."""
from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from tests.test_427_cards_live_states import _render, _text
from tests.test_495_building_card import FILES, FRONT, ROOT, _card_case
from tests.test_efficiency_native_card import _set
from tests.test_native_cards_responsive import _playwright

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")

BROWSER = r"""
const assert = require("node:assert/strict"); const fs = require("node:fs");
const D = JSON.parse(fs.readFileSync(0,'utf8')); const {chromium} = require("playwright");
(async () => {
    const b = await chromium.launch();
    try {
        for (const [name, c] of Object.entries(D.cases)) {
            const p = await b.newPage({viewport:{width:800,height:900}});
            await p.setContent("<html><body></body></html>");
            await p.addScriptTag({content:"customElements.define('ha-card',class extends HTMLElement {})"});
            for (const f of D.files) await p.addScriptTag({content:fs.readFileSync(f,"utf8")});
            await p.evaluate(c=>{
                const el = document.createElement("daikin-building-card");
                el.setConfig({pv_entity:"sensor.pv_test"});
                document.body.append(el);
                el.hass = {...c,language:c.lang};
            }, c);
            const card = p.locator("daikin-building-card");
            await card.locator(".tabs [data-tab=live]").click();
            await card.locator(".tile[data-pop=pv]").first().press("Enter");
            const popup = await card.locator(".lvpop").textContent();
            if (name === "unknown") {
                assert.match(popup, /electrical draw is unavailable/);
                assert.doesNotMatch(popup, /0\.00 kW|%/);
            } else if (name === "zero") {
                assert.match(popup, /reported electrical draw is 0\.00 kW/);
                assert.doesNotMatch(popup, /%/);
            } else {
                assert.match(popup, /uses 3\.00 kW/);
                assert.match(popup, /up to 50 %/);
                assert.match(popup, /grid draw for the heat pump: 1\.50 kW/);
            }
            await p.close();
        }
    } finally { await b.close(); }
})().catch(err=>{console.error(err);process.exitCode=1;});
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_building_pv_popup_distinguishes_missing_power_from_zero():
    cases = {}
    for key, input_w in (("unknown", None), ("zero", 0), ("positive", 3000)):
        case = _card_case("en", running=True)
        _set(case, "compressor_running", state="on")
        _set(case, "thermal_power_live", state="4.85", input_power_w=input_w, input_cop=None)
        case["states"]["sensor.pv_test"] = {
            "entity_id": "sensor.pv_test", "state": "1500", "attributes": {"unit_of_measurement": "W"},
        }
        cases[key] = case
    p = subprocess.run(
        ["node", "-e", BROWSER],
        input=json.dumps({"files": [str(FRONT / f) for f in FILES], "cases": cases}),
        text=True, capture_output=True, timeout=60, check=False,
    )
    assert p.returncode == 0, p.stderr


@pytest.mark.parametrize(("electrical", "input_w", "input_cop", "hold", "watts", "cop", "split"), [
    ("unknown", None, None, None, "—", "—", None),
    ("0", 3300, None, None, "0", "—", None),
    ("900", None, None, None, "900", "—", None),  # no paired thermal snapshot
    ("900", 900, 2.75, None, "900", "2.75", "18.6"),
    ("unknown", 900, 2.75, None, "900", "2.75", "18.6"),
    ("unknown", 900, 2.75, "missing_source", "—", "—", None),
])
def test_bundled_cop_energy_distinguishes_missing_power_from_zero(electrical, input_w, input_cop, hold, watts, cop, split):
    dump = json.loads((ROOT / "tests/fixtures/card_states_427.json").read_text())
    states = dump["states"]
    thermal = states["sensor.daikin_cycle_ml_thermal_power_live"]
    thermal["state"] = "4.85"
    thermal["attributes"].update(input_power_w=input_w, input_cop=input_cop, report_hold=hold)
    states["sensor.daikin_cycle_ml_electrical_power_estimated"]["state"] = electrical
    states["sensor.daikin_cycle_ml_cycle_state"]["state"] = "running"
    result = _text("".join(_render(dump, "en", states=states)["cop-energy"]))
    live = result.split("⚡ ELECTRICAL ", 1)[1].split(" ENERGY TODAY", 1)[0]
    assert live.startswith(f"{watts} W "), live
    assert f" COP {cop} ·" in live
    if split is None:
        assert "OUT (" not in live
        assert "IN (" not in live
    else:
        assert f"IN ({split}%)" in live
