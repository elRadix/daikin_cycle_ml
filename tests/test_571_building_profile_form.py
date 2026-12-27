"""#571: the Building card's Profile tab is the Configure → Home profile form.

Same fields in the same order as the options step (HOME_PROFILE_KEYS, the
weather entity included), grouped under four headings; empty number fields
show the value the integration uses instead (design -7 °C, indoor 20 °C);
the saved profile (the peak-load sensor's ``profile``) fills the form.
EN / NL / FR / IT, rendered from the sensor output.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest

from custom_components.daikin_cycle_ml.const import HOME_PROFILE_KEYS
from tests import test_495_building_card as bc

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")

LANGS = ["en", "nl", "fr", "it", "de", "pl"]
SAVED = {"floor_area_m2": 142, "home_type": "semi_detached", "build_period": "2015_later",
         "heating_system": "underfloor", "room_source": "auto", "weather_entity": "weather.home"}

RUNNER = r"""
const vm = require('vm'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
const win = {};
const ctx = vm.createContext({ window: win, Intl, Date, Math, JSON, Object, Array, String, Number, Set, isFinite, parseFloat,
  RegExp, Error, console: { info() {} }, HTMLElement: class {}, CustomEvent: class {}, document: {},
  setInterval: () => 0, clearInterval: () => 0,
  customElements: { _d: {}, get(n) { return this._d[n]; }, define(n, c) { this._d[n] = c; } } });
for (const f of D.files) vm.runInContext(fs.readFileSync(f, 'utf8'), ctx, { filename: f });
const P = win.DaikinBuildingCardParts, M = P.model;
const out = { PROFILE: M.PROFILE, GROUPS: M.GROUPS, FORM: M.FORM, i18n: P.i18n, cases: {} };
for (const [name, c] of Object.entries(D.cases)) {
  const hass = { states: c.states, entities: c.entities, devices: c.devices, language: c.lang, user:{id:"admin",is_admin:true}, locale: { language: c.lang } };
  out.cases[name] = P.render.render(M.buildModel(hass, {}, { tab: 'profile' }), {});
}
out.req = M.profileRequest({ weather_entity: ' weather.home ', outdoor_sensor_entity: '', design_temp_c: '' }, 'e1');
process.stdout.write(JSON.stringify(out));
"""


def _case(lang: str, options: dict) -> dict:
    """The sensor states for ``lang``; Italian on the English entity names."""
    c = bc._card_case("en" if lang == "it" else lang, options)
    return {**c, "lang": lang}


def _run(cases: dict) -> dict:
    proc = subprocess.run(["node", "-e", RUNNER], capture_output=True, text=True, timeout=120, check=False,
                          input=json.dumps({"files": [str(bc.FRONT / f) for f in bc.FILES], "cases": cases}))
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def _value(html: str, key: str) -> str | None:
    m = re.search(r'data-pf="%s"[^>]*?value="([^"]*)"' % key, html)
    return m.group(1) if m else None


def _selected(html: str, key: str) -> str | None:
    sel = re.search(r'data-pf="%s">(.*?)</select>' % key, html, re.S)
    m = sel and re.search(r'<option value="([^"]+)" selected', sel.group(1))
    return m.group(1) if m else None


def test_profile_tab_is_the_configure_form():
    out = _run({**{lang: _case(lang, SAVED) for lang in LANGS}, "empty": _case("en", {})})
    # the same fields as Configure → Home profile, in its order, every one in one group
    assert out["PROFILE"] == list(HOME_PROFILE_KEYS)
    assert [k for _, keys in out["GROUPS"] for k in keys] == list(HOME_PROFILE_KEYS)
    assert set(out["FORM"]) == set(HOME_PROFILE_KEYS)
    for lang in LANGS:
        T, h = out["i18n"][lang], out["cases"][lang]
        # four headings, the fields in order
        legends = re.findall(r"<legend>(.*?)</legend>", h)
        assert legends == [T["form"]["grp"][g] for g, _ in out["GROUPS"]], lang
        assert re.findall(r'data-pf="(\w+)"', h) == list(HOME_PROFILE_KEYS), lang
        assert all(T["p"].get(k) for k in HOME_PROFILE_KEYS), lang
        assert not set(legends) & {T["p"][k] for k in HOME_PROFILE_KEYS}, lang      # a heading is not a field label
        # the saved profile fills the form
        assert _value(h, "floor_area_m2") == "142" and _value(h, "weather_entity") == "weather.home"
        assert _selected(h, "home_type") == "semi_detached" and _selected(h, "build_period") == "2015_later"
        assert _selected(h, "heating_system") == "underfloor" and _selected(h, "room_source") == "auto"
        # empty numbers show the value used instead; no empty-profile note
        assert re.search(r'data-pf="design_temp_c"[^>]*placeholder="[^"]*-7', h.replace("−", "-")), lang
        assert re.search(r'data-pf="ref_indoor_c"[^>]*placeholder="[^"]*20', h), lang
        assert T["form"]["none_weather"] in h.replace("&#39;", "'") and T["profile_empty"] not in h
        assert not re.search(r"undefined|NaN|\{\w+\}|\[object", h), lang
    assert '<option value="terraced">Dom szeregowy</option>' in out["cases"]["pl"]
    assert '<option value="fan_coils">Klimakonwektory</option>' in out["cases"]["pl"]
    empty = out["cases"]["empty"].replace("&#39;", "'")
    assert out["i18n"]["en"]["profile_empty"] in empty and _value(empty, "weather_entity") == ""
    # the request trims an entity and clears an empty one
    assert out["req"]["data"] == {"weather_entity": "weather.home", "outdoor_sensor_entity": None,
                                  "design_temp_c": None, "entry_id": "e1"}
