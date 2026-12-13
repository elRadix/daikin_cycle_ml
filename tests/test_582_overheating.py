"""#582: an underfloor install with a fixed flow temperature (EPRA08EAV3,
5 Dec diagnostics in the corpus). The heat-loss fit stayed unpublished
(negative internal gains), the room ran above the comfort maximum on mild
days without a curve advice, and an idle day lost its coverage to a "DHW"
label that stayed on while the compressor stood still.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest

from custom_components.daikin_cycle_ml.coordinator import _recent_overheat_k
from custom_components.daikin_cycle_ml.engine import building_day as bd
from custom_components.daikin_cycle_ml.engine import heat_loss as hl
from custom_components.daikin_cycle_ml.engine.cop_analyzer import (
    CopSample,
    analyze_stooklijn,
    curve_flatness,
)

FIX = Path(__file__).parent / "fixtures/diagnostics/epra08eav3_1_36_1_95d43f8546_202612050905.json"
DOC = json.loads(FIX.read_text())
HL = DOC["entities"]["sensor:building_heat_loss"]["attributes"]
DAYS = DOC["period_reports"]["building_day_last7"]
TODAY = dt.date(2026, 12, 5)


def _rows() -> list[tuple[int, dict]]:
    """The 32 heat-loss points of the report as day rows (a whole day each)."""
    out = []
    for p in HL["points"]:
        out.append(((TODAY - dt.date.fromisoformat(p["day"])).days, {
            "day": p["day"], "outdoor_mean": p["t_out"], "indoor_mean": p["t_out"] + p["dt_k"],
            "indoor_drift": 0, "heat_sh_signed_kwh": p["p_w"] * 24 / 1000, "heat_sh_s": 86400,
            "heat_off_s": 0, "day_len_s": 86400, "building_reconstructed": p["rec"],
            "sun_h": None if p["rec"] else p["sun"] * 24}))
    return out


# --- heat loss: gains cannot be negative ---------------------------------------

def test_report_fit_was_unpublished_with_negative_gains():
    assert HL["published"] is False and HL["reason"] == "poor_fit" and HL["gains_w"] < 0


def test_fit_through_origin_publishes_ua():
    res = hl.fit(_rows())
    # free fit: UA 135.7, gains -789 W, R² 0.36 -> refit with G = 0:
    # UA = Σ w·dT·P / Σ w·dT² = 181.6 W/K, σ 5.3 W/K (2.9 % < 5 %)
    assert res["gains_clamped"] is True and res["gains_w"] == 0
    assert res["ua_w_k"] == pytest.approx(181.6, abs=0.2)
    assert res["sigma_w_k"] == pytest.approx(5.3, abs=0.2)
    assert res["published"] is True and res["reason"] is None and res["scatter"] is True
    # agrees with the install's other estimates
    assert 150 < res["ua_w_k"] < HL["ua_night_w_k"]


def test_positive_gains_keep_the_free_fit():
    rows = [(0, {**r, "heat_sh_signed_kwh": (180 * (r["indoor_mean"] - r["outdoor_mean"]) - 300) * 24 / 1000})
            for _, r in _rows()]
    res = hl.fit(rows)
    assert "gains_clamped" not in res and res["gains_w"] == pytest.approx(300, abs=1)
    assert res["published"] is True and "scatter" not in res


def test_scattered_imprecise_fit_stays_unpublished():
    rows = _rows()[:16]
    for i, (_, r) in enumerate(rows):
        r["heat_sh_signed_kwh"] *= 1.8 if i % 2 else 0.3      # ±75 % per day
    res = hl.fit(rows)
    assert res["published"] is False and res["reason"] == "poor_fit"


# --- overheating ---------------------------------------------------------------

def test_overheating_days_from_the_report():
    over = hl.overheating(DAYS, 22.0, "2026-12-05")
    # 12-02 22.06 (0.06 K, inside the 0.3 K margin), 12-03 22.51
    assert [d["day"] for d in over["days"]] == ["2026-12-03"]
    assert over["max_excess_k"] == pytest.approx(0.51)
    assert hl.overheating(DAYS, None, "2026-12-05") is None


def test_recent_overheat_k_window():
    over = {"overheating": hl.overheating(DAYS, 22.0, "2026-12-05")}
    now = dt.datetime(2026, 12, 5, 9, 0).timestamp()
    assert _recent_overheat_k(over, now) == pytest.approx(0.51)
    later = dt.datetime(2026, 12, 9, 9, 0).timestamp()
    assert _recent_overheat_k(over, later) is None
    assert _recent_overheat_k(None, now) is None
    assert _recent_overheat_k({"overheating": {"days": [{"day": "2026-12-04"}]}}, now) is None


def _samples(lwt: float = 30.4, n: int = 30) -> list[CopSample]:
    t0 = dt.datetime(2026, 12, 5, 8, 0).timestamp()
    return [CopSample(cop=5.9, lwt=lwt, outdoor=7.0, flow_lmin=13.8, defrost=False, data_quality="Good",
                      power_stable=True, mode="heating", ts=t0 - 60 * i) for i in range(n)][::-1]


def test_advice_lowers_the_curve_for_a_warm_room():
    kw = dict(comfort_min=21.0, indoor_avg=21.08, rt_setpoint=21.0, setpoint_lwt=29.0,
              comfort_max=22.0, now=dt.datetime(2026, 12, 5, 9, 0).timestamp(), tracking_lwt=None)
    before = analyze_stooklijn(_samples(), **kw)
    assert before.state == "keep" and before.reason == "room_warm_enough"   # the report's advice
    limited = analyze_stooklijn(_samples(), overheat_k=0.51, **kw)
    assert limited.state == "keep" and limited.reason == "comfort_floor_reached"
    after = analyze_stooklijn(_samples(), overheat_k=0.51, **{**kw, "indoor_avg": 21.7})
    # 0.51 K / K_EMIT 0.20 = 2.55 -> 3 K cooler flow
    assert after.state == "lower_lwt" and after.reason == "room_too_warm"
    assert after.step_c == 3 and after.delta_c == -3.0 and after.doel_setpoint == 26.0
    assert after.slope_delta is not None and after.slope_delta < 0
    # a room now below the comfort minimum keeps the advice as it was
    cold = analyze_stooklijn(_samples(), overheat_k=0.51, **{**kw, "indoor_avg": 20.5})
    assert cold.state != "lower_lwt"


def test_curve_flatness_from_the_report_buckets():
    flat = curve_flatness(DOC["cop_analysis"]["buckets"])
    # bands with n >= 20: -6 .. 12 (14-16 has 14 samples) -> 18 K span, LWT 29.7 .. 31.4
    assert flat == {"flat": True, "lwt_spread_c": 1.7, "outdoor_span_k": 18}
    sloped = {f"{t}-{t + 2}": {"lwt": 35 - t * 0.5, "n": 50} for t in range(-6, 14, 2)}
    assert curve_flatness(sloped)["flat"] is False
    assert curve_flatness({"0-2": {"lwt": 30, "n": 50}}) is None


# --- idle day: a stale "DHW" label ---------------------------------------------

def _idle_view(**kw):
    a = dict(DOC["source"]["attributes"])
    a.update({"I/U operation mode": "DHW", "INV frequency (rps)": 0, "3way valve(On:DHW_Off:Space)": "OFF",
              "Leaving water temp. before BUH (R1T)": 24.1, "Leaving water temp. after BUH (R2T)": 24.1,
              "Inlet water temp.(R4T)": 24.0, "Flow sensor (l/min)": 13.8, **kw})
    return a


def test_stale_dhw_label_counts_as_space_circuit():
    p = bd.space_heat_kw(_idle_view())
    assert p is not None and 0 <= p < 0.2                  # 13.8 l/min x 0.1 K
    acc = bd.new_acc()
    for _ in range(2880):
        bd.tick(acc, _idle_view(), dt_s=30, indoor=21.2, indoor_src="controller", sun_elevation=None)
    f = bd.day_fields({"building": acc})
    assert f["heat_sh_s"] == 86400 and f["heat_sh_signed_kwh"] is not None


def test_real_tank_run_still_left_out():
    assert bd.space_heat_kw(_idle_view(**{"INV frequency (rps)": 40})) is None
    assert bd.space_heat_kw(_idle_view(**{"3way valve(On:DHW_Off:Space)": "ON"})) is None
    no_valve = _idle_view()
    no_valve.pop("3way valve(On:DHW_Off:Space)")
    assert bd.space_heat_kw(no_valve) is None
