"""One visible line through the measured heating curve points, on the days of a real install."""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

from tests.test_695_curve_fit_readiness import _curve_case
from tests.test_efficiency_native_card import FRONT, _run, _set

DAYS = json.loads((Path(__file__).parent / "fixtures/curve_days_1572.json").read_text())["days"]
# The outdoor bands of the same install: water temperature and number of samples.
BANDS = {key: {"lwt": lwt, "cop": 5, "n": n} for key, lwt, n in (
    ("-8--6", 31.6, 12), ("-6--4", 30.8, 48), ("-4--2", 30.4, 169), ("-2-0", 30.8, 426), ("0-2", 31.3, 425), ("2-4", 30.7, 720),
    ("4-6", 29.9, 1177), ("6-8", 29.9, 1501), ("8-10", 30.3, 1557), ("10-12", 30.7, 683), ("12-14", 30.2, 35), ("14-16", 27.8, 7))}

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")


def _case(lang="en", days=DAYS, bands=BANDS):
    case = _curve_case(bands, 6, lang=lang)
    _set(case, "heating_curve_advice", curve_2pt={"points": days})
    return case


def _line():
    """Weighted least squares, written independently of the card."""
    pts = [(sum(map(float, re.fullmatch(r"(-?\d+)-(-?\d+)", k).groups())) / 2, b["lwt"], b["n"]) for k, b in BANDS.items()]
    total = sum(n for *_, n in pts)
    mx, my = sum(x * n for x, _, n in pts) / total, sum(y * n for _, y, n in pts) / total
    slope = sum(n * (x - mx) * (y - my) for x, y, n in pts) / sum(n * (x - mx) ** 2 for x, _, n in pts)
    return my - slope * mx, slope


def test_the_line_and_its_band_match_the_measurements():
    out = _run({"all": _case(), "few": _case(days=DAYS[:4]), "none": _case(bands={"4-6": BANDS["4-6"]})})["cases"]
    html, (a, b) = out["all"]["html"]["curve"], _line()
    note = re.search(r"data-fit-note>(.*?)</p>", html).group(1)
    assert f"{a - 7 * b:.1f}° water at -7° outside, {a + 15 * b:.1f}° at 15°" in note
    near = float(re.search(r"within ([\d.]+)° of it", note).group(1))
    inside = sum(abs(d["lwt"] - a - b * d["t_out"]) <= near + 0.05 for d in DAYS)
    assert 0.8 * len(DAYS) <= inside <= 0.9 * len(DAYS)
    # Drawn on top of the averages, and the only line through them.
    assert html.index('data-curve-fit="supported"') > html.rindex('data-key="14-16"')
    assert "data-curve-band" in html and "polyline" not in html.split("data-fit-note")[0]
    assert "within" not in re.search(r"data-fit-note>(.*?)</p>", out["few"]["html"]["curve"]).group(1)
    assert "data-curve-band" not in out["few"]["html"]["curve"]
    assert "data-fit-note" not in out["none"]["html"]["curve"] and "Best-fit line" not in out["none"]["html"]["curve"]


def test_every_language_names_the_line():
    out = _run({lang: _case(lang) for lang in ("en", "nl", "fr", "it", "de", "pl")})["cases"]
    for lang, name in dict(en="Best-fit line", nl="Trendlijn", fr="Droite de tendance", it="Retta di tendenza", de="Ausgleichsgerade").items():
        note = re.search(r"data-fit-note>(.*?)</p>", out[lang]["html"]["curve"]).group(1)
        assert name in note and "{" not in note and re.search(r"0[.,]\d°", note), note


def test_no_deprecated_device_lookup():
    source = "".join(p.read_text() for p in FRONT.parent.rglob("*.py"))
    assert not re.search(r"\basync_get_device\(", source)
