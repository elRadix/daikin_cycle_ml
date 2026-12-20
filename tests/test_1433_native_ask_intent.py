"""Notification consent approves precisely one current, qualified proposal."""
from __future__ import annotations

import time
from dataclasses import replace
from types import SimpleNamespace

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml.native_actions import Change
from custom_components.daikin_cycle_ml.native_ask_intent import NoticeIntents
from custom_components.daikin_cycle_ml.native_fleet import Services, sweep
from custom_components.daikin_cycle_ml.native_live import Live
from custom_components.daikin_cycle_ml.native_profiles import ROOM
from custom_components.daikin_cycle_ml.native_routes import Route
from tests.test_1086_fleet import Installation, setup

CHANGE = Change("climate.hp", "heat", "off", "climate.set_hvac_mode", "hvac_mode")
ROUTE = Route("onecta", "climate", (CHANGE.entity,), ("sensor.hp",), "", "exact_route")


def test_notification_is_opt_in_and_expiry_is_not_a_renewal(freezer):
    live = Live()
    now = time.time()
    live.notice_asks.offer(ROOM, "same", ROUTE.binding, CHANGE, False, now, now+30)
    assert live.notification_intents() == ()
    live.notice_asks.local_decision(ROOM, True)
    assert live.notification_outcomes() == ()
    live.configure_notification_ask(True)
    live.notice_asks.offer(ROOM, "same", ROUTE.binding, CHANGE, False, now, now+30)
    one, = live.notification_intents()
    assert one.expires == now+1800
    freezer.tick(1700)
    live.notice_asks.offer(ROOM, "same", ROUTE.binding, CHANGE, False, now+1700, now+1730)
    assert live.notification_intents() == (one,)
    assert Live().notification_answer(ROOM, one.ticket, True)["status"] == "superseded"
    freezer.tick(100)
    assert live.notification_intents() == ()
    assert live.notification_answer(ROOM, one.ticket, True)["status"] == "expired"
    assert not live.notice_asks.answers
    live.notice_asks.offer(ROOM, "same", ROUTE.binding, CHANGE, False, now+1800, now+1830)
    assert live.notification_intents() == ()


def test_return_keeps_its_short_safety_deadline(freezer):
    book = NoticeIntents()
    book.configure(True)
    now = time.time()
    book.offer(ROOM, "return", ROUTE.binding, CHANGE, True, now, now+24)
    item, = book.pending()
    assert item.expires == now+24
    freezer.tick(24)
    assert book.decide(ROOM, item.ticket, True, ROUTE.binding)["status"] == "expired"


@pytest.mark.parametrize("reason", ["changed", "route", "opt_out", "recovery"])
def test_stale_route_and_scope_fail_closed(reason):
    live = Live()
    live.configure_notification_ask(True)
    now = time.time()
    live.routes[ROOM] = ROUTE
    live.notice_asks.offer(ROOM, "basis", ROUTE.binding, CHANGE, False, now, now+30)
    old, = live.notification_intents()
    if reason == "changed":
        live.notice_asks.offer(ROOM, "new", ROUTE.binding, replace(CHANGE, after="heat"), False, now, now+30)
    elif reason == "route":
        live.routes[ROOM] = replace(ROUTE, binding="another_installation")
    elif reason == "opt_out":
        live.configure_notification_ask(False)
    else:
        live.finish({ROOM: "recovery_required"})
    expected = "blocked" if reason == "route" else "superseded"
    assert live.notification_answer(ROOM, old.ticket, True)["status"] == expected
    assert not live.notice_asks.answers


@pytest.mark.parametrize("approve", [True, False])
def test_dashboard_and_notification_share_one_decision(approve):
    live = Live()
    live.configure_notification_ask(True)
    live.routes[ROOM] = ROUTE
    live.offer(ROOM, "exact", CHANGE, False)
    exact = live.offers[ROOM]
    live.notice_asks.offer(ROOM, "basis", ROUTE.binding, CHANGE, False, exact.expires-30, exact.expires)
    item, = live.notification_intents()
    result = live.notification_answer(ROOM, item.ticket, approve)
    assert result["status"] == ("approved" if approve else "declined")
    assert live.notification_answer(ROOM, item.ticket, not approve)["status"] == "already_handled"
    assert ROOM not in live.offers
    assert (ROOM in live.notice_asks.answers) is approve


@pytest.mark.parametrize("result", ["approve", "changed", "protected", "expired"])
async def test_notification_reaches_dispatch_only_through_current_fleet_gate(hass, tmp_path, freezer, result):
    journal, item, original, evidence = setup(hass, tmp_path/"ask_notice.db", ROOM, mode="ask")
    site = Installation(hass, journal, item, original, evidence)
    now = time.time()
    site.now = now
    frame = replace(evidence.conditions.frame, observed=now)
    site.live = replace(evidence, conditions=replace(evidence.conditions, frame=frame))
    await site.start()
    # The real fleet and HA Services entry point, with only observation/route
    # discovery provided by the independent synthetic test installation.
    notice = Live()
    notice.configure_notification_ask(True)
    notice.routes[ROOM] = ROUTE
    captured = SimpleNamespace(key="")
    calls = async_mock_service(hass, "climate", "set_hvac_mode")

    def read():
        consent, answered = notice.notice_asks.answers.get(ROOM, ("", 0.))
        return replace(site.live, approved_intent=consent, approved_at=answered)

    def offer(key, change, returning):
        captured.key = key
        notice.offer(ROOM, key, change, returning)

    def offer_notice(basis, change, returning):
        offer = notice.offers[ROOM]
        notice.notice_asks.offer(ROOM, basis, ROUTE.binding, change, returning, time.time(), offer.expires)

    port = Services(hass, read, site.edit, offer, offer_notice)
    current = await sweep(journal, site.profiles, {ROOM: port}, time.time())
    assert current[ROOM].startswith("ask:") and not calls
    original_exact = captured.key
    pending, = notice.notification_intents()
    freezer.tick(1790)
    now = time.time()
    site.live = replace(site.live, conditions=replace(site.live.conditions, frame=replace(frame, observed=now, revision=frame.revision+1)))
    current = await sweep(journal, site.profiles, {ROOM: port}, now)
    assert current[ROOM].startswith("ask:") and captured.key != original_exact
    assert notice.notification_intents() == (pending,)
    assert notice.notification_answer(ROOM, pending.ticket, True)["status"] == "approved"
    assert notice.notification_answer(ROOM, pending.ticket, True)["status"] == "already_handled"
    if result == "changed":
        site.live = replace(site.live, conditions=replace(site.live.conditions, frame=replace(frame, observed=now, room_c=20)))
    if result == "protected":
        site.live = replace(site.live, permitted=False)
    if result == "expired":
        freezer.tick(31)
        site.live = replace(site.live, conditions=replace(site.live.conditions,
                            frame=replace(frame, observed=time.time())))
    outcome = await sweep(journal, site.profiles, {ROOM: port}, time.time())
    notice.finish(outcome)
    assert bool(calls) is (result == "approve")
    past = {n.ticket: n for n in notice.notification_outcomes()}
    assert past[pending.ticket].status == ("sending" if result == "approve" else "blocked")
    assert not notice.notice_asks.answers


def test_terminal_decisions_and_explicit_replacement(freezer):
    live = Live()
    live.configure_notification_ask(True)
    live.routes[ROOM] = ROUTE
    assert not live.notice_asks.declined(ROOM, "a")
    now = time.time()
    live.notice_asks.offer(ROOM, "return", ROUTE.binding, CHANGE, True, now, now)
    assert live.notification_intents() == ()
    live.offer(ROOM, "old", CHANGE, False)
    live.notice_asks.offer(ROOM, "a", ROUTE.binding, CHANGE, False, now, now+30)
    first, = live.notification_intents()
    live.answer({"action": "function_decline", "feature": ROOM, "ticket": live.offers[ROOM].ticket})
    assert live.notice_asks.declined(ROOM, "a")
    assert not live.notice_asks.declined(ROOM, "b")
    live.finish({ROOM: "declined"})
    assert live.notice_asks.declined(ROOM, "a")
    freezer.tick(1800)
    assert not live.notice_asks.declined(ROOM, "a")
    live.finish({ROOM: "idle"})
    assert live.notification_answer(ROOM, first.ticket, True)["status"] == "already_handled"

    now = time.time()
    live.notice_asks.offer(ROOM, "a", ROUTE.binding, CHANGE, False, now, now+30)
    old, = live.notification_intents()
    assert live.notification_answer(ROOM, old.ticket, True)["status"] == "approved"
    live.notice_asks.offer(ROOM, "b", ROUTE.binding, CHANGE, False, now, now+30)
    live.finish({ROOM: "ask:updated"})
    assert live.notification_answer(ROOM, old.ticket, True) == {"status": "blocked", "reason": "proposal_changed"}
    next_notice, = live.notification_intents()
    live.offer(ROOM, "new", CHANGE, False)
    live.answer({"action": "function_approve", "feature": ROOM, "ticket": live.offers[ROOM].ticket})
    assert live.notification_answer(ROOM, next_notice.ticket, True)["status"] == "already_handled"
    live.finish({ROOM: "returning"})
    assert live.notification_outcomes()[-1].status == "returning"


def test_notice_outcome_history_is_bounded():
    book = NoticeIntents()
    book.configure(True)
    now = time.time()
    for i in range(129):
        book.offer(ROOM, str(i), ROUTE.binding, CHANGE, False, now, now+30)
        current, = book.pending()
        assert book.decide(ROOM, current.ticket, False, ROUTE.binding)["status"] == "declined"
        book.finish({})
    assert len(book.history) == 128
    assert next(iter(book.history.values())).basis == "1"
