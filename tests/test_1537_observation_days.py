"""Observation days survive settings, modes, controllers and pauses (#1537)."""
from __future__ import annotations

import json
import sqlite3
import time
from types import SimpleNamespace as NS

import pytest
from tests import loop_clock

from custom_components.daikin_cycle_ml import native_observation as obs
from custom_components.daikin_cycle_ml.native_journal import digest, encode
from custom_components.daikin_cycle_ml.native_profiles import CURVE, GUARD, HOT, MILD, PRICE, ROOM, SCHEDULE, SUN, TRIM
from custom_components.daikin_cycle_ml.native_provider import Blocked
from tests.test_1086_live_provider import blueprint, call, pilot, real_reload  # noqa: F401
from tests.test_1086_profiles import edit

START = 1_700_000_000
DAY = 86400


@pytest.fixture
def journal(tmp_path):
    path = tmp_path / "days.sqlite"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE model_state (key TEXT PRIMARY KEY, value_json TEXT, updated_ts REAL)")
    db.close()
    return NS(path=path)


def raw(journal, key=obs.KEY):
    with sqlite3.connect(journal.path) as db:
        row = db.execute("SELECT value_json FROM model_state WHERE key=?", (key,)).fetchone()
    db.close()
    return json.loads(json.loads(row[0])[1]) if row else None


def put(journal, data):
    text = encode(data)
    with sqlite3.connect(journal.path) as db:
        db.execute("INSERT OR REPLACE INTO model_state VALUES(?,?,?)", (obs.KEY, encode([digest(text), text]), 0))
    db.close()


def read(journal, now, error=0, using="a", scope="pump", **kw):
    info = {}
    return *obs.observe(journal, scope, now, now, error, .4, kw.pop("valid", True), progress=info, using=using, **kw), info


def test_changed_settings_keep_days_and_score_but_not_an_open_prediction(journal):
    for n in range(4):
        read(journal, START + n * DAY)
    read(journal, START + 3 * DAY + 60, 1)
    assert read(journal, START + 3 * DAY + 1900, 1)[:2] == (3, True)
    read(journal, START + 3 * DAY + 4000, 1)
    assert "pending" in raw(journal)
    # The next sample would score a target that no longer exists.
    days, scored, info = read(journal, START + 3 * DAY + 5900, using="b")
    assert (days, scored) == (3, True) and info["reset"] is None and "pending" not in raw(journal)


def test_a_prediction_from_other_settings_is_never_scored(journal):
    read(journal, START, 1, using="a")
    assert read(journal, START + 1900, 1, using="b")[1] is False
    assert read(journal, START + 3800, 1, using="b")[1] is True


def test_only_another_installation_starts_again(journal):
    for n in range(4):
        read(journal, START + n * DAY)
    days, _, info = read(journal, START + 3 * DAY + 60, scope="other")
    assert days == 0 and info["reset"] == "scope" and info["since"] == START + 3 * DAY + 60


def test_a_summer_pause_adds_nothing_and_loses_nothing(journal):
    for n in range(4):
        read(journal, START + n * DAY)
    later = START + 150 * DAY
    assert read(journal, later)[0] == 3 and read(journal, later + DAY)[0] == 4
    assert read(journal, later + DAY)[2]["since"] == START


def test_the_old_record_keeps_its_days(journal):
    put(journal, dict(scope="old settings", since=START, last=START + 9 * DAY + 100, scored=True, reset="gap",
                      pending=[START + 9 * DAY, 1]))
    days, scored, info = read(journal, START + 9 * DAY + 200)
    assert (days, scored, info["reset"]) == (9, True, None)
    assert read(journal, START + 10 * DAY + 200)[0] == 10


def test_a_clock_that_was_ahead_does_not_block_counting(journal):
    for n in range(4):
        read(journal, START + n * DAY)
    assert read(journal, START + DAY)[0] == 3
    assert read(journal, START + 2 * DAY)[0] == 4


def test_a_damaged_record_is_not_overwritten(journal):
    with sqlite3.connect(journal.path) as db:
        db.execute("INSERT INTO model_state VALUES(?,?,?)", (obs.KEY, encode(["wrong", "{}"]), 0))
    db.close()
    with pytest.raises(Blocked, match="history_invalid"):
        read(journal, START)


def test_a_sample_after_an_hour_cannot_score(journal):
    read(journal, START, 1)
    assert read(journal, START + 3601, 1)[1] is False


def test_an_older_sample_is_not_counted_again(journal):
    read(journal, START)
    assert obs.observe(journal, "pump", START + 60, START, 0, .4, True)[0] == 0 and raw(journal)["last"] == START


def test_quiet_recording_spares_the_disk(journal):
    read(journal, START, every=obs.EVERY)
    assert read(journal, START + 60, every=obs.EVERY)[2]["collecting"]
    assert raw(journal)["last"] == START
    read(journal, START + 301, every=obs.EVERY)
    assert raw(journal)["last"] == START + 301


def test_fixed_rate_efficiency_has_its_own_record():
    assert obs.key_for(TRIM, {}) == obs.KEY
    assert obs.key_for(PRICE, {"price_kind": "fixed"}) == obs.key_for(PRICE, {}) + ".efficiency"


def hour(day, n, room=20.0, out=8.0, run=1.0):
    return {"ts": START + day * DAY + n * 3600.0, "day": f"d{day}", "room": room, "t_out": out, "run": run}


TRIM_SET = {"target_temp": 20.0, "deadband": .5}
ROOM_SET = {"setpoint": 20.0, "hysteresis": .3, "only_above_turnover": True, "turnover_fallback": 6}


def test_stored_days_count_only_with_enough_measured_heating_hours():
    hours = [hour(d, n) for d in range(5) for n in range(6)] + [hour(6, n) for n in range(5)]
    hours += [hour(7, n, room=None) for n in range(9)] + [hour(8, n, out=None) for n in range(9)]
    hours += [hour(9, n, run=0) for n in range(9)]
    stored = NS(observation_history={"hours": hours, "water_days": ["d0", "d20", "d21"]})
    assert obs.past(stored, TRIM, TRIM_SET) == (5, False)
    assert obs.past(stored, HOT, {})[0] == 3 and obs.past(stored, SUN, {})[0] == 7
    assert obs.past(NS(), TRIM, TRIM_SET) == (0, False)


@pytest.mark.parametrize("name,values,setpoint,first,second,proven", [
    (TRIM, TRIM_SET, None, dict(room=19), dict(room=19.2), True),
    (TRIM, TRIM_SET, None, dict(room=21), dict(room=21), True),
    (TRIM, TRIM_SET, None, dict(room=19), dict(room=21), False),
    (TRIM, TRIM_SET, None, dict(room=19), dict(room=20), False),
    (ROOM, ROOM_SET, None, dict(room=21), dict(room=20.5), True),
    (ROOM, ROOM_SET, None, dict(room=21, out=5), dict(room=21, out=5), False),
    (ROOM, {**ROOM_SET, "only_above_turnover": False}, None, dict(room=21, out=5), dict(room=21, out=5), True),
    (ROOM, {**ROOM_SET, "follow_room_setpoint": True}, 22, dict(room=21), dict(room=21), False),
    (ROOM, {**ROOM_SET, "follow_room_setpoint": True}, None, dict(room=25), dict(room=25), False),
    (MILD, {**ROOM_SET, **TRIM_SET}, None, dict(room=21), dict(room=21), True),
    (HOT, {}, None, dict(room=25), dict(room=25), False),
])
def test_stored_hours_are_replayed_with_the_settings_of_today(name, values, setpoint, first, second, proven):
    stored = NS(observation_history={"hours": [hour(0, 0, **first), hour(0, 1, **second)]})
    assert obs.past(stored, name, values, setpoint)[1] is proven
    apart = NS(observation_history={"hours": [hour(0, 0, **first), hour(0, 3, **second)]})
    apart.dhw_schedule = stored.dhw_schedule = {"cop_check": {"ok": True}}      # the hot-water runs prove hot water only
    assert obs.past(stored, name, values, setpoint)[1] is (proven or name == HOT)
    apart.dhw_schedule = None
    assert obs.past(apart, name, values, setpoint)[1] is False


@pytest.mark.parametrize("name,need", [(ROOM, 3), (MILD, 3), (SCHEDULE, 3), (HOT, 7), (SUN, 7), (PRICE, 14), (TRIM, 14)])
def test_each_function_has_its_own_number_of_days(name, need):
    check, info = {"complete": True, "backtest": True}, {}
    values = {**ROOM_SET, **TRIM_SET}
    assert not obs.gate(NS(), name, check, values, need - 1, True, info)["allowed"]
    assert obs.gate(NS(), name, check, values, need, True, info) == {
        "allowed": True, "reasons": [], "advise_days": need, "need_days": need}
    assert not obs.gate(NS(), name, {**check, "complete": False}, values, need, True, info)["allowed"]
    assert not obs.gate(NS(), name, check, values, need, True, info, eligible=False)["allowed"]


def test_live_and_stored_days_are_not_added_up():
    stored, info = NS(observation_history={"hours": [hour(d, n, room=19) for d in range(10) for n in range(6)]}), {}
    result = obs.gate(stored, TRIM, {"complete": True, "backtest": True}, TRIM_SET, 6, False, info)
    assert result["advise_days"] == 10 and result["reasons"] == ["advise_days"] and info == {"past": 10, "scored": True}


@pytest.fixture
async def installed(hass, tmp_path, monkeypatch, freezer, hass_admin_user):
    monkeypatch.setattr(hass.loop, "time", loop_clock.moving())
    entry, runtime, *_ = await pilot(hass, tmp_path, monkeypatch, freezer, "onecta", "act", standalone=True)
    yield NS(entry=entry, runtime=runtime, user=hass_admin_user.id, freezer=freezer)
    await hass.config_entries.async_unload(entry.entry_id)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_every_function_is_recorded_without_connection_and_survives_changes(hass, installed):
    s = installed
    entry, runtime, coordinator = s.entry, s.runtime, s.entry.runtime_data
    cycle = next(state for state in hass.states.async_all("sensor") if "automation" in state.attributes)
    auto = dict(cycle.attributes["automation"], room_c=20, outdoor_c=5, defrost=False, curve_learning=False,
                heating=True, safe_to_adjust=True)

    async def scan(**changes):
        coordinator.data.last_sample_ts = coordinator.data.last_success_ts = time.time()
        # No control of any backend: nothing here can be paired.
        hass.states.async_set(cycle.entity_id, cycle.state,
                              dict(cycle.attributes, controls={}, automation=dict(auto, **changes)))
        runtime.schedule()
        await hass.async_block_till_done(wait_background_tasks=True)
        return runtime.status

    status = await scan()
    names = set(status["function_progress"])
    assert not names & {GUARD, CURVE, TRIM} and {HOT, PRICE, ROOM} <= names and len(names) == 6
    assert all(row["progress"]["last"] == coordinator.data.last_sample_ts for row in status["function_progress"].values())
    now = time.time()
    for key in (obs.KEY, obs.PREFIX + ROOM):
        for n in range(4):
            stamp = now - (4 - n) * DAY + 3600
            await hass.async_add_executor_job(obs.observe, runtime.journal, obs.source(runtime, cycle), stamp, stamp,
                                              0, 0, True, key)
    s.freezer.tick(400)
    status = await scan()
    gate = status["native_trim"]
    assert gate["advise_days"] == 3 and gate["allowed"] is False and gate["gated"] and not runtime.native_gate

    async def command(action, **kw):
        return await call(hass, entry, action, user=s.user, **kw)

    trim = edit(await command("read_profiles"), TRIM)
    trim["values"]["target_temp"] += 1
    await command("save_profile", **dict(trim, mode="act"))
    room = edit(await command("read_profiles"), ROOM)
    await command("save_profile", **dict(room, mode="ask"))
    s.freezer.tick(400)
    status = await scan()
    assert status["native_trim"]["advise_days"] == 3 and status["function_progress"][ROOM]["advise_days"] == 3
    last = status["function_progress"][ROOM]["progress"]["last"]
    assert last == coordinator.data.last_sample_ts
    # A measurement DCM cannot use adds nothing.
    rows, blank = (await command("read_profiles"))["profiles"], {"function_progress": {}}
    last = raw(runtime.journal, obs.PREFIX + ROOM)["last"]
    s.freezer.tick(500)
    coordinator.data.last_sample_ts = time.time()
    frozen = NS(entity_id=cycle.entity_id, attributes=dict(cycle.attributes, controls={}, automation=dict(auto, defrost=True)))
    await obs.record(runtime, frozen, rows, blank)
    progress = blank["function_progress"][ROOM]["progress"]
    assert progress["last"] == last and progress["collecting"] is False
    # A paired device already counted this scan. A fixed rate never scores without its own heat plan check.
    paired = {"advise_days": 9, "need_days": 14, "progress": {"last": 1}}
    status = {"function_progress": {ROOM: paired}, "native_advice": {"decisions": {PRICE: "review_price_window"}}}
    coordinator.day_plan = {"price_kind": "fixed"}
    frozen.attributes["automation"].update(defrost=False)
    await obs.record(runtime, frozen, rows, status)
    assert status["function_progress"][ROOM] is paired
    assert "pending" not in raw(runtime.journal, obs.PREFIX + PRICE + ".efficiency")


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_a_damaged_record_leaves_the_other_functions_counting(hass, installed):
    runtime = installed.runtime
    with sqlite3.connect(runtime.journal.path) as db:
        db.execute("INSERT OR REPLACE INTO model_state(key,value_json,updated_ts) VALUES(?,?,0)",
                   (obs.PREFIX + ROOM, encode(["wrong", "{}"])))
    db.close()
    runtime.schedule()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert ROOM not in runtime.status["function_progress"] and HOT in runtime.status["function_progress"]
    assert runtime.status["settings_status"] != "recovery"
