"""#1676: ESPAltherma v1 on heat pumps without a boiler: not bivalent, the
room from the room sensor, pulses no bad runs, the seasonal COP in one pass."""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from custom_components.daikin_cycle_ml.coordinator import score_and_count
from custom_components.daikin_cycle_ml.engine.attribute_compat import build_compat_view
from custom_components.daikin_cycle_ml.engine.thermal import bivalent_present_from_attrs
from custom_components.daikin_cycle_ml.storage import building_history as bh
from custom_components.daikin_cycle_ml.storage import reports as rs
from custom_components.daikin_cycle_ml.storage.store import CycleStore
from tests.test_rollup_concurrency import _mk_db

CORPUS = Path(__file__).parent / "fixtures" / "diagnostics"
ERLA11 = "erla11dav3_2_0_0-beta_14_855f04b147_202612251816.json"
EPRA08 = "epra08eav3_2_0_0-beta_14_95d43f8546_202612251842.json"


def _diag(name):
    return json.loads((CORPUS / name).read_text())


@pytest.mark.parametrize("name", [ERLA11, EPRA08])
def test_v1_without_a_boiler_is_not_bivalent(name):
    attrs = _diag(name)["source"]["attributes"]
    assert attrs["Bivalent Operation"] == "OFF"
    assert bivalent_present_from_attrs(build_compat_view(attrs)) is False


async def test_a_new_room_sensor_corrects_the_units_fixed_value(tmp_path):
    days = [r for r in _diag(ERLA11)["period_reports"]["building_day_last7"] if r["day"] < "2026-12-25"]
    assert {(r["indoor_mean"], r["indoor_source"]) for r in days} == {(20.0, "controller")}
    room = {r["day"]: {"sum": 21.8 * 86400.0, "s": 86400.0} for r in days}
    db = await _mk_db(tmp_path)
    try:
        conn = db._require()
        await rs.upsert_days(conn, [(r["day"], "all", {**r, "indoor_s": 86400}, [], True) for r in days])
        assert await bh.fill_room(conn, room) == 0                      # the unit is the chosen source
        assert await bh.fill_room(conn, room, replace_unit=True) == len(days)
        stored = (await rs.fetch_days(conn, "2026-12-01", "2026-12-31", mode="all"))[0]["data"]
        assert (stored["indoor_mean"], stored["indoor_source"]) == (21.8, "statistics")
        # the next build of a day that is not final keeps it
        again = {**days[-1], "indoor_s": 86400}
        bh.keep_rebuilt(again, stored)
        assert (again["indoor_mean"], again["indoor_source"]) == (21.8, "statistics")
    finally:
        await db.async_close()


def test_a_pulse_is_neither_a_good_nor_a_bad_run():
    now = time.time()
    store = CycleStore()
    pulse = {"start_ts": now - 60, "end_ts": now, "duration_s": 60, "mode": "heating",
             "dT_max": 0.8, "dT_avg": 0.7, "rps_max": 10, "rps_avg": 10.0, "is_transient": 1}
    score_and_count(pulse, {}, store, now)
    assert pulse["quality_score"] is not None
    assert (store.get("good_cycles_today", 0), store.get("bad_cycles_today", 0)) == (0, 0)
    score_and_count({**pulse, "is_transient": 0}, {}, store, now)
    assert store.get("good_cycles_today", 0) + store.get("bad_cycles_today", 0) == 1


async def test_seasonal_cop_is_one_pass_in_the_database(tmp_path):
    db = await _mk_db(tmp_path)
    try:
        now = time.time()
        for age, cop, flagged in ((100, 4.0, 0), (200, 5.0, 0), (300, 0.0, 0), (400, 9.0, 1), (5000, 3.0, 0)):
            await db.async_insert_cop_sample({"ts": now - age, "cop": cop, "is_transition_artifact": flagged})
        assert await db.async_mean_cop_since((now - 1000, now - 10000, now - 50), now) == [(4.5, 2), (4.0, 3), (None, 0)]
    finally:
        await db.async_close()
