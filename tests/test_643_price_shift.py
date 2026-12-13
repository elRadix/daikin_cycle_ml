"""#643 PR 4: the pre-heat / coast decision, the week of prices and the
advice score (``engine/price_shift.py``), wired into the live flags, the
control roles, readiness and the cost tracker's excluded days."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import price_cost_tracker as pct
from custom_components.daikin_cycle_ml.control import ControlTracker
from custom_components.daikin_cycle_ml.engine import advice as adv
from custom_components.daikin_cycle_ml.engine import control_tracker as ct
from custom_components.daikin_cycle_ml.engine import price_shift as ps
from custom_components.daikin_cycle_ml.engine import readiness as rd

H = 3600.0
T0 = 1_765_000_000.0
PLAN = {"house": {"ok": True}, "saving_cost": 0.4,
        "actions": [{"kind": "coast", "start": T0 + 5 * H, "end": T0 + 7 * H},
                    {"kind": "preheat", "start": T0 + 2 * H, "end": T0 + 4 * H},
                    {"kind": "cheap", "start": T0, "end": T0 + H}]}


def test_decide() -> None:
    utc = dt.UTC
    assert ps.decide(None, now=T0, defrost=False, solar_want=False)["reason"] == "no_plan"
    assert ps.decide({"house": {"ok": True}, "actions": []}, now=T0, defrost=False,
                     solar_want=False)["reason"] == "no_action"
    nxt = ps.decide(PLAN, now=T0, defrost=False, solar_want=False, tz=utc, lang="nl")
    assert nxt["want"] is None and nxt["reason"] == "not_yet" and nxt["window"]["kind"] == "preheat"
    assert nxt["window"]["text"].startswith("Voorstoken") and "0.40" in nxt["window"]["text"]
    now = ps.decide(PLAN, now=T0 + 3 * H, defrost=False, solar_want=False, tz=utc, lang="xx")
    assert now["want"] == "preheat" and now["window"]["minutes"] == 60 and now["window"]["text"].startswith("Pre-heat")
    assert ps.decide(PLAN, now=T0 + 3 * H, defrost=False, solar_want=True)["reason"] == "solar"   # solar wins
    assert ps.decide(PLAN, now=T0 + 3 * H, defrost=True, solar_want=False)["reason"] == "defrost"
    assert ps.decide(PLAN, now=T0 + 6 * H, defrost=True, solar_want=False)["want"] == "coast"  # a coast in a defrost
    assert ps.decide(PLAN, now=T0 + 8 * H, defrost=False, solar_want=False)["reason"] == "done"


def test_prices_and_advice_score() -> None:
    rows = ps.keep_prices([[T0 - 8 * 86400.0, 0.1]], [{"ts": T0 + k * H, "v": 0.3 if 5 <= k < 7 else 0.1 if 2 <= k < 4
                                                       else 0.2} for k in range(24)] + [{"ts": T0 + 30 * H, "v": None}], T0 + 24 * H)
    assert len(rows) == 24 and rows[0] == [T0, 0.2]
    st = {"price_hours": rows}
    pre = {"slot_ts": T0 + 2 * H, "check_ts": T0 + 4 * H, "comfort_k": 1.0}
    out = ps.advice_outcome(pre, st)
    assert out is not None and out["right"] and out["price_window"] == 0.1
    assert not ps.advice_outcome({**pre, "comfort_k": -0.5}, st)["right"]                  # a coast there was wrong
    assert ps.advice_outcome({"slot_ts": T0 + 5 * H, "check_ts": T0 + 7 * H, "comfort_k": -0.5}, st)["right"]
    for bad in ({**pre, "comfort_k": 0}, {**pre, "check_ts": T0}, {"slot_ts": None}):
        assert ps.advice_outcome(bad, st) is None
    assert ps.advice_outcome(pre, {"price_hours": [[T0 + 2 * H, 0.1]]}) is None             # nothing around it
    assert ps.advice_outcome(pre, {}) is None
    assert adv.OUTCOMES["price_shift"] is ps.advice_outcome


def test_roles_readiness_and_conflicts() -> None:
    assert ct.BLUEPRINT_ROLES["cheap_hours_preheat"] == "price_shift" and ct.conflicts("cheap_hours_preheat", "cheap_hours_preheat")
    assert ("cheap_hours_preheat", "solar_boost") in ct.DEFER and ("damped_lwt_comfort_trim", "cheap_hours_preheat") in ct.DEFER
    assert "cheap_hours_preheat" in rd.GATED and "prices" in rd.NEEDS["cheap_hours_preheat"][0]


def test_shifted_days_left_out_of_the_profile(monkeypatch: pytest.MonkeyPatch) -> None:
    t = ControlTracker.__new__(ControlTracker)
    t.state = {"controllers": {
        "automation.p": {"role": "price_shift", "actions": [{"kind": "hold", "ts": T0}, {"kind": "advice", "ts": T0 + 86400},
                                                            {"kind": "step"}]},
        "automation.s": {"role": "solar_boost", "actions": [{"kind": "hold", "ts": T0 + 2 * 86400}]}}}
    c: Any = SimpleNamespace(control=t)
    assert pct.shifted_days(c, dt.UTC) == {dt.datetime.fromtimestamp(T0, dt.UTC).date().isoformat()}
    assert pct.shifted_days(SimpleNamespace(), dt.UTC) == set()
