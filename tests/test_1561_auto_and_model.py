"""#1561: DCM connects what is certain by itself and keeps functions off that the model cannot run."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import native_autoconnect, native_pairing, native_suitability
from custom_components.daikin_cycle_ml.native_profiles import CURVE, HOT, MILD, SCHEDULE
from tests import test_652_planner_card as card
from tests.test_1006_planner_control import CONTROL
from tests.test_1463_route_fallback import review
from tests.test_1474_control import blocked_case
from tests.test_1561_p1p2_only import bridge_only


def entry(model, tank=True):
    return SimpleNamespace(data={"model": model}, options={}, runtime_data=SimpleNamespace(dhw_present=tank))


@pytest.mark.parametrize(("model", "tank", "expected"), [
    ("epra12eav3", True, dict.fromkeys((CURVE, SCHEDULE), "all_electric")),
    ("epra12eav3", False, {**dict.fromkeys((CURVE, SCHEDULE), "all_electric"), HOT: "no_tank"}),
    ("custom", True, dict.fromkeys((CURVE, SCHEDULE), "model_unconfirmed")),
    (None, None, dict.fromkeys((CURVE, SCHEDULE), "model_unconfirmed")),
    ("evlq08cv3", True, {}),
])
def test_reason_per_model(model, tank, expected):
    assert native_suitability.unsuitable(entry(model, tank)) == expected


def test_a_tank_control_counts_as_a_tank():
    item = entry("epra12eav3", False)
    assert HOT not in native_suitability.unsuitable(item, {"p1p2": {"dhw_boost": "switch.boost"}})
    assert HOT in native_suitability.unsuitable(item, {"p1p2": {"lwt_offset": "number.x"}, "bad": None})


def test_only_a_function_without_a_mandate_is_switched_off():
    rows = {name: dict(source="native", enrolled=name == MILD, effective="advise") for name in (CURVE, MILD, HOT)}
    rows[SCHEDULE] = dict(source="imported", enrolled=False, effective="advise")
    enabled = tuple(SimpleNamespace(feature=name) for name in rows)
    view, left = native_suitability.apply(dict.fromkeys((CURVE, MILD, SCHEDULE), "all_electric"),
                                          {"profiles": rows}, enabled)
    assert view["profiles"][CURVE] == dict(source="native", enrolled=False, effective="off", unsuitable="all_electric")
    assert [item.feature for item in left] == [MILD, HOT, SCHEDULE]


async def saved(hass, item):
    """The connections of this heat pump, by route."""
    return {f'{row["backend"]}-{row["operation"]}': row
            for row in (await native_pairing.administer(hass, item, "", {"action": "list"}))["routes"]}


def runtime(hass, s):
    return SimpleNamespace(hass=hass, entry=s.entry)


async def test_dcm_connects_what_is_certain_and_respects_the_user(hass):
    s = bridge_only(hass)
    run = runtime(hass, s)
    assert await native_autoconnect.connect(run, 31.0)
    links = await saved(hass, s.entry)
    assert links["p1p2-space_heating"]["target"] == s.switch and links["p1p2-hot_water_boost"]["target"] == s.boost
    assert await native_autoconnect.connect(run, 31.0) is False              # at most once per five minutes
    # A removed connection stays away, a connection made by the user is never replaced.
    await native_pairing.administer(hass, s.entry, "u", {"action": "remove", "backend": "p1p2",
                                                         "operation": "space_heating"})
    assert not await native_autoconnect.connect(runtime(hass, s), 31.0)
    assert "p1p2-space_heating" not in await saved(hass, s.entry)
    await review(hass, s, s.space)
    assert "p1p2-space_heating" in await saved(hass, s.entry)


async def test_dcm_never_guesses(hass):
    s = bridge_only(hass)
    # A second bridge with the same control: only the user knows which one it is.
    s.role(s.device("other_Mode"), "switch", "P1P2MQTT_other_S0_Altherma_On_0", "other_on", "on")
    await native_autoconnect.connect(runtime(hass, s), 31.0)
    links = await saved(hass, s.entry)
    assert "p1p2-space_heating" not in links and "p1p2-hot_water_boost" in links


async def test_a_second_heat_pump_leaves_the_choice_to_the_user(hass):
    s = bridge_only(hass)
    MockConfigEntry(domain="daikin_cycle_ml", entry_id="second").add_to_hass(hass)
    assert not await native_autoconnect.connect(runtime(hass, s), 31.0)
    assert not await saved(hass, s.entry)


async def test_a_bridge_must_read_the_same_water_as_the_other_source(hass, monkeypatch):
    s = bridge_only(hass)
    monkeypatch.setattr("custom_components.daikin_cycle_ml.blueprint_support.installation_source_identity",
                        lambda *a: ("esp", "espaltherma"))
    row = er.async_get(hass).async_get(s.switch)
    same = native_autoconnect._same_pump
    assert same(hass, s.entry, row, 31.9) and not same(hass, s.entry, row, 36.0) and not same(hass, s.entry, row, None)
    hass.states.async_set(s.water, "unavailable")
    assert not same(hass, s.entry, row, 31.0)


def test_the_card_says_why_a_function_is_off(monkeypatch):
    monkeypatch.setattr(card, "TABS", ("control",))
    reasons = {CURVE: "all_electric", SCHEDULE: "model_unconfirmed", HOT: "no_tank", MILD: "unknown_code"}
    cases = {}
    for lang in card.LANGS:
        case = blocked_case("unverified_source", lang)
        case["states"][CONTROL]["attributes"]["native_control"]["unsuitable_functions"] = reasons
        cases[lang] = case
    screens = card._node(cases)["cases"]
    texts = set()
    for lang in card.LANGS:
        html = screens[lang]["html"]["control"]
        assert "undefined" not in html and "unknown_code" not in html
        rows = {name: html.split(f'data-pc-feature="{name}"')[1].split("</li>")[0] for name in reasons}
        assert all("data-pc-unsuitable" in rows[name] and "pc-action" not in rows[name] for name in (SCHEDULE, CURVE, HOT))
        assert "data-pc-unsuitable" not in rows[MILD]
        texts.add(rows[CURVE])
    assert len(texts) == len(card.LANGS)
