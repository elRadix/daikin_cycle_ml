"""#585: the cards ask for a weather forecast when none is set.

Without ``weather_entity`` the heat forecast repeats today's weather (the
#573 install: -23 % every day of a warming week). The Building (Live),
Efficiency (Today) and Reports (Forecast) cards now say so and name a free
source; an entity that could not be read gets its own note. The forecast
state is the engine's output with the two fields the coordinator adds
(``weather_entity``, ``weather_error``). EN / NL / FR / IT.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest

from tests import test_495_building_live as bl
from tests import test_508_reports_card as rc
from tests import test_efficiency_native_card as ec
from tests.test_547_forecast_cards import LANGS, _forecast, _text, _with_forecast
from tests.test_547_forecast_cards import reports_resp  # noqa: F401  (fixture)

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")

STATES = {
    "none": {"weather_entity": None, "weather_error": None},
    "err": {"weather_entity": "weather.home", "weather_error": "empty_forecast"},
    "ok": {"weather_entity": "weather.home", "weather_error": None},
}


def _fc(kind: str) -> dict:
    f = _forecast()
    f["attributes"].update(STATES[kind])
    return f


def _check(T: dict, txts: dict) -> None:
    """``txts``: case name -> rendered text."""
    for lang in LANGS:
        t, txt = T[lang], txts[lang]
        assert t["wx_none"] in txt, (lang, txt[-400:])
        assert "Open-Meteo Enhanced" in t["wx_none"]
        assert not re.search(r"undefined|NaN|\{\w+\}|\[object", txt), (lang, txt[:300])
    en = T["en"]
    assert en["wx_err"].replace("{e}", "weather.home") in txts["err"]
    assert en["wx_none"] not in txts["err"]
    assert en["wx_none"] not in txts["ok"] and en["wx_err"].split("(")[0] not in txts["ok"]
    for lang in LANGS:
        assert set(T[lang]) >= {"wx_none", "wx_err"} and "{e}" in T[lang]["wx_err"]


def test_building_live_asks_for_a_weather_forecast():
    cases = {lang: _with_forecast(bl._live(lang, emitters="underfloor"), _fc("none")) for lang in LANGS}
    cases["err"] = _with_forecast(bl._live("en", emitters="underfloor"), _fc("err"))
    cases["ok"] = _with_forecast(bl._live("en", emitters="underfloor"), _fc("ok"))
    cases["absent"] = _with_forecast(bl._live("en", emitters="underfloor"), None)
    proc = subprocess.run(["node", "-e", bl.RUNNER], capture_output=True, text=True, timeout=120, check=False,
                          input=json.dumps({"files": [str(bl.FRONT / f) for f in reversed(bl.FILES)],
                                            "cases": cases, "keys": ["today"]}))
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    _check(out["T"], {k: _text(v["html"]) for k, v in out["cases"].items()})
    assert 'class="note lvwx"' in out["cases"]["en"]["html"]
    assert "lvwx" not in out["cases"]["absent"]["html"]          # no forecast sensor: nothing to ask


def test_efficiency_today_asks_for_a_weather_forecast():
    cases = {lang: _with_forecast(ec._case(lang), _fc("none")) for lang in LANGS}
    cases["err"] = _with_forecast(ec._case("en"), _fc("err"))
    cases["ok"] = _with_forecast(ec._case("en"), _fc("ok"))
    out = ec._run(cases)
    _check(out["i18n"], {k: _text(v["html"]["today"]) for k, v in out["cases"].items()})


def test_reports_forecast_tab_asks_for_a_weather_forecast(reports_resp):  # noqa: F811
    month = reports_resp[0]
    cases = {}
    for lang in LANGS:
        base = rc._card_case(lang if lang != "it" else "en", {"cop": 3.5, "period": "2026-10"})
        cases[lang] = {**_with_forecast(base, _fc("none")), "lang": lang, "config": {"language": lang},
                       "ui": {"type": "month"}, "resp": month}
    cases["err"] = {**cases["en"], **{k: v for k, v in _with_forecast(cases["en"], _fc("err")).items() if k == "states"}}
    cases["ok"] = {**cases["en"], **{k: v for k, v in _with_forecast(cases["en"], _fc("ok")).items() if k == "states"}}
    cases["bare"] = {**cases["nl"], "resp": {**month, "data": {**month["data"], "expect": None}}}
    proc = subprocess.run(["node", "-e", rc.RUNNER], capture_output=True, text=True, timeout=120, check=False,
                          input=json.dumps({"files": [str(rc.FRONT / f) for f in rc.FILES], "cases": cases,
                                            "tabs": ["forecast"]}))
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    _check(out["i18n"], {k: _text(v["forecast"]) for k, v in out["cases"].items()})
    T = out["i18n"]["nl"]
    bare = _text(out["cases"]["bare"]["forecast"])
    assert T["fc_none"] in bare and T["wx_none"] in bare           # a period without the block asks too
