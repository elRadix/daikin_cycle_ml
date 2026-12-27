"""Efficiency chart details are based on selected stored records (#1008)."""

import re
from datetime import datetime

import pytest

from tests.test_efficiency_native_card import _case, _run, _set, _text


def _ts(value: str) -> int:
    return int(datetime.fromisoformat(value).timestamp())


@pytest.mark.parametrize("language", ["en", "nl", "fr", "it"])
def test_hour_bar_uses_actual_stored_bucket_and_never_live_fallback(language: str) -> None:
    hour_a = _ts("2026-10-25T00:00:00+00:00")
    hour_b = hour_a + 3600
    now = "2026-10-25T01:45:00+00:00"
    points = [
        {"ts": hour_a, "mode": "heating", "cop_mean": 4.77, "n_samples": 4, "lwt_mean": 33.25,
         "outdoor_mean": -0.5, "cop_p50": 4.8, "cop_p90": 4.9},
        {"ts": hour_b, "mode": "heating", "cop_mean": 6.36, "n_samples": 5},
        {"ts": hour_b, "mode": "dhw", "cop_mean": 2.71, "lwt_mean": 49.2},
        {"ts": hour_b, "mode": "cooling", "cop_mean": 3.2},
        {"ts": hour_a, "mode": "dhw", "cop_mean": None},
        {"ts": hour_b + 3600, "mode": "heating", "cop_mean": 87},
        {"ts": hour_a - 25 * 3600, "mode": "heating", "cop_mean": 89},
        {"ts": hour_b + 1, "mode": "heating", "cop_mean": 91},
        {"ts": hour_a, "mode": "cooling", "cop_mean": "92"},
        {"ts": hour_a, "mode": "non_operating", "cop_mean": 99},
        None,
    ]
    first = f"heating:{hour_a}"
    second = f"dhw:{hour_b}"
    case = _set(_case(language, now=now, ui={"copHour": first},
                      hass_config={"time_zone": "Europe/Brussels"}), "cop_curve_recent", points=points)
    same = {**case, "ui": {"copHour": second}}
    stale = {**case, "ui": {"copHour": f"heating:{hour_b + 3600}"}}
    absent = _set(_case(language, now=now, ui={"copHour": first}), "cop_curve_recent", points=[])
    output = _run({"first": case, "second": same, "stale": stale, "empty": absent})
    table = output["i18n"][language]
    first_html = output["cases"]["first"]["html"]["today"]
    assert first_html.count('data-act="cop-hour"') == 4
    assert first_html.count('role="button" tabindex="0" aria-pressed="true"') == 1
    assert f'data-cop-hour-detail="{first}"' in first_html
    detail = _text(first_html.split(f'data-cop-hour-detail="{first}"')[1].split('</strong>', 1)[0])
    assert re.search(r'(?:GMT|UTC)\+2.*(?:GMT|UTC)\+1', detail)
    assert re.search(r"COP 4[.,]77", detail)
    assert f"{table['samples']}: 4" in _text(first_html)
    assert re.search(r"COP P50: 4[.,]80", _text(first_html))
    assert re.search(r"-0[.,]5 °C", _text(first_html))
    assert table["cop_hour_rollup"] in first_html
    second_html = output["cases"]["second"]["html"]["today"]
    assert f'data-cop-hour-detail="{second}"' in second_html
    second_detail = second_html.split(f'data-cop-hour-detail="{second}"')[1].split('</div></div>', 1)[0]
    assert re.search(r"COP 2[.,]71", second_detail)
    assert table["cop_hour_partial"] in second_detail
    assert "COP P50" not in second_detail and table["samples"] not in second_detail
    for name in ("stale", "empty"):
        assert "data-cop-hour-detail" not in output["cases"][name]["html"]["today"]
    assert 'data-act="cop-hour"' not in output["cases"]["empty"]["html"]["today"]


def test_curve_popup_keeps_band_hour_live_and_fit_distinct() -> None:
    live = _case(ui={"bucket": "now"}, hass_config={"time_zone": "Europe/Brussels"})
    band = {**live, "ui": {"bucket": "2-4"}}
    sensor = next(k for k, v in live["entities"].items() if v["translation_key"] == "cop_curve_recent")
    first = next(row for row in live["states"][sensor]["attributes"]["points"] if row["mode"] == "heating")
    key = f'r{first["ts"]}'
    recent = {**live, "ui": {"bucket": key}}
    closed = {**live, "ui": {"bucket": "off"}}
    output = _run({"live": live, "recent": recent, "band": band, "closed": closed})
    rows = {name: case["html"]["curve"] for name, case in output["cases"].items()}
    assert 'class="pop"' not in rows["closed"]
    assert 'data-key="now" role="region"' in rows["live"]
    assert f'data-key="{key}" role="region"' in rows["recent"]
    assert 'data-key="2-4" role="region"' in rows["band"]
    for row in (rows["live"], rows["recent"], rows["band"]):
        assert '<dl ' in row
        assert 'aria-label="Close point details"' in row
    assert "Heating hour" in rows["recent"] and "Hourly summary" in rows["recent"]
    assert "Measured average during steady heating" in rows["band"]
    assert "Heat" in rows["live"] or "kW" in rows["live"]


def test_today_bar_pointer_and_keyboard_in_chromium() -> None:
    import json
    import subprocess

    from tests.test_efficiency_native_card import FRONT, ORDER, _playwright

    if not _playwright():
        pytest.skip("playwright (node) not installed")
    run = r"""
const assert = require("node:assert/strict"); const fs = require("node:fs");
const { chromium } = require("playwright"); const d = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch();
  try {
    const p = await b.newPage({ viewport: { width: 360, height: 900 } });
    await p.setContent("<html><body></body></html>");
    await p.addScriptTag({ content: "customElements.define('ha-card', class extends HTMLElement {})" });
    for (const f of d.files) await p.addScriptTag({ content: fs.readFileSync(f, "utf8") });
    await p.evaluate((c) => {
      const now = Date.parse(c.now); Date.now = () => now;
      const el = document.createElement("daikin-efficiency-card");
      el.setConfig({ default_tab: "today" });
      document.body.append(el);
      el.hass = { ...c, language: c.lang, config: { time_zone: "Europe/Brussels" },
        callWS: async () => c.history, callService: () => { throw Error("chart must never call services"); } };
    }, d.case);
    const card = p.locator("daikin-efficiency-card");
    const bars = card.locator('[data-act="cop-hour"]');
    const panel = card.locator("[data-cop-hour-detail]");
    assert(await bars.count() > 2);
    assert.equal(await panel.count(), 0);
    const first = bars.first(), second = bars.nth(1);
    const firstKey = await first.getAttribute("data-key");
    const secondKey = await second.getAttribute("data-key");
    await first.click();
    assert.equal(await panel.getAttribute("data-cop-hour-detail"), firstKey);
    await second.press("Enter");
    assert.equal(await panel.getAttribute("data-cop-hour-detail"), secondKey);
    assert.equal(await second.getAttribute("aria-pressed"), "true");
    assert.equal(await second.evaluate(el => el.getRootNode().activeElement === el), true);
    await second.press("Space");
    assert.equal(await panel.count(), 0);
    await card.locator('[data-tab="curve"]').click();
    const curve = card.locator('.pop[data-key="now"]');
    assert.equal(await curve.count(), 0);                    // #1572: closed until the live dot is chosen
    await card.locator('.pt[data-key="now"]').press("Enter");
    assert.equal(await curve.count(), 1);
    await curve.locator("dt").first().click();
    assert.equal(await curve.count(), 1);
    await curve.getByRole("button", { name: "Close point details" }).press("Enter");
    assert.equal(await curve.count(), 0);
  } finally { await b.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
"""
    result = subprocess.run(
        ["node", "-e", run], capture_output=True, text=True, timeout=120, check=False,
        input=json.dumps({"files": [str(FRONT / f) for f in ORDER], "case": _case()}),
    )
    assert result.returncode == 0, result.stderr
