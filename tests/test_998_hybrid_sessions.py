"""Chronological hybrid heating evidence; no guessed starts/stops."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml import coordinator, sensor
from custom_components.daikin_cycle_ml.const import (
    ATTR_BOILER_OPERATION_DEMAND,
    ATTR_DEFROST_OPERATION,
    ATTR_INV_FREQUENCY_RPS,
    ATTR_IU_OPERATION_MODE,
)
from custom_components.daikin_cycle_ml.engine import hybrid_activity
from tests.test_995_measured_hybrid_activity import _coordinator, _load, _mapping, _resolve

START = datetime.fromisoformat("2026-02-01T00:00:00+00:00").timestamp()
T0 = START + 3600


def _inputs(*, compressor=True, boiler=False, frost=False, heating=True):
    return {k: "ON" if on else "OFF" for k, on in (
        ("compressor_on", compressor), ("gasboiler_active", boiler),
        ("defrost", frost), ("op_heating", heating),
    )}


def _activity():
    return hybrid_activity.Activity("2026-02-01", "UTC", ("test",))


def test_fixture_one_session_across_assisted_defrost_and_handoff():
    fixture = _load()
    mapping = _mapping(fixture)
    acc = _activity()
    when = datetime.fromisoformat(fixture["base_time"]).timestamp()
    for phase in fixture["phases"]:
        for _ in range(phase["ticks"]):
            acc.tick(when, _resolve(fixture, mapping, phase.get("overrides", {})).values)
            when += fixture["seconds_per_tick"]
    [session] = acc.summary()["sessions"]
    assert session["active"] and session["unknown_start"] and not session["unknown_end"]
    assert [s["phase"] for s in session["segments"]] == [
        "heat_pump_only_s", "combined_s", "defrost_s", "heat_pump_only_s", "boiler_only_s",
    ]
    assert sum(s["end_ts"] - s["start_ts"] for s in session["segments"]) == 1140
    assert session["end_ts"] - session["start_ts"] == 1260  # Transition time was not assigned a phase.


def test_distinct_known_idle_and_unresolved_outage_fragments():
    acc = _activity()
    for i, values in enumerate([
        _inputs(compressor=False), _inputs(), _inputs(), _inputs(compressor=False),
        _inputs(), _inputs(), {}, _inputs(), _inputs(),
    ]):
        acc.tick(T0 + i * 30, values)
    first, second, third = acc.summary()["sessions"]
    assert not first["unknown_start"] and not first["unknown_end"] and not first["active"]
    assert not second["unknown_start"] and second["unknown_end"] and not second["active"]
    assert third["unknown_start"] and not third["unknown_end"] and third["active"]
    stale = acc.summary(T0 + 500)["sessions"][-1]
    assert not stale["active"] and stale["unknown_end"]
    acc.tick(T0 + 510, _inputs())
    acc.tick(T0 + 540, _inputs())
    third, fourth = acc.summary()["sessions"][-2:]
    assert third["unknown_end"] and fourth["unknown_start"]


def test_reboot_retains_fragments_without_inventing_a_start():
    acc = _activity()
    for elapsed in (0, 30):
        acc.tick(T0 + elapsed, _inputs())
    snapshot = acc.dump()
    new = _activity()
    new.restore(snapshot, START, START + 86400)
    for elapsed in (60, 90):
        new.tick(T0 + elapsed, _inputs())
    before, after = new.summary()["sessions"]
    assert before["unknown_end"] and not before["active"]
    assert after["unknown_start"] and after["active"]
    assert new.compressor_starts == 0


def test_monolithic_real_standby_lacks_boiler_evidence():
    path = next((Path(__file__).parent / "fixtures/diagnostics").glob("evlq08cv3_1_22_7_*.json"))
    def attrs(root):
        if isinstance(root, dict):
            if "attrs_sample" in root:
                return root["attrs_sample"]
            for v in root.values():
                if found := attrs(v):
                    return found
        return None
    raw = attrs(json.loads(path.read_text(encoding="utf-8")))
    assert ATTR_BOILER_OPERATION_DEMAND not in raw
    values = hybrid_activity.esp_values(raw)
    assert hybrid_activity.evidence(values) == (False, "unknown_s")
    a = _activity()
    a.tick(T0, values)
    a.tick(T0 + 30, values)
    assert a.summary()["sessions"] == [] and a.summary()["phases"]["unknown_s"] == 30


@pytest.mark.parametrize("individual", [False, True])
async def test_selected_esp_source_publishes_gas_demand_as_proxy(monkeypatch, individual):
    stamp = T0
    role_ids = {
        label: f"sensor.espaltherma_{n}" for n, label in enumerate(hybrid_activity.ESP_LABELS)
    }
    active = {ATTR_IU_OPERATION_MODE: "Heating", ATTR_INV_FREQUENCY_RPS: 35.0,
              ATTR_BOILER_OPERATION_DEMAND: True, ATTR_DEFROST_OPERATION: False}
    reports = dict.fromkeys(role_ids.values(), stamp)
    reports["sensor.espaltherma"] = stamp
    def state(entity_id):
        return SimpleNamespace(last_reported=datetime.fromtimestamp(reports[entity_id]).astimezone())
    hass = SimpleNamespace(config=SimpleNamespace(time_zone="UTC"), states=SimpleNamespace(get=state))
    c = _coordinator(hass)
    c.source_entity = "sensor.espaltherma"
    c.individual_prefix = "sensor.espaltherma_"
    monkeypatch.setattr(coordinator.time, "time", lambda: stamp)
    for delta in (0, 30):
        stamp = T0 + delta
        await c._report_esp_activity(active, stamp, individual=role_ids if individual else None)
    payload = sensor._attrs_daily_summary_recent(None, c)["hybrid_activity"]
    [session] = payload["sessions"]
    assert session["segments"][0]["phase"] == "combined_s"
    assert payload["boiler_evidence"] == "demand_proxy"
    # A stale/missing gas sensor is not substituted with a circulating pump or cop.
    stamp = T0 + 120
    if individual:
        for role, entity in role_ids.items():
            if role != ATTR_BOILER_OPERATION_DEMAND:
                reports[entity] = stamp
    await c._report_esp_activity(active, stamp, individual=role_ids if individual else None)
    assert c.daily_summary_recent["hybrid_activity"]["sessions"][0]["unknown_end"]


async def test_p1p2_session_loses_heating_mode_if_its_own_report_is_stale(monkeypatch):
    fixture = _load()
    mapping = _mapping(fixture)
    now = T0
    def state(entity_id):
        ts = T0 if entity_id == mapping["op_heating"] else now
        return SimpleNamespace(last_reported=datetime.fromtimestamp(ts).astimezone())
    hass = SimpleNamespace(config=SimpleNamespace(time_zone="UTC"), states=SimpleNamespace(get=state))
    c = _coordinator(hass)
    monkeypatch.setattr(coordinator.time, "time", lambda: now)
    for dt in (0, 30, 60, 90, 120, 150):
        now = T0 + dt
        await c._tick_hybrid_activity(_resolve(fixture, mapping, {}), mapping, now)
    [session] = c.daily_summary_recent["hybrid_activity"]["sessions"]
    assert session["end_ts"] == T0 + 90 and session["unknown_end"]


def test_non_heating_dhw_and_cooling_do_not_become_sessions():
    acc = _activity()
    for elapsed in (0, 30, 60):
        acc.tick(T0 + elapsed, _inputs(heating=False))
    assert acc.summary()["sessions"] == []


def test_session_and_segment_caps_and_corrupt_snapshots():
    acc = _activity()
    when = T0
    for _ in range(hybrid_activity.MAX_SESSIONS + 2):
        for values in (_inputs(compressor=False), _inputs(), _inputs()):
            acc.tick(when, values)
            when += 30
    assert len(acc.summary()["sessions"]) == hybrid_activity.MAX_SESSIONS
    for i in range(hybrid_activity.MAX_SEGMENTS + 3):
        for _ in range(2):
            acc.tick(when, _inputs(boiler=i % 2 == 1))
            when += 30
    session = acc.summary()["sessions"][-1]
    assert session["unknown_start"] and len(session["segments"]) == hybrid_activity.MAX_SEGMENTS
    snapshot = acc.dump()
    snapshot["sessions"][-1]["segments"][0]["phase"] = "untrusted"
    restored = _activity()
    restored.restore(snapshot, START, START + 86_400)
    assert len(restored.summary()["sessions"]) == hybrid_activity.MAX_SESSIONS - 1


@pytest.mark.parametrize("source_type", ["monolithic", "individual", "auto", "auto_monolithic"])
async def test_real_esp_config_entry_session_report(hass, freezer, tmp_path, source_type):
    from custom_components.daikin_cycle_ml import async_setup_entry
    from custom_components.daikin_cycle_ml.const import CONF_SOURCE_TYPE
    from tests.test_512_p1p2_e2e import _entry, _teardown
    from tests.test_v2_ha_lifecycle_e2e import _set_mono_state, _set_v2_entities

    freezer.move_to("2026-02-01T12:00:00+00:00")
    await hass.config.async_set_time_zone("UTC")
    (tmp_path / ".storage").mkdir()
    hass.config.config_dir = str(tmp_path)
    monolithic = source_type in ("monolithic", "auto_monolithic")

    def publish(on):
        attrs = {ATTR_IU_OPERATION_MODE: "Heating", ATTR_INV_FREQUENCY_RPS: "32" if on else "0",
                 ATTR_BOILER_OPERATION_DEMAND: "ON" if on else "OFF", ATTR_DEFROST_OPERATION: "OFF"}
        if monolithic:
            _set_mono_state(hass, attrs)
        else:
            _set_v2_entities(hass, attrs)

    publish(False)
    entry = _entry(hass, "hybrid_esp_998", "evlq08cv3", {
        CONF_SOURCE_TYPE: "auto" if source_type == "auto_monolithic" else source_type, "source_sensor": "sensor.althermasensors",
    })
    try:
        assert await async_setup_entry(hass, entry)
        c = entry.runtime_data
        for on in (False, True, True):
            freezer.tick(30)
            publish(on)
            c.async_set_updated_data(await c._async_update_data())
        payload = sensor._attrs_daily_summary_recent(c.data, c)["hybrid_activity"]
        assert payload["boiler_evidence"] == "demand_proxy"
        [session] = payload["sessions"]
        assert session["active"] and not session["unknown_start"]
        assert [x["phase"] for x in session["segments"]] == ["combined_s"]
        if monolithic:
            assert hass.states.async_remove("sensor.althermasensors")
            freezer.tick(30)
            c.async_set_updated_data(await c._async_update_data())
            [last] = c.daily_summary_recent["hybrid_activity"]["sessions"]
            assert last["unknown_end"] and not last["active"]
            assert last["end_ts"] == session["end_ts"]
    finally:
        await _teardown(hass, entry)


def test_unknown_mode_is_not_off_and_unversioned_history_is_not_invented():
    assert "op_heating" not in hybrid_activity.esp_values({ATTR_IU_OPERATION_MODE: "Changing mode"})
    old = _activity()
    for elapsed in (0, 30):
        old.tick(T0 + elapsed, _inputs())
    payload = old.dump()
    payload.pop("sessions")  # #995 persisted totals only.
    loaded = _activity()
    loaded.restore(payload, START, START + 86_400)
    assert loaded.summary()["sessions"] == [] and loaded.compressor_s == 30


@pytest.mark.parametrize("data", [None, {"segments": []}, {"segments": ["not a segment"]}])
def test_malformed_persisted_session_is_not_displayed(data):
    assert hybrid_activity.Session.from_snapshot(data, START, START + 86_400) is None


async def test_bad_esp_reporting_does_not_raise_to_control_loop(monkeypatch):
    hass = SimpleNamespace(
        config=SimpleNamespace(time_zone="UTC"),
        states=SimpleNamespace(get=lambda _id: None),
    )
    c = _coordinator(hass)
    c.source_entity = "sensor.espaltherma"
    with monkeypatch.context() as m:
        m.setattr(c, "_record_hybrid_activity", AsyncMock(side_effect=RuntimeError))
        await c._report_esp_activity({}, T0)
    assert c.daily_summary_recent == {"state": 1}


async def test_p1p2_explicit_dhw_excludes_heating_session(monkeypatch):
    fixture = _load()
    mapping = _mapping(fixture)
    stamp = T0
    hass = SimpleNamespace(config=SimpleNamespace(time_zone="UTC"), states=SimpleNamespace(
        get=lambda _entity: SimpleNamespace(last_reported=datetime.fromtimestamp(stamp).astimezone()),
    ))
    c = _coordinator(hass)
    monkeypatch.setattr(coordinator.time, "time", lambda: stamp)
    resolved = _resolve(fixture, mapping, {})
    resolved.values["threeway_valve"] = "ON"  # physically configured tank, rather than a rejected placeholder
    for _ in range(3):
        await c._tick_hybrid_activity(resolved, mapping, stamp)
        stamp += 30
    assert c.daily_summary_recent["hybrid_activity"]["sessions"] == []

async def test_non_hybrid_esp_never_creates_activity():
    c = _coordinator(SimpleNamespace(), model="EPRA12")
    await c._report_esp_activity({ATTR_BOILER_OPERATION_DEMAND: "ON"}, T0)
    assert c.daily_summary_recent == {"state": 1}
