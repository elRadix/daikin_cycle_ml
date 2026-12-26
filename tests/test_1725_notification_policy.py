"""Plan visibility is not permission to notify, even when the user opted in."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.native_notification_center import NotificationCenter
from tests.test_1433_native_notification_center import NOW

PRICE = "cheap_hours_preheat"
HOT = "smart_hot_water"


def _center(hass, monkeypatch):
    from custom_components.daikin_cycle_ml import native_notification_center as module

    monkeypatch.setattr(module, "time", SimpleNamespace(time=lambda: NOW))
    entry = MockConfigEntry(domain="daikin_cycle_ml", title="Fixture pump", options={
        "native_notifications_enabled": True, "native_notify_target": "notify.fixture_notices",
        "native_notify_path": "/dashboard/heating", "native_notify_modes": ["plan", "advise", "ask", "act", "off"],
    })
    entry.add_to_hass(hass)
    runtime = SimpleNamespace(hass=hass, entry=entry, current=lambda: True, lock=asyncio.Lock(),
                              tracker=SimpleNamespace(coordinator=SimpleNamespace(energy_setup={}, dhw_usage={})),
                              live=SimpleNamespace(notification_intents=lambda: (), notification_outcomes=lambda: ()))
    delivered = []
    async def notify(call):
        delivered.append(call.data["message"])
    hass.services.async_register("notify", "fixture_notices", notify)
    return NotificationCenter(runtime), delivered


def _plan(kind, start=NOW + 3600, generated=NOW, tariff="dynamic"):
    return {"ts": generated, "price_kind": tariff,
            "actions": [{"kind": kind, "start": start, "end": NOW + 7200}]}


async def test_off_lifecycle_is_audit_only_in_ha_notification_service(hass, monkeypatch):
    center, delivered = _center(hass, monkeypatch)
    status = {"requested_modes": {PRICE: "off"}}
    try:
        center.observe(status, _plan("preheat"), NOW)
        center.observe(status, _plan("preheat", start=NOW + 4000), NOW + 10)
        center.observe(status, {"ts": NOW + 40, "price_kind": "dynamic", "actions": []}, NOW + 40)
        center.observe(status, {"ts": NOW + 400, "price_kind": "dynamic", "actions": []}, NOW + 400)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert [row["status"] for row in center.view()] == ["cancelled", "rescheduled", "proposed"]
        assert delivered == []
    finally:
        center.close()


async def test_fixed_price_advice_and_plan_audit_only_in_ha_notification_service(hass, monkeypatch):
    center, delivered = _center(hass, monkeypatch)
    status = {"requested_modes": {PRICE: "advise"},
              "native_advice": {"decisions": {PRICE: "review_price_window"}}}
    try:
        center.observe(status, _plan("preheat", tariff="fixed"), NOW)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert {row["mode"] for row in center.view()} == {"plan", "advise"}
        assert delivered == []
    finally:
        center.close()


@pytest.mark.parametrize("requested,effective,tariff,action,expected", [
    ("off", "act", "dynamic", "preheat", False),  # stopping cannot re-enable plan messages
    ("act", "off", "dynamic", "preheat", False),  # unavailable effective mode
    (None, None, "dynamic", "preheat", False),
    (None, "ask", "dynamic", "preheat", True),    # verified effective mode is enough
    ("advise", "advise", None, "preheat", True),
    ("ask", "advise", "dynamic", "preheat", True),
    ("act", "act", "dynamic", "coast", True),
    ("advise", "advise", "fixed", "coast", False),
    ("ask", "ask", "fixed", "preheat", False),
    ("act", "act", "fixed", "coast", False),
    ("advise", "advise", "fixed", "dhw_reheat", True),
    ("act", "act", "fixed", "solar_boost", True),
])
async def test_delivery_matrix(hass, monkeypatch, requested, effective, tariff, action, expected):
    center, delivered = _center(hass, monkeypatch)
    feature = {"preheat": PRICE, "coast": PRICE, "solar_boost": "solar_boost", "dhw_reheat": HOT}[action]
    status = {"requested_modes": {feature: requested}, "function_modes": {feature: effective}}
    try:
        center.observe(status, _plan(action, tariff=tariff), NOW)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert center.view()[0]["status"] == "proposed"
        assert bool(delivered) is expected
    finally:
        center.close()


@pytest.mark.parametrize("source,tariff,expected", [
    ({"number": .25}, "dynamic", False),
    ({"entity": "sensor.fixture_dynamic"}, "fixed", True),
    ({"number": float("nan")}, None, True),
])
async def test_current_tariff_source_overrides_stale_plan(hass, monkeypatch, source, tariff, expected):
    center, delivered = _center(hass, monkeypatch)
    center.runtime.tracker.coordinator.energy_setup = {"lines": {"import_price": source}}
    status = {"requested_modes": {PRICE: "advise"}}
    try:
        center.observe(status, _plan("preheat", tariff=tariff), NOW)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert bool(delivered) is expected
    finally:
        center.close()


async def test_only_tracked_eligible_feature_can_notify_deferred(hass, monkeypatch):
    center, delivered = _center(hass, monkeypatch)
    status = {"requested_modes": {PRICE: "off", HOT: "act"}}
    try:
        center.observe(status, _plan("preheat"), NOW)
        center.observe(status, {}, NOW + 2)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert center.view()[0]["status"] == "deferred" and not delivered
        center.observe(status, _plan("dhw_reheat", generated=NOW + 3), NOW + 3)
        center.observe(status, {}, NOW + 4)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert center.view()[0]["status"] == "deferred"
        assert len(delivered) == 2  # actual tracked hot-water plan + its deferred notice
    finally:
        center.close()


async def test_native_schedule_audit_when_off_and_delivery_when_enabled(hass, monkeypatch):
    from custom_components.daikin_cycle_ml import plan_builder
    center, delivered = _center(hass, monkeypatch)
    center.runtime.tracker.coordinator.dhw_usage = {"schedule": {"ts": NOW, "source": "schedule"}}
    native = [NOW + 3600]
    monkeypatch.setattr(plan_builder, "dhw_inputs", lambda *_: {"native_reheats": native})
    day = {"ts": NOW, "start": NOW - 3600, "actions": []}
    try:
        await center.refresh({"requested_modes": {HOT: "off"}}, day)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert center.view()[0]["status"] == "scheduled" and not delivered
        native.append(NOW + 7200)
        await center.refresh({"requested_modes": {HOT: "advise"}}, day)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert len(center.view()) == 2 and len(delivered) == 1
        assert center.view()[0]["source"] == "daikin"
    finally:
        center.close()


async def test_actual_approval_return_and_operational_failures_are_not_suppressed(hass, monkeypatch):
    center, delivered = _center(hass, monkeypatch)
    day = _plan("preheat", tariff="fixed")
    try:
        intent = SimpleNamespace(ticket="fixture", expires=NOW + 1800, feature=PRICE, returning=False,
                                 change=SimpleNamespace(entity="number.fixture", before=0, after=1))
        center.runtime.live.notification_intents = lambda: (intent,)
        center.observe({"requested_modes": {PRICE: "ask"}}, day, NOW)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert len(delivered) == 1 and center.pending
        active = {"requested_modes": {PRICE: "act"}, "function_modes": {PRICE: "act"}}
        center.observe({**active, "functions": {PRICE: "confirmed"}}, day, NOW + 1)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert len(delivered) == 2 and center.view()[0]["command"] == "confirmed"
        # Off stops proposals; it never suppresses a command already being restored.
        stop = {"requested_modes": {PRICE: "off"}, "function_modes": {PRICE: "act"}}
        center.observe({**stop, "functions": {PRICE: "returning"}}, day, NOW + 2)
        center.observe({**stop, "functions": {PRICE: "confirmed"}}, day, NOW + 3)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert len(delivered) == 3 and center.view()[0]["status"] == "return_confirmed"
        center.observe({"requested_modes": {PRICE: "off"}, "functions": {PRICE: "readback_timeout"}}, day, NOW + 4)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert len(delivered) == 4 and center.view()[0]["status"] == "uncertain"
    finally:
        center.close()


def test_fixed_tariff_explanation_in_all_languages():
    import json
    import subprocess
    from tests import test_652_planner_card as card
    from tests.test_1006_planner_control_parity import _control_home
    from tests.test_1006_planner_control import CONTROL, PLAN

    fixture, _ = _control_home()
    data = {"fixture": fixture, "control": CONTROL, "plan": PLAN, "langs": card.LANGS,
            "files": [str(card.FRONT / n) for n in card.FILES if n != "daikin-planner-card.js"]}
    script = r"""
const assert = require("node:assert/strict"), fs = require("fs");
const D = JSON.parse(fs.readFileSync(0, "utf8")); global.window = global;
for (const file of D.files) require(file);
const P = DaikinPlannerCardParts, messages = new Set();
for (const lang of D.langs) {
  const fixture = structuredClone(D.fixture);
  const control = fixture.states[D.control].attributes.native_control;
  Object.assign(control, {mode:"off", phase:"monitoring", requested_modes:{cheap_hours_preheat:"advise"},
    function_modes:{cheap_hours_preheat:"advise"}});
  const render = kind => {
    fixture.states[D.plan].attributes.price_kind = kind;
    return P.control.render(P.model.buildModel({...fixture,language:lang}, {}, {tab:"control"}));
  };
  const fixed = render("fixed");
  const text = fixed.match(/<small data-pc-fixed-tariff>([^<]+)<\/small>/)?.[1];
  assert.ok(text, lang); messages.add(text);
  assert.match(fixed, /data-pc-feature="cheap_hours_preheat"[^]*?data-native-mode="advise"/);
  assert.doesNotMatch(render("dynamic"), /data-pc-fixed-tariff/);
}
assert.equal(messages.size, 6);
"""
    result = subprocess.run(["node", "-e", script], input=json.dumps(data), text=True, capture_output=True,
                            timeout=20, check=False)
    assert result.returncode == 0, result.stderr


async def test_unknown_stored_plan_kind_does_not_authorize_deferred(hass, monkeypatch):
    center, delivered = _center(hass, monkeypatch)
    center.plan["unknown_old_kind"] = (NOW + 100, NOW + 1000)
    try:
        center.observe({"requested_modes": {HOT: "act"}}, {}, NOW)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert center.view()[0]["status"] == "deferred" and delivered == []
    finally:
        center.close()


async def test_advice_requested_but_effective_off_is_audit_only(hass, monkeypatch):
    center, delivered = _center(hass, monkeypatch)
    status = {"requested_modes": {PRICE: "advise"}, "function_modes": {PRICE: "off"},
              "native_advice": {"decisions": {PRICE: "review_price_window"}}}
    try:
        center.observe(status, _plan("preheat"), NOW)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert {row["mode"] for row in center.view()} == {"plan", "advise"}
        assert delivered == []
    finally:
        center.close()
