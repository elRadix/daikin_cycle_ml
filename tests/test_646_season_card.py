"""#646 §8: the season in the Efficiency card's Control tab.

The state comes from a real integration setup (R397): the comfort trim
holds the offset, two warm complete days start summer, the tracker puts
the offset back (reason ``season``) and holds the trim back; smart hot
water keeps running. The card shows a summer note, "paused" as the trim's
reason and the release reason, in EN / NL / FR / IT; then the unit cools.
"""
from __future__ import annotations

import json
import re
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml import blueprint_support as bs
from custom_components.daikin_cycle_ml import control
from custom_components.daikin_cycle_ml.const import DOMAIN
from homeassistant.core import HomeAssistant
from tests.test_574_blueprint_support import _setup
from tests.test_574_control import _eid, _fake_component, _refresh
from tests.test_574_control_card import BROWSER, LANGS, NAMES, SHOTS, _node
from tests.test_646_safety_card import _case
from tests.test_efficiency_native_card import FRONT, ORDER, _run, _text
from tests.test_native_cards_responsive import _playwright

WARM = {"2026-07-01": 19.4, "2026-07-02": 21.0}


async def _season_states(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    bs._cache.clear()
    monkeypatch.setattr(bs, "controls_cached", lambda hass, entry: {
        "p1p2": {"lwt_offset": "number.hp_offset"}, "onecta": {"room_climate": "climate.hp_room"},
        "backends": ["p1p2", "onecta"]})
    entry = await _setup(hass, {"compressor_rps_threshold": 3})
    coord = entry.runtime_data
    tracker = control.tracker_of(coord)
    autos = {"automation.comfort_trim": "damped_lwt_comfort_trim", "automation.hot_water": "smart_hot_water"}
    _fake_component(hass, "automation", {a: f"elRadix/{b}.yaml" for a, b in autos.items()})
    for a in autos:
        hass.states.async_set(a, "on", {"friendly_name": NAMES.get(a, "Smart hot water")})
    hass.states.async_set("climate.hp_room", "heat")
    await hass.services.async_call(DOMAIN, "report_action", {
        "automation": "automation.comfort_trim", "blueprint": autos["automation.comfort_trim"], "kind": "step",
        "entity": "number.hp_offset", "old": 0, "new": 2}, blocking=True)
    await hass.services.async_call(DOMAIN, "report_action", {
        "automation": "automation.hot_water", "blueprint": autos["automation.hot_water"], "kind": "advice",
        "entity": None}, blocking=True)
    async_mock_service(hass, "number", "set_value")
    coord._degree_day_summary = {"prev_means": WARM}
    coord._outdoor_s, coord._outdoor_sum = 3600.0, 3600.0 * 18.0
    await tracker._on_hold_check()
    await _refresh(hass, entry)
    out = {"summer": json.loads(json.dumps(hass.states.get(_eid(hass, entry, "control")).as_dict(), default=str))}
    hass.states.async_set("climate.hp_room", "cool")
    await tracker._on_hold_check()
    await _refresh(hass, entry)
    out["cooling"] = json.loads(json.dumps(hass.states.get(_eid(hass, entry, "control")).as_dict(), default=str))
    return out


@pytest.mark.timeout(600)
async def test_summer_and_cooling_in_the_control_tab(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    st = await _season_states(hass, monkeypatch)
    a = st["summer"]["attributes"]
    assert a["season"]["season"] == "summer" and a["season"]["limit_c"] == 16.0
    assert a["held"] == [] and a["released"][0]["reason"] == "season"
    assert a["blueprints"]["automation.comfort_trim"]["reason"] == "season"
    assert a["blueprints"]["automation.hot_water"]["verdict"] != "blocked"
    assert st["cooling"]["attributes"]["season"]["season"] == "cooling"
    cases = {lang: _case(lang, st["summer"]) for lang in LANGS}
    cases["cool"] = _case("en", st["cooling"])
    heating = json.loads(json.dumps(st["summer"]))
    heating["attributes"]["season"] = {"season": "heating", "reason": "cold_day", "limit_c": 16.0}
    cases["heating"] = _case("en", heating)
    odd = json.loads(json.dumps(st["summer"]))
    odd["attributes"]["season"]["limit_c"] = None
    odd["attributes"]["blueprints"]["automation.comfort_trim"]["blocked_by"] = []
    cases["odd"] = _case("en", odd)
    out = _run(cases)
    html = {k: v["html"]["control"] for k, v in out["cases"].items()}
    for lang in LANGS:
        assert not re.search(r"undefined|NaN|\{\w+\}|\[object", _text(html[lang])), lang
        assert 'data-season="summer"' in html[lang], lang
    en = _text(html["en"])
    assert "☀️ Summer: hot water only. The space-heating blueprints are paused until a day is colder than 16 °C." in en
    assert "Paused for the summer: hot water only." in en
    assert f"summer or cooling started {NAMES['number.hp_offset']}: back to 0" in en
    assert "Zomer: alleen warm water." in _text(html["nl"]) and "Gepauzeerd voor de zomer" in _text(html["nl"])
    assert "zomer of koelen gestart" in _text(html["nl"])
    assert "Été : eau chaude seulement." in _text(html["fr"]) and "En pause pour l&#39;été" in _text(html["fr"])
    assert "Estate: solo acqua calda." in _text(html["it"]) and "In pausa per l&#39;estate" in _text(html["it"])
    cool = _text(html["cool"])
    assert 'data-season="cooling"' in html["cool"] and "❄️ The heat pump cools: the space-heating blueprints are paused." in cool
    assert "Paused while the heat pump cools." in cool
    assert "data-season" not in html["heating"]
    assert "colder than 16 °C" in _text(html["odd"]) and "Paused for the summer: hot water only." in _text(html["odd"])

    if not _playwright():
        return
    SHOTS.mkdir(exist_ok=True)
    br = _node(BROWSER, {"files": [str(FRONT / f) for f in ["dcm-setup.js", *ORDER]], "setup": str(FRONT / "dcm-setup.js"),
                         "cases": {"en_control": {**cases["en"], "tab": "control"},
                                   "season_nl_dark": {**cases["nl"], "tab": "control", "dark": True}},
                         "shots": str(SHOTS)})
    for name in ("en_control", "season_nl_dark"):
        assert br[name]["errors"] == [] and br[name]["tab"] == "control" and br[name]["width"], (name, br[name])
