"""#596 PR 1: the advice inside the integration: opt-in option, sensor,
shadow key in the entity map, shadow log, control sensor, diagnostics and
the Efficiency card setting."""
from __future__ import annotations

import time
from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import blueprint_support as bs
from custom_components.daikin_cycle_ml import card_setup, control
from custom_components.daikin_cycle_ml import diagnostics as dg
from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.engine import control_tracker as ct
from custom_components.daikin_cycle_ml.engine import lwt_trim_forecast as lt
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from tests.test_574_blueprint_support import _setup
from tests.test_596_lwt_trim_forecast import _inp

ON = {"compressor_rps_threshold": 3, "heating_system": "underfloor", "lwt_trim_forecast": "advise"}


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    bs._cache.clear()


def _eid(hass: HomeAssistant, entry: MockConfigEntry, key: str) -> str:
    reg = er.async_get(hass)
    return next(e.entity_id for e in er.async_entries_for_config_entry(reg, entry.entry_id)
                if e.translation_key == key)


async def _refresh(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()


async def _report(hass: HomeAssistant, **data: Any) -> dict[str, Any]:
    base = {"automation": "automation.trim", "blueprint": "damped_lwt_comfort_trim", "version": "1.1.0",
            "kind": "step", "entity": "number.hp_offset", "old": 0, "new": 1, "target": 21.5}
    base.update(data)
    return await hass.services.async_call(DOMAIN, "report_action", base, blocking=True, return_response=True)


async def test_off_by_default_and_hidden_from_the_trim(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    st = hass.states.get(_eid(hass, entry, "recommended_lwt_trim"))
    assert st.state == "unknown" and st.attributes["reason_unknown"] == "disabled"
    assert st.attributes["enabled"] is False and st.attributes["unit_of_measurement"] == "K"
    assert getattr(entry.runtime_data, "_lwt_trim_state", None) is None      # nothing computed
    emap = bs.entity_map(hass, entry.entry_id)["sensor"]
    # shadow mode: the comfort trim blueprint reads ``recommended_lwt_trim``
    assert "recommended_lwt_trim" not in emap and emap["recommended_lwt_trim_shadow"] == st.entity_id


async def test_advise_with_live_inputs_says_why_it_waits(hass: HomeAssistant) -> None:
    entry = await _setup(hass, ON)
    c = entry.runtime_data
    adv = c.lwt_trim_advice
    assert adv["enabled"] is True and adv["state"] is None
    assert adv["reason_unknown"] in lt.REASONS
    await _report(hass, automation="automation.guard", blueprint="mild_weather_turnover_guard",
                  kind="hold", target=19)                     # another role: not its target
    await _report(hass)                                       # the trim's own target wins
    inp = c._lwt_trim_inputs(time.time())
    assert inp["target_c"] == 21.5 and inp["heating_system"] == "underfloor"
    assert inp["lat"] == hass.config.latitude and inp["fit"] == (c._heat_loss or {})


async def test_value_shadow_log_control_sensor_and_diagnostics(hass: HomeAssistant) -> None:
    entry = await _setup(hass, ON)
    c = entry.runtime_data
    now = time.time()
    cold = _inp(now, temp=lambda i: 3.0 - 0.8 * i, room_c=21.0, target_c=21.0)
    with patch.object(type(c), "_lwt_trim_inputs", lambda self, t: cold):
        # the setup already evaluated; #623: the room settled for 15 min
        c._lwt_trim_state = {**lt.new_state(), "room_hist": [[now - i * lt.EVAL_S, 21.0] for i in (3, 2, 1)]}
        assert c.lwt_trim_advice["state"] is None                # first pass
        c._lwt_trim_state["eval_ts"] = 0.0
        adv = c.lwt_trim_advice
        assert adv["state"] >= 1 and adv["drivers"]["cold_ahead"] > 0 and adv["shadow"] is True
        await _refresh(hass, entry)
        st = hass.states.get(_eid(hass, entry, "recommended_lwt_trim"))
        assert int(st.state) == adv["state"] and st.attributes["window_h"] == 6.0
        # the trim steps up as the advice says, then down against it
        await _report(hass, old=0, new=1)
        await _report(hass, old=1, new=0)
        await _report(hass, kind="hold", old=0, new=0)            # not a step: not logged
        await _report(hass, automation="automation.guard", blueprint="mild_weather_turnover_guard",
                      kind="hold", old="Off", new="On")           # another blueprint: no advice on it
        tracker = control.tracker_of(c)
        rows = tracker.state["shadow"]
        assert [(r["old"], r["new"], r["advice"]) for r in rows] == [(0, 1, adv["state"]), (1, 0, adv["state"])]
        assert rows[0]["err"] == 0.0
        await _refresh(hass, entry)
        ctl = hass.states.get(_eid(hass, entry, "control")).attributes
        assert ctl["controllers"]["automation.trim"]["advice"]["state"] == adv["state"]
        assert "advice" not in ctl["controllers"]["automation.guard"]
        assert ctl["shadow"]["agree"] == 1 and ctl["shadow"]["disagree"] == 1
        diag = await dg.async_get_config_entry_diagnostics(hass, entry)
        sec = diag["lwt_trim_forecast"]
        assert sec["advice"]["state"] == adv["state"] and sec["shadow_rows"] == 2
        assert sec["shadow_7d"]["steps"] == 2


async def test_room_error_from_live_values_when_the_advice_has_none(hass: HomeAssistant) -> None:
    entry = await _setup(hass, ON)
    c = entry.runtime_data
    tracker = control.tracker_of(c)
    with (patch.object(type(c), "lwt_trim_advice", {"enabled": True, "state": None, "room_error_k": None}),
          patch.object(bs, "live_flags", lambda s, cc: {"room_c": 21.0})):
        await _report(hass, old=0, new=1, target=21.5)
    assert tracker.state["shadow"][-1]["err"] == 0.5 and tracker.state["shadow"][-1]["advice"] is None
    with patch.object(type(c), "lwt_trim_advice", "not a dict"):
        await _report(hass, old=1, new=2)
    assert len(tracker.state["shadow"]) == 1                     # off: nothing logged


async def test_a_failing_input_never_raises(hass: HomeAssistant) -> None:
    entry = await _setup(hass, ON)
    c = entry.runtime_data

    def boom(self: Any, t: float) -> dict[str, Any]:
        raise ValueError("bad")

    c._lwt_trim_state = lt.new_state()                            # the setup already evaluated
    with patch.object(type(c), "_lwt_trim_inputs", boom):
        adv = c.lwt_trim_advice
    assert adv["state"] is None and c._lwt_trim_state["eval_ts"] > 0


async def test_inputs_without_a_snapshot(hass: HomeAssistant) -> None:
    entry = await _setup(hass, ON)
    c = entry.runtime_data
    with patch.object(c, "data", None):
        inp = c._lwt_trim_inputs(time.time())
    assert inp["source_stale"] is True and inp["room_c"] is None
    assert inp["outdoor_c"] is None and inp["outdoor_source"] is None   # no sensor, no forecast


async def test_no_outdoor_sensor_falls_back_to_the_forecast(hass: HomeAssistant) -> None:
    entry = await _setup(hass, ON)
    c = entry.runtime_data
    now = time.time()
    c._weather = {"entity": "weather.x", "ts": now, "ok_ts": now,
                  "rows": [{"ts": now - 1800 + i * 3600, "t": 2.0 + i, "cloud": None} for i in range(8)]}
    with patch.object(c, "data", None):
        inp = c._lwt_trim_inputs(now)
    assert inp["outdoor_source"] == "forecast" and inp["outdoor_c"] == pytest.approx(2.5)
    assert inp["weather"]["shift_k"] == 0.0                           # nothing to align with
    res = lt.compute({**inp, "fit": {"published": True, "ua_w_k": 200.0}, "room_c": 21.0,
                      "target_c": 21.0, "lwt_c": 30.0}, now)
    assert res["outdoor_source"] == "forecast"


async def test_the_card_switches_it_on(hass: HomeAssistant) -> None:
    assert "lwt_trim_forecast" in card_setup.CARDS["efficiency"]["fields"]
    assert card_setup.clean(hass, "efficiency", {"lwt_trim_forecast": "advise"}) == {"lwt_trim_forecast": "advise"}
    assert card_setup.clean(hass, "efficiency", {"lwt_trim_forecast": "follow"}) == {"lwt_trim_forecast": "follow"}  # PR 2
    with pytest.raises(ServiceValidationError):
        card_setup.clean(hass, "efficiency", {"lwt_trim_forecast": "always"})
    entry = await _setup(hass)
    res = await hass.services.async_call(DOMAIN, "get_card_setup", {"card": "efficiency", "entry_id": entry.entry_id},
                                         blocking=True, return_response=True)
    f = next(x for x in res["fields"] if x["key"] == "lwt_trim_forecast")
    assert f["kind"] == "select" and f["value"] == "off" and f["options"] == ["off", "advise", "follow"]
    assert f["choices"]["advise"].startswith("Advise")


def test_shadow_log_pure() -> None:
    st = ct.new_state()
    assert ct.record_shadow(st, now=0.0, old=1, new=1, advice=1, room_error_k=0) is None
    assert ct.record_shadow(st, now=0.0, old=None, new=1, advice=1, room_error_k=0) is None
    for i in range(ct.SHADOW_MAX + 5):
        ct.record_shadow(st, now=float(i), old=0, new=1, advice=1, room_error_k=None)
    assert len(st["shadow"]) == ct.SHADOW_MAX
    ct.record_shadow(st, now=ct.SHADOW_KEEP_S + 1000.0, old=0, new=-1, advice=-1, room_error_k=-0.4)
    assert len(st["shadow"]) == 1                                     # 14 days kept
    now = ct.SHADOW_KEEP_S + 1000.0
    st["shadow"] += [{"ts": now, "old": 0, "new": 1, "advice": 0, "err": 0.2},
                     {"ts": now, "old": 0, "new": 1, "advice": None, "err": None},
                     {"ts": now, "old": None, "new": 1, "advice": 1, "err": 0.1},
                     "junk", {"ts": 0.0, "old": 0, "new": 1, "advice": 1}]
    s = ct.shadow_summary(st, now)
    # PR 2: "followed" counts the steps a following trim took from the advice (none here)
    assert s == {"steps": 3, "followed": 0, "agree": 1, "agree_err_k": -0.4, "disagree": 1, "disagree_err_k": 0.2,
                 "no_advice": 1, "no_advice_err_k": None}
    assert ct.normalize({"shadow": [{"ts": 1}, "x"]})["shadow"] == [{"ts": 1}]


def test_shadow_agree_is_by_direction() -> None:
    """prod-1 (v1.37.0): offset -3 -> -2 with advice -2 counted as agree
    (the step reached -2), while the advice asked for 2 K less water."""
    st = ct.new_state()
    ct.record_shadow(st, now=10.0, old=-3, new=-2, advice=-2, room_error_k=-0.55)
    ct.record_shadow(st, now=11.0, old=-2, new=-3, advice=-1, room_error_k=-0.5)
    s = ct.shadow_summary(st, 12.0)
    assert (s["agree"], s["disagree"]) == (1, 1) and s["disagree_err_k"] == -0.55
