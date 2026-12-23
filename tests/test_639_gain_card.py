"""#639 PR3: the gain per blueprint in the Efficiency card's Control tab.

One install replays prod-1's database (R397): the comfort trim reported a
step through ``report_action`` and is dated back to its first write on
2026-11-28, the turnover guard reports its first hold now. The savings
tracker builds the control ledger from that (savings sensor
``controllers``), the coordinator the control sensor; the card renders both
in EN / NL / FR / IT: the trim's kWh and cost since it started, the guard
waiting out its first 48 h.
"""
from __future__ import annotations

import json
import re
import time
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import control
from custom_components.daikin_cycle_ml import savings_tracker as st
from homeassistant.core import HomeAssistant
from tests.test_574_control import _eid, _fake_component, _refresh
from tests.test_574_control_card import BROWSER, LANGS, NAMES, SHOTS, _node, _report, _with_control
from tests.test_639_savings import _now, _with_history
from tests.test_efficiency_native_card import FRONT, ORDER, _run, _text
from tests.test_native_cards_responsive import _playwright

SV_ID = {"en": "savings", "nl": "besparing", "fr": "economies", "it": "risparmio", "de": "einsparung", "pl": "oszczednosci"}


async def _states(hass: HomeAssistant) -> tuple[dict[str, Any], dict[str, Any]]:
    c = await _with_history(hass)
    entry = c.config_entry
    _fake_component(hass, "automation", {"automation.comfort_trim": "elRadix/damped_lwt_comfort_trim.yaml",
                                         "automation.mild_guard": "elRadix/mild_weather_turnover_guard.yaml"})
    for eid in ("automation.comfort_trim", "automation.mild_guard"):
        hass.states.async_set(eid, "on", {"friendly_name": NAMES[eid]})
    await _report(hass, "automation.comfort_trim", "damped_lwt_comfort_trim", "step", "number.hp_offset", 0, -1)
    await _report(hass, "automation.mild_guard", "mild_weather_turnover_guard", "hold", "select.hp_quiet", "Off", "On")
    trim = control.tracker_of(c).state["controllers"]["automation.comfort_trim"]
    t0 = time.mktime(time.strptime("2026-11-28 09", "%Y-%m-%d %H"))
    trim["first_write_ts"] = t0                                    # it started controlling on 28 Nov
    trim["actions"] = [{**a, "ts": t0} for a in trim.get("actions") or []]
    c.energy_setup = {"lines": {"import_price": {"status": "found", "number": 0.30}}}
    res = await st.async_refresh(hass, c, now=_now())
    assert "automation.mild_guard" not in res["controllers"] or not res["controllers"]["automation.mild_guard"]["total"]["days_judged"]
    await _refresh(hass, entry)
    ctl = json.loads(json.dumps(hass.states.get(_eid(hass, entry, "control")).as_dict(), default=str))
    sav = json.loads(json.dumps(hass.states.get(_eid(hass, entry, "savings")).as_dict(), default=str))
    return ctl, sav


def _case(lang: str, ctl: dict[str, Any], sav: dict[str, Any] | None) -> dict[str, Any]:
    case = _with_control(lang, ctl)
    cid = next(k for k, v in case["entities"].items() if v["translation_key"] == "control")
    if sav is not None:
        sid = "sensor.daikin_cycle_ml_" + SV_ID[lang]
        case["entities"][sid] = {**case["entities"][cid], "translation_key": "savings"}
        case["states"][sid] = {**sav, "entity_id": sid}
    case["ui"] = {"tab": "control"}
    return case


@pytest.mark.timeout(600)
async def test_gain_per_blueprint_in_the_control_tab(hass: HomeAssistant) -> None:
    ctl, sav = await _states(hass)
    bps = ctl["attributes"]["blueprints"]
    assert bps["automation.mild_guard"]["reason_verdict"] == "first_48h"           # the guard just started
    assert bps["automation.comfort_trim"]["reason_verdict"] != "first_48h"
    tot = sav["attributes"]["controllers"]["automation.comfort_trim"]["total"]
    assert tot["days_judged"] > 0 and tot["kwh_delta"] is not None and tot["cost_delta"] is None  # fixed rate has no confirmed denomination
    cases = {lang: _case(lang, ctl, sav) for lang in LANGS}
    cases["no_ledger"] = _case("en", ctl, None)
    out = _run(cases)
    html = {k: v["html"]["control"] for k, v in out["cases"].items()}
    for lang in LANGS:
        assert not re.search(r"undefined|NaN|\{\w+\}|\[object", _text(html[lang])), lang
    en = _text(html["en"])
    word = "saved" if tot["kwh_delta"] >= 0 else "more used"
    # The ledger publishes hundredths. The card interpolates the number
    # directly, including when a different local day changes the last digit.
    k = f"{abs(tot['kwh_delta']):.2f}".rstrip("0").rstrip(".")
    assert f"Since 28 Nov: {k} kWh {word}" in en or f"Since Nov 28: {k} kWh {word}" in en, en
    assert f"{k} kWh {word} (€" not in en
    assert f"over {tot['days_judged']} days judged" in en
    assert "Gain: measured after the first 48 h of control." in en
    assert 'data-gain="automation.comfort_trim"' in html["en"] and 'data-gain="automation.mild_guard"' in html["en"]
    assert "Sinds 28 nov" in _text(html["nl"]) and "beoordeelde dagen" in _text(html["nl"])
    assert "Winst: gemeten na de eerste 48 u regeling." in _text(html["nl"])
    assert "Depuis le 28 nov." in _text(html["fr"]) and "jours évalués" in _text(html["fr"])
    assert "Dal 28 nov" in _text(html["it"]) and "giorni valutati" in _text(html["it"])
    # Synthetic period contract: a proven cost has its own currency.
    verified = json.loads(json.dumps(sav))
    p = verified["attributes"]["controllers"]["automation.comfort_trim"]["total"]
    p.update(cost_delta=0.25, currency="EUR", cost_days=1)
    euro = _case("en", ctl, verified)
    euro["hass_config"] = {"currency": "EUR"}
    gbp = {**euro, "hass_config": {"currency": "GBP"}}
    cases2 = _run({"match": euro, "mismatch": gbp})["cases"]
    assert "€0.25" in _text(cases2["match"]["html"]["control"])
    mismatch = _text(cases2["mismatch"]["html"]["control"])
    assert f"{k} kWh {word}" in mismatch and "£0.25" not in mismatch and "€0.25" not in mismatch

    # no savings sensor: the guard still waits, the trim shows nothing
    no = _text(html["no_ledger"])
    assert 'data-gain="automation.comfort_trim"' not in html["no_ledger"] and "first 48 h of control" in no
    if not _playwright():
        return
    SHOTS.mkdir(exist_ok=True)
    br = _node(BROWSER, {"files": [str(FRONT / f) for f in ["dcm-setup.js", *ORDER]], "setup": str(FRONT / "dcm-setup.js"),
                         "cases": {"en_control": {**cases["en"], "tab": "control"}, "gain_fr_dark": {**cases["fr"], "tab": "control", "dark": True}},
                         "shots": str(SHOTS)})
    for name in ("en_control", "gain_fr_dark"):
        assert br[name]["errors"] == [] and br[name]["tab"] == "control" and br[name]["width"], (name, br[name])
