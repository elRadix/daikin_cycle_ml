"""#611: the Efficiency card helps new users add a blueprint, explains each
blueprint, and keeps the advice in line with a blueprint that steers the
water temperature.

- Control tab: "Add a blueprint" with what each blueprint does, what it
  needs and Home Assistant's import link. The v2 documentation points to
  legacy references without those import links. In the card, new users see all five with "Start here" on the
  comfort trim, others only the ones no automation uses yet.
- Advice: with the comfort trim steering the water, a warm or cool room is
  the trim's job (no "lower the curve by 2 °C" next to it) unless the trim
  has sat at its limit; without a blueprint, a room the integration's own
  curve advice does not back ("keep") is a wait-a-day note of 1 °C.

The control sensor comes from the real integration (test_574_control_card);
the card is rendered under Node in EN / NL / FR / IT and in Chromium.
"""
from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest

from homeassistant.core import HomeAssistant
from custom_components.daikin_cycle_ml.engine.blueprint_tuning import BLUEPRINT_REF
from tests.test_574_control import _clear_cache, _eid, _fake_component, _refresh  # noqa: F401
from tests.test_574_control_card import BROWSER, LANGS, SHOTS, _control_states, _node, _with_control
from tests.test_efficiency_native_card import FRONT, ORDER, _case, _run, _set, _settled, _text
from tests.test_native_cards_responsive import _playwright

# the Control tab's Chromium runner, without its jump to the Control tab (the advice is shot too)
SHOOT = BROWSER.replace("if (c.tab !== 'control') { q('[data-ds=\"ctl\"]').click(); await wait(); }", "")
assert SHOOT != BROWSER
pytestmark = pytest.mark.skipif(not _playwright(), reason="node / playwright not installed")
ROOT = Path(__file__).resolve().parents[1]
BLUEPRINTS = {"damped_lwt_comfort_trim": "automation", "room_temp_climate_start_stop": "automation",
              "mild_weather_turnover_guard": "automation", "learning_phase_guard": "automation",
              "p1p2_curve_sync": "script", "cheap_hours_preheat": "automation"}


def _import_url(bp: str) -> str:
    src = f"https://github.com/elRadix/daikin_cycle_ml/blob/{BLUEPRINT_REF}/blueprints/{BLUEPRINTS[bp]}/daikin_cycle_ml/{bp}.yaml"
    return "https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=" + quote(src, safe="")


def _head(html: str) -> str | None:
    m = re.search(r'data-dx="(\w+)"', html)
    return m.group(1) if m else None


def _main(html: str) -> str:
    """The main advice block only (before "Also" / the curve advice)."""
    return _text(html).split("Heating-curve advice")[0].split(" Also ")[0]


def _keep(case: dict[str, Any], room: float, reason: str = "low_confidence") -> dict[str, Any]:
    """The integration keeps the curve (it has a room sensor) while the room is off.

    #623: the card reads the room over its last hour, so the hour holds it.
    """
    return _set(_settled(case, room_c=room), "heating_curve_advice", "keep", reason=reason, step_c=0, delta_c=0.0)


def test_catalog_links_match_the_docs_and_the_blueprint_files() -> None:
    docs = (ROOT / "docs" / "BLUEPRINTS.md").read_text(encoding="utf-8")
    for bp, kind in BLUEPRINTS.items():
        assert (ROOT / "blueprints" / kind / "daikin_cycle_ml" / f"{bp}.yaml").is_file(), bp
        assert f"blueprints/{bp}/README.md" in docs, bp
        assert _import_url(bp) not in docs, bp


@pytest.mark.timeout(600)
async def test_new_user_catalog_and_coherent_advice(hass: HomeAssistant) -> None:
    first, _ = await _control_states(hass)
    # ---------- Node: new user (no blueprint), every language ----------
    cases: dict[str, Any] = {f"new_{lang}": _case(lang) for lang in LANGS}
    # only the comfort trim in use: the others are offered under "More blueprints"
    trim_only = copy.deepcopy(first)
    bps = trim_only["attributes"]["blueprints"]
    for k in [k for k in bps if k != "automation.comfort_trim"]:
        del bps[k]
    cases["trim_only"] = _with_control("en", trim_only)
    cases["all_used"] = _with_control("en", first)
    # ---------- advice ----------
    cases["keep_warm"] = _keep(_case("en"), 21.8)
    cases["keep_cool"] = _keep(_case("nl"), 19.0)
    cases["trim_warm"] = _keep(_with_control("en", first), 21.8)
    lower = _set(_with_control("en", first), "heating_curve_advice", "lower_lwt", step_c=2, doel_setpoint=32.0, reason="")
    cases["trim_lower"] = _settled(lower, room_c=21.8)
    at_limit = copy.deepcopy(first)
    at_limit["attributes"]["blueprints"]["automation.comfort_trim"]["reason_verdict"] = "at_limit"
    cases["trim_at_limit"] = _keep(_with_control("en", at_limit), 21.8)
    for lang in LANGS:
        cases[f"trim_{lang}"] = _keep(_with_control(lang, first), 21.8)
    out = _run(cases)
    html = {k: v["html"] for k, v in out["cases"].items()}

    # the new user: five blueprints, what they do and need, the import link
    en = html["new_en"]["control"]
    for bp in BLUEPRINTS:
        assert f'data-add="{bp}"' in en and f'href="{_import_url(bp)}"' in en, bp
    t = _text(en)
    assert "New here? Blueprints are ready-made automations" in t and "Start here" in t
    assert t.index("Comfort trim (water offset)") < t.index("Room start / stop")
    assert "Add to Home Assistant" in t and "Create automation" in t and "Open my blueprints" in t
    assert "Keeps the room on its target by moving the water temperature 1 K at a time" in t
    assert "Use it instead of the comfort trim, not together." in t
    assert 'href="https://my.home-assistant.io/redirect/blueprints/"' in en
    words = {"nl": ("Begin hier", "Toevoegen aan Home Assistant"), "fr": ("Commencez ici", "Ajouter à Home Assistant"),
             "it": ("Inizia da qui", "Aggiungi a Home Assistant")}
    for lang in LANGS:
        h = html[f"new_{lang}"]["control"]
        # #641 PR5: the catalog grew by smart_hot_water and solar_boost, 5 + 2 = 7; #643 PR 4: cheap_hours_preheat = 8
        assert h.count('class="imp"') == 8 and not re.search(r"undefined|NaN|\{\w+\}|\[object", _text(h)), lang
        if lang in words:
            assert all(w in _text(h) for w in words[lang]) and "Add to Home Assistant" not in _text(h), lang
    # #885: the localized name and fixed-tariff guidance are visible in the
    # native add flow; the existing ID, import URL and manual stay intact.
    timing = {
        "en": ("Efficient Heating Timing", "On a fixed tariff, use Advise only"),
        "nl": ("Efficiënt verwarmen op het juiste moment", "Gebruik bij een vast tarief alleen Advies"),
        "fr": ("Chauffer efficacement au bon moment", "Avec un tarif fixe, restez en Conseil"),
        "it": ("Riscaldare in modo efficiente al momento giusto", "Con una tariffa fissa, usa solo Consiglio"),
    }
    for lang, (name, fixed_guidance) in timing.items():
        row = html[f"new_{lang}"]["control"].split('data-add="cheap_hours_preheat"', 1)[1].split("</li>", 1)[0]
        assert name in _text(row) and fixed_guidance in _text(row), lang
        assert _import_url("cheap_hours_preheat") in row
        assert "/docs/blueprints/cheap_hours_preheat/README.md" in row
    # in use: the rest under "More blueprints", nothing when all five are used
    t = _text(html["trim_only"]["control"])
    assert "More blueprints" in t and "New here?" not in t
    # #641 PR5: 7 in the catalog - the comfort trim in use = 6; #643 PR 4: 8 - 1 = 7
    assert html["trim_only"]["control"].count('class="imp"') == 7 and 'data-add="damped_lwt_comfort_trim"' not in html["trim_only"]["control"]
    # #641 PR5: the five here in use, the two newer ones (smart hot water, solar boost) are still offered
    au = html["all_used"]["control"]
    assert "More blueprints" in _text(au) and au.count('class="imp"') == 3          # #643 PR 4: + cheap_hours_preheat
    assert 'data-add="smart_hot_water"' in au and 'data-add="solar_boost"' in au and 'data-add="cheap_hours_preheat"' in au and 'data-add="comfort_trim"' not in au

    # the reported contradiction: "keep" from the integration, a warm room: no 2 °C step
    h = html["keep_warm"]["advice"]
    assert _head(h) == "room_warm" and "Lower the curve by 2" not in _text(h)
    assert "The room is warmer than its setpoint" in _main(h) and "lower the curve by 1 °C" in _main(h)
    assert "Keep the curve: too few measurements" in _text(h)
    assert not re.search(r'data-lw="lw_lower_', html["keep_warm"]["curve"])
    assert _head(html["keep_cool"]["advice"]) == "room_cool" and "verhoog de stooklijn dan met 1 °C" in _text(html["keep_cool"]["advice"])
    # the comfort trim steers the water: the room is its job, a way to the Control tab
    for name in ("trim_warm", "trim_lower"):
        h = html[name]["advice"]
        # an info block: nothing to do by hand, so this morning's backup heater leads
        dx = re.findall(r'data-dx="(\w+)"', h)
        assert "trim_high" in dx and "curve_high" not in dx and _head(h) == "buh", (name, dx)
        todo = _text(h).split("Heating-curve advice")[0]
        assert "Room warm: Comfort trim corrects it" in todo and not re.search(r"Lower the curve by \d", todo), name
        assert "The room is 1.3 K above its setpoint (21.8 ° / 20.5 °)." in todo and "the curve can go down" not in todo, name
        assert 'class="dx info sm" data-dx="trim_high"' in h, name
        assert 'data-act="tab" data-tab="control">See Control' in h and 'data-ctl-owner="1"' in h, name
    assert "The heating-curve advice points the same way (2 °C cooler water)" in _text(html["trim_lower"]["advice"])
    # at its limit for a day: the curve itself needs the change again
    assert _head(html["trim_at_limit"]["advice"]) == "curve_high"
    trim = {"nl": "Kamer warm: Comfort trim corrigeert het", "fr": "Pièce chaude : Comfort trim corrige",
            "it": "Stanza calda: ci pensa Comfort trim"}
    for lang, w in trim.items():
        h = _text(html[f"trim_{lang}"]["advice"])
        assert w in h and "corrects it" not in h and not re.search(r"undefined|NaN|\{\w+\}", h), lang

    # ---------- Chromium: the element, a look at it ----------
    SHOTS.mkdir(exist_ok=True)
    shots = {"new_user_control": {**cases["new_en"], "tab": "control"},
             "nl_new_user_dark": {**cases["new_nl"], "tab": "control", "dark": True},
             "trim_warm_advice": {**cases["trim_warm"], "tab": "advice"}}
    br = _node(SHOOT, {"files": [str(FRONT / f) for f in ["dcm-setup.js", *ORDER]], "setup": str(FRONT / "dcm-setup.js"),
                         "cases": {**shots, "en_control": shots["trim_warm_advice"]}, "shots": str(SHOTS)})
    for name in shots:
        assert br[name]["errors"] == [] and br[name]["width"], (name, br[name])
    assert br["new_user_control"]["tab"] == "control" and br["new_user_control"]["rows"] == 0
    assert br["trim_warm_advice"]["tab"] == "advice"
