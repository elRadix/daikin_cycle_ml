"""LWT shadow evidence goes from observed HA settings to the Control card only."""

from __future__ import annotations

import json
import subprocess
import time
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from custom_components.daikin_cycle_ml import blueprint_support, control
from custom_components.daikin_cycle_ml.engine import trim_arrival_shadow as shadow
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers.event import async_track_state_change_event
from tests.test_efficiency_native_card import FRONT

ENTITY = "number.hp_offset"
AUTO = "automation.comfort_trim"
STEP = {"blueprint": shadow.TRIM, "automation": AUTO, "kind": "step", "entity": ENTITY, "old": 0.0, "new": 1.0}


@pytest.mark.parametrize(("eid", "value", "expected"), [
    (ENTITY, 1, 1.0), (ENTITY, True, None), (ENTITY, object(), None), (ENTITY, float("nan"), None),
    ("climate.hp", "heat/-1", -1.0), ("climate.hp", "cool/-1", None), ("climate.hp", 1, None),
    ("switch.hp", "1", None),
])
def test_offset_target_never_guesses_an_absolute_or_cooling_adjustment(eid, value, expected):
    assert shadow.target(eid, value) == expected


def test_observation_matching_and_bounded_ephemeral_storage():
    rows = {}
    for i in range(50):
        shadow.observe(rows, at=100, entity=f"number.x{i}", old="0", new="1", context="a", parent=None, user=False)
    assert len(rows) == shadow.MAX_OBSERVATIONS
    assert "number.x0" not in rows
    for changes in ({"user": True}, {"old": None}, {"new": "unavailable"}, {"old": 1}, {"context": None}):
        rows = {}
        cfg = {"at": 100, "entity": ENTITY, "old": 0, "new": 1, "context": "a", "parent": None, "user": False}
        shadow.observe(rows, **(cfg | changes))
        assert rows == {}


def _evidence(**kw):
    baseline = dict(now=220, obs=shadow.Observation(100, ENTITY, "event", "report", 0, 1),
                    current=1, snapshot=shadow.Snapshot(180, (1.2, 1.4), object()),
                    last=STEP | {"ts": 95, "context_id": "report"}, other_reports=[], lag_h=3.0)
    return shadow.evidence(**(baseline | kw))


def test_target_readback_and_room_response_are_separate_values():
    result = _evidence()
    assert result == {"basis": "modeled_read_only", "target_observed_in_ha_ts": 100,
                      "as_of_ts": 180, "arriving_kw": [1.2, 1.4], "reported_response_lag_h": 3.0}
    assert _evidence(lag_h="unknown")["reported_response_lag_h"] is None
    assert _evidence(lag_h=10)["reported_response_lag_h"] is None
    assert _evidence(lag_h=0)["reported_response_lag_h"] is None


@pytest.mark.parametrize("changes", [
    {"current": 0}, {"now": 2000},
    {"snapshot": shadow.Snapshot(50, (1.2, 1.4), object())},
    {"snapshot": shadow.Snapshot(500, (1.2, 1.4), object())},
    {"snapshot": shadow.Snapshot(180, (1.4, 1.2), object())},
    {"snapshot": shadow.Snapshot(180, (0.0, .04), object())},
    {"snapshot": shadow.Snapshot(180, (-1.0, 2.0), object())},
    {"snapshot": shadow.Snapshot(180, (1.0, float("inf")), object())},
    {"obs": shadow.Observation(-30000, ENTITY, "event", "report", 0, 1),
     "last": STEP | {"ts": -30000, "context_id": "report"}},
    {"last": STEP | {"kind": "refresh", "ts": 95, "context_id": "report"}},
    {"last": STEP | {"blueprint": "other", "ts": 95, "context_id": "report"}},
    {"last": STEP | {"entity": "number.other", "ts": 95, "context_id": "report"}},
    {"last": STEP | {"ts": 95}},
    {"last": STEP | {"ts": 95, "context_id": "outside"}},
    {"last": STEP | {"ts": None, "context_id": "report"}},
    {"last": STEP | {"ts": -500, "context_id": "report"}},
    {"last": STEP | {"ts": 95, "context_id": "report", "old": 2}},
    {"last": STEP | {"ts": 95, "context_id": "report", "new": 2}},
    {"other_reports": [STEP | {"ts": 95, "context_id": "report"}]},
])
def test_invalid_or_ambiguous_evidence_is_suppressed(changes):
    assert _evidence(**changes) is None


RENDER = r"""
const fs = require('fs'), vm = require('vm');
const spec = JSON.parse(fs.readFileSync(0,'utf8'));
const W = { DaikinEfficiencyCardParts: { data: { esc: String } } };
const at = spec.summary.controllers['automation.comfort_trim'].heat_arrival_shadow.as_of_ts;
const ctx = vm.createContext({window:W, Date:class extends Date { static now() { return at * 1000 + 100; } }, Intl});
const T = W.DaikinEfficiencyCardParts;
for (const f of spec.files) vm.runInContext(fs.readFileSync(f,'utf8'), ctx);
const fmt = {fill:(s,a)=>s.replace(/\{(\w+)\}/g, (_,k)=>a[k]),
             n1:x=>String(x), time:()=>"12:34"};
const c = { a: spec.summary, lang: spec.lang, names: {}, edit: {} };
const m = { ctl:c, lang:spec.lang };
const html = T.control.render(m, {}, fmt, {});
process.stdout.write(html);
"""


@pytest.mark.asyncio
async def test_real_ha_target_event_to_localized_control_card_without_changing_actions(hass: HomeAssistant):
    basis = (("sensor.room", "sensor.out"), "sensor.thermal", 100, 50, 10, 0, "underfloor")
    obs_conf = {AUTO: {"enabled": True, "blueprint": shadow.TRIM, "target": ENTITY,
                       "target_unique_entry": "entry_a"}}
    coord = SimpleNamespace(options={"outdoor_sensor": "sensor.out", "heating_system": "underfloor"}, indoor_temp_entity="sensor.room",
                            _heat_arrival_basis=basis,
                            _trim_arrival_snapshot=None, data=SimpleNamespace(mode="heating"))
    tracker = control.ControlTracker(hass, coord, "entry_a")
    tracker.state["entity_roles"] = {ENTITY: "lwt_offset"}
    tracker._watched = frozenset({ENTITY})
    with patch.object(tracker, "_instances", return_value=obs_conf), patch.object(tracker, "_save"), \
            patch.object(tracker, "refresh_watch"), \
            patch.object(blueprint_support, "live_flags", return_value={"defrost": False}), \
            patch("custom_components.daikin_cycle_ml.heat_arrival_tracker.paired_entities", return_value=basis[0]), \
            patch("custom_components.daikin_cycle_ml.heat_arrival_tracker.sources_fresh", return_value=True):
        unsub_state = async_track_state_change_event(hass, [ENTITY], tracker._on_state)
        unsub_call = hass.bus.async_listen(EVENT_CALL_SERVICE, tracker._on_call, event_filter=tracker._call_filter)
        hass.states.async_set(ENTITY, "0")
        ctx = Context()
        tracker.report(STEP, ctx)
        await hass.async_block_till_done()
        assert "heat_arrival_shadow" not in tracker.summary()["controllers"][AUTO]
        hass.states.async_set(ENTITY, "1", context=Context(parent_id=ctx.id))
        await hass.async_block_till_done()

        now = time.time()
        coord._trim_arrival_snapshot = shadow.Snapshot(now, (1.0, 1.4), basis)
        summary = tracker.summary()
        hint = summary["controllers"][AUTO]["heat_arrival_shadow"]
        assert hint["arriving_kw"] == [1.0, 1.4]
        coord._trim_arrival_snapshot = None
        without_shadow = tracker.summary()
        assert summary["controllers"][AUTO]["response"] == without_shadow["controllers"][AUTO]["response"]
        assert summary["advice"] == without_shadow["advice"]
        coord._trim_arrival_snapshot = shadow.Snapshot(now, (1.0, 1.4), basis)
        for lang, label in {"en": "Read-only", "nl": "Alleen ter informatie", "fr": "Lecture seule", "it": "Sola lettura"}.items():
            files = [str(FRONT / f) for f in ("dcm-efficiency-ctltext.js", "dcm-efficiency-ui.js", "dcm-efficiency-control.js")]
            out = subprocess.run(["node", "-e", RENDER], input=json.dumps({"files": files, "summary": summary, "lang": lang}),
                                 capture_output=True, text=True, check=True, timeout=15).stdout
            assert 'data-trim-arrival-shadow="1"' in out and label in out and "12:34" in out

        real_snapshot = coord._trim_arrival_snapshot
        coord._trim_arrival_snapshot = shadow.Snapshot(now - 2000, (1.0, 1.4), basis)
        assert "heat_arrival_shadow" not in tracker.summary()["controllers"][AUTO]
        for invalid_basis in (None, (), (("sensor.other", "sensor.out"),)):
            coord._trim_arrival_snapshot = replace(real_snapshot, basis=invalid_basis)
            assert "heat_arrival_shadow" not in tracker.summary()["controllers"][AUTO]
        coord._trim_arrival_snapshot = real_snapshot
        coord.options["heating_system"] = "radiators"
        assert "heat_arrival_shadow" not in tracker.summary()["controllers"][AUTO]
        coord.options["heating_system"] = "underfloor"
        obs_conf[AUTO]["target_unique_entry"] = "entry_b"
        assert "heat_arrival_shadow" not in tracker.summary()["controllers"][AUTO]
        obs_conf[AUTO]["target_unique_entry"] = "entry_a"
        with patch.object(blueprint_support, "live_flags", return_value={"defrost": True}):
            assert "heat_arrival_shadow" not in tracker.summary()["controllers"][AUTO]
        obs = tracker._trim_observations[ENTITY]
        tracker._trim_observations[ENTITY] = replace(obs, context="superseded")
        assert "heat_arrival_shadow" not in tracker.summary()["controllers"][AUTO]
        tracker._trim_observations[ENTITY] = obs

        restarted = control.ControlTracker(hass, coord, "entry_a")
        restarted.state = tracker.state.copy()
        with patch.object(restarted, "_instances", return_value=obs_conf):
            assert "heat_arrival_shadow" not in restarted.summary()["controllers"][AUTO]

        called = []
        hass.services.async_register("number", "set_value", lambda call: called.append(call.data))
        await hass.services.async_call("number", "set_value", {"entity_id": ENTITY, "value": 1}, blocking=True)
        assert called == [{"entity_id": ENTITY, "value": 1}]
        await hass.async_block_till_done()
        assert "heat_arrival_shadow" not in tracker.summary()["controllers"][AUTO]
        assert hass.states.get(ENTITY).state == "1"
        unsub_state()
        unsub_call()
