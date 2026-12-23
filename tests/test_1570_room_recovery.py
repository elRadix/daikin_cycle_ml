"""#1570: what a hot-water run costs the room, a COP over the whole run, and
one reheat that stays one reheat.

The room fixture is a real home: 11 days of a room sensor that reports on
change, with its 11 hot-water runs.
"""
from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import aiosqlite
import pytest
from sqlalchemy.exc import OperationalError

from custom_components.daikin_cycle_ml import dhw_room_tracker as tracker
from custom_components.daikin_cycle_ml import dhw_usage as du
from custom_components.daikin_cycle_ml.const import ATTR_BUH_STEP1
from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator as Coord
from custom_components.daikin_cycle_ml.engine import dhw_room as room
from custom_components.daikin_cycle_ml.engine import dhw_tank as dt
from custom_components.daikin_cycle_ml.storage import dhw_cop_repair as repair
from homeassistant.core import State
from tests.test_efficiency_native_card import FRONT, ORDER, _case, _playwright
from tests.test_1564_efficiency_run_bands import BROWSER

DATA = json.loads((Path(__file__).parent / "fixtures/room_recovery_1570.json").read_text())
POINTS = [(float(t), v) for t, v in DATA["points"]]
RUNS = [(float(a), float(b)) for a, b in DATA["runs"]]
NOW = POINTS[-1][0]
W = {"unit_of_measurement": "W", "device_class": "power"}


# ---------- the room ----------
def test_real_runs_loss_and_recovery():
    rows = room.analyse(POINTS, RUNS, NOW)
    got = {(r["before_c"], r["low_c"], r["recovery_min"], r["status"]) for r in rows}
    assert {(22.3, 20.6, 116, "recovered"), (21.6, 20.6, 9, "recovered"), (21.5, 20.6, 7, "recovered")} <= got
    last = rows[-1]                                                  # 23 December, still on its way back
    assert (last["status"], last["loss_k"], last["recovery_min"], last["recovered_ts"]) == ("recovering", 1.4, None, None)
    assert last["expected_from_min"] <= last["expected_min"] <= last["expected_to_min"] == 12
    # total: from the start of the hot water, 65 min of run and 7 min of recovery
    assert next(r for r in rows if r["before_c"] == 21.5)["total_min"] == 72


def test_the_expectation_only_uses_earlier_runs_and_fits_the_real_time():
    rows = room.analyse(POINTS, RUNS, NOW)
    assert all(r["expected_min"] is None for r in rows if r["expected_runs"] < room.MIN_RUNS)
    judged = [r for r in rows if r["status"] == "recovered" and r["expected_runs"] >= 5]
    assert len(judged) == 3
    for r in judged:                                                 # 116 / 99, 9 / 9 and 7 / 9 minutes
        assert abs(r["recovery_min"] - r["expected_min"]) <= 0.2 * r["recovery_min"] + 2
    until = [p for p in POINTS if p[0] <= RUNS[-2][1] + 3600]
    assert room.analyse(until, RUNS[:-1], until[-1][0])[-1]["expected_min"] == rows[-2]["expected_min"]


def test_a_run_in_progress_and_the_edges():
    start, end = RUNS[-1]
    live = room.analyse(POINTS, [*RUNS[:-1], (start, None)], end - 1800)[-1]
    assert (live["status"], live["end_ts"], live["low_c"], live["expected_min"]) == ("running", None, 20.2, 7)
    h = 3600.0
    flat = [(0.0, 21.0), (h, 21.1)]
    assert room.analyse(flat, [(100.0, 2 * h)], 3 * h)[0]["status"] == "no_drop"
    warm = [(0.0, 21.0), (h, 20.5), (1.5 * h, 21.0)]                 # back before the run was over
    assert room.analyse(warm, [(100.0, 2 * h)], 3 * h)[0]["recovery_min"] == 0
    cold = [(0.0, 21.0), (h, 20.5), (5 * h, None), (6 * h, 20.6)]
    assert room.analyse(cold, [(100.0, 2 * h)], 15 * h)[0]["status"] == "not_recovered"
    assert room.analyse(cold, [(100.0, 2 * h)], 4 * h)[0]["status"] == "recovering"
    assert room.analyse(cold, [(8 * h, 9 * h)], 9 * h)[0]["before_c"] == 20.6
    assert room.analyse([(0.0, 21.0)], [(7 * h, 8 * h)], 9 * h) == []             # too old to be "before"
    assert room.analyse([(0.0, None)], [(100.0, 2 * h)], 3 * h) == []
    assert room.summary([(0.0, None)], RUNS, NOW) is None
    # a pause of ten minutes is the same run, five minutes of hot water is none
    assert room.merge([(0, 1000), (1600, 3000), (9000, 9300)]) == [(0, 3000)]
    assert room.merge([(0, 1000), (1100, None), (1200, 1300)]) == [(0, None)]


async def test_tracker_reads_history_once_then_follows_the_sensor(hass, monkeypatch):
    calls: list[str] = []

    async def reader(_hass, entity, attr, start):
        calls.append(entity)
        if len(calls) == 1:
            raise OperationalError("select", {}, Exception("locked"))
        return [(t, v) for t, v in POINTS if t < NOW - 600]

    async def runs(_conn, since):
        return [(a, b, False) for a, b in RUNS[:-1] if b >= since]

    monkeypatch.setattr(tracker.ds, "dhw_runs", runs)
    snap = SimpleNamespace(state="running", mode="dhw", cycle_start_ts=RUNS[-1][0])
    c = SimpleNamespace(indoor_temp_entity="sensor.room", data=snap)
    t = tracker.DhwRoom(hass, c, reader)
    await t.async_update(None, NOW)
    assert not calls and t.result is None                            # the sensor is not up yet
    hass.states.async_set("sensor.room", "68.0", {"unit_of_measurement": "°F"})
    await t.async_update(None, NOW)
    await t.async_update(None, NOW + 60)                             # waits before it tries again
    assert len(calls) == 1 and t.result is None
    hass.states.async_set("sensor.room", "20.0", {"unit_of_measurement": "°C"})
    await t.async_update(None, NOW + 700)
    await t.async_update(None, NOW + 760)
    assert len(calls) == 2 and t.points[-1] == (NOW + 700, 20.0)
    assert t.result["runs"][-1]["status"] == "running" and len(t.result["runs"]) == room.KEEP
    c.data = SimpleNamespace(state="running", mode="heating", cycle_start_ts=1.0)
    await t.async_update(None, NOW + 820)
    assert t.result["runs"][-1]["start_ts"] == RUNS[-2][0]
    c.indoor_temp_entity = None
    await t.async_update(None, NOW + 880)
    assert t.result is None and t.points == []


# ---------- one reheat ----------
def test_minutes_without_a_matching_report_do_not_split_a_run():
    seen, blind = dt.HEATING | dt.OBSERVED, dt.HEATING
    flags = [seen, blind, blind, seen, seen, *[blind] * 5, seen, 0, seen]
    rows = [(i * 60.0, 40.0, f) for i, f in enumerate(flags)]
    assert dt.observed_reheats(rows, 0, 9999) == [
        {"first_ts": 0.0, "last_ts": 600.0, "auxiliary": False}, {"first_ts": 720.0, "last_ts": 720.0, "auxiliary": False}]
    long = [(i * 60.0, 40.0, f) for i, f in enumerate([seen, *[blind] * 15, seen])]
    assert len(dt.observed_reheats(long, 0, 9999)) == 2              # that long is not proof


@pytest.mark.parametrize(("live", "proven"), [("40.5", True), ("40.0", True), ("47.0", False), ("unknown", False)])
async def test_a_tank_that_heats_up_is_still_a_current_report(hass, live, proven):
    """The snapshot is up to 30 s old and the tank has risen half a degree since."""
    hass.states.async_set("sensor.r5t", live)
    now = time.time()
    snap = SimpleNamespace(attrs={"DHW tank temp. (R5T)": 40.0}, source_entity_ids=("sensor.r5t",), last_sample_ts=now)
    c = SimpleNamespace(data=snap, _source_resolution={"mapping": {"dhw_tank": "sensor.r5t"}}, source_entity="sensor.x")
    temp, ts, _entity = du.DhwUsage(hass, c)._tank_observation()
    assert temp == 40.0 and (ts is not None) is proven


# ---------- the backup-heater meter ----------
@pytest.mark.parametrize(("watts", "step", "expected"), [
    ("-3.18", False, 0.0), ("-250", False, 0.0), ("2900", True, 2900.0), ("-2900", True, None), ("unavailable", False, None)])
def test_below_zero_is_off_unless_the_heater_runs(hass, watts, step, expected):
    hass.states.async_set("sensor.buh", watts, W)
    c = SimpleNamespace(hass=hass, buh_power_sensor="sensor.buh", power_sensor="sensor.hp",
                        data=SimpleNamespace(attrs={ATTR_BUH_STEP1: "ON" if step else "OFF"}))
    c._buh_meter_w_from_state = Coord._buh_meter_w_from_state
    assert Coord._power_from_buh_meter(c) == expected
    fresh = Coord._fresh_buh_meter_report(c, time.time())
    assert (fresh[0] if fresh else None) == expected


def test_a_reading_that_is_no_number_stays_unknown():
    for raw in ("nan", "-inf"):
        assert Coord._buh_meter_w_from_state(State("sensor.buh", raw, W)) is None


# ---------- the COP of a partly measured run ----------
async def test_partly_measured_runs_get_the_cop_of_their_energy(monkeypatch):
    start = RUNS[-1][0]
    day = 86400.0
    async with aiosqlite.connect(":memory:") as conn:
        assert await repair.repair(conn) == {"corrected": 0, "cleared": 0}          # a new database
        await conn.executescript(
            "CREATE TABLE cycles (id INTEGER PRIMARY KEY, start_ts, end_ts, duration_s, mode, thermal_kw_avg, cop_avg, buh_used);"
            "CREATE TABLE cop_samples (ts, mode); CREATE TABLE dhw_cop_meter_gaps (ts);"
            "CREATE TABLE daily_stats (day, mode, data_json);")
        # the real run: 6.78 kW over 6816 s = 12.8 kWh, 11 samples, then 10 gaps; day 12.855 / 3.212 kWh
        runs = [(1, start, 6816, 4.83, 0), (2, start - day, 6816, 4.5, 0), (3, start - 2 * day, 6816, 4.4, 0),
                (4, start - 3 * day, 6816, 3.3, 0), (5, start - 4 * day, 6816, 3.1, 1), (6, start - 5 * day, 6816, 4.2, 0)]
        await conn.executemany("INSERT INTO cycles VALUES (?,?,?,?,'dhw',6.78,?,?)",
                               [(i, s, s + n, n, cop, buh) for i, s, n, cop, buh in runs])
        for i, s, *_ in runs:
            await conn.executemany("INSERT INTO cop_samples VALUES (?, 'dhw')", [(s + 300 * k,) for k in range(20 if i == 4 else 11)])
            await conn.execute("INSERT INTO dhw_cop_meter_gaps VALUES (?)", (s + 5000,))
        local = repair.dt_util.as_local
        days = {i: local(repair.dt_util.utc_from_timestamp(s)).date().isoformat() for i, s, *_ in runs}
        await conn.executemany("INSERT INTO daily_stats VALUES (?, 'dhw', ?)", [
            (days[1], json.dumps({"th_kwh": 12.855, "el_kwh": 3.212})),
            (days[2], json.dumps({"th_kwh": 20.0, "el_kwh": 5.0})),                  # two runs that day
            (days[3], json.dumps({"th_kwh": None, "el_kwh": 5.0}))])
        assert await repair.repair(conn) == {"corrected": 1, "cleared": 3}
        async with conn.execute("SELECT cop_avg FROM cycles ORDER BY id") as cur:
            # run 4 was measured well enough, run 5 had the backup heater on
            assert [r[0] for r in await cur.fetchall()] == [4.0, None, None, 3.3, 3.1, None]


# ---------- the card ----------
SAYS = {"en": ("Real recovery", "Expected back"), "nl": ("Echt herstel", "Verwacht terug"), "fr": ("Retour réel", "Retour prévu"),
        "it": ("Recupero reale", "Rientro previsto"), "de": ("Tatsächliche Erholung", "Erwartet zurück")}


def _run(**kw):
    return {"start_ts": 0, "end_ts": 0, "status": "recovered", "before_c": 21.5, "low_c": 20.6, "low_ts": 0, "loss_k": 0.9,
            "recovered_ts": None, "recovery_min": None, "total_min": None, "expected_min": 9, "expected_from_min": 8,
            "expected_to_min": 40, "expected_runs": 8, **kw}


JS = BROWSER.replace('for (const mode of ["dhw","stale","heating"])', "for (const mode of Object.keys(D.rooms))").replace(
    "({c,lang,mode}) =>", "({c,lang,mode,given}) =>").replace("{c:D.case,lang:D.lang,mode}", "{c:D.case,lang:D.lang,mode,given:D.rooms[mode]}").replace(
    'mode !== "heating"', 'mode === "running"').replace(
    "room_c:20.4,room_setpoint_c:21,", "room_c:given.curve(t-N),room_setpoint_c:21.5,").replace(
    "const live = S[roles.thermal_power_live];", """const live = S[roles.thermal_power_live];
        if (hot === false) { hist[roles.dhw_active] = [{lu:N-9000,s:"off"},{lu:N+given.start,s:"on"},{lu:N+given.end,s:"off"}]; set("dhw_active","off",N+given.end); }
        S[roles.dhw_usage].attributes.room_recovery = {needed_runs:3,runs:given.runs.map(r=>Object.fromEntries(Object.entries(r).map(([k,v])=>[k,k.endsWith("_ts")&&v!==null?N+v:v])))};""").replace(
    "given.curve(t-N)", "(k=>k<given.start?21.4:k<given.end?Math.max(20,21.4-(k-given.start)/3600):Math.min(21.4,20+(k-given.end)/600))(t-N)").replace(
    "words:[", """room:el.shadowRoot.querySelector(".room-recovery")?.textContent||"",status:el.shadowRoot.querySelector(".room-recovery")?.dataset.roomStatus,
          marks:["lost","before","expected","back"].filter(k=>el.shadowRoot.querySelector(`[data-room-${k}]`)),legend:el.shadowRoot.textContent,
          words:[""")


def _render(lang, shot=""):
    older = _run(start_ts=-86400, end_ts=-82500, low_ts=-83000, recovered_ts=-82080, recovery_min=7, total_min=72)
    ended = {"start": -7200, "end": -2000}
    now = {"start_ts": -7200, "end_ts": -2000, "low_ts": -2100, "before_c": 21.4, "low_c": 20.0, "loss_k": 1.4,
           "expected_min": 7, "expected_from_min": 5, "expected_to_min": 12}
    rooms = {
        "back": {**ended, "runs": [older, _run(**now, recovered_ts=-1160, recovery_min=14, total_min=101)]},
        "late": {**ended, "runs": [_run(**now, status="recovering")]},
        "running": {"start": -3787, "end": 0, "runs": [older, _run(**{**now, "start_ts": -3787, "end_ts": None, "low_ts": -60, "expected_min": None, "expected_runs": 1}, status="running")]},
        "never": {**ended, "runs": [_run(**now, status="not_recovered")]},
        "warm": {**ended, "runs": [_run(**now, status="no_drop")]},
        "empty": {**ended, "runs": []},
    }
    case, eid = _case(), "sensor.daikin_cycle_ml_dhw_usage"
    owner = next(v for v in case["entities"].values() if v["translation_key"] == "hp_specs")
    case["entities"][eid] = {**owner, "entity_id": eid, "translation_key": "dhw_usage"}
    case["states"][eid] = {"entity_id": eid, "state": "1.4", "attributes": {}}
    done = subprocess.run(["node", "-e", JS], text=True, capture_output=True, timeout=110,
                          input=json.dumps({"case": case, "lang": lang, "shot": shot, "rooms": rooms, "files": [str(FRONT / f) for f in ORDER]}))
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
@pytest.mark.parametrize("lang", SAYS)
def test_the_comfort_graph_shows_loss_and_recovery(lang):
    out = _render(lang)
    real, due = SAYS[lang]
    back = out["back"]
    assert back["marks"] == ["lost", "before", "expected", "back"] and due in back["legend"]
    assert real in back["room"] and "14 min" in back["room"] and "7 min" in back["room"]
    assert "1.4 K" in back["room"].replace(",", ".") and "<" not in back["room"]
    assert out["late"]["marks"] == ["lost", "before", "expected"] and "33 min" in out["late"]["room"]
    assert out["running"]["marks"] == ["lost", "before"] and out["running"]["status"] == "running"
    assert "back" not in out["never"]["marks"] and out["never"]["status"] == "not_recovered"
    assert out["warm"]["marks"] == [] and out["warm"]["status"] == "no_drop" and due not in out["warm"]["legend"]
    assert out["empty"]["room"] == "" and out["empty"]["marks"] == []
    assert not any("{" in v["room"] or "undefined" in v["room"] or "NaN" in v["room"] for v in out.values())
