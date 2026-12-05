"""#570: the heat-loss sun term fitted the switch between rebuilt and live days.

Install 1 (EPRA12EAV3, corpus file epra12eav3_1_36_0_...): 28 days rebuilt
from history (no sun value, read as 0) and, from 2026-11-29, live days with
the sun measured (about 0.066 of the day). The live days use less heat at
the same dT, and the sun coefficient bridged that level: solar_w 11,792 W.
Install 2 got -4,312 W, gains -651 W and a poor fit (r2 0.39).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from custom_components.daikin_cycle_ml.engine import heat_loss as hl

FIX = Path(__file__).parent / "fixtures" / "diagnostics" / "epra12eav3_1_36_0_441e207ca5_202611300027.json"
POINTS = json.loads(FIX.read_text())["entities"]["sensor:building_heat_loss"]["attributes"]["points"]
# the live days of install 1 as #570 reports them (building_heat_loss.points)
LIVE = [
    {"day": "2026-11-29", "dt_k": 20.34, "p_w": 4367, "t_out": 1.2, "sun": 0.066, "cov": 0.90, "rec": False},
    {"day": "2026-11-30", "dt_k": 19.05, "p_w": 4025, "t_out": 2.6, "sun": 0.066, "cov": 1.0, "rec": False},
    {"day": "2026-12-01", "dt_k": 15.86, "p_w": 4134, "t_out": 5.8, "sun": 0.065, "cov": 1.0, "rec": False},
]


def _row(p: dict) -> dict:
    """The day row a point came from."""
    return {"day": p["day"], "indoor_mean": p["t_out"] + p["dt_k"], "outdoor_mean": p["t_out"],
            "heat_sh_signed_kwh": p["p_w"] * 24 / 1000.0, "heat_sh_s": 86400 * max(p["cov"], 0.95),
            "heat_off_s": 0, "day_len_s": 86400, "building_reconstructed": p["rec"],
            "sun_h": None if p["rec"] else p["sun"] * 24}


def _fit(points: list[dict]) -> dict:
    newest = max(p["day"] for p in points)
    age = {d: i for i, d in enumerate(sorted({p["day"] for p in points}, reverse=True))}
    assert newest in age
    return hl.fit((age[p["day"]], _row(p)) for p in points)


def test_rebuilt_days_have_no_sun_value():
    p, _ = hl.day_point(_row(POINTS[0]))
    assert p["sun"] == 0 and p["sun_known"] is False
    p, _ = hl.day_point(_row(LIVE[0]))
    assert p["sun"] == pytest.approx(0.066) and p["sun_known"] is True


def test_three_live_days_do_not_fit_a_sun_term():
    before = _fit(POINTS)
    assert before["published"] and before["solar_w"] is None
    after = _fit(POINTS + LIVE)
    # before #570: solar_w ~11,800 W from the rebuilt/live switch
    assert after["solar_w"] is None
    assert after["published"] and after["ua_w_k"] == pytest.approx(before["ua_w_k"], rel=0.25)
    assert after["gains_w"] < 5000


def _live_days(n: int, solar_w: float) -> list[dict]:
    """Live days of a house with UA 150 W/K, gains 300 W and the given sun gain."""
    out = []
    for i in range(n):
        t_out, sun = -2.0 + i * 1.1, 0.02 + (i % 5) * 0.06
        dt_k = 21.0 - t_out
        out.append({"day": f"2026-12-{i + 1:02d}", "dt_k": dt_k, "t_out": t_out, "sun": sun, "cov": 1.0,
                    "rec": False, "p_w": 150 * dt_k - 300 - solar_w * sun})
    return out


def test_the_sun_term_is_learned_from_measured_days():
    res = _fit(_live_days(16, 2000.0))
    assert res["solar_w"] == pytest.approx(2000, abs=1)
    assert res["ua_w_k"] == pytest.approx(150, abs=0.1) and res["gains_w"] == pytest.approx(300, abs=1)
    # rebuilt days in the window do not move it: they take the measured mean
    mixed = [{**p, "day": f"2026-10-{i + 1:02d}", "rec": True, "p_w": p["p_w"] + 400}
             for i, p in enumerate(_live_days(16, 0.0))]
    res = _fit(_live_days(16, 2000.0) + mixed)
    assert res["solar_w"] == pytest.approx(2000, rel=0.2)


def test_a_negative_sun_gain_drops_the_term():
    res = _fit(_live_days(16, -1500.0))
    assert res["solar_w"] is None
    assert res["ua_w_k"] > 0
