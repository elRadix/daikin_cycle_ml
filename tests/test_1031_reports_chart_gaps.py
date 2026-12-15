"""Native Reports charts must distinguish measured zero from missing data."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from datetime import datetime

import pytest

from tests.test_508_reports_card import FILES, FRONT, RUNNER, _card_case
from tests.test_native_cards_responsive import _playwright

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="Node required")
COP = "#43A047"
OUTDOOR = "#0097E0"


def _report(days: list[dict]) -> dict:
    return {"found": True, "key": "2026-01", "period_type": "month", "days": days, "data": {}}


def _render(cases: dict) -> dict:
    proc = subprocess.run(
        ["node", "-e", RUNNER],
        input=json.dumps({"files": [str(FRONT / f) for f in FILES], "cases": cases,
                          "tabs": ["energy", "temps", "solar"]}),
        text=True, capture_output=True, timeout=30, check=False,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)["cases"]


def _chart(html: str, title: str | None = None) -> ET.Element:
    charts = [ET.fromstring(svg) for svg in re.findall(r"<svg\b.*?</svg>", html)]
    return next(svg for svg in charts if title is None or title in svg.get("aria-label", ""))


def _trend(svg: ET.Element, color: str) -> list:
    return svg.findall(f'path[@stroke="{color}"]')


def test_report_lines_break_at_missing_not_at_measured_zero() -> None:
    def case(data: list) -> dict:
        return {**_card_case("en", {"cop": 3}), "resp": _report([
            {"day": f"2026-01-0{i}", "cop": value, "el_kwh": 1}
            for i, value in enumerate(data, 1)
        ])}

    out = _render({"gap": case([3, None, 5]), "zero": case([3, 0, 5])})
    gap, zero = [_chart(out[k]["energy"]) for k in ("gap", "zero")]
    assert not _trend(gap, COP)
    paths = _trend(zero, COP)
    assert len(paths) == 1 and paths[0].get("d", "").count(" L") == 2
    g, z = [svg.findall(f'circle[@fill="{COP}"]') for svg in (gap, zero)]
    assert [point.get("cx") for point in g] == [z[0].get("cx"), z[2].get("cx")]
    assert [dot.findtext("title").split(":", 1)[-1].strip() for dot in z] == [
        "3.00", "0.00", "5.00"
    ]
    assert [text.text for text in zero.findall('text[@class="ax"]')][-3:] == ["1", "2", "3"]


def test_reports_minmax_bands_end_at_gaps_and_draw_singleton_range() -> None:
    days = [
        {"day": "2026-01-01", "outdoor_min": 1, "outdoor_max": 7, "outdoor_mean": 4},
        {"day": "2026-01-02", "outdoor_min": 2, "outdoor_max": 9, "outdoor_mean": 5},
        {"day": "2026-01-03", "outdoor_min": 0, "outdoor_max": None, "outdoor_mean": None},
        {"day": "2026-01-04", "outdoor_min": 0, "outdoor_max": 6, "outdoor_mean": 3},
    ]
    case = _card_case("en", {"cop": 3})
    out = _render({"gap": {**case, "resp": _report(days)},
                   "single": {**case, "resp": _report(days[3:])}})
    for where in ("gap", "single"):
        svg = _chart(out[where]["temps"])
        marker = svg.find('line[@class="band-point"]')
        assert marker is not None
        assert marker.get("x1") == marker.get("x2")
        assert float(marker.get("y1")) > float(marker.get("y2"))
        assert marker.get("stroke") and float(marker.get("stroke-width")) >= 2
        assert "4" in marker.findtext("title") and "0.0" in marker.findtext("title")
        bands = svg.findall('path[@fill="rgba(0,151,224,0.14)"]')
        assert len(bands) == (1 if where == "gap" else 0)
        if bands:
            assert bands[0].get("d", "").count(" L") == 3   # exactly two covered dates
            distinct_x = set(re.findall(r"[ML]([0-9.]+)", bands[0].get("d", "")))
            assert len(distinct_x) == 2 and marker.get("x1") not in distinct_x


def test_solar_forecast_slots_use_elapsed_hours_not_adjacent_rows() -> None:
    start = datetime.fromisoformat("2026-01-08T10:00:00+00:00").timestamp()
    case = _card_case("en", {"cop": 3})
    sensor = "sensor.dcm_solar"
    case["entities"][sensor] = {"platform": "daikin_cycle_ml", "translation_key": "solar", "device_id": "dev1"}
    case["states"][sensor] = {"state": "ok", "attributes": {"plan": {"plan": {"rows": [
        {"ts": start, "pv": 1, "base": .4, "hp": .6, "spare": 0},
        {"ts": start + 3 * 3600, "pv": 4, "base": .5, "hp": 1, "spare": 2.5},
        {"ts": start + 4 * 3600, "pv": 3, "base": .5, "hp": 1, "spare": 1.5},
    ]}}}}
    history = _report([
        {"day": "2026-01-01", "solar": {"hp_kwh": 9, "green_kwh": 1}},
        {"day": "2026-01-02", "solar": {"hp_kwh": 7, "green_kwh": 2}},
    ])
    history["data"]["solar"] = {"hp_kwh": 16, "green_kwh": 3, "solar_kwh": 7, "export_kwh": 1, "green_pct": 19}
    html = _render({"solar": {**case, "resp": history}})["solar"]["solar"]
    assert "Heat pump electricity per day: own solar and total (kWh)" in html
    svg = _chart(html, "Forecast per hour")
    for color in (OUTDOOR, COP):
        dots = svg.findall(f'circle[@fill="{color}"]')
        assert len(dots) == 3
        a, b, c = [float(dot.get("cx")) for dot in dots]
        assert b - a == pytest.approx((c - b) * 3, abs=.2)
        paths = _trend(svg, color)
        assert len(paths) == 1 and paths[0].get("d", "").count(" L") == 1
        assert paths[0].get("d", "").startswith(f"M{b:.1f} ")
    assert len(svg.findall('rect[@fill="#F9A825"]')) == 3


@pytest.mark.skipif(not _playwright(), reason="Playwright (node) not installed")
def test_singleton_minmax_has_painted_stroke_at_phone_width() -> None:
    report = _report([{"day": "2026-01-04", "outdoor_min": 0, "outdoor_max": 6, "outdoor_mean": 3}])
    html = _render({"single": {**_card_case("en", {"cop": 3}), "resp": report}})["single"]["temps"]
    script = r"""
const assert = require("node:assert/strict"), fs = require("node:fs");
const { chromium } = require("playwright");
(async () => {
  const b = await chromium.launch();
  try {
    const p = await b.newPage({viewport:{width:390,height:900}});
    await p.setContent("<style>svg.chart{display:block;width:100%;height:auto}</style>" + fs.readFileSync(0,"utf8"));
    assert.deepEqual(await p.locator("svg.chart .band-point").evaluate(m => {
      const halfway = m.getPointAtLength(m.getTotalLength()/2);
      const style = getComputedStyle(m);
      return [m.isPointInStroke(halfway), Number(style.strokeOpacity)>0, m.getBoundingClientRect().height>10];
    }),[true,true,true]);
  } finally { await b.close(); }
})().catch(err=>{ console.error(err); process.exit(1); });
"""
    proc = subprocess.run(["node", "-e", script], input=html, text=True, capture_output=True, timeout=30, check=False)
    assert proc.returncode == 0, proc.stderr
