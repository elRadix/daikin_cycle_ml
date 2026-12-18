"""Automatic local room holdout never credits an unexecuted plan."""

from __future__ import annotations

import datetime as dt

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.daikin_cycle_ml import planner_coast_tracker as tracker
from custom_components.daikin_cycle_ml.engine import planner_coast_evidence as eng
from custom_components.daikin_cycle_ml.engine.heat_arrival_evidence import Run, Trace
from custom_components.daikin_cycle_ml.heat_arrival_tracker import PlanStart

NOW = 2_000_000.0
ROOM, OUT, THERMAL = "sensor.room", "sensor.out", "sensor.entry_a_heat"
FIT = {"published": True, "ua_w_k": 160.0, "gains_w": 200.0, "t_out_range": [-2, 8]}
COOL = {"published": True, "capacity_kwh_k": 9.0}
BASIS = ((ROOM, OUT), THERMAL, 160.0, 200.0, 9.0, NOW - 7200, "underfloor")
WARM = PlanStart(20.0, 2.0, (1.0, 2.0), 6.0)


def _project(**kw):
    d = dict(now=NOW, emitter="underfloor", room_c=20.0, delay_h=2.0, pending_kw=(1.0, 2.0),
             outside_c=3.0, weather_at=NOW - 30, fit=FIT, cooldown=COOL)
    return eng.project(**(d | kw))


def test_same_issue_weather_gives_distinct_coast_models_without_assuming_heat():
    probe = _project()
    assert probe is not None
    assert probe.end == NOW + eng.HORIZON_S
    assert probe.immediate_c < probe.delayed_lo_c < probe.delayed_hi_c
    assert probe.immediate_c == pytest.approx(20 + (0.2 - .16 * 17) / 18)


@pytest.mark.parametrize("changes", [
    {"emitter": "mixed"}, {"emitter": "unknown"}, {"weather_at": NOW + 1}, {"weather_at": NOW - 10801},
    {"fit": {"published": False}}, {"fit": FIT | {"scatter": True}}, {"cooldown": {"published": False}},
    {"fit": FIT | {"t_out_range": None}}, {"fit": FIT | {"t_out_range": [1]}},
    {"fit": FIT | {"t_out_range": [-100, 8]}}, {"fit": FIT | {"t_out_range": [6, 2]}},
    {"outside_c": 9}, {"room_c": float("nan")}, {"fit": FIT | {"ua_w_k": 0.0}},
    {"cooldown": COOL | {"capacity_kwh_k": 0.0}}, {"fit": FIT | {"gains_w": None}},
    {"delay_h": 0.0}, {"pending_kw": (-1.0, 2.0)}, {"pending_kw": (2.0, 1.0)},
])
def test_probe_primary_forecast_stays_untouched_on_unsupported_inputs(changes):
    assert _project(**changes) is None


def _traces(probe):
    room = Trace.from_rows([(probe.end - 30, 20.0), (probe.end + 30, 20.0)])
    heat = Trace.from_rows([(t, 0.0) for t in range(int(probe.at) - 30, int(probe.end) + 180, 120)])
    return room, heat


def test_scored_export_retains_errors_and_counts_but_not_raw_temperatures_or_times():
    probe = _project()
    room, heat = _traces(probe)
    scored = eng.score(probe, room, heat)
    assert scored.keys() == {"at", "emitter", "status", "immediate_abs_k", "delayed_abs_k", "covered",
                             "immediate_error_k", "delayed_error_k"}
    assert scored["status"] == "scored"
    summary = eng.summary([scored, eng.withheld(probe, "overlapping_run")])
    assert summary["scored"] == 1 and summary["resolved_origins"] == 2
    assert summary["withheld"] == {"overlapping_run": 1}
    assert summary["scored_by_emitter"] == {"underfloor": 1}
    assert summary["delayed_mae_k"] < summary["immediate_mae_k"]
    assert summary["delayed_interval_coverage"] == float(scored["covered"])
    assert "at" not in summary and "room_c" not in summary
    assert eng.summary([])["delayed_mae_k"] is None


def test_not_zero_without_both_recorder_brackets_and_contiguous_measured_values():
    probe = _project()
    room, heat = _traces(probe)
    assert heat.ts[0] < probe.at and heat.ts[-1] > probe.end
    cases = (
        Trace.from_rows([]), Trace(heat.ts[1:], heat.val[1:]), Trace(heat.ts[:-1], heat.val[:-1]),
        Trace(heat.ts[:-1] + (probe.end + 400,), heat.val),
        Trace(heat.ts, heat.val[:-1] + (None,)),
        Trace(heat.ts, heat.val[:-1] + (1.0,)),
        Trace(heat.ts, heat.val[:3] + (None,) + heat.val[4:]),
        Trace(heat.ts, heat.val[:3] + (1.0,) + heat.val[4:]),
        Trace(heat.ts[:2] + heat.ts[6:], heat.val[:2] + heat.val[6:]),
    )
    for bad in cases:
        assert eng.score(probe, room, bad)["status"] == "no_zero_heat_evidence"
    for bad in (Trace.from_rows([]), Trace.from_rows([(probe.end + 30, 20)]),
                Trace.from_rows([(probe.end - 30, 20), (probe.end + 30, 99)])):
        assert eng.score(probe, bad, heat)["status"] == "no_room_endpoint"


def test_retention_and_stored_rows_never_leak_fields():
    p = _project()
    one = eng.withheld(p, "overlapping_run")
    assert eng.compact({}, NOW) == []
    malformed = [1, {}, one | {"at": NOW + 1}, one | {"emitter": []}, one | {"emitter": "other"},
                 one | {"status": []}, one | {"status": "future_model"}, one | {"status": "scored"},
                 one | {"status": "scored", "immediate_abs_k": 1.0, "delayed_abs_k": 2.0},
                 one | {"at": NOW - eng.KEEP_S - 1}]
    assert eng.compact(malformed, NOW) == []
    raw = [one | {"at": NOW - i, "entity_id": ROOM} for i in range(120)]
    assert len(eng.compact(raw, NOW)) == eng.MAX_ROWS
    assert all("entity_id" not in x for x in eng.compact(raw, NOW))
    assert eng.compact([one, one], NOW) == [one]


def _coord():
    return SimpleNamespace(
        options={tracker.CONF_HEATING_SYSTEM: "underfloor", tracker.arrival.CONF_OUTDOOR_SENSOR: OUT},
        indoor_temp_entity=ROOM, _heat_arrival_basis=BASIS, entry=SimpleNamespace(entry_id="entry_a"),
        heat_loss=FIT, house_cooldown=COOL,
        db=SimpleNamespace(async_get_model_state=AsyncMock(return_value=[]), async_set_model_state=AsyncMock()),
    )


@pytest.fixture
def env(monkeypatch):
    reg = MagicMock()
    reg.async_get_entity_id.return_value = THERMAL
    monkeypatch.setattr(tracker.er, "async_get", lambda _h: reg)
    hass = SimpleNamespace(config=SimpleNamespace(components={"recorder"}))
    return hass, _coord(), reg


def _state(ts, val, **attrs):
    return SimpleNamespace(last_updated=dt.datetime.fromtimestamp(ts, dt.UTC), state=str(val), attributes=attrs)


def _records(probe):
    r, h = _traces(probe)
    room = [_state(t, v, unit_of_measurement="°C") for t, v in zip(r.ts, r.val, strict=True)]
    thermal = [_state(t, v, heat_arrival_sample=[int(t) // tracker.arrival.OBSERVATION_SLOT_S, v])
               for t, v in zip(h.ts, h.val, strict=True)]
    return {ROOM: room, THERMAL: thermal}


async def _update(hass, coord, *, now=NOW, start=WARM, basis=BASIS, outside=3.0):
    await tracker.async_update(hass, coord, object(), now=now, forecast_window=lambda _start, _end: outside, weather={"ok_ts": now - 20},
                               start=start, basis=basis)


@pytest.mark.asyncio
async def test_auto_capture_scores_later_without_raw_persistence_or_an_outside_service(env, monkeypatch):
    hass, coord, reg = env
    hist = AsyncMock(return_value=_records(_project()))
    runs = AsyncMock(return_value=[])
    monkeypatch.setattr(tracker.arrival, "_history", hist)
    monkeypatch.setattr(tracker.arrival, "_runs", runs)
    await _update(hass, coord)
    reg.async_get_entity_id.assert_called_with("sensor", tracker.DOMAIN, f"{tracker.DOMAIN}_entry_a_thermal_power_live")
    hist.assert_not_called()
    marker = coord.db.async_set_model_state.await_args.args[1]
    assert marker == [{"at": NOW, "emitter": "underfloor", "status": "interrupted"}]
    assert tracker.diagnostics(coord, NOW)["resolved_origins"] == 0
    await _update(hass, coord, now=NOW + 1800)
    hist.assert_not_called()  # Wait for the right bracket to be recorded.
    await _update(hass, coord, now=NOW + 2150)
    assert hist.await_args.args[1] == [ROOM, THERMAL]
    assert coord._planner_coast_session.pending is None  # cadence prevents double counting
    key, rows = coord.db.async_set_model_state.await_args.args
    assert key == tracker.STATE_KEY and rows[0]["status"] == "scored"
    assert not {ROOM, THERMAL} & rows[0].keys()
    assert tracker.diagnostics(coord, NOW + 2150)["scored"] == 1
    assert tracker.diagnostics(coord, NOW + eng.KEEP_S + 1)["scored"] == 0
    await _update(hass, coord, now=NOW + 3600, outside=15.0)
    assert coord._planner_coast_session.pending is None  # no new out-of-range model
    await _update(hass, coord, now=NOW + 3601, start=None)
    assert coord._planner_coast_session.pending is None


@pytest.mark.asyncio
@pytest.mark.parametrize(("damage", "reason"), [
    ("overlap", "overlapping_run"), ("scope", "scope_changed"), ("expired", "expired"), ("db", "history_unavailable"),
])
async def test_pending_origin_is_withheld_after_phase_or_scope_loss(env, monkeypatch, damage, reason):
    hass, coord, _ = env
    now = NOW + 2150
    await _update(hass, coord)
    runs = AsyncMock(return_value=[Run(NOW, now, True)] if damage == "overlap" else [])
    hist = AsyncMock(side_effect=RuntimeError("recorder outage"))
    if damage == "scope":
        coord.indoor_temp_entity = "sensor.other"
    if damage == "expired":
        now += 4 * 3600
    monkeypatch.setattr(tracker.arrival, "_runs", runs)
    monkeypatch.setattr(tracker.arrival, "_history", hist)
    await _update(hass, coord, now=now, start=None)
    assert tracker.diagnostics(coord, now)["withheld"] == {reason: 1}


@pytest.mark.asyncio
async def test_restart_discards_pending_and_keeps_only_finalized_anonymous_errors(env, monkeypatch):
    hass, coord, _ = env
    await _update(hass, coord)
    assert coord._planner_coast_session.pending is not None
    restarted = _coord()
    restarted.db.async_get_model_state.return_value = [eng.withheld(_project(), "overlapping_run")]
    hist = AsyncMock()
    monkeypatch.setattr(tracker.arrival, "_history", hist)
    await _update(hass, restarted, now=NOW + 2150, start=None)
    hist.assert_not_called()
    assert restarted._planner_coast_session.pending is None
    assert tracker.diagnostics(restarted, NOW + 2150)["withheld"] == {"overlapping_run": 1}


@pytest.mark.asyncio
async def test_no_new_scope_or_write_for_unsupported_inputs_or_storage_outage(env):
    hass, coord, reg = env
    for change in (
        {"is_hybrid": True}, {"options": {tracker.CONF_HEATING_SYSTEM: "mixed", tracker.arrival.CONF_OUTDOOR_SENSOR: OUT}},
        {"entry": None},
    ):
        other = _coord()
        vars(other).update(change)
        await _update(hass, other)
        assert other._planner_coast_session.pending is None
    reg.async_get_entity_id.return_value = None
    await _update(hass, coord)
    assert coord._planner_coast_session.pending is None
    reg.async_get_entity_id.return_value = THERMAL
    await _update(hass, coord, basis=None)
    await _update(hass, coord, basis=((*BASIS[0], "unused"),))
    await _update(hass, coord, basis=(*BASIS[:-1], "radiators"))
    await _update(hass, coord, basis=tuple([*BASIS]))  # stale identity, despite equal contents
    assert coord._planner_coast_session.pending is None
    broken = _coord()
    broken.db.async_get_model_state.side_effect = RuntimeError("store unavailable")
    await _update(hass, broken)
    assert tracker.diagnostics(broken, NOW) is None and broken._planner_coast_session.pending is None

async def test_restart_counts_missing_outcome_once_without_reissuing_or_leaking_identity(env):
    hass, coord, _ = env
    await _update(hass, coord)
    restarted = _coord()
    restarted.db.async_get_model_state.return_value = coord.db.async_set_model_state.await_args.args[1]
    await _update(hass, restarted, now=NOW+120)
    assert restarted._planner_coast_session.pending is None
    await _update(hass, restarted, now=NOW+3600, outside=20)
    details = tracker.diagnostics(restarted, NOW+3600)["by_emitter"]["underfloor"]
    assert details == {"requested_s": 3600, "available_s": 1800, "paired_s": 0,
                       "excluded_s": {"interrupted": 1800, "forecast_unavailable": 1800}}
    assert ROOM not in str(details)


async def test_temporary_binding_change_invalidates_pending_even_if_restored(env):
    hass, coord, _ = env
    await _update(hass, coord)
    coord.indoor_temp_entity = "sensor.other"
    await _update(hass, coord, now=NOW+100)
    coord.indoor_temp_entity = ROOM
    await _update(hass, coord, now=NOW+2200)
    assert tracker.diagnostics(coord, NOW+2200)["withheld"] == {"scope_changed": 1}


def test_legacy_rows_have_no_signed_bias():
    row = {"at": NOW, "emitter": "radiators", "status": "scored", "immediate_abs_k": .5,
           "delayed_abs_k": .25, "covered": False}
    summary = eng.summary(eng.compact([row], NOW))
    assert summary["signed_pairs"] == 0 and summary["delayed_bias_k"] is None
