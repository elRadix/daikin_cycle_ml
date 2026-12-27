"""#1847: a planned change is asked before its start, and an approval waits for that start."""
from __future__ import annotations

import time
from dataclasses import replace
from types import SimpleNamespace as NS
from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from custom_components.daikin_cycle_ml.engine.native_notification_format import render_notification
from custom_components.daikin_cycle_ml.native_actions import plan
from custom_components.daikin_cycle_ml.native_ask_intent import APPROVED
from custom_components.daikin_cycle_ml.native_decisions import forecast
from custom_components.daikin_cycle_ml.native_live import Adapter
from custom_components.daikin_cycle_ml.native_profiles import SUN
from custom_components.daikin_cycle_ml.native_routes import window
from tests import test_652_planner_card as card
from tests.test_1086_live_routes import site
from tests.test_672_planner_card import _base, _copy
from tests.test_1845_plan_answer_time import HOUR, PRICE, _adapter, _ask


def _early(freezer: Any, via: str) -> tuple[Any, Any]:
    now = time.time()
    live, adapter = _adapter(NS(slot=NS(start=now + HOUR, end=now + 4 * HOUR), move={}, tank_request=""))
    _ask(adapter)
    if via == "message":
        live.notification_answer(PRICE, live.notification_intents()[0].ticket, True)
    else:
        live.answer({"action": "function_approve", "feature": PRICE, "ticket": live.offers[PRICE].ticket})
    return live, adapter


@pytest.mark.parametrize("via", ["card", "message"])
def test_an_early_approval_waits_and_is_used_once(freezer: Any, via: str) -> None:
    live, _ = _early(freezer, via)
    for result in (APPROVED, "incomplete_evidence", "idle", APPROVED):       # a missing reading takes nothing away
        freezer.tick(600)
        live.finish({PRICE: result})
        assert live.held[PRICE].key == "basis"
    assert live.notice_asks.current[PRICE].status == "approved"
    live.finish({PRICE: "sending"})
    assert not live.held and live.notification_intents() == ()


@pytest.mark.parametrize("result", ["paused_by_you", "ask:other", "owner_lost", "manual_takeover", None])
def test_what_ends_an_early_approval(freezer: Any, result: str | None) -> None:
    live, _ = _early(freezer, "card")
    live.finish({PRICE: result} if result else {})
    assert not live.held


def test_an_early_approval_ends_with_the_plan(freezer: Any) -> None:
    live, _ = _early(freezer, "card")
    freezer.tick(4 * HOUR - 2700)
    live.finish({PRICE: "idle"})
    assert not live.held


def test_putting_back_is_never_kept() -> None:
    live, adapter = _adapter(NS(slot=NS(start=time.time() + HOUR, end=time.time() + 2 * HOUR), move={}, tank_request=""))
    adapter.offer("basis", NS(), True)
    live.answer({"action": "function_approve", "feature": PRICE, "ticket": live.offers[PRICE].ticket})
    assert not live.held


def test_the_heat_model_agrees_for_every_hour_of_a_plan() -> None:
    def seen(heat: list[float], at: float | None = None) -> Any:
        n = len(heat)
        return forecast({"now": 0.0, "delayed_heat_advice": {
            "model": "measured_heat_arrival", "reference_feasible": True, "modeled_saving": .1,
            "starts": [k * 3600.0 for k in range(n)], "ends": [(k + 1) * 3600.0 for k in range(n)],
            "room_low_c": [20.0] * n, "room_high_c": [20.5] * n, "heat_kw": heat}}, 10.0,
            {"min_room_c": 19.0, "max_room_c": 22.0}, at)
    assert (seen([2, 2, 2])["through"], seen([2, 2, 2])["agreed"]) == (3600, 3 * 3600)     # was the first hour only
    assert seen([2, 2, 0, 2])["agreed"] == 2 * 3600
    assert seen([0, 0, 2, 2])["agreed"] == 2 * 3600                                        # coasting the same way
    assert seen([0, 2, 2], 3600.0)["agreed"] == 3 * 3600


async def test_the_solar_window_opens_an_hour_early(hass: HomeAssistant, tmp_path: Any, freezer: Any) -> None:
    s = await site(hass, tmp_path, freezer, SUN)
    c = Adapter(s.owner, s.runtime, s.cycle, SUN, s.stored[SUN], s.profiles[SUN], s.local).read().conditions
    now, target = time.time(), hass.states.get("number.hp")

    def slot(start: float, reason: str = "not_yet") -> Any:
        boost = {**s.cycle.attributes["automation"]["solar_boost"]["boost"], "start": start, "end": start + 7200}
        auto = dict(s.cycle.attributes["automation"], dhw_boost={"want": False}, dhw_move={},
                    solar_boost={"want": False, "reason": reason, "boost": boost})
        full.append(window(s.item, replace(c, slot=None), auto, target, now, 100, s.coordinator))
        return full[-1].slot
    full: list[Any] = []
    ready = slot(now + 3600)
    assert plan(s.item, full[0], now) == plan(s.item, c, now) != ()        # the same change as at the start
    assert ready.start == now + 3600 and ready.kind == "solar" and ready.solar_active
    assert slot(now + 3601) is None and slot(now + 1800, "defrost") is None


def test_the_answer_says_what_happens_next() -> None:
    from zoneinfo import ZoneInfo
    args: dict[str, Any] = dict(language="nl", tz=ZoneInfo("UTC"), model="EPRA12EAV3", observed_at=0.0, status="approved", category="ask", start=3600.0, end=7200.0)
    assert "stuurt de opdracht vanzelf" in render_notification(**args, feature="solar_boost")[1]
    assert "stuurt de opdracht vanzelf" not in render_notification(**args, feature="room_start_stop")[1]


async def test_the_card_shows_the_approved_start(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    base = await _base(hass, monkeypatch)
    case = _copy(base)
    control = case["states"][card._node({"en": {**base, "lang": "en"}})["cases"]["en"]["model"]["ids"]["control"]]
    control["attributes"].setdefault("native_control", {})["functions"] = {PRICE: APPROVED}
    out = card._node({"en": {**case, "lang": "en"}})
    text = card._text(out["cases"]["en"]["html"]["today"])
    assert "13:00 Pre-heat Approved · starts by itself at about 12:55 18:00 Coast Suggestion" in text
