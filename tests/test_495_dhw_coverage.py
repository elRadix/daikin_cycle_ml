"""Building card without valid days: hot-water time counted as missing heat.

Replay of a reported install (EPRA08EAV3, ESPAltherma v1, runs almost
24/7): every day had 70 995 - 81 580 s of space heat and 4 621 - 14 639 s
of hot water, so heat_sh_s / day stayed below 0.9 and the heat-loss fit
rejected 42 days as low_coverage. Hot-water time is zero space heat for
the house, not an unknown: it counts in the coverage.
"""
from __future__ import annotations

import datetime as dt

import pytest

from custom_components.daikin_cycle_ml.const import (
    ATTR_3WAY_VALVE,
    ATTR_DEFROST_OPERATION,
    ATTR_FLOW_SENSOR,
)
from custom_components.daikin_cycle_ml.engine import building_day as bd
from custom_components.daikin_cycle_ml.engine import heat_loss as hl
from custom_components.daikin_cycle_ml.storage import building_query as bq
from custom_components.daikin_cycle_ml.storage import reports as rs
from tests.test_495_building_day import HEAT
from tests.test_495_heat_loss import _mk_db

# day, outdoor_mean, indoor_mean, heat_sh_signed_kwh, heat_sh_s (building_day_last7)
# and the day's DHW runtime (daily_summary dhw total_duration_s), from the diagnostics
REPORTED = [
    ("2026-11-21", 3.3, 22.53, 64.949, 72234, 13349),
    ("2026-11-22", 2.3, 22.05, 68.998, 72768, 12657),
    ("2026-11-23", -0.4, 21.34, 78.077, 79394, 5970),
    ("2026-11-24", -0.6, 21.37, 116.073, 77770, 8431),
    ("2026-11-25", 0.7, 21.43, 87.514, 77165, 7828),
    ("2026-11-26", -0.4, 21.38, 93.817, 70995, 14639),
    ("2026-11-27", -2.1, 21.4, 110.289, 81580, 4621),
]


def _row(o, i, kwh, s):
    return {"outdoor_mean": o, "indoor_mean": i, "indoor_source": "cycles", "indoor_drift": None,
            "heat_sh_signed_kwh": kwh, "heat_sh_s": s, "sun_h": None}


def test_reported_days_are_valid():
    # without the DHW runtime only the 3 days with little hot water pass:
    # the diagnostics showed valid_days 3
    old = [d for d, o, i, kwh, s, _ in REPORTED if hl.day_point(_row(o, i, kwh, s))[1] is None]
    assert old == ["2026-11-23", "2026-11-24", "2026-11-27"]
    for _day, o, i, kwh, s, dhw in REPORTED:
        p, why = hl.day_point({**_row(o, i, kwh, s), "dhw_runtime_s": dhw})
        assert why is None and p["cov"] >= 0.98
        # the heat per second of the day is unchanged: DHW adds no space heat
        assert p["p_w"] == pytest.approx(kwh * 1000 * 3600 / 86400)


def test_new_rows_count_dhw_themselves():
    acc = bd.new_acc()
    bd.tick(acc, HEAT, dt_s=72000, indoor=21.0, indoor_src="sensor", sun_elevation=None)
    bd.tick(acc, {**HEAT, ATTR_3WAY_VALVE: "ON"}, dt_s=12000, indoor=21.0, indoor_src="sensor",
            sun_elevation=None)
    bd.tick(acc, {**HEAT, ATTR_FLOW_SENSOR: 0.0}, dt_s=2400, indoor=21.0, indoor_src="sensor",
            sun_elevation=None)
    f = bd.day_fields({"building": acc})
    assert f["heat_sh_s"] == 86400 and f["heat_off_s"] == 14400
    assert f["heat_sh_signed_kwh"] == pytest.approx(bd.space_heat_kw(HEAT) * 20.0, abs=0.01)
    # a row that has heat_off_s is not given the DHW runtime a second time
    row = {**f, "indoor_mean": 21.0, "outdoor_mean": 2.0, "day_len_s": 86400, "dhw_runtime_s": 12000}
    assert hl.day_point(row)[0]["cov"] == 1.0
    # nothing but known-off time: no space-heat value
    off = bd.new_acc()
    bd.tick(off, {**HEAT, ATTR_3WAY_VALVE: "ON"}, dt_s=600, indoor=21.0, indoor_src="sensor", sun_elevation=None)
    assert bd.day_fields({"building": off})["heat_sh_signed_kwh"] is None
    # not known off: flow 0 during a defrost, a boiler, a missing flow
    assert not bd.heat_known_off({**HEAT, ATTR_FLOW_SENSOR: 0.0, ATTR_DEFROST_OPERATION: "ON"})
    assert not bd.heat_known_off({k: v for k, v in HEAT.items() if k != ATTR_FLOW_SENSOR})
    boiler = bd.new_acc()
    bd.tick(boiler, {**HEAT, ATTR_3WAY_VALVE: "ON"}, dt_s=600, indoor=21.0, indoor_src="sensor",
            sun_elevation=None, boiler=True)
    assert boiler["heat_off_s"] == 0 and boiler["heat_sh_s"] == 0


async def test_query_adds_the_dhw_runtime(tmp_path):
    db = await _mk_db(tmp_path)
    try:
        rows = []
        for day, o, i, kwh, s, dhw in REPORTED:
            rows.append((day, "all", _row(o, i, kwh, s), [], True))
            rows.append((day, "dhw", {"runtime_s": dhw}, [], True))
        await rs.upsert_days(db._require(), rows)
        r = await bq.heat_loss(db._require(), "2026-11-28")
        assert r["valid_days"] == len(REPORTED) and "low_coverage" not in (r.get("rejected") or {})
        assert r["reason"] == "too_few_days"           # 7 of the 14 days needed
    finally:
        await db.async_close()


# rebuilt days of the same install (building_reconstructed, from cop_samples):
# day, t_out, t_in, heat_kwh, heat_sh_s, heating runtime_s, dhw runtime_s
REBUILT = [
    ("2026-10-30", 11.8, 23.71, 33.186, 23879, 22077, 5820),
    ("2026-10-31", 8.9, 23.13, 58.638, 43384, 42544, 9029),
    ("2026-11-01", 6.7, 23.34, 66.774, 63387, 61910, 3539),
    ("2026-11-19", 9.3, 22.75, 61.042, 50469, 49374, 14370),
    ("2026-11-20", 6.8, 22.78, 77.392, 68751, 67466, 4230),
]


def test_rebuilt_days_count_against_the_heating_runtime():
    for _day, o, i, kwh, s, run, dhw in REBUILT:
        row = {**_row(o, i, kwh, s), "building_reconstructed": True, "dhw_runtime_s": dhw}
        # day-based, even with the DHW time: the compressor's off hours are missing
        assert hl.day_point(row) == (None, "low_coverage")
        p, why = hl.day_point({**row, "heat_runtime_s": run})
        assert why is None and p["cov"] == 1.0
        assert p["p_w"] == pytest.approx(kwh * 1000 * 3600 / 86400)
    # a rebuilt day whose runs were only half sampled stays out
    half = {**_row(5.0, 21.0, 40.0, 30000), "building_reconstructed": True, "heat_runtime_s": 60000}
    assert hl.day_point(half) == (None, "low_coverage")
    # a live day is never judged by the runtime
    live = {**_row(5.0, 21.0, 40.0, 30000), "heat_off_s": 0, "heat_runtime_s": 30000}
    assert hl.day_point(live) == (None, "low_coverage")


async def test_query_adds_the_heating_runtime(tmp_path):
    db = await _mk_db(tmp_path)
    try:
        rows = []
        for day, o, i, kwh, s, run, dhw in REBUILT:
            rows.append((day, "all", {**_row(o, i, kwh, s), "building_reconstructed": True}, [], True))
            rows.append((day, "heating", {"runtime_s": run}, [], True))
            rows.append((day, "dhw", {"runtime_s": dhw}, [], True))
        for day, o, i, kwh, s, dhw in REPORTED:
            rows.append((day, "all", {**_row(o, i, kwh, s), "building_reconstructed": True}, [], True))
            rows.append((day, "dhw", {"runtime_s": dhw}, [], True))
        await rs.upsert_days(db._require(), rows)
        r = await bq.heat_loss(db._require(), "2026-11-28")
        assert r["valid_days"] == len(REBUILT) + len(REPORTED) == 12
        assert r["reconstructed_days"] == 12
    finally:
        await db.async_close()
