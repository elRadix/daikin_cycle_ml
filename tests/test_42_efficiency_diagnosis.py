"""#42: one diagnosis on the Efficiency card (headline advice + curve advice).

The Advice tab is headed by one diagnosis (cause, one action, the checks
behind it); the rest follows under "Also"; the Curve tab carries advice in
the same direction. Tested on:

- the diagnostics corpus, newest installs first (1.33.0 EPRA08EAV3 with a
  suspect COP, 1.33.0 EDLA04 on P1/P2, 1.31.0 installs), plus invariants
  over every file: each badge item listed once, no "raise" next to
  "lower", curve advice in the headline's direction;
- the real-integration fixture with the cases of the Tweakers reports
  (#475 "Act" badge without advice; "raise the curve" next to
  "comfortable").
"""
from __future__ import annotations

import html as _html
import json
import re
import subprocess

import pytest

from tests.test_corpus_native_cards import EFF, FRONT as CFRONT, NO_STATES, RUNNER as CRUNNER, _doc, _hass_case
from tests.test_diagnostics_corpus import FILES
from tests.test_efficiency_native_card import _case, _run, _set, _settled, _text

CURVE = {"curve_high", "curve_low"}


@pytest.fixture(scope="module")
def corpus() -> dict:
    cases = {p.stem: _hass_case(_doc(p)) for p in FILES if p.stem not in NO_STATES}
    proc = subprocess.run(["node", "-e", CRUNNER], capture_output=True, text=True, timeout=120, check=False,
                          input=json.dumps({"files": [str(CFRONT / f) for f in EFF + ["daikin-daily-summary-card.js"]],
                                            "cases": cases}))
    assert proc.returncode == 0, proc.stderr
    return {k: v for k, v in json.loads(proc.stdout).items() if not k.startswith("__")}


# --- newest diagnostics -------------------------------------------------------

def test_latest_installs(corpus):
    # 1.33.0, EPRA08EAV3 (ESPAltherma v1, 24/7): COP above what the unit can
    # deliver and a Carnot share above 70 %: the measurement comes first,
    # the backup-heater minutes follow under "Also"
    d = corpus["epra08eav3_1_33_0_95d43f8546_202611282345"]["dx"]
    assert d["head"] == ["measure", "watch", ["cop", "carnot"]]
    assert [x[0] for x in d["more"]] == ["buh"] and d["rest"] == []
    # 1.33.0, EDLA04 on the P1/P2 bridge: only the datasheet comparison
    assert corpus["edla04ev3_1_33_0_d5616d23b3_202611282326"]["dx"]["head"] == ["eff_low", "watch", ["sheet"]]
    # 1.31.0, EPRA12 prod-1: water below target, backup heater used earlier
    # today. Before #623 this read "buh_lag" (the heat pump cannot reach
    # the curve, bad) from one live reading. #623 (HVAC): one reading is
    # no shortfall; the diagnostics hold no settled hour of history, so the
    # tracker collects / sees the compressor at part speed (32 of 74 rps)
    # and only this morning's backup-heater minutes remain, as a watch
    d = corpus["epra12eav3_1_31_0_441e207ca5_202611281225"]["dx"]
    assert d["head"] == ["buh", "watch", ["events"]]
    assert ["watch", "lw_no_raise"] not in d["lwt"]
    # 1.31.0, ERRA08 split: the integration says lower the curve, the room is
    # fine: one advice, and the curve advice moves the mild end (8 °C outdoor)
    d = corpus["epra08eav3_1_31_0_b63203fae1_202611281009"]["dx"]
    assert d["head"][0] == "curve_high" and ["watch", "lw_lower_mild"] in d["lwt"]
    # ERGA06 split: COP far below the datasheet, nothing else explains it
    assert corpus["erga06eav3_1_26_1_f817e241d6_202611210845"]["dx"]["head"][:2] == ["eff_low", "bad"]
    # basic profile without problems: no headline (the card says all good)
    assert corpus["basisprofiel_1_24_1_f817e241d6_202611191925"]["dx"]["head"] is None


@pytest.mark.parametrize("path", [p for p in FILES if p.stem not in NO_STATES], ids=lambda p: p.stem)
def test_every_install_is_coherent(corpus, path):
    r = corpus[path.stem]
    d = r["dx"]
    diags = ([d["head"]] if d["head"] else []) + d["more"]
    listed = [k for x in diags for k in x[2]] + d["rest"]
    # every check of the badge appears exactly once
    assert sorted(listed) == sorted(d["actions"]), (listed, d["actions"])
    assert len(listed) == len(set(listed))
    ids = [x[0] for x in diags]
    # never raise and lower together; no efficiency verdict while the
    # measurement is in doubt
    assert not CURVE <= set(ids)
    assert not ("measure" in ids and "eff_low" in ids)
    assert ids[:1] == ["measure"] or "measure" not in ids
    # the curve advice follows the headline
    lw = [k for _, k in d["lwt"]]
    head = ids[0] if ids else None
    if any(k.startswith("lw_raise_") for k in lw):
        assert head == "curve_low"
    if any(k.startswith("lw_lower_") for k in lw):
        assert head == "curve_high"
    # rendered: the headline block, one item per check, no template left
    adv = r["html"]["advice"]
    assert adv.count("data-todo=") == len(d["actions"])
    assert 'data-dx="' in adv
    for html in (adv, r["html"]["curve"]):
        assert not re.search(r"undefined|NaN|\{\w+\}|\[object", _text(html))


# --- scenarios on the real-integration fixture --------------------------------

def _scenarios() -> dict:
    c = {}
    for lang in ("en", "nl", "fr"):   # #475: COP below datasheet, day comparison critical
        c["act_" + lang] = _set(_set({**_case(lang), "history": {}}, "thermal_power_live", input_cop=3.8),
                                "cop_vs_datasheet_pct", "-31", band="critical")
    c["cold_on_target"] = _settled(_case(), room_c=19.0)
    # #623: a lag is judged on an hour of settled heating ...
    c["cold_lagging"] = _set(_settled(_case(), room_c=19.0, lwt_c=32.4),
                             "heating_curve_advice", "raise_lwt", step_c=2, doel_setpoint=35.0, reason="")
    # ... one reading below the target only collects: warming up, wait
    c["cold_one_reading"] = _set(_set({**_case(), "history": {}}, "thermal_power_live", room_c=19.0, lwt_c=32.4),
                                 "heating_curve_advice", "raise_lwt", step_c=2, doel_setpoint=35.0, reason="")
    c["warm"] = _set(_settled(_case(), room_c=21.8), "heating_curve_advice", "lower_lwt",
                     step_c=2, doel_setpoint=32.0, besparing_cop_pct=4.0, reason="")
    # the original contradiction: "lower" from the integration with a cold room
    c["lower_but_cold"] = _set(_settled(_case(), room_c=19.0), "heating_curve_advice", "lower_lwt",
                               step_c=2, doel_setpoint=32.0, reason="")
    c["suspect"] = _set(_set({**_case(), "history": {}}, "thermal_power_live", input_cop=7.0),
                        "heating_curve_advice", "lower_lwt", step_c=2, doel_setpoint=32.0, reason="")
    c["calm"] = _set(_case(), "runtime_buh_today", "0")
    return c


@pytest.fixture(scope="module")
def out() -> dict:
    return _run(_scenarios())["cases"]


def _head(r) -> str | None:
    m = re.search(r'data-dx="(\w+)"', r["html"]["advice"])
    return m.group(1) if m else None


def _lw(r) -> list[str]:
    return re.findall(r'data-lw="(\w+)"', r["html"]["curve"])


@pytest.mark.parametrize(("lang", "title", "action"), [
    ("en", "Efficiency below the datasheet", "Lower water temperatures"),
    ("nl", "Rendement onder het datasheet", "Lagere watertemperaturen"),
    ("fr", "Rendement sous la fiche technique", "Une eau plus fraîche"),
])
def test_act_badge_has_one_main_advice(out, lang, title, action):
    r = out["act_" + lang]
    assert r["overall"] == "bad" and _head(r) == "eff_low"
    text = _html.unescape(_text(r["html"]["advice"]))
    assert title in text and action in text


def test_comfort_decides_the_direction(out):
    # cold room (19 ° for 20.5 °, 1.5 K low), unit on its target: a warmer
    # target warms the room, by round(1.5) = 2 °C; this morning's 3 min of
    # backup heater follows under "Also" (it is not running now)
    r = out["cold_on_target"]
    assert _head(r) == "curve_low" and "Raise the curve by 2 °C" in _text(r["html"]["advice"])
    assert 'data-dx="buh"' in r["html"]["advice"]
    assert any(k.startswith("lw_raise_") for k in _lw(r))
    # cold room, unit below its target: a warmer curve will not help; the
    # integration's "raise" waits, without an apply button
    r = out["cold_lagging"]
    assert _head(r) == "capacity" and "lw_no_raise" in _lw(r)
    assert not any(k.startswith("lw_raise_") for k in _lw(r))
    # nothing under the headline contradicts it: the room states the fact,
    # the integration's "raise" is marked as on hold
    todo = _text(r["html"]["advice"]).split("Heating-curve advice")[0]
    assert "The room is 1.5 K below its setpoint (19 ° / 20.5 °)." in todo
    assert "the curve is probably too low" not in _text(r["html"]["advice"])
    assert "On hold until the main advice above is dealt with: Raise the curve by 2 °C" in todo
    # #623: the same cold room with one reading below the target (no
    # settled hour yet): the water is still on its way, a warmer curve
    # would only move the target away; the integration's "raise" waits
    # (this morning's backup-heater minutes rank first as a watch; the
    # warming-up diagnosis is info and follows under "Also")
    r = out["cold_one_reading"]
    assert 'data-dx="warming"' in r["html"]["advice"] and "lw_no_raise_wait" in _lw(r)   # on its way, not short
    assert not any(k.startswith("lw_raise_") for k in _lw(r))
    # warm room with "lower" from the integration: one advice with the
    # integration's step (2 °C, from the measured bands), on the Advice and
    # the Curve tab alike
    r = out["warm"]
    head = _text(r["html"]["advice"]).split("Because")[0]
    assert _head(r) == "curve_high" and "Lower the curve by 2 °C" in head
    assert "lw_lower_all" in _lw(r) and "shift the whole curve 2 °C down" in _text(r["html"]["curve"])
    # the simulated water stays at 33 °C: a fixed setpoint, not a "good curve"
    assert "lw_flat" in _lw(r) and "lw_shape_ok" not in _lw(r)
    # the reported contradiction: "lower" next to a cold room never wins
    r = out["lower_but_cold"]
    assert _head(r) == "curve_low" and "Lower the curve" not in _text(r["html"]["advice"]).split("Heating curve")[0]


def test_measurement_doubt_holds_the_rest(out):
    r = out["suspect"]
    assert _head(r) == "measure"
    adv = r["html"]["advice"]
    assert 'data-held="1"' in adv and "On hold until the main advice above is dealt with:" in _text(adv)
    assert 'data-act="set-lwt"' not in adv or "apply" not in adv
    assert 'data-dx="eff_low"' not in adv


def test_nothing_to_do(out):
    r = out["calm"]
    if r["overall"] in ("good", "info"):
        assert _head(r) == "ok" and "All good" in _text(r["html"]["advice"])
    else:
        assert _head(r) not in (None, "ok")


# --- texts ----------------------------------------------------------------------

def test_texts_complete(out):
    src = (CFRONT / "dcm-efficiency-diagnose.js").read_text(encoding="utf-8")
    proc = subprocess.run(["node", "-e", """
const vm = require('vm'), fs = require('fs'); const win = {}, ctx = vm.createContext({ window: win });
for (const f of process.argv.slice(1)) vm.runInContext(fs.readFileSync(f, 'utf8'), ctx);
win.DaikinEfficiencyCardParts.dyntext.merge();   /* #623: texts of the dyntext part */
process.stdout.write(JSON.stringify(win.DaikinEfficiencyCardParts.diagnose.T));""",
                           str(CFRONT / "dcm-efficiency-diagnose.js"), str(CFRONT / "dcm-efficiency-dyntext.js")],
        capture_output=True, text=True, timeout=60, check=True)
    T = json.loads(proc.stdout)
    ph = lambda s: sorted(re.findall(r"\{(\w+)\}", s))  # noqa: E731
    for lang in ("nl", "fr", "it"):
        assert set(T[lang]) == set(T["en"]), lang
        for k, v in T["en"].items():
            assert ph(T[lang][k]) == ph(v), (lang, k)
    rules = set(re.findall(r'R\.push\(\["(\w+)"', src))
    assert len(rules) >= 14
    for rid in rules:
        assert rid + "_t" in T["en"] and rid + "_a" in T["en"], rid
    used = set(re.findall(r'"(lw_\w+)"', src)) | {f"lw_{d}_{w}" for d in ("lower", "raise") for w in ("mild", "cold", "all")}
    assert used - {"lw_title"} <= set(T["en"]), used - set(T["en"])
