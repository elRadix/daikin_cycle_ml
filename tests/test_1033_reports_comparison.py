"""Comparison warnings and raw changes reflect the report's evidence."""
import json
import subprocess

import pytest

from tests.test_508_reports_card import FILES, FRONT, _playwright, _run


def _case(coverage, counts=(31, 31), partial=True, verdict="incomplete"):
    return {
        "lang": "en", "states": {"sensor.test_last_month_report": {"state": "ok"}},
        "entities": {}, "devices": {},
        "resp": {
            "key": "2026-10", "period_type": "month", "found": True, "finalised": True,
            "data": {"coverage_days": coverage, "n_days_recorded": counts[0], "n_days": counts[1], "cop": 3.2, "el_kwh": 71},
            "reference": {"found": True, "key": "2026-09"},
            "compare": {"partial": partial, "verdicts": {"overall": verdict},
                        "metrics": {"cop": {"delta": 0.2, "delta_pct": 6.7, "ref": 3.0}}},
        },
    }


def test_reports_distinguishes_coverage_gaps_and_ungraded_metrics():
    out = _run({"ref": _case(1), "current": _case(0.5, (15, 31)),
                "unknown": _case(None, (None, None)), "ungraded": _case(1, partial=False),
                "day": _case(0.5, (1, 1)), "full": _case(1, partial=False, verdict="good")})["cases"]
    for tab in ("overview", "compare"):
        assert out["ref"][tab].count("The reference period has too little data") == 1
        assert "31 of 31" not in out["ref"][tab]
        assert "The selected period has data for only 15 of 31 days" in out["current"][tab]
        assert "One or both periods have too little data" in out["unknown"][tab]
        assert "Not enough comparable measurements" in out["ungraded"][tab]
        assert "The selected period has too little data" in out["day"][tab]
        assert "too little data" not in out["full"][tab]
        assert 'class="chg n">+6.7 %' in out["full"][tab]
        assert 'class="chg g"' not in out["full"][tab]
    assert 'scope="row">Electricity <small>kWh</small></th>' in out["full"]["compare"]
    assert 'scope="col">October 2026</th>' in out["full"]["compare"]
    assert 'scope="col">September 2026</th>' in out["full"]["compare"]


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_reports_compare_table_in_light_and_dark_mobile_themes():
    proc = subprocess.run(
        ["node", "-e", r"""
const assert = require("node:assert/strict");
const fs = require("node:fs"), { chromium } = require("playwright");
const {files, sample} = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch();
  try {
    for (const [bg, secondary, fg] of [["#ffffff", "#eeeeee", "#222222"], ["#181818", "#303030", "#eeeeee"]]) {
      const page = await b.newPage({ viewport: { width: 320, height: 900 } });
      await page.setContent(`<style>:root{--card-background-color:${bg};--secondary-background-color:${secondary};
        --primary-text-color:${fg};--secondary-text-color:${fg};--divider-color:#888}</style><main></main>`);
      for (const file of files) await page.addScriptTag({ path: file });
      const result = await page.evaluate(async ({sample, fg, secondary}) => {
        const card = document.createElement("daikin-reports-card");
        card.setConfig({ default_tab: "compare" });
        document.querySelector("main").appendChild(card);
        card.hass = { ...sample, language: sample.lang, callWS: async () => ({ response: sample.resp }) };
        await new Promise(resolve => setTimeout(resolve, 0));
        const root = card.shadowRoot, sel = s => root.querySelector(s);
        const box = sel(".cmp-scroll"), chip = sel(".cmp .chg"), header = sel(".cmp thead th");
        const swatch = document.createElement("span");
        swatch.style.color = fg;
        swatch.style.backgroundColor = secondary;
        document.body.appendChild(swatch);
        box.focus();
        return {
          focused: root.activeElement === box, label: box.getAttribute("aria-label"),
          fits: document.documentElement.scrollWidth <= window.innerWidth, scrollable: box.scrollWidth > box.clientWidth,
          headText: getComputedStyle(header).color === getComputedStyle(swatch).color,
          headColor: getComputedStyle(header).backgroundColor === getComputedStyle(swatch).backgroundColor,
          chipText: getComputedStyle(chip).color === getComputedStyle(swatch).color,
          message: sel(".why").textContent,
        };
      }, {sample, fg, secondary});
      assert.deepEqual(result, {focused:true, label:"Compare", fits:true, scrollable:true,
        headText:true, headColor:true, chipText:true,
        message:"The reference period has too little data; the comparison is shown but not judged."});
      await page.close();
    }
  } finally { await b.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
"""], input=json.dumps({"files": [str(FRONT / f) for f in FILES], "sample": _case(1)}),
        capture_output=True, text=True, timeout=60, check=False,
    )
    assert proc.returncode == 0, proc.stderr
