"""#1883: the saving counts less heat too, and every built-in function has its share."""
from __future__ import annotations

import datetime as dt
import json
import math
import subprocess
from pathlib import Path

import pytest

from custom_components.daikin_cycle_ml.engine import control_savings as cs
from custom_components.daikin_cycle_ml.engine import savings as sv
from tests.test_639_savings import VALUES, models_at

UTC = dt.UTC
D0 = dt.datetime(2026, 12, 1, tzinfo=UTC).timestamp()
DAY = 86400.0
FRONTEND = Path(__file__).parent.parent / "custom_components" / "daikin_cycle_ml" / "frontend"


def test_less_heat_counts_for_the_controlled_hours_only() -> None:
    base = sv.choose(None, VALUES, models_at, first_write_day=None, scheme="nl18", now=0)
    day = next(v for v in VALUES if v["day"] == "2026-12-01")
    mean = base["fit"]["t_in_mean"]
    off, half, on = (sv.judge({**day, "t_in": mean - 1.0}, base, 1.0, s) for s in (0.0, 0.5, 1.0))
    assert off["less_heat_kwh"] == 0 and off["room_kwh"] < 0
    assert on["less_heat_kwh"] == -on["room_kwh"] and half["less_heat_kwh"] == pytest.approx(on["less_heat_kwh"] / 2, abs=1e-3)
    assert on["saved_kwh"] == pytest.approx(off["saved_kwh"] + on["less_heat_kwh"], abs=2e-3)
    assert on["el_expected_kwh"] - on["el_kwh"] == pytest.approx(on["saved_kwh"], abs=2e-3)
    warm = sv.judge({**day, "t_in": mean + 1.0}, base, 1.0, 1.0)      # a warmer room is extra use, never hidden
    assert warm["less_heat_kwh"] < 0 and warm["saved_kwh"] < off["saved_kwh"]
    assert sv.aggregate([on, on])["less_heat_kwh"] == pytest.approx(2 * on["less_heat_kwh"], abs=0.06)
    # without a house scale there is no estimate of less heat
    assert sv.judge(day, {**base, "heat_scale": None}, 1.0, 1.0)["less_heat_kwh"] == 0


def test_the_functions_share_the_day() -> None:
    always = [(D0 - DAY, math.inf)]
    ctrls = cs.built_in({"room_temp_climate_start_stop": always, "damped_lwt_comfort_trim": [(D0, D0 + DAY / 2)],
                         "smart_hot_water": always, "quiet_hours": always, "learning_phase_guard": always})
    assert set(ctrls) == {"room_temp_climate_start_stop", "damped_lwt_comfort_trim", "smart_hot_water"}
    block = {"reason": None, "saved_kwh": 3.0, "less_heat_kwh": 1.0, "dhw_saved_kwh": 0.4}

    def rows(which: dict) -> dict:
        return {r["controller"]: r for r in cs.day_rows("2026-12-01", which, block=block, heating={"el_kwh": 9.0, "lwt_mean": 30.0},
                                                        t_out=5.0, price=0.5, now=D0 + 2 * DAY, tz=UTC)}
    pair = rows({k: ctrls[k] for k in ("room_temp_climate_start_stop", "smart_hot_water")})
    assert pair["room_temp_climate_start_stop"]["kwh_delta"] == 2.6 and pair["smart_hot_water"]["kwh_delta"] == 0.4
    assert {r["method"] for r in pair.values()} == {"measured"} and pair["smart_hot_water"]["cost_delta"] == 0.2
    three = rows(ctrls)
    assert three["room_temp_climate_start_stop"]["kwh_delta"] == 1.3      # two heating functions: half each
    assert three["damped_lwt_comfort_trim"]["kwh_delta"] == pytest.approx((1.6 * 0.5 + 1.0) / 2)
    assert sum(r["kwh_delta"] for r in three.values()) <= block["saved_kwh"]


def test_a_function_and_its_older_blueprint_are_one_row() -> None:
    money = {"currency": "EUR", "currency_status": "confirmed"}
    ctl = {"automation.room": {"blueprint": "room", "month": {"kwh_delta": 2.0, "cost_delta": 0.5, **money}, "total": {"kwh_delta": 2.0}},
           "room": {"blueprint": "room", "month": {"kwh_delta": 1.5, "cost_delta": 0.25, **money}, "week": {"kwh_delta": 1.5}},
           "smart_hot_water": {"blueprint": "smart_hot_water", "month": {"kwh_delta": None}}}
    code = f"""
      globalThis.window = globalThis;
      require({json.dumps(str(FRONTEND / 'dcm-planner-model.js'))});
      console.log(JSON.stringify(window.DaikinPlannerCardParts.model.savingsRows({json.dumps({'controllers': ctl})}, {{config: {{currency: "EUR"}}}})));"""
    out = json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout)
    assert [r["name"] for r in out] == ["room", "smart_hot_water"]
    assert out[0]["month"] == {"cost": 0.75, "kwh": 3.5} and out[0]["week"] == {"cost": None, "kwh": 1.5}
    assert out[0]["total"]["kwh"] == 2 and out[1]["month"] == {"cost": None, "kwh": None}
