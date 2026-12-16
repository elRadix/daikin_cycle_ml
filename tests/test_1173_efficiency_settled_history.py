"""#1173: heating observations are not settled without recorded phase coverage."""
from __future__ import annotations

import shutil
from datetime import datetime, timedelta

import pytest

from tests.test_efficiency_native_card import _case, _run, _set, _settled

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
ROLES = ("compressor_running", "defrost_active", "dhw_active", "buh_active")


def _sample():
    return _set(_settled(_case(), lwt_c=32.4), "thermal_power_live", input_flow_lmin=0)


def test_absent_or_unknown_phase_history_does_not_confirm_settled_heat():
    cases = {"fully_observed": _sample()}
    for role in ROLES:
        for missing in (True, False):
            case = _sample()
            eid = next(i for i, e in case["entities"].items() if e["translation_key"] == role)
            if missing:
                case["history"].pop(eid)
            else:
                start = datetime.fromisoformat(case["now"]).timestamp() - 24 * 3600
                case["history"][eid] = [{"s": "unavailable", "lu": start}]
            cases[f"{role}_{missing}"] = case
    out = _run(cases)["cases"]
    assert out["fully_observed"]["v"]["tracker"] == ["watch", "trk_below"]
    for name in set(cases) - {"fully_observed"}:
        assert out[name]["v"]["tracker"] == ["info", "trk_collecting"], name
        assert out[name]["live"]["win"]["min"] == 0, name
    for name, result in out.items():
        assert result["v"]["hydraulics"] == ["bad", "h_no_flow"], name


def test_phase_evidence_must_cover_the_interval_with_no_unknown_gap():
    case = _sample()
    eid = next(i for i, e in case["entities"].items() if e["translation_key"] == "dhw_active")
    end = datetime.fromisoformat(case["now"]).timestamp()
    case["history"][eid] += [
        {"s": "unknown", "lu": end - 45 * 60 - 30},
        {"s": "off", "lu": end - 12 * 60},
    ]
    tested = _run({"gap": case})["cases"]["gap"]
    assert 0 < tested["live"]["win"]["min"] < 30
    assert tested["v"]["tracker"] == ["info", "trk_collecting"]
    assert tested["v"]["hydraulics"] == ["bad", "h_no_flow"]


def test_live_snapshot_does_not_backfill_missing_recorder_history():
    case = _sample()
    eid = next(i for i, e in case["entities"].items() if e["translation_key"] == "compressor_running")
    case["history"].pop(eid)
    case["states"][eid].update(state="on", last_changed="2026-11-18T00:00:00+00:00")
    tp = next(i for i, e in case["entities"].items() if e["translation_key"] == "thermal_power_live")
    when = datetime.fromisoformat(case["now"]) + timedelta(seconds=1)
    case["states"][tp]["last_updated"] = when.isoformat()
    case["append_live"] = True
    result = _run({"live_only": case})["cases"]["live_only"]
    assert result["samples"] == len(case["history"][tp]) + 1
    assert result["live"]["win"]["min"] == 0
    assert result["v"]["tracker"] == ["info", "trk_collecting"]


@pytest.mark.parametrize("fresh_thermal", [False, True])
def test_live_phase_updates_cut_recorder_coverage(fresh_thermal):
    cases = {}
    for state in ("unavailable", "off"):
        for replace_history in (False, True):
            case = _sample()
            end = datetime.fromisoformat(case["now"])
            role_ids = {e["translation_key"]: i for i, e in case["entities"].items()}
            updated = end + timedelta(seconds=int(fresh_thermal))
            case["states"][role_ids["thermal_power_live"]]["last_updated"] = updated.isoformat()
            case["states"][role_ids["dhw_active"]].update(
                state=state, last_changed=(end - timedelta(minutes=45)).isoformat(),
            )
            case.update(append_live=True, replace_history=replace_history)
            cases[f"{state}_{replace_history}"] = case
    out = _run(cases)["cases"]
    for name in cases:
        row = out[name]
        assert row["live"]["win"]["min"] < 30, name
        assert row["v"]["tracker"] == ["info", "trk_collecting"], name
        assert row["v"]["hydraulics"] == ["bad", "h_no_flow"], name
        assert len(row["phases"]["dhw_active"]) == (3 if name.startswith("off") else 2), name
        assert row["phases"]["dhw_active"][-1]["state"] == name.split("_")[0]


def test_recovery_starts_when_defrost_is_confirmed_off_not_unavailable():
    case = _sample()
    role_ids = {e["translation_key"]: i for i, e in case["entities"].items()}
    now = datetime.fromisoformat(case["now"]).timestamp()
    tp = role_ids["thermal_power_live"]
    start = now - 60 * 60
    attrs = case["history"][tp][0]["a"]
    case["history"][tp] = [{"s": "2", "lu": start + i * 60, "a": attrs} for i in range(61)]
    case["history"][role_ids["defrost_active"]] = [
        {"s": "on", "lu": now - 70 * 60},
        {"s": "unavailable", "lu": now - 55 * 60},
        {"s": "off", "lu": now - 35 * 60},
    ]
    tested = _run({"recovery": case})["cases"]["recovery"]
    assert tested["live"]["win"]["min"] == 15
    assert tested["v"]["tracker"] == ["info", "trk_collecting"]
    assert tested["v"]["hydraulics"] == ["bad", "h_no_flow"]


@pytest.mark.parametrize("fresh_thermal", [False, True])
def test_same_value_reconnection_does_not_certify_the_previous_unknown_tail(fresh_thermal):
    cases = {}
    for kind in ("missing", "reconstructed", "matching"):
        case = _sample()
        end = datetime.fromisoformat(case["now"])
        role_ids = {e["translation_key"]: i for i, e in case["entities"].items()}
        case["states"][role_ids["thermal_power_live"]]["last_updated"] = (
            end + timedelta(seconds=int(fresh_thermal))
        ).isoformat()
        dhw = role_ids["dhw_active"]
        live_stamp = end - timedelta(minutes=1)
        if kind == "matching":
            live_stamp = end - timedelta(hours=25)
        elif kind == "reconstructed":
            case["history"][dhw] += [
                {"s": "on", "lu": (end - timedelta(minutes=2)).timestamp()},
                {"s": "off", "lu": live_stamp.timestamp()},
            ]
        case["states"][dhw].update(state="off", last_changed=live_stamp.isoformat())
        case.update(append_live=True, replace_history=True)
        cases[kind] = case
    out = _run(cases)["cases"]
    assert out["missing"]["live"]["win"]["min"] == 0
    assert out["missing"]["v"]["tracker"] == ["info", "trk_collecting"]
    for name in ("reconstructed", "matching"):
        assert out[name]["live"]["win"]["min"] >= 30, name
        assert out[name]["v"]["tracker"] == ["watch", "trk_below"], name
    for name, result in out.items():
        assert result["v"]["hydraulics"] == ["bad", "h_no_flow"], name
