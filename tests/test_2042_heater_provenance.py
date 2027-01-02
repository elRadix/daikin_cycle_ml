"""#2042: prove heater-free historical temperature only from explicit live status."""
import time
from types import SimpleNamespace

import pytest

from custom_components.daikin_cycle_ml.const import ATTR_BUH_STEP1, ATTR_BUH_STEP2, ATTR_DHW_TANK_TEMP
from custom_components.daikin_cycle_ml.dhw_usage import _known_absent_heaters, sample_of
from custom_components.daikin_cycle_ml.engine import dhw_tank as dtank
from custom_components.daikin_cycle_ml.storage import dhw_samples as ds
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from tests.test_v2_restart_open_cycle_e2e import _mk_db
from tests.test_651_dhw_tank import _coord, _setup

OFF = {ATTR_BUH_STEP1: "OFF", ATTR_BUH_STEP2: "OFF", "BSH": "OFF"}
ON = {**OFF, "BSH": "ON"}
UNKNOWN = {ATTR_BUH_STEP1: "unavailable", ATTR_BUH_STEP2: "unknown", "BSH": "unknown"}


@pytest.mark.parametrize(("scenario", "expected"), [
    ("explicit_off", 58.0), ("heater_on", None), ("missing", None), ("unknown", None),
    ("partly_unknown", None), ("known_lower_unknown_higher", 53.0),
    ("previous_unknown_flag_then_proven", 53.0),
])
async def test_real_persisted_history_does_not_invent_heater_free_peak(tmp_path, scenario, expected):
    db = await _mk_db(tmp_path)
    await ds.migrate_v36(db._require())  # actual tank-history schema setup
    rows = []
    ack = []
    async def report(ts, temp, heating, evidence, previous_unknown=False):
        snapshot = SimpleNamespace(state="running" if heating else "idle", mode="dhw",
                                   attrs={"DHW tank temp. (R5T)": temp, **evidence})
        sample = sample_of(snapshot)
        assert sample is not None
        # Bit 128 was HEATER_UNKNOWN in the previous beta. It never grants proof.
        row = (float(ts), sample[0], sample[1] | dtank.OBSERVED | (128 if previous_unknown else 0))
        await ds.insert_live(db.path, row, lambda restored: ack.append(row), [])
        rows.append(row)
    try:
        # A separate verified 53-degree run must remain a valid lower bound.
        if scenario == "known_lower_unknown_higher":
            await report(60, 50.0, True, OFF)
            await report(120, 53.0, True, OFF)
            await report(180, 53.0, False, OFF)
        if scenario == "previous_unknown_flag_then_proven":
            await report(60, 50.0, True, UNKNOWN, previous_unknown=True)
            await report(120, 58.0, True, UNKNOWN, previous_unknown=True)
            await report(180, 58.0, False, UNKNOWN)
            await report(600, 50.0, True, OFF)
            await report(660, 53.0, True, OFF)
            await report(720, 53.0, False, OFF)
        else:
            evidence = {"explicit_off": OFF, "heater_on": ON, "unknown": UNKNOWN}.get(scenario, {})
            await report(600, 50.0, True, OFF if scenario == "partly_unknown" else evidence)
            await report(660, 58.0, True, UNKNOWN if scenario == "partly_unknown" else evidence)
            await report(720, 58.0, False, evidence)
        assert ack == rows and await ds.fetch(db._require(), 0) == rows
    finally:
        await db.async_close()
    reopened = CycleDB(str(tmp_path / "cycle.db"))
    await reopened.async_open()
    try:
        stored = await ds.fetch(reopened._require(), 0)
        assert stored == rows
        async with reopened._require().execute("PRAGMA quick_check") as cur:
            assert [tuple(x) for x in await cur.fetchall()] == [("ok",)]
        # Use the actual history-to-usage output rather than calling hp_max directly.
        result = dtank.usage(stored, 230.0, 0, week_start=0)
        assert result["hp_max_proven_tank_c"] == expected, (scenario, result["hp_max_proven_tank_c"], stored)
        if scenario == "previous_unknown_flag_then_proven":
            assert not dtank.may_heat_to(result, 57.0, 51.0)
    finally:
        await reopened.async_close()


@pytest.mark.parametrize(("saved", "resolved", "expected"), [
    ({"dhw_tank": "sensor.tank"}, {"mode": "p1p2", "saved_map": True, "mapping": {"dhw_tank": "sensor.tank"}},
     frozenset({ATTR_BUH_STEP1, ATTR_BUH_STEP2})),
    ({"dhw_tank": "sensor.tank", "buh1": "binary_sensor.buh"}, {"mode": "p1p2", "saved_map": True,
      "mapping": {"dhw_tank": "sensor.tank", "buh1": "binary_sensor.buh"}}, frozenset({ATTR_BUH_STEP2})),
    ({}, {"mode": "p1p2", "saved_map": False, "mapping": {"dhw_tank": "sensor.tank"}}, frozenset()),
    ({"dhw_tank": "sensor.tank"}, {"mode": "p1p2", "saved_map": True, "mapping": {"dhw_tank": "sensor.other"}}, frozenset()),
])
def test_only_explicit_saved_p1p2_optional_absence_counts(saved, resolved, expected):
    coordinator = SimpleNamespace(source_type="p1p2", p1p2_map=saved, _source_resolution=resolved)
    absent = _known_absent_heaters(coordinator)
    assert absent == expected
    assert _known_absent_heaters(SimpleNamespace(source_type="auto", p1p2_map=saved, _source_resolution=resolved)) == frozenset()
    attrs = {"DHW tank temp. (R5T)": 58.0, "BSH": "OFF"}
    sample = SimpleNamespace(state="running", mode="dhw", attrs=attrs)
    result = sample_of(sample, absent_heaters=absent)
    assert bool(result[1] & dtank.HEATER_OFF_PROVEN) == (expected == {ATTR_BUH_STEP1, ATTR_BUH_STEP2})
    # A missing booster is never treated as declared absent, even on a saved P1/P2 map.
    attrs.pop("BSH")
    assert not sample_of(sample, absent_heaters=absent)[1] & dtank.HEATER_OFF_PROVEN


@pytest.mark.parametrize("flags", [dtank.HEATING | dtank.OBSERVED, dtank.HEATING | dtank.HEATER_OFF_PROVEN,
                                   dtank.HEATING | dtank.HEATER_OFF_PROVEN | dtank.OBSERVED | dtank.HOURLY])
def test_legacy_or_reconstructed_rows_do_not_certify_capacity(flags):
    rows = [(0.0, 50.0, flags), (60.0, 58.0, flags), (120.0, 58.0, dtank.OBSERVED)]
    result = dtank.usage(rows, 230.0, 0.0, week_start=0.0)
    assert result["hp_max_proven_tank_c"] is None
    assert result["reheats_today"] == 1 and result["tank_c"] == 58.0


def test_missing_heating_minutes_do_not_make_a_verified_peak():
    flags = dtank.HEATING | dtank.OBSERVED | dtank.HEATER_OFF_PROVEN
    rows = [(0.0, 50.0, flags), (600.0, 58.0, flags), (660.0, 58.0, dtank.OBSERVED)]
    assert dtank.hp_max(rows, proven=True) is None
    rows[1] = (60.0, 58.0, flags)
    assert dtank.hp_max(rows, proven=True) == 58.0


def test_absent_booster_cannot_be_asserted_by_the_optional_buh_map():
    snap = SimpleNamespace(state="running", mode="dhw", attrs={"DHW tank temp. (R5T)": 58.0, **{
        ATTR_BUH_STEP1: "OFF", ATTR_BUH_STEP2: "OFF"}})
    assert not sample_of(snap, absent_heaters=frozenset({"BSH"}))[1] & dtank.HEATER_OFF_PROVEN


@pytest.mark.parametrize("snapshot", ["live", "stale", "unavailable", "retained"])
async def test_actual_live_writer_persists_proof_only_for_current_snapshot(hass, freezer, snapshot):
    entry = await _setup(hass)
    c = _coord(entry)
    usage = c.dhw_tank
    freezer.tick(60)
    now = time.time()
    attrs = {**c.data.attrs, ATTR_DHW_TANK_TEMP: 58.0, **OFF}
    hass.states.async_set(c.source_entity, "Online", attrs)
    c.data.attrs = attrs
    c.data.state, c.data.mode = "running", "dhw"
    c.data.last_success_ts = now - 180 if snapshot == "stale" else now
    c.data.hydraulics_source_unavailable = snapshot == "unavailable"
    c.data.retained_individual = snapshot == "retained"
    assert await usage.async_sample(now)
    rows = await ds.fetch(c.db._require(), int(now) // 60 * 60, until=int(now) // 60 * 60)
    assert len(rows) == 1
    flags = rows[0][2]
    assert dtank.observed(flags) and bool(flags & dtank.HEATING)
    assert bool(flags & dtank.HEATER_OFF_PROVEN) == (snapshot == "live")


def test_learning_keeps_its_limit_and_a_reheat_proves_only_itself():
    def run(start, top, flags):
        return [(start, 45.0, flags), (start + 60, top, flags), (start + 120, top, dtank.OBSERVED)]
    unproven = dtank.HEATING | dtank.OBSERVED
    proven = unproven | dtank.HEATER_OFF_PROVEN
    rows = run(0.0, 58.0, unproven) + run(9000.0, 53.0, proven)
    result = dtank.usage(rows, 230.0, 0.0, week_start=0.0)
    assert (result["hp_max_tank_c"], result["hp_max_proven_tank_c"]) == (58.0, 53.0)     # advice keeps 58, Automatic gets 53
    assert not dtank.may_heat_to(result, 58.0, 50.0) and dtank.may_heat_to(result, 53.0, 50.0)
    assert dtank.hp_max(rows + run(18000.0, 57.0, unproven), proven=True) == 53.0       # nor does a later one
    assert dtank.hp_max(rows + run(18000.0, 57.0, proven), proven=True) == 57.0


@pytest.mark.parametrize(("usage", "goal", "allowed"), [
    ({"hp_max_tank_c": 59.0}, 52.0, False), ({"hp_max_tank_c": 59.0}, 50.0, True), ({"hp_max_proven_tank_c": None}, 45.0, True),
    ({"hp_max_proven_tank_c": 57.0}, 57.0, True), ({"hp_max_proven_tank_c": 57.0}, 58.0, False)])
def test_only_proof_allows_more_than_the_own_setting(usage, goal, allowed):
    assert dtank.may_heat_to(usage, goal, 50.0) is allowed


@pytest.mark.parametrize(("state", "read"), [("off", True), ("on", True), ("unavailable", False), (None, False)])
async def test_separate_espaltherma_sensors_deliver_the_heater_in_the_tank(hass, state, read):
    from custom_components.daikin_cycle_ml.engine.espaltherma_v2.resolver import resolve_attrs
    if state is not None:
        hass.states.async_set("binary_sensor.espaltherma_bsh", state)
    found = resolve_attrs(hass)
    assert ("BSH" in found.attrs) is read and "BSH" not in found.missing_consumed
    assert found.entity_ids.get("BSH") == ("binary_sensor.espaltherma_bsh" if read else None)
