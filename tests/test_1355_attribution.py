"""Only restored changes with comparable metered evidence contribute to estimates."""
import sqlite3
from types import SimpleNamespace as NS

from custom_components.daikin_cycle_ml.native_savings import attribute, confirmation, cycles
from tests.test_1086_fleet import make


def windows(start):
    a = dict(start=start, end=start+900, uncontrolled=False, heat_kwh=4, electricity_kwh=1,
             gas_kwh=0, solar_kwh=.1, electric_rate=.3, export_rate=.05, gas_rate=.09,
             room_start_c=21, room_end_c=21, room_min_c=21, room_mean_c=21, target_c=20,
             outdoor_c=7, occupied=True, metered=True, complete=True, recovered=True,
             override=False, confounded=False)
    return [a, dict(a, start=start-3600, end=start-2700, uncontrolled=True, electricity_kwh=1.2)]


def test_comparison():
    e = dict(applied_at=5000, measured=5040, proposal="first")
    a, b = windows(5000)

    def match(rows, events=None):
        return attribute(events or [e], rows, 10000)

    assert match([a, b])["estimated_cost_saved"] == .06
    assert match([dict(a, electricity_kwh=1.4), b])["estimated_cost_saved"] == -.06
    for changes in (dict(override=True), dict(occupied=False), dict(room_mean_c=22),
                    dict(outdoor_c=8), dict(heat_kwh=6), dict(metered=False),
                    dict(room_min_c=19), dict(gas_kwh=None), dict(electric_rate=.2)):
        assert match([a, dict(b, **changes)])["estimated_cost_saved"] is None
    assert not match([a, b, dict(b, electricity_kwh=3)])["matched"]
    assert not match([a, a, b])["matched"]
    assert not match([a, b], [dict(e, measured=None)])["matched"]
    assert not match([a, b], [e, dict(e, applied_at=5030)])["matched"]
    assert not match([a, b], [e, dict(e, applied_at=1500, measured=1600)])["matched"]
    assert match([a, b, windows(8000)[0]], [e, dict(e, applied_at=8000, measured=8100)])["matched"] == 1


async def test_verified_sequence(hass, tmp_path):
    s = await make(hass, tmp_path)
    await s.start()
    assert await s.run() == "sending"
    s.observe()
    start = s.now
    assert await s.run(meter_pin="pin", meter_at=start) == "confirmed"
    assert await s.run() == "holding"
    assert await s.run(rollback=True) == "returning"
    s.observe()
    assert await s.run(meter_at=s.now) == "confirmed"
    events = await hass.async_add_executor_job(cycles, s.journal, s.item.feature, "pin")
    assert attribute(events, windows(start), start+901)["matched"] == 1
    assert not await hass.async_add_executor_job(cycles, s.journal, s.item.feature, "changed")


def test_missing_outcome_table():
    db = sqlite3.connect(":memory:")
    live = NS(meter_pin="p", meter_at=2)
    prior = dict(pending=-1, sent=1)
    state = NS(pending=0, phase="native", changes=[])
    confirmation(db, "test", live, prior, state)
    db.execute("CREATE TABLE model_state(key, value_json)")
    confirmation(db, "test", live, prior, state)
    assert db.execute("SELECT * FROM model_state").fetchall() == []
    db.close()


def test_conflicting_meter_evidence_cannot_be_filtered_into_a_saving():
    events = [dict(applied_at=5000, measured=5040, proposal="first")]
    a, b = windows(5000)
    for conflict in (dict(a, override=True), dict(b, confounded=True), dict(a, complete=False)):
        assert attribute(events, [a, b, conflict], 10000)["matched"] == 0
    pair = attribute(events, [a, b], 10000)["comparisons"][0]
    assert round(pair["baseline_cost"] - pair["actual_cost"], 5) == .06
    assert pair["target_c"] == 20
    assert pair["actual_room_mean_c"] == pair["baseline_room_mean_c"] == 21
    assert pair["baseline_start"] == b["start"] and pair["window_end"] == a["end"]
