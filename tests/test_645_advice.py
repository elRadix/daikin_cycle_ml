"""#645 PR1: the advice contract and its shadow score."""
from __future__ import annotations

from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml import blueprint_support as bs
from custom_components.daikin_cycle_ml import control
from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.engine import advice as adv
from custom_components.daikin_cycle_ml.engine import control_tracker as ct
from homeassistant.core import HomeAssistant
from tests.test_574_blueprint_support import _setup
from tests.test_574_control import _eid, _refresh

T0 = 1_800_000_000.0
H = 3600.0


def _rec(s: dict[str, Any], now: float = T0, auto: str = "automation.trim", role: str = "lwt_offset",
         err: float | None = None, **data: Any) -> dict[str, Any]:
    return adv.record(s, now=now, automation=auto, blueprint="damped_lwt_comfort_trim", role=role,
                      data=data, room_err_k=err)


# ---------- engine ----------

def test_record_fields_and_defaults() -> None:
    s = ct.new_state()
    r = _rec(s, action="Raise water +1 K", best_time="now", why="room 0.8 K low", expected_kwh=1.234,
             expected_cost="0.3", lost_kwh=0.5, confidence="HIGH", confidence_reason="21 days",
             comfort="+0.4 K", comfort_k=0.4, expires_h=3, err=0.8)
    assert r["status"] == "open" and r["expires_ts"] == T0 + 3 * H and r["confidence"] == "high"
    assert r["expected"] == {"kwh": 1.234, "cost": 0.3} and r["lost"] == {"kwh": 0.5}
    assert r["comfort_k"] == 0.4 and r["room_err_k"] == 0.8 and r["best_time"] == "now"
    r2 = _rec(s, now=T0 + 60, action="x" * 300, confidence="sure", expires_h=500)
    assert r2["confidence"] == "low" and len(r2["action"]) == adv.TEXT_MAX
    assert r2["expires_ts"] == T0 + 60 + adv.MAX_EXPIRES_H * H and "expected" not in r2
    assert s["advice"][0]["status"] == "superseded"                 # one open advice per automation
    r3 = _rec(s, now=T0 + 120, expires_h=0)
    assert r3["status"] == "none" and r3["reason_none"] == "no reason given" and r3["expires_ts"] == T0 + 120
    r4 = _rec(s, now=T0 + 180, action="", no_advice_reason="no forecast")
    assert r4["reason_none"] == "no forecast"
    assert _rec(s, now=T0, action="a", expires_h=None)["expires_ts"] == T0 + adv.DEFAULT_EXPIRES_H * H


def test_normalize_trim_and_room_error() -> None:
    assert adv.normalize(None) == []
    assert adv.normalize([{"automation": "a", "ts": 1}, {"automation": "a"}, "x"]) == [{"automation": "a", "ts": 1}]
    s = ct.new_state()
    _rec(s, now=T0 - adv.KEEP_S - 10, action="old")
    for i in range(adv.MAX_RECORDS + 3):
        _rec(s, now=T0 + i, auto=f"automation.a{i}", action="a")
    assert len(s["advice"]) == adv.MAX_RECORDS and s["advice"][0]["automation"] == "automation.a3"
    assert adv.room_error({}, T0) is None
    s = {"rooms": [[T0 - 100, 20.5, 21.0]]}
    assert adv.room_error(s, T0) == 0.5
    assert adv.room_error(s, T0 + 2 * H) is None                    # too old
    assert adv.room_error({"rooms": [[T0, 20.5, None]]}, T0) is None
    assert adv.room_error({"rooms": [[T0, 20.5]]}, T0) is None


def test_followed_settle_and_outcomes() -> None:
    s = ct.new_state()
    s["rooms"] = [[T0 + H, 20.4, 21.0], [T0 + 2 * H, 20.8, 21.0], ["bad"], [T0 + 10 * H, 20, 21],
                  [T0 + H, None, 21]]
    _rec(s, action="Raise", comfort_k=0.5, err=0.8, expires_h=3)                     # right
    _rec(s, auto="automation.b", action="Lower", comfort_k=-0.5, err=0.8, expires_h=3)  # wrong
    _rec(s, auto="automation.c", action="Hold", comfort_k=0, err=0.2, expires_h=3)     # right (on target)
    _rec(s, auto="automation.d", action="Lower", comfort_k=-1, err=-0.9, expires_h=3)  # right, no rows
    s["rooms"].append([T0 + 2.5 * H, 21.5, 20.6])
    _rec(s, auto="automation.e", action="Raise", expires_h=3)                         # no comfort_k
    _rec(s, auto="automation.f", role="dhw", action="Heat tank", expected_kwh=1, expires_h=3)
    _rec(s, auto="automation.g", action="", no_advice_reason="no forecast")
    assert adv.followed(s, "automation.b", T0 + H) is True
    assert adv.followed(s, "automation.b", T0 + H) is False          # already closed
    assert adv.followed(s, "automation.e", T0 + 4 * H) is False      # expired by then
    assert adv.settle(s, T0 + H) == 0                                # nothing ended yet
    n = adv.settle(s, T0 + 4 * H)
    by = {r["automation"]: r for r in s["advice"]}
    assert by["automation.trim"]["status"] == "expired" and by["automation.b"]["status"] == "followed"
    assert by["automation.trim"]["outcome"]["right"] is True
    assert by["automation.trim"]["outcome"]["err_after_k"] == pytest.approx(-0.03, abs=0.01)
    assert by["automation.b"]["outcome"]["right"] is False and by["automation.c"]["outcome"]["right"] is True
    assert "err_after_k" not in by["automation.d"]["outcome"] or by["automation.d"]["outcome"]["right"]
    assert by["automation.e"]["outcome"] == {"right": None, "unscored": True}
    assert by["automation.f"]["outcome"] == {"right": None, "unscored": True}
    assert "outcome" not in by["automation.g"] and n >= 6
    assert adv.settle(s, T0 + 5 * H) == 0                            # scored once
    sc = adv.score(s, T0 + 5 * H, 7)
    assert sc["advice"] == 6 and sc["no_advice"] == 1 and sc["followed"] == 1
    assert sc["scored"] == 4 and sc["right"] == 3 and sc["right_pct"] == 75
    assert sc["missed_kwh"] == 0.0 and sc["saved_kwh"] == 0.0
    assert adv.score(ct.new_state(), T0, 7)["right_pct"] is None
    # an advice window without room samples is scored without err_after_k
    late = ct.new_state()
    _rec(late, now=T0 + 20 * H, action="Raise", comfort_k=1, err=1.0, expires_h=1, expected_cost=0.2)
    adv.settle(late, T0 + 22 * H)
    assert late["advice"][0]["outcome"] == {"right": True, "needed": 1, "advised": 1}
    assert late["advice"][0]["expected"] == {"cost": 0.2}
    assert _rec(late, now=T0, action="a", expected_kwh="abc")["confidence"] == "low"


def test_open_advice_view() -> None:
    s = ct.new_state()
    _rec(s, action="Raise", expires_h=1)
    _rec(s, now=T0 + 10, auto="automation.b", action="", no_advice_reason="no data")
    _rec(s, now=T0 + 20, auto="automation.c", action="Old", expires_h=1)
    adv.followed(s, "automation.c", T0 + 30)
    v = adv.view(s, T0 + 60)
    assert [r["automation"] for r in v["advice"]] == ["automation.b", "automation.trim"]
    assert set(v["advice_score"]) == {"7d", "30d"}
    assert [r["automation"] for r in adv.open_advice(s, T0 + 2 * H)] == ["automation.b"]
    assert ct.summary(ct.normalize(s), T0 + 60)["advice"][0]["automation"] == "automation.b"


def test_advice_log_is_bounded_and_detached() -> None:
    s = ct.new_state()
    for i in range(adv.MAX_LOG_ROWS + 2):
        _rec(s, now=T0 + i, auto=f"automation.test_{i}", action="Raise", expected_kwh=0.4)
    _rec(s, now=T0 + 100, auto="automation.none", action="")
    _rec(s, now=T0 + 300, auto="automation.future", action="Future")
    _rec(s, now=T0 - adv.KEEP_S, auto="automation.old", action="Old")
    assert adv.followed(s, "automation.test_31", T0 + 60)
    log = adv.view(s, T0 + 200)["advice_log"]
    assert len(log) == adv.MAX_LOG_ROWS
    assert [r["ts"] for r in log] == list(reversed(range(int(T0) + 2, int(T0) + 32)))
    assert log[0]["status"] == "followed"
    log[0]["expected"]["kwh"] = 99
    assert adv.view(s, T0 + 200)["advice_log"][0]["expected"]["kwh"] == 0.4


# ---------- Home Assistant ----------

@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    bs._cache.clear()


async def test_report_advice_and_follow(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    res = await hass.services.async_call(DOMAIN, "report_action", {
        "automation": "automation.trim", "blueprint": "damped_lwt_comfort_trim", "kind": "advice",
        "action": "Raise water +1 K", "best_time": "now", "why": "room 0.8 K below target",
        "expected_kwh": 0.4, "confidence": "medium", "comfort": "+0.4 K", "comfort_k": 0.4,
        "expires_h": 3}, blocking=True, return_response=True)
    assert res["recorded"] is True and res["kind"] == "advice" and res["status"] == "open"
    tracker = control.tracker_of(entry.runtime_data)
    assert tracker.state["controllers"] == {}             # an advice does not take control
    await _refresh(hass, entry)
    st = hass.states.get(_eid(hass, entry, "control"))
    assert st.state == "manual" and st.attributes["advice"][0]["action"] == "Raise water +1 K"
    assert st.attributes["advice_score"]["7d"]["advice"] == 1
    assert st.attributes["advice_log"][0]["action"] == "Raise water +1 K"
    # Act: the automation writes while its advice is open
    await hass.services.async_call(DOMAIN, "report_action", {
        "automation": "automation.trim", "blueprint": "damped_lwt_comfort_trim", "kind": "step",
        "entity": "number.hp_offset", "old": 0, "new": 1}, blocking=True)
    assert tracker.state["advice"][-1]["status"] == "followed"
    # a notify is not a write: it follows nothing
    await hass.services.async_call(DOMAIN, "report_action", {
        "automation": "automation.trim", "blueprint": "damped_lwt_comfort_trim", "kind": "advice",
        "action": "Lower water -1 K"}, blocking=True)
    await hass.services.async_call(DOMAIN, "report_action", {
        "automation": "automation.trim", "blueprint": "damped_lwt_comfort_trim", "kind": "notify"},
        blocking=True)
    assert tracker.state["advice"][-1]["status"] == "open"
    res = await hass.services.async_call(DOMAIN, "report_action", {
        "automation": "automation.guard", "blueprint": "mild_weather_turnover_guard", "kind": "advice",
        "no_advice_reason": "turnover not learned"}, blocking=True, return_response=True)
    assert res["status"] == "none"


async def test_advice_diagnostics(hass: HomeAssistant) -> None:
    from custom_components.daikin_cycle_ml.diagnostics import (
        _advice_snapshot,
        async_get_config_entry_diagnostics,
    )
    entry = await _setup(hass)
    async_mock_service(hass, "number", "set_value")
    control.tracker_of(entry.runtime_data).report({
        "automation": "automation.trim", "blueprint": "damped_lwt_comfort_trim", "kind": "advice",
        "action": "Lower water -1 K"})
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["advice"]["records"] == 1 and diag["advice"]["last"][0]["action"] == "Lower water -1 K"
    assert diag["advice"]["score_30d"]["advice"] == 1
    entry.runtime_data.control = None
    assert _advice_snapshot(entry.runtime_data) is None


def test_dismiss_and_score() -> None:
    s: dict[str, Any] = {}
    rec = _rec(s, action="Raise water +1 K", expected_kwh=0.5)
    assert adv.dismiss(s, "nope", T0) is None
    assert adv.dismiss(s, rec["id"], T0 + rec["expires_ts"]) is None          # after it expired: not open
    out = adv.dismiss(s, rec["id"], T0 + 60)
    assert out is rec and rec["status"] == "dismissed" and rec["closed_ts"] == T0 + 60
    assert adv.dismiss(s, rec["id"], T0 + 61) is None                         # once
    assert adv.open_advice(s, T0 + 61) == []
    sc = adv.score(s, T0 + 120, 7)
    assert sc["dismissed"] == 1 and sc["followed"] == 0 and sc["missed_kwh"] == 0.0   # not counted as missed
    adv.settle(s, rec["expires_ts"] + 1)
    assert "outcome" in rec                                                       # still scored


async def test_dismiss_advice_service(hass: HomeAssistant) -> None:
    from homeassistant.exceptions import ServiceValidationError
    entry = await _setup(hass)
    res = await hass.services.async_call(DOMAIN, "report_action", {
        "automation": "automation.trim", "blueprint": "damped_lwt_comfort_trim", "kind": "advice",
        "action": "Raise water +1 K", "expected_kwh": 0.4}, blocking=True, return_response=True)
    out = await hass.services.async_call(DOMAIN, "dismiss_advice", {"advice_id": res["advice_id"]},
                                         blocking=True, return_response=True)
    assert out == {"dismissed": res["advice_id"], "automation": "automation.trim"}
    tracker = control.tracker_of(entry.runtime_data)
    assert tracker.state["advice"][-1]["status"] == "dismissed"
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(DOMAIN, "dismiss_advice", {"advice_id": res["advice_id"]}, blocking=True)
    assert err.value.translation_key == "advice_not_open"
    entry.runtime_data.control = None
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "dismiss_advice", {"advice_id": "x"}, blocking=True)
