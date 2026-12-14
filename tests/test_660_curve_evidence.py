"""Low-load tracking and relative trim evidence for #660."""
from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml import curve_advice as ca
from custom_components.daikin_cycle_ml import curve_tracking as ct
from custom_components.daikin_cycle_ml.coordinator import DataSnapshot
from custom_components.daikin_cycle_ml.engine import curve_2pt, curve_evidence as ce
from custom_components.daikin_cycle_ml.engine.lwt_tracking import LwtMotion, Reading
from homeassistant.core import HomeAssistant
from tests.test_623_advice_dynamics import R1T, _coord
from tests.test_660_curve_2pt import HOUSE, _rows, load_now
from tests.test_660_curve_card_notify import _Db

NOW = datetime(2026, 12, 14, 12, tzinfo=UTC).timestamp()
DAY = 86400
SOURCE = "sensor.test_heat_pump"


def _frame(end: float, gap: float = 1.2) -> list[Reading]:
    return [Reading(end - 1800 + minute * 60, 30.0, 30.0 + gap, 25.0, True, True)
            for minute in range(31)]


def test_gap_is_setpoint_minus_actual_and_needs_covered_steady_low_load() -> None:
    good = _frame(NOW)
    assert ce.low_load_gap(good, NOW, 25.0) == 1.2
    assert ce.low_load_gap(_frame(NOW, -1.2), NOW, 25.0) == -1.2
    assert ce.low_load_gap(good[1:], NOW, 25.0) is None
    assert ce.low_load_gap(good[::3], NOW, 25.0) is None
    assert ce.low_load_gap(_frame(NOW - 3601), NOW, 25.0) is None
    assert ce.low_load_gap(_frame(NOW + 1), NOW, 25.0) is None
    for changes in ({"curve_ok": False}, {"settled": False}, {"rps": 40.0}, {"rps": 0.0},
                    {"lwt": float("inf")}, {"sp": None}, {"rps": True}, {"sp": 38.0}):
        rows = [replace(r, **changes) for r in good]
        assert ce.low_load_gap(rows, NOW, 25.0) is None
    assert ce.low_load_gap([replace(good[0], sp=31.8), *good[1:]], NOW, 25.0) is None
    assert ce.low_load_gap([replace(good[0], lwt=28.9), *good[1:]], NOW, 25.0) is None


def _hours(gaps: list[float], count: int = 2) -> dict[str, float]:
    return {str(int((NOW - n * DAY) / 3600) + h): gap
            for n, gap in enumerate(gaps, 1) for h in range(count)}


def test_tracking_waits_for_completed_distinct_local_days_and_agreement() -> None:
    zone = ZoneInfo("Europe/Brussels")
    assert ce.tracking_summary(_hours([1.2, 1.4, 1.0]), NOW, zone) == {"days": 3, "gap_k": 1}
    assert ce.tracking_summary(_hours([1.2, 1.4, 1.0], 1), NOW, zone) == {"days": 0, "gap_k": None}
    assert ce.tracking_summary(_hours([1.2, -1.4, 1.0]), NOW, zone) == {"days": 3, "gap_k": None}
    historic = _hours([1.2, 1.0, 1.0])
    historic[str(int(NOW / 3600))] = 2.9
    historic[str(int((NOW - 9 * DAY) / 3600))] = 2.9
    assert ce.tracking_summary(historic, NOW, zone) == {"days": 3, "gap_k": 1}


def _trim() -> dict:
    entity = "number.offset"
    return {"entity_roles": {entity: "lwt_offset", "climate.offset": "lwt_offset", "number.target": "lwt_absolute"},
            "controllers": {"trim": {"blueprint": "damped_lwt_comfort_trim", "actions": [
                 {"kind": "step", "ts": NOW - n * DAY, "entity": entity, "new": v}
                 for n, v in [(3, 1.0), (2, 2.0), (1, 2.0), (1, 4.0), (8, 8.0), (-1, 4.0)]
            ] + [{"kind": "advice", "ts": NOW - DAY, "entity": entity, "new": 9.0},
                 {"kind": "step", "ts": NOW - DAY, "entity": "number.target", "new": 35.0},
                 {"kind": "step", "ts": NOW - DAY, "entity": entity, "new": "bad"},
                 {"kind": "step", "ts": NOW - DAY, "entity": entity, "new": 20.0}]}}}


def test_trim_only_uses_known_relative_steps_and_not_other_ownership() -> None:
    state = _trim()
    assert ce.trim_summary(state, NOW, UTC) == {"days": 3, "offset_k": 2.0}
    steps = state["controllers"]["trim"]["actions"]
    state["changes"] = [{"ts": NOW - DAY * 1.5, "entity": "climate.offset", "by": "readback"}]
    assert ce.trim_summary(state, NOW, UTC)["offset_k"] == 2.0
    state["changes"].append({"ts": NOW - DAY * 1.5, "entity": "climate.offset", "by": "external"})
    assert ce.trim_summary(state, NOW, UTC) == {"days": 1, "offset_k": None}
    state["changes"] = []
    state["controllers"]["other"] = {"blueprint": "solar_boost", "actions": [
        {"ts": NOW - DAY * 1.5, "entity": "climate.offset", "kind": "step", "new": 1.0}]}
    assert ce.trim_summary(state, NOW, UTC) == {"days": 1, "offset_k": None}
    state["controllers"]["other"] = {"blueprint": "damped_lwt_comfort_trim", "actions": steps}
    assert ce.trim_summary(state, NOW, UTC) == {"days": 0, "offset_k": None}
    state["controllers"]["trim"]["mixed_blueprints"] = True
    assert ce.trim_summary(state, NOW, UTC) == {"days": 1, "offset_k": None}
    assert ce.trim_summary({}, NOW, UTC)["offset_k"] is None


def test_current_tick_marks_only_fresh_same_source_unassisted_measurements() -> None:
    attrs = {R1T: 30.0, "LW setpoint (main)": 31.2, "INV frequency (rps)": 25, "Defrost Operation": "OFF"}
    coord = _coord({})
    coord.source_entity = SOURCE
    snap = DataSnapshot(attrs=attrs, source_entity_ids=(SOURCE,), last_success_ts=NOW)
    coord._record_lwt_motion(NOW, snap)
    row = coord._lwt_motion().rows[-1]
    assert row.curve_ok and row.settled and (row.lwt, row.sp, row.rps) == (30.0, 31.2, 25.0)
    for changes in ({"last_success_ts": 0}, {"last_success_ts": NOW - 121}, {"last_success_ts": NOW + 1},
                    {"source_entity_ids": (SOURCE, "sensor.other")}, {"is_hybrid": True},
                    {"is_bivalent": True}, {"boiler_active": True}):
        coord._record_lwt_motion(NOW, replace(snap, **changes))
        assert not coord._lwt_motion().rows[-1].curve_ok


async def test_history_is_persisted_by_source_and_not_reused_on_split_feed(hass: HomeAssistant) -> None:
    db = _Db()
    c = SimpleNamespace(db=db, entry=SimpleNamespace(data={"model": "EPRA"}),
                        source_entity=SOURCE, _rps_learned={"rps_min": 25},
                        data=DataSnapshot(source_entity_ids=(SOURCE,)))
    original = {"source": [SOURCE, "EPRA", 25.0], "windows": {**_hours([1.2, 1.2, 1.2]),
                "x": 1.2, "5": 2.0, "0" * 100: 0.2, "\u0661": 1.0, str(int(NOW / 3600) - 3): float("nan")}}
    await db.async_set_model_state(ct.KEY, original)
    c._lwt_motion_state = LwtMotion()
    c._lwt_motion_state.rows.extend(_frame(NOW))
    assert (await ct.async_evidence(hass, c, NOW))["tracking"] == {"days": 3, "gap_k": 1}
    assert len((await db.async_get_model_state(ct.KEY))["windows"]) == 7
    c._lwt_motion_state.rows.clear()
    assert (await ct.async_evidence(hass, c, NOW + 60))["tracking"]["gap_k"] == 1
    for data in [DataSnapshot(), DataSnapshot(source_entity_ids=(SOURCE,), is_hybrid=True),
                 DataSnapshot(source_entity_ids=(SOURCE,), is_bivalent=True)]:
        c.data = data
        assert (await ct.async_evidence(hass, c, NOW))["tracking"]["gap_k"] is None
    c.data = DataSnapshot(source_entity_ids=(SOURCE,))
    c._model_profile = {"model": "EPRA", "fields": {"rps_min": 26}}
    assert (await ct.async_evidence(hass, c, NOW))["tracking"]["gap_k"] is None
    c._rps_learned = {"rps_min": -1}
    c._model_profile = {"model": "old"}
    assert (await ct.async_evidence(hass, c, NOW))["tracking"]["days"] == 0


async def test_refresh_converts_measured_water_to_target_without_stacking_trim(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = load_now()
    rows = _rows()

    async def fetched(*args):
        return rows

    db = _Db()
    windows = {str(int((now - d * DAY) / 3600) + h - 3): 1.1 for d in (1, 2, 3) for h in (0, 1)}
    await db.async_set_model_state(ct.KEY, {"source": [SOURCE, None, 25.0], "windows": windows})
    trim = _trim()
    for action in trim["controllers"]["trim"]["actions"]:
        action["ts"] += now - NOW

    monkeypatch.setattr(ca.rp, "fetch_days", fetched)
    c = SimpleNamespace(db=db, source_entity=SOURCE, _rps_learned={"rps_min": 25},
                        data=DataSnapshot(source_entity_ids=(SOURCE,)), options={"heating_system": "fan_coils"},
                        _heat_loss=HOUSE, control=SimpleNamespace(state=trim))
    c.db._require = lambda: None
    c.db.state[ca.NOTIFIED_KEY] = {"ts": now}
    res = await ca.async_refresh(hass, c, now)
    pts = ca.points(rows)
    expected = curve_2pt.advise(pts, house=HOUSE, target_c=res["target_c"], heating_system="fan_coils",
                               tracking_gap_k=1)
    assert res["curve_evidence"] == {"tracking": {"days": 3, "gap_k": 1},
                                     "trim": {"days": 3, "offset_k": 2.0}}
    assert res["table"] == expected["table"]
    assert res["low_lwt_c"] == expected["low_lwt_c"]
    assert ca.diagnostics(c)["advice"]["curve_evidence"] == res["curve_evidence"]
