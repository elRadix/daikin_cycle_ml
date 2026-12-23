"""Planner card, Hot water tab: the current Onecta hot-water schedule and
what blueprints changed (user request on 2.0.0-beta.1, 2026-12-13).

The schedule is prod-1's own ``daikin_onecta.get_schedule_data`` response
(diagnostics 2026-12-13, ``dhw_tank.onecta_schedule_raw``): "User defined",
Comfort 11:00-15:00 Monday to Saturday, off all Sunday. It reaches the card
through the integration (dhw_usage -> ``schedule.current``); the blueprint
change goes through the control tracker (``blueprint_changes``).
"""
from __future__ import annotations

import json
import time
from typing import Any

import pytest

from custom_components.daikin_cycle_ml.engine import control_tracker as ct
from custom_components.daikin_cycle_ml.engine import dhw_schedule as dsch
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.helpers import entity_registry as er
from tests.test_652_planner_card import LANGS, ONECTA, ROOT, _hot_water, _node, _states, _text

RAW = json.loads((ROOT / "tests/fixtures/states/onecta_dhw_schedule_prod1.json").read_text(encoding="utf-8"))["response"]
WEEK = [{"time": "00:00", "action": "turn_off"}, {"time": "11:00", "action": "comfort"}, {"time": "15:00", "action": "turn_off"}]


def test_current_schedule_from_the_onecta_response() -> None:
    cur = dsch.current(dsch.parse_onecta(RAW))
    assert cur is not None and cur["mode"] == "heating" and cur["id"] == "scheduleHeatingMode1"
    assert cur["name"] == "User defined" and cur["read_only"] is False
    assert list(cur["days"]) == list(dsch.WEEKDAYS)
    assert all(cur["days"][d] == WEEK for d in dsch.WEEKDAYS[:6])
    assert [x["action"] for x in cur["days"]["sunday"]] == ["turn_off"] * 3
    assert dsch.current(None) is None and dsch.current({"heating": {"schedules": [], "current": None}}) is None
    assert dsch._label({"t": 48}) == 48.0 and dsch._label({"x": True}) is None


def test_dhw_log_keeps_hot_water_writes_only() -> None:
    st = ct.new_state()
    st["entity_roles"] = {"water_heater.tank": "dhw", "number.off": "lwt_offset"}
    now = 1797190000.0
    ct.record_action(st, now=now - 3600, automation="automation.shw", blueprint="smart_hot_water", kind="start",
                     entity="water_heater.tank", old="off", new="on", reason="warm afternoon")
    ct.record_action(st, now=now - 1800, automation="automation.trim", blueprint="damped_lwt_comfort_trim", kind="step",
                     entity="number.off", old=1, new=0)
    ct.record_action(st, now=now - 600, automation="automation.solar", blueprint="solar_boost", kind="hold",
                     entity="water_heater.tank", old=48, new=55)
    ct.record_action(st, now=now - 8 * 86400, automation="automation.shw", blueprint="smart_hot_water", kind="stop",
                     entity="water_heater.tank", old="on", new="off")         # older than 7 days
    ct.record_action(st, now=now - 60, automation="automation.shw", blueprint="smart_hot_water", kind="advice")
    st["held"] = {"water_heater.tank": {"normal": 48}}
    log = ct.dhw_log(st, now)
    assert [(e["blueprint"], e["kind"]) for e in log] == [("solar_boost", "hold"), ("smart_hot_water", "start")]
    assert log[0]["held"] is True and log[1]["reason"] == "warm afternoon"


async def test_schedule_and_blueprint_changes_on_the_card(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    async def handler(call: ServiceCall) -> Any:
        return {call.data["entity_id"]: next(iter(RAW.values()))}

    async def hook(c: Any) -> None:
        hass.services.async_register("daikin_onecta", "get_schedule_data", handler, supports_response=SupportsResponse.ONLY)
        await _hot_water(hass, c, monkeypatch)
        heater = next(e.entity_id for e in er.async_get(hass).entities.values()
                      if e.platform == ONECTA["platform"] and e.domain == "water_heater")
        ct.record_action(c.control.state, now=time.time() - 2 * 3600, automation="automation.smart_hot_water",
                         blueprint="smart_hot_water", kind="start", entity=heater, old="off", new="on",
                         reason="9 °C at 13:00, COP 3.1")
    base = await _states(hass, monkeypatch, savings=False, hook=hook)
    hid = next(k for k, v in base["entities"].items() if v["translation_key"] == "dhw_usage")
    a = base["states"][hid]["attributes"]
    assert a["schedule"]["source"] == "schedule" and a["schedule"]["current"]["name"] == "User defined"
    assert len(a["blueprint_changes"]) == 1 and a["blueprint_changes"][0]["blueprint"] == "smart_hot_water"
    none = json.loads(json.dumps(base))
    none["states"][hid]["attributes"]["schedule"]["current"] = None
    none["states"][hid]["attributes"]["schedule"]["source"] = "runs"
    none["states"][hid]["attributes"]["blueprint_changes"] = []
    assert "move_plan" in a["schedule"]                                   # the integration's own plan
    moved = json.loads(json.dumps(base))
    moved["states"][hid]["attributes"]["schedule"]["move_plan"] = {"reason": None, "next_reheat": {"time": "11:00"}, "boost": {
        "kind": "move", "start": "13:00", "reheat": "11:00", "target_c": 50.0, "t_out": 9.0, "cop": 3.1,
        "reheat_t_out": 1.0, "reheat_cop": 2.5, "saving_kwh": 0.4}}
    out = _node({**{lang: {**base, "lang": lang} for lang in LANGS}, "none": {**none, "lang": "en"},
                 **{f"mv_{lang}": {**moved, "lang": lang} for lang in LANGS}})
    for lang, title in (("en", "Reheat moves 11:00 → 13:00 (one run) · heats to 50 °C"),
                        ("nl", "Opwarming verschuift 11:00 → 13:00 (één run) · warmt op tot 50 °C"),
                        ("fr", "La chauffe passe de 11:00 à 13:00 (une seule chauffe) · chauffe jusqu'à 50 °C"),
                        ("it", "Il riscaldamento passa dalle 11:00 alle 13:00 (un solo ciclo) · scalda fino a 50 °C")):
        assert title in _text(out["cases"][f"mv_{lang}"]["html"]["water"]), lang
    assert "Next reheat 13:00 · to 50 °C" in _text(out["cases"]["mv_en"]["html"]["water"])
    for k in LANGS:
        for sub in ("act", "bp_names", "bp_kind"):
            assert set(out["i18n"][k]["w"][sub]) == set(out["i18n"]["en"]["w"][sub]), (k, sub)
    html = out["cases"]["en"]["html"]["water"]
    w = _text(html)
    assert 'class="tl ws"' in html and html.count('class="sa comfort"') == 6          # Mon-Sat 11:00-15:00, Sunday off
    assert html.count('class="bpm"') == 1 and "Hot-water schedule" in w and "Read from Daikin Onecta: “User defined”" in w
    assert "Changes by automations (7 days)" in w and "Smart hot water · boost on · Off → On" in w
    assert "9 °C at 13:00, COP 3.1" in w and "Comfort" in w and "Change by an automation" in w
    # The comfort preview leads with the timeline. The existing Onecta
    # schedule and blueprint history remain together in a disclosure.
    detail = html.index('data-hw-disclosure="schedule"')
    assert html.index('class="hw-timeline"') < detail < html.index('class="tl ws"')
    assert w.index("Schedule, weekly pattern and safety") < w.index("Hot-water schedule")
    nl = _text(out["cases"]["nl"]["html"]["water"])
    assert "Warmwaterschema" in nl and "Slim warm water · boost aan · Uit → Aan" in nl
    for lang, word in (("fr", "Programme d'eau chaude"), ("it", "Programma acqua calda")):
        assert word in _text(out["cases"][lang]["html"]["water"]), lang
    n = _text(out["cases"]["none"]["html"]["water"])
    assert "No Onecta schedule read: the reheat times are learned" in n and "No automation changed the hot water" in n


def test_label_skips_flags_and_empty_values():
    """An action value that is a flag, empty or not a string / number is skipped."""
    from custom_components.daikin_cycle_ml.engine import dhw_schedule as dsch

    assert dsch._label({"on": True, "x": None, "y": "", "domesticHotWaterTemperature": 48}) == 48.0
    assert dsch._label({"x": None, "y": ""}) is None
    assert dsch._label({"mode": "Comfort"}) == "comfort"
