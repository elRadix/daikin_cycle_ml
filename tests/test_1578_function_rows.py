"""Every function in the Control tab explains itself, Comfort trim too (#1578)."""
from __future__ import annotations

from types import SimpleNamespace as NS

import pytest

from custom_components.daikin_cycle_ml import native_standalone
from custom_components.daikin_cycle_ml.native_profiles import ROOM, TRIM
from tests import test_652_planner_card as card
from tests.test_1474_control import blocked_case
from tests.test_1006_planner_control import CONTROL

SOLAR = "solar_boost"
DONE = {"advise_days": 30, "need_days": 7, "progress": {
    "backtest": True, "ready": True, "scored": False, "collecting": True, "past": 30, "since": 1797984466, "last": 1798037878, "reset": None}}


def _row(html, name):
    return html.split(f'data-pc-feature="{name}"')[1].split("</li>")[0]


def _case(lang="en", **progress):
    case = blocked_case("unverified_source", lang)
    seen = {**DONE, "progress": {**DONE["progress"], **progress}}
    case["states"][CONTROL]["attributes"]["native_control"].update(
        functions={SOLAR: "readiness_required", ROOM: "idle"}, requested_modes={TRIM: "advise", SOLAR: "ask"},
        function_modes={SOLAR: "advise", ROOM: "act", "quiet_hours": "off"}, function_backends={TRIM: "onecta", SOLAR: "onecta"},
        function_progress={SOLAR: seen}, trim_advice=True, native_trim={**DONE, "reasons": []})
    return case


@pytest.fixture(scope="module")
def screens():
    patch = pytest.MonkeyPatch()
    patch.setattr(card, "TABS", ("control",))
    cases = {**{lang: _case(lang) for lang in card.LANGS}, "missing": _case(ready=False)}
    out = card._node(cases)["cases"]
    patch.undo()
    return {key: value["html"]["control"] for key, value in out.items()}


def test_comfort_trim_has_the_same_row_as_the_others(screens):
    for lang in card.LANGS:
        trim, solar = _row(screens[lang], TRIM), _row(screens[lang], SOLAR)
        assert "Onecta" in trim and "Onecta" in solar
        assert "data-pc-disclosure" in trim and "data-pc-disclosure" in solar
        assert "30/7" in trim


def test_a_function_held_on_advice_says_why(screens):
    reasons = {lang: _row(screens[lang], SOLAR).split('data-pc-next-check="')[1].split("</small>")[0] for lang in card.LANGS}
    assert "judge one of its own suggestions" in reasons["en"] and "geschikt moment" in reasons["nl"]
    assert len(set(reasons.values())) == len(card.LANGS)
    assert "is still missing" in _row(screens["missing"], SOLAR)


def test_the_setup_guide_is_only_in_settings(screens):
    for lang in card.LANGS:
        assert "NC_COMMISSIONING" not in _row(screens[lang], TRIM) + _row(screens[lang], SOLAR)
        assert "NC_COMMISSIONING" not in screens[lang].split("data-pc-native-status")[1]


def test_the_row_shows_its_mode(screens):
    html = screens["en"]
    assert 'data-row-mode="advise"' in html.split(f'data-pc-feature="{SOLAR}"')[1][:40]
    assert 'data-row-mode="act"' in html.split('data-pc-feature="room_temp_climate_start_stop"')[1][:40]
    assert 'data-row-mode="off"' in html.split('data-pc-feature="quiet_hours"')[1][:40]


async def test_trim_reports_the_route_it_would_use(monkeypatch):
    def found(*_, **__):
        return "onecta", "number.offset", "print"

    async def job(function, *args):
        return 30, True

    monkeypatch.setattr(native_standalone, "route", found)
    monkeypatch.setattr(native_standalone, "trim_sample", lambda *_: (0.0, True))
    monkeypatch.setattr(native_standalone, "source", lambda *_: "source")
    monkeypatch.setattr(native_standalone, "settings", lambda *_: {})
    monkeypatch.setattr(native_standalone, "readiness", lambda *_: {TRIM: {}})
    monkeypatch.setattr(native_standalone, "gate", lambda *_, **__: {"allowed": True})
    monkeypatch.setattr(native_standalone, "trim_details", lambda *_: {})
    runtime = NS(tracker=NS(coordinator=NS(data=NS(last_sample_ts=0))), hass=NS(async_add_executor_job=job), journal=None, trim_backend="p1p2")
    cycle = NS(entity_id="sensor.cycle", attributes={"automation": "native", "controls": {}})
    profile = {"source": "native", "effective": "advise", "mode": "advise", "scope": "s", "values": {"deadband": 0.3, "target_temp": 21}}
    assert await native_standalone.prepare(runtime, cycle, profile, None, {}) is None
    assert runtime.trim_backend == "onecta" and runtime.anchor == ""      # shown, never armed
    await native_standalone.prepare(runtime, cycle, {**profile, "effective": "off"}, None, {})
    assert runtime.trim_backend == ""
