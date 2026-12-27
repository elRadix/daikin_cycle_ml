"""Offline Home Assistant-day activity replay for an explicitly mapped hybrid."""
import json
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml import coordinator, sensor
from custom_components.daikin_cycle_ml.engine import hybrid_activity, p1p2
from custom_components.daikin_cycle_ml.storage.db import CycleDB


def _load():
    path = Path(__file__).parent / "fixtures/p1p2/template_evlq08cv3_hybrid.json"
    return json.loads(path.read_text())


def _mapping(fixture):
    return {role: specification["entity"] for role, specification in fixture["signals"].items()}


def _resolve(fixture, mapping, overrides):
    return p1p2.resolve(mapping, lambda entity_id: next(
        overrides.get(role, item["state"]) for role, item in fixture["signals"].items()
        if item["entity"] == entity_id
    ))


def _coordinator(hass, db=None, model="EVLQ08CV3"):
    c = coordinator.DaikinCycleMLCoordinator.__new__(coordinator.DaikinCycleMLCoordinator)
    c.hass = hass
    c.db = db
    c._daily_summary_recent = {"state": 1}
    c._source_resolution = {}
    c.entry = SimpleNamespace(data={"model": model})
    return c


def _states(report):
    return SimpleNamespace(get=lambda _id: SimpleNamespace(last_reported=datetime.fromisoformat(report)))


def test_published_fixture_uses_explicit_signals_and_exclusive_intervals():
    fixture = _load()
    mapping = _mapping(fixture)
    acc = hybrid_activity.Activity("2026-02-01", "UTC", hybrid_activity.source_key(mapping))
    tick = datetime.fromisoformat(fixture["base_time"]).timestamp()
    for phase in fixture["phases"]:
        for _ in range(phase["ticks"]):
            acc.tick(tick, _resolve(fixture, mapping, phase.get("overrides", {})).values)
            tick += fixture["seconds_per_tick"]
    payload = acc.summary()
    assert payload["compressor_starts"] == 1
    assert payload["compressor_s"] == 960
    assert payload["phases"] == {
        "heat_pump_only_s": 840, "combined_s": 30, "boiler_only_s": 60,
        "defrost_s": 210, "unknown_s": 120,
    }
    assert payload["observed_s"] == 1140
    assert sum(payload["phases"].values()) == 1260


@pytest.mark.parametrize("values,result", [
    ({"compressor_on": "ON", "compressor_hz": 0, "gasboiler_active": "ON", "defrost": "OFF"}, (None, "unknown_s")),
    ({"compressor_on": "OFF", "gasboiler_active": "OFF", "defrost": "OFF"}, (False, "idle")),
    ({"compressor_hz": 25, "defrost": "ON"}, (True, "defrost_s")),
    ({"pump": "ON", "gas_power": 3500}, (None, "unknown_s")),
    ({"compressor_hz": 0, "gasboiler_active": "ON"}, (False, "unknown_s")),
])
def test_evidence_no_synthesized_off(values, result):
    assert hybrid_activity.evidence(values) == result


@pytest.mark.parametrize("before,after,old_day,new_day,day_hours", [
    ("2026-03-29T21:59:30+00:00", "2026-03-29T22:00:00+00:00", "2026-03-29", "2026-03-30", 23),
    ("2026-10-25T22:59:30+00:00", "2026-10-25T23:00:00+00:00", "2026-10-25", "2026-10-26", 25),
])
async def test_local_day_dst_and_unavailable_bridge(monkeypatch, before, after, old_day, new_day, day_hours):
    fixture = _load()
    mapping = _mapping(fixture)
    hass = SimpleNamespace(config=SimpleNamespace(time_zone="Europe/Amsterdam"), states=_states(before))
    c = _coordinator(hass)
    t0, t1 = datetime.fromisoformat(before).timestamp(), datetime.fromisoformat(after).timestamp()
    monkeypatch.setattr(coordinator.time, "time", lambda: t1)
    day = coordinator._forecast_day(hass, t0)
    assert day.tomorrow - day.today == day_hours * 3600

    off = _resolve(fixture, mapping, {"compressor_on": "off", "compressor_hz": "0"})
    await c._tick_hybrid_activity(off, mapping, t0)
    assert c._hybrid_activity.day == old_day
    on = _resolve(fixture, mapping, {})
    hass.states = _states(after)
    await c._tick_hybrid_activity(on, mapping, t1)
    attr = sensor._attrs_daily_summary_recent(None, c)["hybrid_activity"]
    assert attr["day"] == new_day and attr["compressor_starts"] is None
    assert attr["compressor_s"] is None and attr["observed_s"] == 0
    # The same cached reports become stale: no extra on time is invented.
    await c._tick_hybrid_activity(on, mapping, t1 + 100)
    assert c._hybrid_activity.summary()["phases"]["unknown_s"] == 100
    assert c._hybrid_activity.compressor_s is None


async def test_persistence_never_restores_a_transition():
    fixture = _load()
    mapping = _mapping(fixture)
    on = _resolve(fixture, mapping, {})
    off = _resolve(fixture, mapping, {"compressor_on": "off", "compressor_hz": "0"})
    t = datetime.fromisoformat(fixture["base_time"]).timestamp()
    hass = SimpleNamespace(config=SimpleNamespace(time_zone="UTC"), states=_states(fixture["base_time"]))
    db = SimpleNamespace(async_get_model_state=AsyncMock(return_value=None), async_set_model_state=AsyncMock())
    first = _coordinator(hass, db)
    for i, resolved in enumerate([off, on, on, off]):
        await first._tick_hybrid_activity(resolved, mapping, t + i * 30)
    await first._persist_hybrid_activity(t + 90)
    saved = db.async_set_model_state.await_args.args[1]
    assert (saved["compressor_starts"], saved["compressor_s"]) == (1, 30)
    db.async_get_model_state.return_value = saved

    restarted = _coordinator(hass, db)
    now = t + 300
    hass.states = _states(datetime.fromtimestamp(now).astimezone().isoformat())
    await restarted._tick_hybrid_activity(on, mapping, now)
    payload = restarted._hybrid_activity.summary()
    assert (payload["compressor_starts"], payload["compressor_s"]) == (1, 30)
    assert payload["phases"]["unknown_s"] == saved["phases"]["unknown_s"] + 210
    await restarted._tick_hybrid_activity(on, mapping, now - 1)
    await restarted._tick_hybrid_activity(on, mapping, now)
    assert restarted._hybrid_activity.summary() == payload


async def test_ineligible_install_and_missing_mapped_source_omit_payload():
    fixture = _load()
    mapping = _mapping(fixture)
    t = datetime.fromisoformat(fixture["base_time"]).timestamp()
    for model, source_map in [("EPRA12", mapping), ("EVLQ08CV3", {"pump": mapping["pump"]})]:
        c = _coordinator(SimpleNamespace(), model=model)
        await c._tick_hybrid_activity(p1p2.Resolved(), source_map, t)
        assert "hybrid_activity" not in sensor._attrs_daily_summary_recent(None, c)


def test_unknown_observations_and_untrustworthy_stored_totals():
    source = ("binary_sensor.comp", "", "binary_sensor.boiler", "binary_sensor.defrost")
    acc = hybrid_activity.Activity("2026-02-01", "UTC", source)
    acc.tick(1000, {})
    acc.tick(1030, {})
    assert acc.compressor_s is None and acc.phases["unknown_s"] == 30
    saved = acc.dump()
    restored = hybrid_activity.Activity(acc.day, acc.zone, acc.source)
    for payload in [
        None, {**saved, "v": 2}, {**saved, "phases": {}},
        {**saved, "observed_s": 86_400}, {**saved, "compressor_s": -1},
        {**saved, "compressor_starts": True},
    ]:
        restored.restore(payload, 0, 86_400)
        assert not any(restored.phases.values())
    restored.restore({**saved, "last_ts": 100_000}, 0, 86_400)
    assert restored.phases["unknown_s"] == 30
    assert restored.dump()["last_ts"] is None


async def test_poll_and_save_errors_are_read_only_best_effort(monkeypatch):
    fixture = _load()
    mapping = _mapping(fixture)
    resolved = _resolve(fixture, mapping, {})
    t = datetime.fromisoformat(fixture["base_time"]).timestamp()
    hass = SimpleNamespace(config=SimpleNamespace(time_zone="UTC"), states=_states(fixture["base_time"]))
    db = SimpleNamespace(async_get_model_state=AsyncMock(side_effect=OSError),
                         async_set_model_state=AsyncMock(side_effect=OSError))
    c = _coordinator(hass, db)
    monkeypatch.setattr(coordinator.time, "time", lambda: t + 300)
    await c._tick_hybrid_activity(resolved, mapping, t - 30)
    await c._persist_hybrid_activity()
    db.async_set_model_state.assert_not_awaited()      # #1745: an unread day is not saved over
    db.async_get_model_state = AsyncMock(return_value=None)
    await c._tick_hybrid_activity(resolved, mapping, t)
    await c._tick_hybrid_activity(resolved, mapping, t + 300)
    db.async_set_model_state.assert_awaited_once()
    assert c.daily_summary_recent["hybrid_activity"]["phases"]["unknown_s"] == 300
    await c._persist_hybrid_activity()
    assert db.async_set_model_state.await_count == 2

    # An obsolete day isn't labelled today's, even before the next poll.
    monkeypatch.setattr(coordinator.time, "time", lambda: t + 86400)
    assert "hybrid_activity" not in c.daily_summary_recent


def test_idle_is_observed_but_is_not_an_operating_phase():
    acc = hybrid_activity.Activity("2026-02-01", "UTC", ("comp", "", "boiler", "defrost"))
    inputs = {"compressor_on": "OFF", "gasboiler_active": "OFF", "defrost": "OFF"}
    acc.tick(1000, inputs)
    acc.tick(1030, inputs)
    assert acc.observed_s == 30
    assert not any(acc.phases.values())
    assert acc.compressor_s == acc.compressor_starts == 0


async def test_real_refresh_publishes_measured_activity_and_isolates_failure(hass, freezer, tmp_path, monkeypatch):
    from custom_components.daikin_cycle_ml import async_setup_entry
    from custom_components.daikin_cycle_ml.const import CONF_P1P2_MAP
    from tests.test_512_p1p2_e2e import _entry, _teardown

    fixture = _load()
    freezer.move_to(fixture["base_time"])
    await hass.config.async_set_time_zone("UTC")
    (tmp_path / ".storage").mkdir()
    hass.config.config_dir = str(tmp_path)

    def publish(on):
        for role, signal in fixture["signals"].items():
            value = signal["state"]
            if not on:
                value = {"compressor_on": "off", "compressor_hz": "0", "hp_power": "0",
                         "heat_power": "0", "cop_realtime": "0"}.get(role, value)
            hass.states.async_set(signal["entity"], value, {"unit_of_measurement": signal["unit"]}
                                 if "unit" in signal else {})

    publish(False)
    entry = _entry(hass, "hybrid_activity_995", fixture["model"], {CONF_P1P2_MAP: _mapping(fixture)})
    try:
        assert await async_setup_entry(hass, entry)
        c = entry.runtime_data
        for on in (False, True, True):
            freezer.tick(30)
            publish(on)
            c.async_set_updated_data(await c._async_update_data())
        values = sensor._attrs_daily_summary_recent(c.data, c)["hybrid_activity"]
        assert values["compressor_starts"] == 1 and values["compressor_s"] == 30
        evidence = c._source_resolution["hybrid_phase_evidence"]
        assert evidence["phase"] == "heat_pump_only_s"
        assert evidence["roles"]["gasboiler_active"]["status"] == "fresh"
        assert c.data.state == "running"
        with monkeypatch.context() as m:
            m.setattr(c, "_tick_hybrid_activity", AsyncMock(side_effect=RuntimeError))
            freezer.tick(30)
            publish(True)
            c.async_set_updated_data(await c._async_update_data())
            assert c.data.state == "running" and c.data.errors_total == 0
    finally:
        await _teardown(hass, entry)


async def test_hybrid_save_before_first_observation_is_a_noop():
    db = SimpleNamespace(async_set_model_state=AsyncMock())
    c = _coordinator(SimpleNamespace(), db)
    await c._persist_hybrid_activity()
    db.async_set_model_state.assert_not_awaited()


@pytest.mark.parametrize("stale_role", [None, "gasboiler_active", "defrost"])
async def test_hybrid_phase_reports_age_without_inventing_sessions(hass, stale_role):
    fixture = _load()
    mapping = _mapping(fixture)
    resolved = _resolve(fixture, mapping, {"compressor_on": "on", "compressor_hz": "20",
                                           "gasboiler_active": "off", "defrost": "off",
                                           "op_heating": "on", "op_cooling": "off",
                                           "threeway_valve": "off"})
    now = datetime.fromisoformat(fixture["base_time"]).timestamp()
    c = _coordinator(hass)
    for elapsed in range(0, 181, 30):
        for role, value in resolved.values.items():
            if role == stale_role and elapsed:
                continue
            stamp = now - 120 if role == stale_role else now + elapsed
            hass.states.async_set(mapping[role], str(value).lower(), timestamp=stamp)
        await c._tick_hybrid_activity(resolved, mapping, now + elapsed)
    summary = c._hybrid_activity.summary()
    assert summary["compressor_s"] == 180 and summary["compressor_starts"] == 0
    report = c._source_resolution["hybrid_phase_evidence"]
    assert report["compressor_verified"] and report["poll_ts"] == now + 180
    assert report["roles"]["compressor_hz"] == {
        "status": "fresh", "last_reported_ts": now + 180, "age_s": 0.0,
    }
    if stale_role is None:
        assert report["phase"] == "heat_pump_only_s"
        assert summary["phases"]["heat_pump_only_s"] == 180
        assert summary["sessions"][0]["active"]
        assert summary["sessions"][0]["unknown_start"]
    else:
        assert report["roles"][stale_role] == {
            "status": "stale", "last_reported_ts": now - 120, "age_s": 300.0,
        }
        assert report["phase"] == "unknown_s"
        assert summary["phases"]["unknown_s"] == 180 and summary["sessions"] == []


async def test_hybrid_phase_reports_missing_invalid_and_future_reports(hass):
    now = datetime.fromisoformat(_load()["base_time"]).timestamp()
    mapping = {
        "compressor_hz": "sensor.bridge_speed",
        "gasboiler_active": "binary_sensor.bridge_boiler",
        "defrost": "binary_sensor.bridge_defrost",
        "op_heating": "binary_sensor.bridge_heat",
        "op_cooling": "binary_sensor.bridge_cooling",
    }
    hass.states.async_set(mapping["defrost"], "nonsense", timestamp=now)
    hass.states.async_set(mapping["op_cooling"], "unknown", timestamp=now)
    hass.states.async_set(mapping["gasboiler_active"], "off", timestamp=now + 5)
    resolved = p1p2.Resolved(values={"compressor_hz": 20.0, "gasboiler_active": "OFF"},
                            rejected={"defrost": "invalid"})
    c = _coordinator(hass)
    await c._tick_hybrid_activity(resolved, mapping, now)
    out = c._source_resolution["hybrid_phase_evidence"]
    statuses = {role: row["status"] for role, row in out["roles"].items()}
    assert statuses == {
        "compressor_on": "not_mapped", "compressor_hz": "no_report",
        "gasboiler_active": "future_report", "defrost": "invalid_value",
        "op_heating": "no_value", "op_cooling": "no_value", "threeway_valve": "not_mapped",
    }
    assert not out["compressor_verified"]
    assert out["phase"] == "unknown_s"
    assert out["roles"]["gasboiler_active"]["age_s"] == -5.0
    await c._tick_hybrid_activity(resolved, {"compressor_hz": mapping["compressor_hz"]}, now)
    assert c._hybrid_activity is None
    assert c._source_resolution["hybrid_phase_evidence"]["status"] == "incomplete_or_ambiguous_source"


async def test_dropout_on_auto_keeps_the_day_of_both_sources(tmp_path):
    """#1742: without readings AUTO falls back to its other source, which overwrote the day."""
    db = CycleDB(tmp_path / "hybrid.db")
    await db.async_initialize()
    hass = SimpleNamespace(config=SimpleNamespace(time_zone="UTC"))
    v2, fallback = ("esp-individual", "espaltherma"), ("esp-monolithic", "sensor.althermasensors")
    on = {"compressor_hz": 40, "gasboiler_active": "OFF", "defrost": "OFF", "op_heating": "ON"}
    t = datetime.fromisoformat("2026-02-01T08:00:00+00:00").timestamp()
    try:
        c = _coordinator(hass, db)
        for i in range(9):                                   # 240 s: not saved by the 5-minute rule yet
            await c._record_hybrid_activity(v2, on, t + 30 * i, "demand_proxy")
        before = c._hybrid_activity.summary()
        assert before["compressor_s"] == 240
        for i in range(9, 31):                               # 11 minutes without readings
            await c._record_hybrid_activity(fallback, {}, t + 30 * i, "demand_proxy")
            if i == 20:
                await c._persist_hybrid_activity(t + 30 * i)
                c = _coordinator(hass, db)                   # and a restart in between
        assert c._hybrid_activity.compressor_s is None       # the sources are not mixed
        await c._record_hybrid_activity(v2, on, t + 930, "demand_proxy")
        after = c._hybrid_activity.summary()
        assert (after["compressor_s"], after["observed_s"]) == (240, before["observed_s"])
        assert after["phases"]["unknown_s"] == before["phases"]["unknown_s"] + 690
        await c._persist_hybrid_activity(t + 930)
        saved = await db.async_get_model_state("hybrid_activity_v1")
        assert [row["source"] for row in saved["others"]] == [list(fallback)] and "others" not in saved["others"][0]
        await c._record_hybrid_activity(v2, on, t + 86400, "demand_proxy")
        assert c._hybrid_others == [] and c._hybrid_activity.compressor_s is None      # a new day starts empty
    finally:
        await db.async_close()


async def test_a_busy_database_does_not_empty_the_day():
    hass = SimpleNamespace(config=SimpleNamespace(time_zone="UTC"))
    db = SimpleNamespace(async_get_model_state=AsyncMock(side_effect=OSError("busy")), async_set_model_state=AsyncMock())
    c = _coordinator(hass, db)
    t = datetime.fromisoformat("2026-02-01T08:00:00+00:00").timestamp()
    on = {"compressor_hz": 40, "gasboiler_active": "OFF", "defrost": "OFF", "op_heating": "ON"}
    source = ("esp-individual", "espaltherma")
    saved = hybrid_activity.Activity("2026-02-01", "UTC", source)
    for i in range(3):
        saved.tick(t - 90 + 30 * i, on)
    await c._record_hybrid_activity(source, on, t, "demand_proxy")
    assert c._hybrid_activity is None
    db.async_get_model_state = AsyncMock(return_value=saved.dump())
    await c._record_hybrid_activity(source, on, t + 30, "demand_proxy")
    assert c._hybrid_activity.compressor_s == 60


@pytest.mark.parametrize("failure", ["write", "read", "no_db"])
async def test_live_hybrid_source_switch_retains_already_collected_data(tmp_path, monkeypatch, failure):
    """A transient DB error at source handover must not discard in-memory observations."""
    db = CycleDB(tmp_path / "hybrid.db")
    await db.async_initialize()
    hass = SimpleNamespace(config=SimpleNamespace(time_zone="UTC"))
    c = _coordinator(hass, None if failure == "no_db" else db)
    t = datetime.fromisoformat("2026-02-01T08:00:00+00:00").timestamp()
    v2, fallback = ("esp-individual", "espaltherma"), ("esp-monolithic", "sensor.althermasensors")
    on = {"compressor_hz": 40, "gasboiler_active": "OFF", "defrost": "OFF", "op_heating": "ON"}
    try:
        for i in range(9):
            await c._record_hybrid_activity(v2, on, t + i * 30, "demand_proxy")
        assert c._hybrid_activity.compressor_s == 240
        with monkeypatch.context() as m:
            if failure == "write":
                m.setattr(db, "async_set_model_state", AsyncMock(side_effect=OSError("busy")))
            elif failure == "read":
                m.setattr(db, "async_get_model_state", AsyncMock(side_effect=OSError("busy")))
            await c._record_hybrid_activity(fallback, {}, t + 270, "demand_proxy")
        assert c._hybrid_activity is not None
        assert c._hybrid_activity.compressor_s is None
        await c._record_hybrid_activity(fallback, {}, t + 300, "demand_proxy")
        await c._record_hybrid_activity(v2, on, t + 330, "demand_proxy")
        assert c._hybrid_activity.compressor_s == 240
        assert c._hybrid_activity.phases["unknown_s"] == 90
        assert c._hybrid_activity.observed_s == 240
        if failure != "no_db":
            await c._persist_hybrid_activity(t + 330)
            restarted = _coordinator(hass, db)
            await restarted._record_hybrid_activity(v2, on, t + 360, "demand_proxy")
            assert restarted._hybrid_activity.compressor_s == 240
            assert restarted._hybrid_activity.phases["unknown_s"] == 120
    finally:
        await db.async_close()
