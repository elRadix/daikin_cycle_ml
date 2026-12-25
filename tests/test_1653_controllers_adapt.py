"""#1653: the controller screen follows what the home has, in the language of the user.

The case is an installation with ESPAltherma 2.0 and Onecta, without a P1/P2 bridge.
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from homeassistant.components.frontend.storage import async_user_store
from homeassistant.components.http import KEY_HASS_USER

from custom_components.daikin_cycle_ml import native_controllers as nc
from custom_components.daikin_cycle_ml import user_language
from custom_components.daikin_cycle_ml.native_profiles import FIXED, HOT, PRICE, ROOM, SUN, TRIM, ranked
from custom_components.daikin_cycle_ml.native_routes import rank
from custom_components.daikin_cycle_ml.user_language import own_language
from tests.test_1338_native_pairing import _setup
from tests.test_1474_options import options
from tests.test_1561_auto_and_model import runtime
from tests.test_1651_onecta_first import site

LANGUAGES = ["en", "nl", "fr", "it", "de", "pl"]
TEXT = Path(nc.__file__).parent / "translations"


def common(language):
    return json.loads((TEXT / f"{language}.json").read_text(encoding="utf-8"))["common"]


@pytest.fixture
def viewer(monkeypatch):
    """Somebody has the screen open in the browser."""
    return lambda user: monkeypatch.setattr(user_language, "current_request", NS(get=lambda: {KEY_HASS_USER: user}))


def running(hass, s, monkeypatch, scans, auto=False):
    import asyncio

    live = runtime(hass, s)
    live.lock, live.schedule, live.autoconnect_at = asyncio.Lock(), lambda: scans.append(1), 1e12
    monkeypatch.setattr(nc, "native", lambda entry: live)
    order = ["p1p2", "onecta", "espaltherma_v2"]

    async def orders(entry):
        return dict.fromkeys(nc.FUNCTIONS, (order, True, auto))

    monkeypatch.setattr(nc, "orders", orders)


async def test_only_the_controllers_of_this_home(hass, monkeypatch):
    s, scans = await site(hass, monkeypatch), []
    running(hass, s, monkeypatch, scans)
    page = await options(hass, s.entry).async_step_controllers()
    info, text = page["description_placeholders"], common("en")
    # Opening the screen connected Onecta at once, without waiting for the next check.
    for group in nc.FUNCTIONS:
        # Nothing here reads the water offset itself, and the water setpoint is no proof (#1651).
        state = text["route_missing" if group == "heating" else "controller_connected"]
        assert info[group] == f'- **{text["controller_main"]}: Onecta** · {state}'
    assert scans == [1]
    # One controller per group: nothing to choose, and no remark about different orders.
    assert page["menu_options"] == ["native_pairing", "controllers_remove"]
    await options(hass, s.entry).async_step_controllers()
    assert scans == [1]


async def test_a_backup_can_be_chosen_when_there_is_one(hass, monkeypatch):
    s, scans = await site(hass, monkeypatch), []
    running(hass, s, monkeypatch, scans)
    esp = s.device("ESPAltherma", "ESP32")
    s.role(esp, "number", "espaltherma_dhw_target", "espaltherma_hot_water_target", "48", min=30, max=60, step=1,
           unit_of_measurement="°C")
    flow = options(hass, s.entry)
    page = await flow.async_step_controllers()
    assert page["menu_options"][0] == "controllers_water" and "controllers_heating" not in page["menu_options"]
    lines = page["description_placeholders"]["water"].splitlines()
    assert lines[0].startswith("- **Main: Onecta**") and lines[1].startswith("- **Backup: ESPAltherma v2**")
    form = await flow.async_step_controllers_water()
    # With two controllers the other one is the backup.
    assert form["data_schema"]({}) == {"main": "onecta"}
    assert form["data_schema"].schema["main"].config["options"] == ["auto", "onecta", "espaltherma_v2"]


@pytest.mark.parametrize("language", LANGUAGES)
async def test_automatic_shows_what_is_connected_first(hass, monkeypatch, language):
    s = await site(hass, monkeypatch)
    hass.config.language = language
    esp = s.device("ESPAltherma", "ESP32")
    s.role(esp, "number", "espaltherma_dhw_target", "espaltherma_hot_water_target", "48", min=30, max=60, step=1,
           unit_of_measurement="°C")
    running(hass, s, monkeypatch, [], auto=True)

    async def orders(entry):
        return dict.fromkeys(nc.FUNCTIONS, (["p1p2", "espaltherma_v2", "onecta"], False, True))

    monkeypatch.setattr(nc, "orders", orders)
    flow, text = options(hass, s.entry), common(language)
    lines = (await flow.async_step_controllers())["description_placeholders"]["water"].splitlines()
    assert "Onecta" in lines[0] and "ESPAltherma" in lines[1] and lines[2] == "- " + text["controller_auto"]
    assert (await flow.async_step_controllers_water())["data_schema"]({}) == {"main": "auto"}


@pytest.mark.parametrize(("feature", "values", "best"), [
    (ROOM, {}, ["onecta", "p1p2", "espaltherma_v2"]),
    (HOT, {"strategy": "move"}, ["onecta", "p1p2", "espaltherma_v2"]),
    (HOT, {"strategy": "learned_timing"}, ["onecta", "p1p2", "espaltherma_v2"]),
    (HOT, {"strategy": "extra"}, ["p1p2", "espaltherma_v2", "onecta"]),
    (SUN, {}, ["onecta", "p1p2", "espaltherma_v2"]),        # P1/P2 reads the offset that Onecta sent
    (PRICE, {}, ["onecta", "p1p2", "espaltherma_v2"]),
    (TRIM, {}, ["onecta", "p1p2", "espaltherma_v2"]),
])
def test_each_function_has_its_own_best_controller(feature, values, best):
    assert ranked(feature, values) == best
    # A choice of the user wins for every function, also the order that used to be the default.
    assert ranked(feature, {**values, "backend_order": FIXED}) == ["p1p2", "onecta", "espaltherma_v2"]
    assert ranked(feature, {**values, "backend_order": "espaltherma_v2,onecta,p1p2"})[0] == "espaltherma_v2"


def test_hot_water_takes_a_temperature_before_a_boost():
    def order(**prefs):
        item = NS(feature=HOT, inputs=tuple({"strategy": "extra", **prefs}.items()))
        routes = [("onecta", "performance"), ("p1p2", "switch"), ("espaltherma_v2", "target"), ("p1p2", "target")]
        return sorted(routes, key=lambda route: rank(item, *route))

    assert order() == [("p1p2", "target"), ("espaltherma_v2", "target"), ("p1p2", "switch"), ("onecta", "performance")]
    assert order(backend_order="onecta,p1p2,espaltherma_v2")[0] == ("onecta", "performance")


@pytest.mark.parametrize("language", LANGUAGES)
async def test_a_home_without_controllers_says_so(hass, language):
    entry, _, _ = _setup(hass)
    hass.config.language = language
    page = await options(hass, entry).async_step_controllers()
    info = page["description_placeholders"]
    assert {info[group] for group in nc.FUNCTIONS} == {"- " + common(language)["controller_none"]}
    assert page["menu_options"] == ["native_pairing"]


async def test_the_text_follows_the_profile_of_the_user(hass, viewer):
    """The report: Home Assistant in English, the user's profile in Dutch, and a screen in both."""
    entry, _, _ = _setup(hass)
    hass.config.language = "en"
    viewer(NS(id="reader"))
    await (await async_user_store(hass, "reader")).async_set_item("language", {"language": "nl", "number_format": "language"})
    page = await options(hass, entry).async_step_controllers()
    assert page["description_placeholders"]["heating"] == "- " + common("nl")["controller_none"]


@pytest.mark.parametrize("saved", [None, {}, {"language": None}, 5])
async def test_without_a_choice_the_language_of_home_assistant_counts(hass, viewer, saved):
    hass.config.language = "fr"
    assert await own_language(hass) == "fr"
    viewer(NS(id="reader"))
    if saved is not None:
        await (await async_user_store(hass, "reader")).async_set_item("language", saved)
    assert await own_language(hass) == "fr"
