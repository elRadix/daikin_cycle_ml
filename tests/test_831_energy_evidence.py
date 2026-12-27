"""Prospective duration accounting on the actual tick and SQLite restore paths."""
import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from freezegun import freeze_time

from custom_components.daikin_cycle_ml.coordinator import _forecast_day
from custom_components.daikin_cycle_ml.const import (
    ATTR_FLOW_SENSOR, ATTR_INLET_WATER_R4T, ATTR_LEAVING_WATER_AFTER_BUH,
)
from custom_components.daikin_cycle_ml.engine import energy_evidence as ee
from tests.test_508_period_reports_coordinator import _coord, _mk_db

ATTRS = {ATTR_FLOW_SENSOR: 15, ATTR_INLET_WATER_R4T: 28, ATTR_LEAVING_WATER_AFTER_BUH: 32}


def _tick(c, ts, watts=1000, cop=None, *, measured=True, thermal=True, boiler=False):
    c._tick_energy(ATTRS, ts, "heating", watts, cop, meter_observed=measured,
                   thermal_observed=thermal, boiler_on=boiler)


@pytest.mark.parametrize(("zone", "day", "hours"), [
    ("Europe/Brussels", "2026-03-29", 23),
    ("Europe/Brussels", "2026-10-25", 25),
    ("Asia/Kolkata", "2026-10-25", 24),
])
async def test_provenance_source_switch_gap_and_calendar(tmp_path, zone, day, hours):
    db = await _mk_db(tmp_path)
    try:
        c = _coord(db)
        c.hass = SimpleNamespace(config=SimpleNamespace(time_zone=zone))
        c.detector = SimpleNamespace(state="running")
        start = datetime.fromisoformat(day).replace(tzinfo=ZoneInfo(zone)).timestamp()
        c._maybe_reset_daily_accumulators(start)
        c._last_energy_tick_ts = start - 10
        _tick(c, start, thermal=False)
        _tick(c, start + 10)
        _tick(c, start + 20)
        _tick(c, start + 30, None, 3, measured=False)
        _tick(c, start + 40, None, 3, measured=False)
        _tick(c, start + 440)  # gap isn't evidence
        _tick(c, start + 450, boiler=True)  # co-fire thermal cannot be attributed
        await c._persist_energy_acc()
        saved = await db.async_get_model_state("energy_acc." + day)
        evidence = saved[ee.KEY]
        assert evidence == {
            "v": 1, "day_s": hours * 3600, "through_s": 450,
            "el_s": {"meter": 30, "inferred": 10, "unverified": 10},
            "th_s": {"flow_dt": 30, "unverified": 20},
        }
        assert saved["heating_boiler_heat_unattributed"] is True
        restarted = _coord(db)
        restarted.hass = c.hass
        restarted.detector = c.detector
        with freeze_time(datetime.fromtimestamp(start + 450, UTC)):
            assert await restarted._restore_energy_acc()
        restarted._last_energy_tick_ts = start + 450
        _tick(restarted, start + 460, cop=3)
        _tick(restarted, start + 470, cop=3)
        assert restarted._energy_evidence["el_s"]["meter"] == 40
        assert restarted._energy_evidence["th_s"]["inferred"] == 10
        restarted._maybe_reset_daily_accumulators(start + hours * 3600)
        assert restarted._energy_evidence is None
    finally:
        await db.async_close()
        await asyncio.sleep(.05)


def test_fresh_meter_and_explicit_units():
    c = _coord()
    now = datetime.now(UTC)
    state = SimpleNamespace(entity_id="sensor.fixture_power", state="1.5", attributes={"unit_of_measurement": "kW"}, last_reported=now)
    c.power_sensor = "sensor.fixture_power"
    c.hass = SimpleNamespace(states={c.power_sensor: state})
    assert c._fresh_energy_meter(now.timestamp(), 1500)
    assert not c._fresh_energy_meter(now.timestamp(), None)
    state.attributes.clear()
    assert not c._fresh_energy_meter(now.timestamp(), 1500)
    state.attributes["unit_of_measurement"] = "W"
    state.last_reported = now - timedelta(minutes=6)
    assert not c._fresh_energy_meter(now.timestamp(), 1500)


@pytest.mark.parametrize("bad", [
    None, {"v": 2}, {"v": True}, {"v": 1, "day_s": 0},
    {"v": 1, "day_s": 86400, "through_s": 87000},
    {"v": 1, "day_s": 86400, "through_s": 10, "el_s": []},
    {"v": 1, "day_s": 86400, "through_s": 10, "el_s": {"other": 1}},
    {"v": 1, "day_s": 86400, "through_s": 10, "el_s": {"meter": True}},
    {"v": 1, "day_s": 86400, "through_s": 10, "el_s": {"meter": float("inf")}},
    {"v": 1, "day_s": 86400, "through_s": 10, "el_s": {"meter": 0}},
    {"v": 1, "day_s": 86400, "through_s": 10, "el_s": {"meter": 6, "inferred": 6}},
    {"v": 1, "day_s": 86400, "through_s": 10, "el_s": {"meter": 4}, "th_s": {"flow_dt": 3}},
])
def test_bad_provenance_is_not_restored(bad):
    assert ee.load(bad) is None


async def test_old_accumulator_is_unverified_and_rewind_keeps_saved_evidence(tmp_path):
    db = await _mk_db(tmp_path)
    try:
        c = _coord(db)
        c.hass = SimpleNamespace(config=SimpleNamespace(time_zone="UTC"))
        c.detector = SimpleNamespace(state="running")
        start = datetime(2026, 10, 25, tzinfo=UTC).timestamp()
        key = "energy_acc.2026-10-25"
        await db.async_set_model_state(key, {"day": "2026-10-25", "heating_el_kwh": 20})
        with freeze_time("2026-10-25"):
            assert await c._restore_energy_acc()
        await c._persist_energy_acc()
        assert ee.KEY not in await db.async_get_model_state(key)
        c._last_energy_tick_ts = start
        _tick(c, start + 40)
        _tick(c, start + 50)
        _tick(c, start + 20)  # out-of-order clock
        _tick(c, start + 30)
        _tick(c, start + 40)
        assert c._energy_evidence["el_s"] == {"meter": 10}
        assert c._energy_evidence["through_s"] == 50
        await c._persist_energy_acc()
        saved = await db.async_get_model_state(key)
        lagging = _coord(db)
        lagging._energy_day_key = c._energy_day_key
        await lagging._persist_energy_acc()  # existing anti-rewind guard
        assert lagging._energy_evidence == saved[ee.KEY]
        assert await db.async_get_model_state(key) == saved
    finally:
        await db.async_close()
        await asyncio.sleep(.05)


def test_optional_evidence_failure_keeps_primary_energy(monkeypatch):
    c = _coord()
    c.hass = SimpleNamespace(config=SimpleNamespace(time_zone="UTC"))
    c.detector = SimpleNamespace(state="running")
    now = datetime(2026, 10, 25, 12, tzinfo=UTC).timestamp()
    c._last_energy_tick_ts = now - 20
    _tick(c, now - 10)

    def fail(*args):
        raise RuntimeError("optional evidence unavailable")

    monkeypatch.setattr(c, "_record_energy_evidence", fail)
    _tick(c, now)
    assert c._energy_acc["heating"]["el"] == pytest.approx(20 / 3600)
    assert c._energy_evidence_previous is None

    c.source_entity = "sensor.fixture_bridge"
    snap = SimpleNamespace(source_entity_ids=(c.source_entity,), power_w=1000)
    assert c._energy_observation_flags(now, snap) == {}


def test_snapshot_flags_only_attribute_fresh_matched_inputs():
    c = _coord()
    now = datetime(2026, 10, 25, 12, tzinfo=UTC)
    c.source_entity = "sensor.fixture_bridge"
    c.power_sensor = "sensor.fixture_power"
    bridge = SimpleNamespace(last_reported=now)
    c.hass = SimpleNamespace(states={
        c.power_sensor: SimpleNamespace(entity_id=c.power_sensor, state="1000", attributes={"unit_of_measurement": "W"}, last_reported=now),
        c.source_entity: bridge,
    })
    for ids, expected in ((None, False), (("sensor.other",), False), ((c.source_entity,), True)):
        snap = SimpleNamespace(source_entity_ids=ids, power_w=1000)
        assert c._energy_observation_flags(now.timestamp(), snap) == {
            "meter_observed": True, "thermal_observed": expected,
        }
    bridge.last_reported = now + timedelta(seconds=1)
    assert c._energy_observation_flags(now.timestamp(), snap)["thermal_observed"] is False
    bridge.last_reported = None
    assert c._energy_observation_flags(now.timestamp(), snap)["thermal_observed"] is False


def test_repeated_evidence_endpoints_cannot_replace_the_latest_observation():
    c = _coord()
    now = datetime(2026, 10, 25, 12, tzinfo=UTC).timestamp()
    day = _forecast_day(None, now)
    c._record_energy_evidence(now, day, "meter", "flow_dt")
    c._record_energy_evidence(now, day, "inferred", "inferred")
    c._record_energy_evidence(now - 1, day, "inferred", "inferred")
    assert c._energy_evidence is None
    c._record_energy_evidence(now + 30, day, "meter", "flow_dt")
    assert c._energy_evidence["el_s"] == {"meter": 30}
    assert c._energy_evidence["th_s"] == {"flow_dt": 30}


def test_thermal_power_rounded_to_zero_is_not_inferred_heat_coverage():
    c = _coord()
    c.detector = SimpleNamespace(state="running")
    now = datetime(2026, 10, 25, 12, tzinfo=UTC).timestamp()
    c._last_energy_tick_ts = now - 30
    _tick(c, now, watts=1.0, cop=0.1)
    _tick(c, now + 30, watts=1.0, cop=0.1)
    assert c._energy_evidence["el_s"] == {"meter": 30}
    assert c._energy_evidence["th_s"] == {"unverified": 30}
    assert c._energy_acc["heating"]["th"] == 0
    assert c._energy_acc["heating"]["el"] == pytest.approx((1.0 / 1000) * (60 / 3600))


def test_energy_evidence_cannot_relabel_an_old_power_value_with_a_new_report():
    from homeassistant.core import State

    c = _coord()
    now = datetime.now(UTC)
    c.power_sensor = "sensor.fixture_power"
    fresh = State(c.power_sensor, "1.5", {"unit_of_measurement": "kW"}, last_reported=now)
    c.hass = SimpleNamespace(states={c.power_sensor: fresh})
    # The previously captured scalar belongs to a different or older report.
    assert not c._fresh_energy_meter(now.timestamp(), 1000)
    assert c._fresh_energy_meter(now.timestamp(), 1500)


def test_energy_evidence_uses_captured_reports_not_replacements():
    from homeassistant.core import State

    c = _coord()
    now = datetime.now(UTC)
    old = now - timedelta(minutes=10)
    c.source_entity, c.power_sensor = "sensor.fixture_bridge", "sensor.fixture_power"
    attrs = {"unit_of_measurement": "W"}
    meter = State(c.power_sensor, "1000", attrs, last_reported=old)
    source = State(c.source_entity, "online", last_reported=old)
    c.hass = SimpleNamespace(states={
        c.power_sensor: State(c.power_sensor, "1000", attrs, last_reported=now),
        c.source_entity: State(c.source_entity, "online", last_reported=now),
    })
    snap = SimpleNamespace(source_entity_ids=(c.source_entity,), power_w=1000)
    assert c._energy_observation_flags(now.timestamp(), snap, meter_state=meter, source_state=source) == {
        "meter_observed": False, "thermal_observed": False,
    }
    assert c._energy_observation_flags(
        now.timestamp(), snap, meter_state=c.hass.states[c.power_sensor],
        source_state=c.hass.states[c.source_entity],
    ) == {"meter_observed": True, "thermal_observed": True}
    assert c._energy_observation_flags(now.timestamp(), snap, meter_state=None, source_state=None) == {
        "meter_observed": False, "thermal_observed": False,
    }
    assert not c._fresh_energy_meter(now.timestamp(), 1000, State("sensor.other", "1000", attrs, last_reported=now))
    assert not c._fresh_energy_meter(now.timestamp(), 1000, State(c.power_sensor, "unknown", attrs, last_reported=now))
