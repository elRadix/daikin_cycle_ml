"""HA configuration reload plus deterministic external thermostat signal model.
Synthetic observations only; never calls a thermostat/heat-pump service.
"""

import json
from dataclasses import replace
from datetime import datetime
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml import binary_sensor
from custom_components.daikin_cycle_ml import native_room_night as night
from custom_components.daikin_cycle_ml.coordinator import resolve_room_setpoint
from custom_components.daikin_cycle_ml.engine import control_tracker
from custom_components.daikin_cycle_ml.engine.native_heat_plan import room_target
from custom_components.daikin_cycle_ml.native_profiles import ROOM
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from tests import loop_clock
from tests.test_1086_live_provider import blueprint, call, real_reload  # noqa:F401
from tests.test_1086_nc1_trim_shadow import prepare
from tests.test_1086_profiles import edit
from tests.test_1535_room_stop import FRAME
from tests.test_1923_smarter_room import QUICK, SET, SLOW

ZONE = ZoneInfo("Europe/Brussels")
HISTORY = SLOW._replace(pauses=QUICK.pauses)


@pytest.fixture
def hass_storage():
    """Disable PHCC's memory-backed Store: use the real local disk."""


@pytest.fixture
def hass_config_dir(tmp_path):
    (tmp_path / ".storage").mkdir(exist_ok=True)
    return str(tmp_path)


@pytest.fixture
def brussels():
    before = dt_util.DEFAULT_TIME_ZONE
    dt_util.set_default_time_zone(ZONE)
    yield
    dt_util.set_default_time_zone(before)


def signal(coordinator):
    # Actual sensor property used by an automation, even when the user has
    # not enabled this default-disabled entity in the registry.
    sensor = binary_sensor.DaikinCycleMLBinarySensor.__new__(
        binary_sensor.DaikinCycleMLBinarySensor
    )
    sensor._key = "night_target"
    sensor.coordinator = coordinator
    return sensor.is_on


def stamp(text, fold=0):
    return datetime.fromisoformat(text).replace(tzinfo=ZONE, fold=fold).timestamp()


@blueprint.HASS
@pytest.mark.usefixtures("real_reload", "brussels")
@pytest.mark.parametrize("change", ["same", "other_thermostat"])
async def test_saved_day_target_and_external_follower_after_real_ha_entry_reload(
    hass, tmp_path, monkeypatch, freezer, hass_admin_user, change
):
    monkeypatch.setattr(hass.loop, "time", loop_clock.moving())
    freezer.move_to("2026-12-25T20:00:00+00:00")
    # We explicitly sample the feature at each synthetic multi-hour clock
    # jump. Unrelated periodic DB/learning tasks do not belong in this lab;
    # normal setup/unload, tracker Store and profile service are real.
    from custom_components.daikin_cycle_ml import coordinator as coord_module
    from custom_components.daikin_cycle_ml import dhw_usage

    monkeypatch.setattr(dhw_usage, "async_track_time_interval", lambda *a, **kw: lambda: None)
    monkeypatch.setattr(coord_module, "async_track_time_change", lambda *a, **kw: lambda: None)
    monkeypatch.setattr(coord_module, "async_track_time_interval", lambda *a, **kw: lambda: None)
    (tmp_path / ".storage").mkdir(exist_ok=True)
    entry, _, _ = await prepare(hass, tmp_path, standalone=True, disable_polling=True)
    user = hass_admin_user.id
    source = "climate.external_thermostat"
    alt = "climate.replacement_thermostat"
    options = {**entry.options, "room_setpoint_entity": source}
    hass.states.async_set(
        source, "heat", {"temperature": 21.5, "current_temperature": 21.5, "temperature_unit": "°C"}
    )
    hass.states.async_set(
        alt, "heat", {"temperature": 19.0, "current_temperature": 20.5, "temperature_unit": "°C"}
    )
    hass.config_entries.async_update_entry(entry, options=options)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    # Actual admin profile endpoint, persisted preferences.
    view = await call(hass, entry, "read_profiles", user=user)
    await call(hass, entry, "save_profile", user=user, **edit(view, ROOM, **SET))
    stored = (await call(hass, entry, "read_profiles", user=user))["profiles"][ROOM]["values"]
    assert stored["night_ready"] and stored["follow_room_setpoint"]
    monkeypatch.setattr(night, "room_learned", lambda *_: HISTORY)
    reading = ["heat"]
    monkeypatch.setattr(night, "observe", lambda *_: ((reading[0],), 0))

    def step(text, actual, *, selected=source):
        freezer.move_to(datetime.fromtimestamp(stamp(text), ZONE).isoformat())
        coordinator = entry.runtime_data
        # Resolve the selected real HA state; model only the independent
        # physical pump feedback and the measured warm-up model.
        target, kind = resolve_room_setpoint(hass, dict(entry.options), None)
        assert (
            selected
            == entry.options["room_setpoint_entity"]
            == coordinator.options["room_setpoint_entity"]
        )
        if selected == alt:
            assert target == 19.0 and kind == "entity"
        auto = dict(
            room_setpoint_c=target,
            room_setpoint_source=kind,
            room_setpoint_lost=kind != "entity",
            outdoor_c=10.0,
            room_c=actual,
        )
        runtime = NS(tracker=coordinator.control, hass=hass, live=NS(routes={ROOM: object()}))
        found = night.update(
            runtime, {ROOM: dict(values=dict(stored), effective="advise")}, {ROOM: "advise"}, auto
        )
        return found, signal(coordinator)

    try:
        # The external sensor only goes low once heating proves off.
        first, on = step("2026-12-25T21:00", 21.5)
        assert first["phase"] == "day" and on is False
        assert entry.runtime_data.control.state[night.DAY_KEY] == 21.5
        wait, on = step("2026-12-25T22:00", 21.1)
        assert wait["phase"] == "waiting" and on is False
        reading[0] = "off"
        lower, on = step("2026-12-25T23:00", 20.8)
        assert lower["phase"] == "night" and on is True
        hass.states.async_set(
            source,
            "heat",
            {"temperature": 20.5, "current_temperature": 20.5, "temperature_unit": "°C"},
        )
        freezer.move_to("2026-12-26T03:00:00+00:00")
        old = entry.runtime_data
        if change == "other_thermostat":
            hass.config_entries.async_update_entry(
                entry, options={**entry.options, "room_setpoint_entity": alt}
            )
            await hass.async_block_till_done(wait_background_tasks=True)
        # Actual HA config-entry reload recreates the coordinator and Store.
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert entry.runtime_data is not old and entry.runtime_data.control is not old.control
        if change == "same":
            assert entry.runtime_data.control.state[night.DAY_KEY] == 21.5
            receipt_file = tmp_path / ".storage" / f"daikin_cycle_ml.control_{entry.entry_id}"
            persisted = await hass.async_add_executor_job(
                lambda: json.loads(receipt_file.read_text())
            )
            assert persisted["data"][night.DAY_KEY] == 21.5
            assert persisted["data"][night.DAY_SCOPE_KEY] == night.target_scope(
                entry.runtime_data.control, stored
            )
        selected = alt if change == "other_thermostat" else source
        again, on = step("2026-12-26T04:30", 20.5, selected=selected)
        if change == "other_thermostat":
            # The replacement thermostat has never reported 21.5. Its
            # 19°C target is already reached; prior-source memory must not
            # manufacture a 60-minute warm-up requirement.
            assert again["lead_min"] == 0 and again["until"] == "07:00"
            # Switching back before a daytime observation cannot resurrect
            # the abandoned value from A through another actual reload.
            hass.config_entries.async_update_entry(
                entry, options={**entry.options, "room_setpoint_entity": source}
            )
            await hass.async_block_till_done(wait_background_tasks=True)
            assert await hass.config_entries.async_reload(entry.entry_id)
            await hass.async_block_till_done(wait_background_tasks=True)
            assert entry.runtime_data.control.state.get(night.DAY_KEY) is None
            returned, _ = step("2026-12-26T04:35", 20.5)
            assert returned["lead_min"] == 0 and returned["until"] == "07:00"
            return
        assert again["lead_min"] == 60 and again["until"] == "06:00" and on is True
        # Missing chosen thermostat does not turn its stale number into a new lead.
        hass.states.async_set(source, "unavailable")
        unavailable, _ = step("2026-12-26T04:45", 20.5)
        assert unavailable["lead_min"] is None
        hass.states.async_set(
            source,
            "heat",
            {"temperature": 20.5, "current_temperature": 20.5, "temperature_unit": "°C"},
        )
        assert step("2026-12-26T05:59", 20.5)[1] is True
        warm, on = step("2026-12-26T06:00", 20.5)
        assert warm["phase"] == "day" and on is False
        # Another system follows the actual signal (simulated state only).
        hass.states.async_set(
            source,
            "heat",
            {"temperature": 21.5, "current_temperature": 20.5, "temperature_unit": "°C"},
        )
        reading[0] = "heat"
        assert step("2026-12-26T06:20", 21.0)[1] is False
        # Explicit daytime change becomes the next night's learned target.
        hass.states.async_set(
            source,
            "heat",
            {"temperature": 21.0, "current_temperature": 21.0, "temperature_unit": "°C"},
        )
        assert step("2026-12-26T12:00", 21.0)[1] is False
        assert entry.runtime_data.control.state[night.DAY_KEY] == 21.0
        reading[0] = "off"
        hass.states.async_set(
            source,
            "heat",
            {"temperature": 20.5, "current_temperature": 20.5, "temperature_unit": "°C"},
        )
        next_night, _ = step("2026-12-27T04:00", 20.5)
        assert next_night["lead_min"] == 30
    finally:
        await hass.async_block_till_done(wait_background_tasks=True)
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)


@pytest.mark.usefixtures("brussels")
@pytest.mark.parametrize("rollback", ["normal", "fall_fold", "clock_back"])
def test_warmup_release_never_reasserts_night_in_same_window(monkeypatch, rollback):
    """The documented 'no way back to night' rule for an external follower."""
    values = dict(SET, night_hours="22:00-02:55")
    tracker = NS(state=control_tracker.new_state(), coordinator=NS())
    tracker.note = tracker.state.__setitem__
    monkeypatch.setattr(night, "room_learned", lambda *_: HISTORY)
    reading = ["off"]
    monkeypatch.setattr(night, "observe", lambda *_: ((reading[0],), 0))
    runtime = NS(tracker=tracker, hass=None, live=NS(routes={ROOM: object()}))

    def at(text, fold=0, target=20.5, room_c=21.25):
        monkeypatch.setattr(night.time, "time", lambda: stamp(text, fold))
        found = night.update(
            runtime,
            {ROOM: dict(values=values, effective="act")},
            {ROOM: "act"},
            dict(
                room_c=room_c, room_setpoint_c=target, room_setpoint_source="entity", outdoor_c=10
            ),
        )
        return found, signal(tracker.coordinator)

    # 21.5°C daytime target and 21.25°C actual imply 15 minutes warm-up.
    assert at("2026-10-24T21:00", target=21.5, room_c=21.5)[1] is False
    assert at("2026-10-25T02:39", fold=0)[1] is True
    assert at("2026-10-25T02:40", fold=0)[1] is False
    reading[0] = "heat"
    tracker.state = control_tracker.normalize(tracker.state)
    tracker.note = tracker.state.__setitem__
    if rollback == "normal":
        next_time, fold = "2026-10-25T02:41", 0
    elif rollback == "fall_fold":
        next_time, fold = "2026-10-25T02:00", 1
    else:
        next_time, fold = "2026-10-25T02:35", 0
    if rollback == "fall_fold":
        assert stamp(next_time, fold) > stamp("2026-10-25T02:40", 0), (
            "DST fold is forward in absolute time"
        )
    found, on = at(next_time, fold, target=21.5)
    assert on is False, found
    ts = stamp(next_time, fold)
    frame = replace(
        FRAME,
        target_c=21.5,
        outdoor_c=10.0,
        minute=night.local_minute(ts),
        night_lead=found["lead_min"] or 0,
        night_active=night.active_at(tracker, values, ts, found["lead_min"] or 0),
    )
    assert room_target(frame, values) == 21.5
    # The next independently scheduled night is not swallowed by the latch.
    assert at("2026-10-25T12:00", target=21.5, room_c=21.5)[1] is False
    reading[0] = "off"
    assert at("2026-10-26T02:39")[1] is True


@pytest.mark.usefixtures("brussels")
@pytest.mark.parametrize(
    "date_pair",
    [("2026-12-25", "2026-12-26"), ("2027-03-27", "2027-03-28"), ("2026-10-24", "2026-10-25")],
)
def test_warmup_duration_counts_real_elapsed_minutes_even_when_local_hour_is_skipped(
    monkeypatch, date_pair
):
    """15 minutes of learned warming are physical elapsed minutes, not missing wall slots."""
    evening, morning = date_pair
    values = dict(SET, night_hours="22:00-03:00")
    tracker = NS(state=control_tracker.new_state(), coordinator=NS())
    tracker.note = tracker.state.__setitem__
    monkeypatch.setattr(night, "room_learned", lambda *_: HISTORY)
    monkeypatch.setattr(night, "observe", lambda *_: (("off",), 0))
    runtime = NS(tracker=tracker, hass=None, live=NS(routes={ROOM: object()}))

    def at(ts, target=20.5, actual=21.25):
        monkeypatch.setattr(night.time, "time", lambda: ts)
        found = night.update(
            runtime,
            {ROOM: dict(values=values, effective="act")},
            {ROOM: "act"},
            dict(
                room_c=actual, room_setpoint_c=target, room_setpoint_source="entity", outdoor_c=10.0
            ),
        )
        return found, signal(tracker.coordinator)

    assert at(stamp(evening + "T21:00"), 21.5, 21.5)[1] is False
    ready = stamp(morning + "T03:00")
    expected_start = ready - 15 * 60  # independent epoch-duration oracle
    if morning == "2026-10-25":
        assert (
            at(stamp(morning + "T02:45", 0))[1] is True
        )  # first fold is still 75 real minutes before 03:00
    assert at(expected_start - 60)[1] is True
    found, on = at(expected_start)
    assert found["lead_min"] == 15
    assert not on, (datetime.fromtimestamp(expected_start, ZONE).isoformat(), found)


def test_day_memory_receipt_migration_never_accepts_unbound_or_invalid_target():
    scope = "a" * 64
    state = control_tracker.normalize({night.DAY_KEY: 21.5, night.DAY_SCOPE_KEY: scope})
    assert state[night.DAY_KEY] == 21.5 and state[night.DAY_SCOPE_KEY] == scope
    for target, binding in (
        (21.5, None),
        (21.5, "bad"),
        (21.5, "z" * 64),
        (90.0, scope),
        (True, scope),
        (float("nan"), scope),
    ):
        invalid = control_tracker.normalize({night.DAY_KEY: target, night.DAY_SCOPE_KEY: binding})
        assert night.DAY_KEY not in invalid and night.DAY_SCOPE_KEY not in invalid


def test_source_receipt_dispatch_uses_registry_identity_and_explicit_targets(hass):
    registry = er.async_get(hass)
    entry = registry.async_get_or_create(
        "climate", "mqtt", "first", suggested_object_id="receipt_thermostat"
    )
    tracker = NS(coordinator=NS(hass=hass, options={"room_setpoint_entity": entry.entity_id}))
    original = night.target_scope(tracker, SET)
    registry.async_update_entity(entry.entity_id, new_entity_id="climate.detached_thermostat")
    replacement = registry.async_get_or_create(
        "climate", "mqtt", "replacement", suggested_object_id="receipt_thermostat"
    )
    assert replacement.entity_id == tracker.coordinator.options["room_setpoint_entity"]
    assert replacement.id != entry.id and night.target_scope(tracker, SET) != original
    assert night.target_scope(tracker, {**SET, "follow_room_setpoint": False}) is None
    tracker.coordinator.options = {"room_setpoint_c": 19.0}
    assert night.target_scope(tracker, SET) is None
    sensor = registry.async_get_or_create(
        "sensor", "mqtt", "source", suggested_object_id="receipt_controller"
    )
    tracker.coordinator.options = {}
    tracker.coordinator.source_entity = sensor.entity_id
    tracker.coordinator.entry = NS(
        entry_id="fixture", data={"source_type": "monolithic", "source_sensor": sensor.entity_id}
    )
    first = night.target_scope(tracker, SET)
    tracker.coordinator.entry = NS(
        entry_id="fixture", data={"source_type": "p1p2", "p1p2_prefix": "bridge1_"}
    )
    assert first != night.target_scope(tracker, SET)


@pytest.mark.usefixtures("brussels")
def test_legacy_released_night_is_safe_but_does_not_inherit_the_old_lead(monkeypatch):
    values = dict(SET, night_hours="22:00-03:00")
    raw = {night.DAY_KEY: 21.5, night.READY_KEY: "2026-12-25 22:00-03:00 20.5|60"}
    tracker = NS(state=control_tracker.normalize(raw), coordinator=NS())
    tracker.note = tracker.state.__setitem__
    assert night.DAY_KEY not in tracker.state
    monkeypatch.setattr(night, "room_learned", lambda *_: HISTORY)
    monkeypatch.setattr(night.time, "time", lambda: stamp("2026-12-26T02:15"))
    monkeypatch.setattr(night, "observe", lambda *_: (("heat",), 0))
    runtime = NS(tracker=tracker, hass=None, live=NS(routes={ROOM: object()}))
    found = night.update(
        runtime,
        {ROOM: dict(values=values, effective="act")},
        {ROOM: "act"},
        dict(room_setpoint_source="entity", room_setpoint_c=20.5, room_c=20.5, outdoor_c=10.0),
    )
    assert found["lead_min"] == 0 and found["phase"] == "day"
    assert signal(tracker.coordinator) is False
    assert tracker.state[night.READY_KEY] != raw[night.READY_KEY]
    assert (
        control_tracker.normalize(tracker.state)[night.READY_KEY] == tracker.state[night.READY_KEY]
    )


def test_civil_gap_and_fold_deadline_and_entirely_skipped_window():
    from custom_components.daikin_cycle_ml.engine import room_night

    # Explicit skipped 02:30 ready is 03:00; ambiguous autumn 02:30 is first occurrence.
    gap = room_night.civil_night(
        dict(SET, night_hours="22:00-02:30"), stamp("2027-03-28T01:40"), ZONE
    )
    assert gap.end == stamp("2027-03-28T03:00") and gap.release(15) == stamp("2027-03-28T01:45")
    fold = room_night.civil_night(
        dict(SET, night_hours="22:00-02:30"), stamp("2026-10-25T02:00", 0), ZONE
    )
    assert fold.end == stamp("2026-10-25T02:30", 0)
    assert (
        room_night.civil_night(
            dict(SET, night_hours="22:00-02:30"), stamp("2026-10-25T02:00", 1), ZONE
        )
        is None
    )
    assert (
        room_night.civil_night(
            dict(SET, night_hours="02:10-02:40"), stamp("2027-03-28T03:00"), ZONE
        )
        is None
    )


def test_entire_civil_day_can_be_missing_without_inventing_a_night_boundary():
    from datetime import date

    from custom_components.daikin_cycle_ml.engine import room_night

    apia = ZoneInfo("Pacific/Apia")
    assert room_night._civil_instant(date(2011, 12, 30), 0, apia) is None
    around = datetime(2011, 12, 31, 0, 15, tzinfo=apia).timestamp()
    assert (
        room_night.civil_night(dict(SET, night_hours="00:00-03:00"), around, apia).start
        == datetime(2011, 12, 31, 0, 0, tzinfo=apia).timestamp()
    )


@pytest.mark.usefixtures("brussels")
async def test_real_native_planner_uses_released_target_after_clock_rollback(monkeypatch):
    from custom_components.daikin_cycle_ml.engine import room_plan as engine
    from tests.test_1912_room_plan import HOUSE, rules_of, update

    values = dict(SET, night_hours="22:00-02:55")
    coordinator = NS(
        room_rules=rules_of(**values), room_targets=None, room_plan=None, detector=None, data=None
    )
    tracker = NS(state=control_tracker.new_state(), coordinator=coordinator)
    tracker.note = tracker.state.__setitem__
    coordinator.control = tracker
    runtime = NS(tracker=tracker, hass=None, live=NS(routes={ROOM: object()}))
    monkeypatch.setattr(night, "room_learned", lambda *_: HISTORY)
    monkeypatch.setattr(night, "observe", lambda *_: (("off",), 0))

    def advance(text, target, actual):
        monkeypatch.setattr(night.time, "time", lambda: stamp(text))
        return night.update(
            runtime,
            {ROOM: dict(values=values, effective="act")},
            {ROOM: "act"},
            dict(
                room_c=actual, room_setpoint_c=target, room_setpoint_source="entity", outdoor_c=10.0
            ),
        )

    advance("2026-10-24T21:00", 21.5, 21.5)
    assert advance("2026-10-25T02:39", 20.5, 21.25)["phase"] == "night"
    assert advance("2026-10-25T02:40", 20.5, 21.25)["phase"] == "day"
    restored = control_tracker.normalize(tracker.state)
    tracker.state = restored
    tracker.note = restored.__setitem__
    now = stamp("2026-10-25T02:35")
    advance("2026-10-25T02:35", 21.5, 21.25)
    original = engine.build
    seen = {}

    def inspect(*args, **kwargs):
        # The real Planner is run; inspect its actual target callback against
        # independent expected day/night temperatures in the two windows.
        target = kwargs["target_at"]
        seen["rollback"] = target(now, 10.0)
        seen["next_night"] = target(stamp("2026-10-25T23:00"), 10.0)
        return original(*args, **kwargs)

    monkeypatch.setattr(engine, "build", inspect)
    result = await update(
        None,
        coordinator,
        now=now,
        civil_end=now + 14 * 3600,
        house={**HOUSE, "target_c": 21.5},
        prices=[(now - 60, 0.3)],
    )
    assert result and seen == {"rollback": 21.5, "next_night": 20.5}
