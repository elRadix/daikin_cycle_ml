"""#695.6: immature fits and extrapolations never grade current heating."""
from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from tests.test_efficiency_native_card import FRONT, ORDER, _case, _playwright, _run, _set, _settled

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")

NARROW = {"2-4": {"lwt": 37, "cop": 4, "n": 20}, "4-6": {"lwt": 36, "cop": 4, "n": 20}}
WIDE = {
    # HUD shows the actual paired count, not the larger number of COP samples.
    "0-2": {"lwt": 38, "cop": 4, "n": 20, "n_paired": 7},
    "4-6": {"lwt": 36, "cop": 4, "n": 20},
    "8-10": {"lwt": 34, "cop": 4, "n": 30, "n_paired": 15},
    # A legacy-looking LWT field must not turn a zero-pair band into fit support.
    "12-14": {"lwt": 60, "cop": 4, "n": 30, "n_paired": 0},
}


def _curve_case(bands: dict, outside: float, *, lwt: float = 47, lang: str = "en") -> dict:
    # #1873: the target is as high as the water, so the setting itself is graded
    case = _settled(_case(lang), outdoor_c=outside, lwt_c=lwt)
    _set(case, "heating_curve_advice", buckets=bands, huidige_setpoint=lwt)
    return {**case, "ui": {"bucket": "now"}}


def test_incomplete_curve_does_not_grade_live_water():
    r = _run({"learning": _curve_case(NARROW, 4)})["cases"]["learning"]
    assert r["fit"]["spread"] == 2
    assert r["v"]["curveFit"] == ["info", "cv_learning"]
    assert r["v"]["curveLive"] == ["info", "cl_learning"]
    assert "higher than what works best" not in r["html"]["curve"]


def test_outside_fit_is_extrapolation_and_supported_fit_still_grades():
    cases = {
        "cold": _curve_case(WIDE, -8),
        "warm": _curve_case(WIDE, 13),
        "edge": _curve_case(WIDE, 9),
        "supported": _curve_case(WIDE, 5),
        "on_curve": _curve_case(WIDE, 5, lwt=36),
    }
    out = _run(cases)["cases"]
    for key in ("cold", "warm"):
        r = out[key]
        assert r["v"]["curveLive"] == ["info", "cl_extrapolated"]
        assert "higher than what works best" not in r["html"]["curve"]
        assert "Extrapolated (not judged)" in r["html"]["curve"]
        assert 'data-curve-fit="extrapolated"' in r["html"]["curve"]
        assert 'data-curve-fit="supported"' in r["html"]["curve"]
        assert 'data-key="12-14"' not in r["html"]["curve"]
        assert " · n 7" in r["html"]["curve"] and " · n 20" in r["html"]["curve"]
    for key in ("edge", "supported"):
        assert out[key]["v"]["curveLive"] == ["watch", "cl_above"]
    assert out["on_curve"]["v"]["curveLive"] == ["good", "cl_ok"]


BROWSER = r"""
const { chromium } = require("playwright"); const fs = require("node:fs");
const D = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch();
  try {
    const p = await b.newPage({ viewport: { width: 420, height: 900 } });
    const errors = [];
    p.on("pageerror", e => errors.push(e.message));
    await p.setContent("<html><body></body></html>");
    await p.addScriptTag({ content: "customElements.define('ha-card', class extends HTMLElement {});" });
    for (const f of D.files) await p.addScriptTag({ content: fs.readFileSync(f, "utf8") });
    const rows = await p.evaluate(async (cases) => {
      const out = {};
      for (const [k, c] of Object.entries(cases)) {
        Date.now = () => Date.parse(c.now);
        const el = document.createElement("daikin-efficiency-card");
        el.setConfig({ default_tab: "curve" });
        document.body.appendChild(el);
        el.hass = { entities: c.entities, states: c.states, language: c.lang, locale: {language: c.lang},
          callWS: async () => c.history };
        await new Promise(resolve => setTimeout(resolve, 50));
        const R = el.shadowRoot, line = R.querySelector('[data-vd="curveLive"]');
        out[k] = { key: line.dataset.k, info: line.classList.contains("info"), text: line.textContent,
          extrapolated: R.querySelectorAll('[data-curve-fit="extrapolated"]').length,
          supported: R.querySelectorAll('[data-curve-fit="supported"]').length };
        el.remove();
      }
      return out;
    }, D.cases);
    console.log(JSON.stringify({ rows, errors }));
  } finally { await b.close(); }
})().catch(err => { console.error(err); process.exit(1); });
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_efficiency_curve_live_verdict_in_chromium():
    run = subprocess.run(
        ["node", "-e", BROWSER], capture_output=True, text=True, timeout=60, check=False,
        input=json.dumps({"files": [str(FRONT / f) for f in ORDER], "cases": {
            "learning": _curve_case(NARROW, 4),
            "extrapolated": _curve_case(WIDE, 13, lang="nl"),
            "supported": _curve_case(WIDE, 5, lang="fr"),
        }}),
    )
    assert run.returncode == 0, run.stderr
    result = json.loads(run.stdout)
    assert result["errors"] == []
    rows = result["rows"]
    assert rows["learning"]["key"] == "cl_learning" and rows["learning"]["info"]
    assert rows["extrapolated"]["key"] == "cl_extrapolated" and rows["extrapolated"]["info"]
    assert "buiten het gemeten bereik" in rows["extrapolated"]["text"]
    assert rows["extrapolated"]["supported"] == 1 and rows["extrapolated"]["extrapolated"] == 2
    assert rows["supported"]["key"] == "cl_above" and not rows["supported"]["info"]
