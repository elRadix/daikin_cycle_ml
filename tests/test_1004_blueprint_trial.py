"""Automatic read-only sampling must never qualify an uninstalled blueprint."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from custom_components.daikin_cycle_ml.engine import blueprint_trial as trial
from custom_components.daikin_cycle_ml.engine import control_tracker, readiness
from tests.test_512_p1p2_e2e import _entry
from tests.test_v2_ha_lifecycle_e2e import _patch_platforms, _set_mono_state, _teardown

BP = "room_temp_climate_start_stop"
TRIM = "damped_lwt_comfort_trim"
SOLAR = "solar_boost"
ZONE = ZoneInfo("Europe/Brussels")
START = datetime(2026, 3, 21, 12, tzinfo=ZONE)


def _key(**overrides):
    return trial.fingerprint({"source": "fixture", "target": 20.5, "blueprint": "revision-1", **overrides})


def _fill(book, first=START, days=14):
    for day in range(days):
        for slot in range(trial.MIN_SLOTS):
            ts = (first + timedelta(days=day, minutes=30 * slot)).timestamp()
            assert trial.observe(book, BP, _key(), ts, ZONE)
            assert not trial.observe(book, BP, _key(), ts + 1, ZONE)


def test_preview_is_prospective_distinct_and_separate_from_legacy_gate():
    s = control_tracker.new_state()
    checks = {BP: {"complete": True, "backtest": True}}
    t = START.timestamp()
    assert trial.summary(s, checks, t, ZONE)["candidates"][BP]["eligible_days"] == 0
    _fill(s)
    t = (START + timedelta(days=14)).replace(hour=0, minute=0).timestamp()
    # The current date cannot be credited, even if it is the fourteenth date.
    before = trial.summary(s, checks, t - 60, ZONE)["candidates"][BP]
    assert before["eligible_days"] == 13
    # Fresh evidence after the local midnight counts only for a later day.
    assert trial.observe(s, BP, _key(), t, ZONE)
    persisted = control_tracker.normalize(s)
    report = trial.summary(persisted, checks, t, ZONE)["candidates"]
    assert report[BP] == {"status": "preview_ready", "eligible_days": 14, "scored_days": 0,
                          "reusable": False, "reason": "preview_only", "historical_backtest": True}
    assert report[SOLAR]["reason"] == "no_exact_engine" and report[SOLAR]["eligible_days"] == 0
    for instance in ("automation.first_import", "automation.same_entity_name"):
        result, changed = readiness.gates(persisted, {instance: {"blueprint": BP}}, checks, t)
        assert not changed and result[instance]["reasons"] == ["advise_days", "shadow_score"]


def test_missing_days_and_fingerprint_changes_cannot_carry_preview():
    s = {}
    _fill(s, days=2)
    t = (START + timedelta(days=3)).timestamp()
    before = trial.summary(s, {}, t, ZONE)["candidates"][BP]
    assert before["eligible_days"] == 2 and before["status"] == "waiting"
    assert not trial.observe(s, BP, _key(), START.timestamp() - 10, ZONE)
    assert trial.observe(s, BP, _key(source="different-entry"), t, ZONE)
    report = trial.summary(s, {}, t, ZONE)["candidates"][BP]
    assert report["eligible_days"] == 0 and report["status"] == "collecting"
    later = t + (trial.MAX_AGE_DAYS + 1) * 86400
    assert trial.observe(s, BP, _key(source="different-entry"), later, ZONE)
    assert len(s[trial.STATE_KEY][BP]["days"]) == 1
    assert trial.summary({}, {}, later, ZONE)["candidates"][BP]["eligible_days"] == 0


def test_bad_slots_and_bad_temperature_are_not_evidence():
    assert not trial.normalize(None)
    t = START.timestamp()
    raw = {BP: {"key": _key(), "start": t, "seen": t + 3600, "days": {
        "not-a-date": [0], "2026-03-21": [True, -100, int(t // 1800)], "2026-03-20": None,
    }}, TRIM: {"key": "bad", "start": t, "seen": float("inf"), "days": {}}}
    assert trial.normalize(raw)[BP]["days"] == {"2026-03-21": [int(t // 1800)]}
    valid = {"room_c": 20.5, "room_setpoint_c": 21, "outdoor_c": 7}
    assert trial.usable(valid, BP) and not trial.usable(valid, TRIM)
    assert trial.usable(valid | {"lw_setpoint_c": 32}, TRIM)
    assert not trial.usable(valid | {"room_c": True}, BP)
    assert not trial.usable(valid | {"outdoor_c": float("nan")}, BP)


async def test_fresh_home_assistant_install_starts_read_only_before_import(hass, freezer, tmp_path, monkeypatch):
    from custom_components.daikin_cycle_ml import async_setup_entry
    from custom_components.daikin_cycle_ml.const import CONF_SOURCE_TYPE
    from custom_components.daikin_cycle_ml.sensor import _attrs_control

    freezer.move_to("2026-12-15 12:00:00+00:00")
    await hass.config.async_set_time_zone("UTC")
    hass.config.config_dir = str(tmp_path)
    _set_mono_state(hass)
    entity = "sensor.althermasensors"
    attrs = dict(hass.states.get(entity).attributes)
    attrs.update({"INV frequency (rps)": 25, "Indoor ambient temp. (R1T)": 20.5, "RT setpoint": 21.0})
    hass.states.async_set(entity, "heating", attrs)
    entry = _entry(hass, "trial_readonly_1004", "epra12eav3", {
        CONF_SOURCE_TYPE: "monolithic", "source_sensor": entity,
    })
    _patch_platforms(hass)
    try:
        assert await async_setup_entry(hass, entry)
        c = entry.runtime_data
        tracker = c.control
        out = _attrs_control(c.data, c)
        first = out["blueprint_trial"]["candidates"][BP]
        assert first["status"] == "collecting" and first["eligible_days"] == 0
        assert out["act_gate"] == {} and out["controllers"] == {}
        initial = tracker.state[trial.STATE_KEY][BP]["seen"]
        # Repeated sensor reads must not constitute extra measurements.
        for _ in range(3):
            _attrs_control(c.data, c)
        assert tracker.state[trial.STATE_KEY][BP]["seen"] == initial
        freezer.tick(1800)
        hass.states.async_set(entity, "heating", attrs)
        await c.async_refresh()
        await tracker._on_interval()
        assert tracker.state[trial.STATE_KEY][BP]["seen"] > initial
        assert _attrs_control(c.data, c)["act_gate"] == {}
        # A sensor that answers or not is no other configuration: the days stay.
        row = tracker.state[trial.STATE_KEY][BP]
        days = {"2026-12-10": [int(row["start"] // trial.SLOT_S)], **row["days"]}
        row["days"] = dict(days)
        freezer.tick(1800)
        hass.states.async_set(entity, "heating", attrs)
        hass.states.async_set("sensor.extra", "1")
        await c.async_refresh()
        tracker._sample_blueprint_trial(replace(c.data, source_entity_ids=(entity, "sensor.extra")))
        row = tracker.state[trial.STATE_KEY][BP]
        assert row["seen"] > initial and "2026-12-10" in row["days"]
        seen = tracker.state[trial.STATE_KEY][BP]["seen"]
        tracker._sample_blueprint_trial(replace(c.data, missing_attrs=["outdoor"]))
        with monkeypatch.context() as m:
            m.setattr(c, "indoor_temp_entity", "sensor.missing_room")
            tracker._sample_blueprint_trial(c.data)
        with monkeypatch.context() as m:
            m.setattr(c, "options", {"room_setpoint_entity": "sensor.unavailable_target"})
            tracker._sample_blueprint_trial(c.data)
        tracker._sample_blueprint_trial(c.data, {"room_c": float("nan")})
        with monkeypatch.context() as m:
            def bad_configuration(*args):
                raise ValueError("unserializable source")
            m.setattr(tracker, "_observe_blueprint_trial", bad_configuration)
            tracker._sample_blueprint_trial()
        assert tracker.state[trial.STATE_KEY][BP]["seen"] == seen
    finally:
        await _teardown(hass, entry)


def test_day_storage_prunes_old_dates_without_resetting_a_fresh_fingerprint():
    state = {}
    first = datetime(2026, 3, 1, 23, 50, tzinfo=ZONE)
    latest = datetime(2026, 4, 5, 0, 1, tzinfo=ZONE)
    assert 0 < (latest.timestamp() - first.timestamp()) < trial.MAX_AGE_DAYS * 86400
    assert trial.observe(state, BP, _key(), first.timestamp(), ZONE)
    assert trial.observe(state, BP, _key(), latest.timestamp(), ZONE)
    scoped = state[trial.STATE_KEY][BP]
    assert list(scoped["days"]) == ["2026-04-05"]
    assert scoped["start"] == first.timestamp()


def test_days_saved_with_the_answering_sensors_in_the_key_are_kept():
    state = {}
    _fill(state, days=2)
    t = (START + timedelta(days=3)).timestamp()
    assert trial.observe(state, BP, "n" * 64, t, ZONE, _key())
    row = state[trial.STATE_KEY][BP]
    assert row["key"] == "n" * 64 and len(row["days"]) == 3
