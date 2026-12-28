"""#547 A PR 3: the forecast on the native cards.

- Reports 1.4.0, tab *Heat loss & forecast*: a month and a day report of the
  simulated house of PR 1 (built by the integration), a period without the
  expect block, the Compare rows.
- Building 1.5.0, Live tab: the *Today so far* row and its explanation.
- Efficiency 1.7.0, Today tab: expected so far / today / tomorrow.

The heat forecast state is the engine's own output (``day_forecast``) on
the round-number house of PR 2, written into the real-integration fixture
the card tests use. Every card in EN / NL / FR / IT, then Chromium.
"""
from __future__ import annotations

import html as _html
import json
import re
import shutil
import subprocess

import pytest

from custom_components.daikin_cycle_ml.engine import day_forecast as df
from custom_components.daikin_cycle_ml.storage import report_builder as rb
from custom_components.daikin_cycle_ml.storage import report_query as rq
from tests import test_495_building_live as bl
from tests import test_508_reports_card as rc
from tests import test_efficiency_native_card as ec
from tests.test_508_period_reports_coordinator import _mk_db
from tests.test_547_day_expect import _day, _house
from tests.test_547_heat_forecast import _hours, _models

LANGS = ("en", "nl", "fr", "it", "de", "pl")
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")


def _text(h: str) -> str:
    return _html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h)))


def _forecast(**kw) -> dict:
    f = df.forecast(_models(), _hours(12), elapsed_s=12 * 3600, weekday=0, t_in=20.0, sun_h=0.0,
                    el_so_far=30.2, dhw_el_so_far=8.1, **kw)   # #1663: a disinfection run
    # Synthetic fixture has complete heating electricity observations.
    f["building_heating_so_far_kwh"] = f["heating_so_far_kwh"]
    f["building_heating_delta_pct"] = f["heating_delta_pct"]
    f["heating_electricity_coverage_pct"] = 93.7   # #1736: a restart left a hole
    return {"state": str(f["state"]), "attributes": {k: v for k, v in f.items() if k != "state"}}


def _with_forecast(case: dict, fc: dict | None) -> dict:
    eid = next(k for k, v in case["entities"].items() if v["translation_key"] == "heat_forecast")
    case = json.loads(json.dumps(case))
    if fc is None:
        case["states"].pop(eid, None)
    else:
        case["states"][eid] = {"entity_id": eid, **fc}
    return case


# ---------- Reports ----------

@pytest.fixture(scope="module")
def reports_resp(tmp_path_factory):
    import asyncio

    async def go():
        db = await _mk_db(tmp_path_factory.mktemp("fc"))
        try:
            today = "2026-11-29"
            await _house(db, today, days=90)
            await rb.build_reports(db, today=today, full=True)
            conn = db._require()
            month = await rq.get_report(conn, period_type="month", key="2026-11", include_days=True)
            day = await rq.get_report(conn, period_type="day", key=_day(3, today), include_days=True)
            early = await rq.get_report(conn, period_type="month", key="2026-09", include_days=True)
            return [json.loads(json.dumps(x)) for x in (month, day, early)]
        finally:
            await db.async_close()
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(go())
    finally:
        loop.close()


def test_reports_forecast_tab_in_every_language(reports_resp):
    month, day, early = reports_resp
    assert month["data"]["expect"]["el_days"] > 0
    bare = json.loads(json.dumps(month))
    bare["data"]["expect"] = None
    cases = {}
    for lang in LANGS:
        base = rc._card_case(lang if lang != "it" else "en", {"cop": 3.5, "period": "2026-10"})
        cases[lang] = {**base, "lang": lang, "config": {"language": lang}, "ui": {"type": "month"}, "resp": month}
    cases["day"] = {**cases["en"], "ui": {"type": "day"}, "resp": day}
    cases["bare"] = {**cases["nl"], "resp": bare}
    cases["early"] = {**cases["en"], "resp": early}
    proc = subprocess.run(["node", "-e", rc.RUNNER], capture_output=True, text=True, timeout=120, check=False,
                          input=json.dumps({"files": [str(rc.FRONT / f) for f in rc.FILES], "cases": cases,
                                            "tabs": ["overview", "forecast", "compare"]}))
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    T = out["i18n"]
    assert set(T["nl"]["fc_reason"]) == set(T["en"]["fc_reason"]) == set(T["it"]["fc_reason"])
    for lang in LANGS:
        h = out["cases"][lang]["forecast"]
        txt = _text(h)
        assert T[lang]["tabs"]["forecast"] in _text(out["cases"][lang]["overview"])     # the tab button
        assert T[lang]["fc_el_expected"] in txt and T[lang]["m"]["ua_w_k"] in txt and "W/K" in txt
        assert T[lang]["fc_chart"] in _html.unescape(h) and "<rect" in h and "stroke-dasharray" in h  # bars + forecast dashed
        assert T[lang]["fc_on"].split("{")[0].strip()[:8] in txt                        # on expectation
        assert not re.search(r"undefined|NaN|\{\w+\}|\[object", txt), (lang, txt[:300])
        cmp_txt = _text(out["cases"][lang]["compare"])
        assert T[lang]["m"]["el_delta_pct"] in cmp_txt and T[lang]["m"]["forecast_wape_pct"] in cmp_txt
    # the first month of the house: days not judged while the heat loss was learning
    assert T["en"]["fc_not_judged"] in _text(out["cases"]["early"]["forecast"])
    assert T["en"]["fc_reason"]["no_fit"] in _text(out["cases"]["early"]["forecast"])
    assert T["en"]["fc_not_judged"] not in _text(out["cases"]["en"]["forecast"])
    # a day: no per-day chart, the forecast source
    dtxt = _text(out["cases"]["day"]["forecast"])
    assert T["en"]["fc_source"]["persistence"] in dtxt and T["en"]["fc_chart"] not in out["cases"]["day"]["forecast"]
    # a period without the block: the explanation instead
    assert T["nl"]["fc_none"] in _text(out["cases"]["bare"]["forecast"])


# ---------- Building ----------

def test_building_today_row_in_every_language():
    cases = {lang: _with_forecast(bl._live(lang, emitters="underfloor"), _forecast()) for lang in LANGS}
    cases["weather"] = _with_forecast(bl._live("en", emitters="underfloor"), _forecast(
        weather={"tomorrow": {"hours": [(3600.0, -5.0, 50.0)] * 24, "covered_s": 86400.0, "t_mean": -5.0, "cloud_pct": 50.0}}))
    cases["today_weather_only"] = _with_forecast(bl._live("en", emitters="underfloor"), _forecast(
        weather={"rest": {"hours": [(3600.0, -5.0, 50.0)] * 12, "covered_s": 43200.0, "t_mean": -5.0, "cloud_pct": 50.0}}))
    # #1879: below 90 % measured the electricity stays visible and the card says so
    low = _forecast()
    low["attributes"].update(building_heating_delta_pct=None, heating_thermal_so_far_kwh=40.4, heating_thermal_coverage_pct=97.3, heating_electricity_coverage_pct=82.4)
    unknown = {**low, "attributes": {**low["attributes"], "building_heating_so_far_kwh": None}}
    cases |= {f"low_{lang}": _with_forecast(bl._live(lang, emitters="underfloor"), low) for lang in LANGS}
    cases["unknown"] = _with_forecast(bl._live("en", emitters="underfloor"), unknown)
    cases["none"] = _with_forecast(bl._live("en", emitters="underfloor"), None)
    cases["learning"] = bl._live("en", emitters="underfloor")       # the fixture's own state: still learning
    proc = subprocess.run(["node", "-e", bl.RUNNER], capture_output=True, text=True, timeout=120, check=False,
                          input=json.dumps({"files": [str(bl.FRONT / f) for f in reversed(bl.FILES)],
                                            "cases": cases, "keys": ["today"]}))
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    for lang in LANGS:
        c, t = out["cases"][lang], out["T"][lang]
        txt = _text(c["html"])
        assert 'data-pop="today"' in c["html"] and t["t_today"] in txt
        assert t["t_heat"] in txt and ("22,1" in txt or "22.1" in txt)
        assert t["t_cov"].replace("{p}", "93") in txt
        assert "+15 %" in txt                                          # 22.1 against 19.2 kWh expected
        assert t["t_thermal"] in txt and "8,1 kWh" not in txt and "8.1 kWh" not in txt
        pop = c["pops"]["today"]
        assert t["src_persistence"] in pop and "{" not in pop
        part = _text(out["cases"][f"low_{lang}"]["html"])
        assert t["t_el_part"].replace("{p}", "93") not in txt and t["t_el_part"].replace("{p}", "82") in part
        assert ("22,1" in part or "22.1" in part) and t["t_cov"].replace("{p}", "97") in part
    assert "real use may be higher" not in out["cases"]["unknown"]["html"]
    assert out["T"]["en"]["src_forecast"] in out["cases"]["weather"]["pops"]["today"]
    assert out["T"]["en"]["src_persistence"] in out["cases"]["today_weather_only"]["pops"]["today"]
    for name in ("none", "learning"):
        assert 'data-pop="today"' not in out["cases"][name]["html"] and out["cases"][name]["pops"]["today"] == ""


# ---------- Efficiency ----------

def test_efficiency_today_tiles_in_every_language():
    cases = {lang: _with_forecast(ec._case(lang), _forecast()) for lang in LANGS}
    cases["none"] = ec._case("en")
    out = ec._run(cases)
    for lang in LANGS:
        t, h = out["i18n"][lang], out["cases"][lang]["html"]["today"]
        txt = _text(h)
        assert t["heating"] + ": " + t["exp_so_far"] in txt and t["exp_today"] in txt and t["exp_tomorrow"] in txt
        assert t["conf"]["high"] in txt and "+15 %" in txt
        assert not re.search(r"undefined|NaN|\{\w+\}|\[object", txt), (lang, txt[:300])
    assert out["i18n"]["en"]["exp_so_far"] not in _text(out["cases"]["none"]["html"]["today"])


# ---------- Chromium ----------

@pytest.mark.skipif(not bl._playwright(), reason="playwright (node) not installed")
def test_today_row_opens_its_explanation_in_chromium():
    c = _with_forecast(bl.CASES["solar_covers"], _forecast())
    proc = subprocess.run(["node", "-e", bl.BROWSER], capture_output=True, text=True, timeout=180, check=False,
                          input=json.dumps({"files": [str(bl.FRONT / f) for f in reversed(bl.FILES)], "c": c}))
    assert proc.returncode == 0, proc.stderr
    r = json.loads(proc.stdout)
    assert r["errors"] == [] and r["opened"].get("today", 0) > 40, r["opened"]
