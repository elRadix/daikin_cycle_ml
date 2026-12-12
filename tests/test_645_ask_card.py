"""#645 PR4: Apply in the Efficiency card for a blueprint in Ask mode.

The control sensor comes from the real integration (R397): one advice in
Ask mode (open, with Apply) and one approved (waits for the blueprint).
Node renders EN / NL / FR / IT; Apply calls ``approve_advice``; Chromium
mounts the card and writes screenshots to look at (R402).
"""
from __future__ import annotations

import json
import re
from typing import Any

import pytest

from custom_components.daikin_cycle_ml.const import DOMAIN
from homeassistant.core import HomeAssistant
from tests.test_574_blueprint_support import _setup
from tests.test_574_control import _eid, _fake_component, _refresh
from tests.test_645_advice_card import BROWSER, CLICK, LANGS, SHOTS, _case, _node
from tests.test_efficiency_native_card import FRONT, ORDER, _run, _text
from tests.test_native_cards_responsive import _playwright

pytestmark = pytest.mark.skipif(not _playwright(), reason="node / playwright not installed")


async def _state(hass: HomeAssistant) -> tuple[dict[str, Any], str]:
    entry = await _setup(hass, {"compressor_rps_threshold": 3})
    _fake_component(hass, "automation", {
        "automation.comfort_trim": "elRadix/damped_lwt_comfort_trim.yaml",
        "automation.room_start_stop": "elRadix/room_temp_climate_start_stop.yaml"})
    for eid, name in (("automation.comfort_trim", "Comfort trim"), ("automation.room_start_stop", "Room start/stop")):
        hass.states.async_set(eid, "on", {"friendly_name": name, "id": eid.split(".")[1]})
    call = hass.services.async_call
    room = await call(DOMAIN, "report_action", {
        "automation": "automation.room_start_stop", "blueprint": "room_temp_climate_start_stop", "kind": "advice",
        "action": "Stop the heating (climate.hp_room)", "best_time": "now", "ask": True, "confidence": "medium"},
        blocking=True, return_response=True)
    await call(DOMAIN, "approve_advice", {"advice_id": room["advice_id"]}, blocking=True)
    res = await call(DOMAIN, "report_action", {
        "automation": "automation.comfort_trim", "blueprint": "damped_lwt_comfort_trim", "kind": "advice",
        "action": "Water offset 0 → 1 K", "best_time": "now", "why": "Room 20.0 °C, target 21 °C",
        "comfort": "warmer room within about 3.0 h", "comfort_k": 1, "confidence": "high", "ask": True,
        "expires_h": 3}, blocking=True, return_response=True)
    await hass.async_block_till_done()
    await _refresh(hass, entry)
    st = json.loads(json.dumps(hass.states.get(_eid(hass, entry, "control")).as_dict(), default=str))
    return st, res["advice_id"]


@pytest.mark.timeout(600)
async def test_apply_in_the_control_tab(hass: HomeAssistant) -> None:
    st, aid = await _state(hass)
    assert sorted(r["status"] for r in st["attributes"]["advice"]) == ["approved", "open"]
    cases = {lang: _case(lang, st) for lang in LANGS}
    cases["user"] = _case("en", st, user={"is_admin": False})
    out = _run(cases)
    html = {k: v["html"]["control"] for k, v in out["cases"].items()}
    words = {"en": ("Apply", "Approved: the blueprint applies it"), "nl": ("Toepassen", "Goedgekeurd"),
             "fr": ("Appliquer", "Approuvé"), "it": ("Applica", "Approvato")}
    for lang in LANGS:
        txt = _text(html[lang])
        assert not re.search(r"undefined|NaN|\{\w+\}|\[object", txt), lang
        assert f'data-act="bp-approve" data-adv="{aid}"' in html[lang] and html[lang].count('data-act="bp-approve"') == 1
        assert words[lang][0] in txt and words[lang][1] in txt, lang
        assert html[lang].count("data-adv-approved") == 1
    en = _text(html["en"])
    assert "Stop the heating (climate.hp_room)" in en and "Water offset 0 → 1 K" in en
    assert "In Ask mode, Apply lets it do that step." in en
    assert "best time now" in en and "meilleur moment maintenant" in _text(html["fr"])
    assert "no advice now" not in en                                  # approved is not "no advice"
    assert 'data-act="bp-approve"' not in html["user"] and "data-adv-approved" in html["user"]

    clicks = _node(CLICK.replace("'bp-dismiss'", "'bp-approve'"),
                   {"files": [str(FRONT / f) for f in ORDER], "case": cases["en"], "id": aid})
    assert clicks["calls"][0] == [DOMAIN, "approve_advice", {"advice_id": aid, "entry_id": "entry1"}]
    assert clicks["calls"][2] == [DOMAIN, "approve_advice", {"advice_id": aid}]

    SHOTS.mkdir(exist_ok=True)
    br = _node(BROWSER.replace('[data-act="bp-dismiss"]', '[data-act="bp-approve"]'),
               {"files": [str(FRONT / f) for f in ORDER], "shots": str(SHOTS),
                "cases": {"ask_en": cases["en"], "ask_fr_dark": {**cases["fr"], "dark": True}}})
    for name, r in br.items():
        assert r["errors"] == [] and r["width"], (name, r)
        assert r["items"] == 2 and r["calls"][0][:2] == [DOMAIN, "approve_advice"]
    assert (SHOTS / "ask_en.png").exists()
