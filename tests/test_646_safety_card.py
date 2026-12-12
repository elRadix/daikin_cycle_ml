"""#646 §1: held values and Release all in the Efficiency card's Control tab.

The state comes from a real integration setup (R397): the comfort trim
holds the offset (maximum hold 6 h), the start / stop holds the room
thermostat off; ``release_control`` puts the offset back and fails on the
thermostat (no climate service), which stays held. The card renders that
in EN / NL / FR / IT; Release all calls the service with its response and
reports what was and was not put back.
"""
from __future__ import annotations

import json
import re
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml.const import DOMAIN
from homeassistant.core import HomeAssistant
from tests.test_574_blueprint_support import _setup
from tests.test_574_control import _eid, _fake_component, _refresh
from tests.test_574_control_card import BROWSER, CLICKS, LANGS, NAMES, SHOTS, _node, _with_control
from tests.test_efficiency_native_card import FRONT, ORDER, _run, _text
from tests.test_native_cards_responsive import _playwright


async def _held_state(hass: HomeAssistant) -> dict[str, Any]:
    entry = await _setup(hass, {"compressor_rps_threshold": 3})
    _fake_component(hass, "automation", {"automation.comfort_trim": "elRadix/damped_lwt_comfort_trim.yaml",
                                         "automation.room_start_stop": "elRadix/room_temp_climate_start_stop.yaml"})
    for eid in ("automation.comfort_trim", "automation.room_start_stop"):
        hass.states.async_set(eid, "on", {"friendly_name": NAMES[eid]})
    await hass.services.async_call(DOMAIN, "report_action", {
        "automation": "automation.comfort_trim", "blueprint": "damped_lwt_comfort_trim", "kind": "step",
        "entity": "number.hp_offset", "old": 0, "new": 2, "max_hold_h": 6}, blocking=True)
    await hass.services.async_call(DOMAIN, "report_action", {
        "automation": "automation.room_start_stop", "blueprint": "room_temp_climate_start_stop", "kind": "stop",
        "entity": "climate.hp_room", "old": "heat", "new": "off", "restore": "heat/21"}, blocking=True)
    await hass.services.async_call(DOMAIN, "report_action", {
        "automation": "automation.comfort_trim", "blueprint": "damped_lwt_comfort_trim", "kind": "step",
        "entity": "number.hp_offset2", "old": 0, "new": 1}, blocking=True)
    async_mock_service(hass, "number", "set_value")
    res = await hass.services.async_call(DOMAIN, "release_control", {"entity": "number.hp_offset2"},
                                         blocking=True, return_response=True)
    assert res["released"] == ["number.hp_offset2"]
    res = await hass.services.async_call(DOMAIN, "release_control", {"entity": "climate.hp_room"},
                                         blocking=True, return_response=True)
    assert [x["entity"] for x in res["failed"]] == ["climate.hp_room"]          # no climate service: stays held
    await _refresh(hass, entry)
    return json.loads(json.dumps(hass.states.get(_eid(hass, entry, "control")).as_dict(), default=str))


def _case(lang: str, ctl: dict[str, Any], **extra: Any) -> dict[str, Any]:
    case = _with_control(lang, ctl, **extra)
    case["states"]["climate.hp_room"] = {"entity_id": "climate.hp_room", "state": "off", "attributes": {"friendly_name": "Living room"}}
    case["ui"] = {"tab": "control"}
    return case


RELEASE = CLICKS.split("(async () => {")[0] + r"""
(async () => {
  const out = { calls: [], msgs: [], busy: [] };
  let mode = 'mixed';
  const hass = { states: c.states, entities: c.entities, language: 'en',
    callService: async (d, s, data, target, notify, ret) => {
      out.calls.push([d, s, data, ret === true]);
      if (mode === 'throw') throw new Error('boom');
      if (mode === 'empty') return {};
      return { response: mode === 'ok' ? { released: ['number.hp_offset'], failed: [], held: [] }
        : { released: ['number.hp_offset'], failed: [{ entity: 'climate.hp_room', error: 'x' }], held: ['climate.hp_room'] } };
    } };
  const m = P.data.buildModel(hass, {}, { samples: [], spans: {} }, Date.parse(c.now) / 1000, '3h');
  m.ctl.lang = 'en';
  const card = { _ui: {}, _hass: hass, _sig: 1, _draw() { out.busy.push(!!this._ui.sfBusy); }, _lastModel: m, _ctlEntry: () => 'entry1' };
  for (const k of ['mixed', 'ok', 'empty', 'throw']) {
    mode = k; if (k === 'ok') card._ctlEntry = null;
    await P.safety.click(card, {}, 'sf-rel'); out.msgs.push(card._ui.sfMsg);
  }
  out.other = P.safety.click(card, {}, 'sf-x');
  card._lastModel = null; out.noModel = P.safety.click(card, {}, 'sf-rel');
  process.stdout.write(JSON.stringify(out));
})().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
"""


@pytest.mark.timeout(600)
async def test_held_values_and_release_all(hass: HomeAssistant) -> None:
    ctl = await _held_state(hass)
    a = ctl["attributes"]
    assert {h["entity"] for h in a["held"]} == {"number.hp_offset", "climate.hp_room"}
    assert [(r["entity"], r["ok"]) for r in a["released"]] == [("climate.hp_room", False), ("number.hp_offset2", True)]
    cases = {lang: _case(lang, ctl) for lang in LANGS}
    cases["user"] = {**_case("en", ctl), "user": {"is_admin": False}}
    nothing = json.loads(json.dumps(ctl))
    nothing["attributes"].update(held=[], released=[])
    cases["nothing"] = _case("en", nothing)
    out = _run(cases)
    html = {k: v["html"]["control"] for k, v in out["cases"].items()}
    for lang in LANGS:
        assert not re.search(r"undefined|NaN|\{\w+\}|\[object", _text(html[lang])), lang
        assert 'data-held-n="2"' in html[lang] and 'data-sec="ctl-rel"' in html[lang], lang
    en = _text(html["en"])
    assert "2 value(s) held away from their normal setting" in en
    assert "Living room : off (normal heat/21)" in en, en
    assert f"{NAMES['number.hp_offset']} : 2 (normal 0)" in en
    assert f"by {NAMES['automation.comfort_trim']} · since " in en and "put back at " in en
    assert 'data-act="sf-rel"' in html["en"] and "Release all" in en
    assert "Last releases" in en and "released by hand Living room: failed: Action climate.set_temperature not found" in en
    assert "released by hand number.hp_offset2: back to 0" in en
    assert "Alles vrijgeven" in _text(html["nl"]) and "2 waarde(n) vastgehouden" in _text(html["nl"])
    assert "Tout libérer" in _text(html["fr"]) and "Dernières libérations" in _text(html["fr"])
    assert "Rilascia tutto" in _text(html["it"]) and "Ultimi rilasci" in _text(html["it"])
    assert 'data-act="sf-rel"' not in html["user"] and "Only an administrator can release values." in _text(html["user"])
    assert "data-held-n" not in html["nothing"] and "ctl-rel" not in html["nothing"]

    files = [str(FRONT / f) for f in ORDER]
    r = _node(RELEASE, {"files": files, "case": _case("en", ctl)})
    assert r["calls"][0] == ["daikin_cycle_ml", "release_control", {"entry_id": "entry1"}, True]
    assert r["calls"][1][2] == {}
    assert r["msgs"][0] == {"ok": False, "text": f"Not put back: Living room. Put back: {NAMES['number.hp_offset']}."}
    assert r["msgs"][1] == {"ok": True, "text": f"Put back: {NAMES['number.hp_offset']}."}
    assert r["msgs"][2] == {"ok": True, "text": "Put back: —."}
    assert r["msgs"][3] == {"ok": False, "text": "Not released: boom"}
    assert r["busy"][:2] == [True, False] and r["other"] is None and r["noModel"] is None

    if not _playwright():
        return
    SHOTS.mkdir(exist_ok=True)
    br = _node(BROWSER, {"files": [str(FRONT / f) for f in ["dcm-setup.js", *ORDER]], "setup": str(FRONT / "dcm-setup.js"),
                         "cases": {"en_control": {**cases["en"], "tab": "control"}, "held_nl_dark": {**cases["nl"], "tab": "control", "dark": True}},
                         "shots": str(SHOTS)})
    for name in ("en_control", "held_nl_dark"):
        assert br[name]["errors"] == [] and br[name]["tab"] == "control" and br[name]["width"], (name, br[name])
