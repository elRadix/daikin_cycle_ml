"""#1845: a request from the plan can be answered as long as the plan is still useful."""
from __future__ import annotations

import time
from types import SimpleNamespace as NS

import pytest

from custom_components.daikin_cycle_ml.native_ask_intent import ask_until
from custom_components.daikin_cycle_ml.native_live import Adapter, Live
from custom_components.daikin_cycle_ml.native_routes import Route
from custom_components.daikin_cycle_ml.native_provider import Blocked
from tests.test_1433_native_ask_intent import CHANGE

PRICE, HOUR = "cheap_hours_preheat", 3600


def _conditions(now: float, hours: float, **more):
    return NS(slot=NS(start=now, end=now + hours * HOUR), move={}, tank_request="", **more)


def _adapter(c):
    live = Live()
    live.configure_notification_ask(True)
    live.routes[PRICE] = Route("p1p2", "offset", (CHANGE.entity,), (), "", "binding")
    adapter = Adapter.__new__(Adapter)
    adapter.owner, adapter.name, adapter.asked = live, PRICE, c
    return live, adapter


def _ask(adapter):
    adapter.offer("basis", CHANGE, False)
    adapter.notice_offer("basis", CHANGE, False)


@pytest.mark.parametrize("via", ["card", "message"])
def test_a_three_hour_plan_can_still_be_approved_after_two_hours(freezer, via):
    now = time.time()
    live, adapter = _adapter(_conditions(now, 3))
    _ask(adapter)
    notice, = live.notification_intents()
    assert live.offers[PRICE].expires == notice.expires == now + 3 * HOUR - 2700
    freezer.tick(2 * HOUR)
    _ask(adapter)
    assert live.notification_intents() == (notice,)      # still the same request, no second message
    if via == "message":
        assert live.notification_answer(PRICE, notice.ticket, True)["status"] == "approved"
    else:
        live.answer({"action": "function_approve", "feature": PRICE, "ticket": live.offers[PRICE].ticket})
        assert live.answers[PRICE][0] == "basis"


def test_near_the_end_of_the_plan_nothing_is_asked(freezer):
    live, adapter = _adapter(_conditions(time.time(), 3))
    _ask(adapter)
    freezer.tick(3 * HOUR - 2700)
    with pytest.raises(Blocked, match="idle"):
        _ask(adapter)
    assert live.notification_intents() == ()


def test_what_decides_the_time_to_answer():
    now = 1_800_000_000.0
    plan = _conditions(now, 3)
    assert ask_until(plan, True, now) == now + 1800                           # going back
    assert ask_until(NS(slot=None, move={}, tank_request=""), False, now) == now + 1800      # no plan
    assert ask_until(_conditions(now, .25), False, now) == now + 450          # a short window
    plan.tank_request = "tank:learned:x"
    assert ask_until(plan, False, now) == now + 1800
    move = {"boost": {"start_ts": now + 2 * HOUR, "reheat_ts": now + HOUR}}
    assert ask_until(NS(slot=None, move=move, tank_request=""), False, now) == now + HOUR - 300
    move["boost"]["reheat_ts"] = now - HOUR                                   # that run has passed
    assert ask_until(NS(slot=None, move=move, tank_request=""), False, now) == now + 2 * HOUR - 300
