"""#639: savings against the user's own frozen baseline (prod-1 replay)."""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import sqlite3
import tempfile
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import aiosqlite
import pytest

from custom_components.daikin_cycle_ml import savings_tracker as st
from custom_components.daikin_cycle_ml.engine import period_reports as pr
from custom_components.daikin_cycle_ml.engine import savings as sv
from custom_components.daikin_cycle_ml.storage import building_history
from custom_components.daikin_cycle_ml.storage import report_builder as rb
from homeassistant.core import HomeAssistant
from tests.test_574_blueprint_support import _setup
from tools.ingest_db import load

DB = Path(__file__).parent / "fixtures" / "db" / "epra12eav3_20261206.sql.gz"
UTC = dt.UTC


async def _add_gaps(path: Path) -> None:
    async with aiosqlite.connect(path) as live:
        live.row_factory = aiosqlite.Row
        assert await building_history.add_heat_gaps(live, rb.REPORTS_STATE_KEY) == {"days": 30, "unproven": 0}


def upgraded(conn: sqlite3.Connection) -> None:
    """#1566: the step an installation takes at its first start after the
    update, in the time zone the days were stored in. In a thread of its own:
    other tests import this module while a loop is running."""
    with tempfile.TemporaryDirectory() as tmp, pytest.MonkeyPatch.context() as patch:
        path = Path(tmp) / "db"
        with closing(sqlite3.connect(path)) as copy:
            conn.backup(copy)
        patch.setenv("TZ", "Europe/Brussels")
        time.tzset()
        with ThreadPoolExecutor(1) as pool:
            pool.submit(lambda: asyncio.run(_add_gaps(path))).result()
        with closing(sqlite3.connect(path)) as copy:
            copy.backup(conn)
    time.tzset()


def _fixture() -> tuple[dict[str, dict[str, dict[str, Any]]], dict[str, list[Any]]]:
    with closing(load(DB)) as conn:
        upgraded(conn)
        by_day: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
        for d, m, j, ch, f in conn.execute("SELECT day, mode, data_json, checks, finalised FROM daily_stats"):
            by_day[d][m] = {"data": json.loads(j), "checks": [c for c in ch.split(",") if c], "finalised": bool(f)}
        hourly: dict[str, list[Any]] = defaultdict(list)
        for ts, t, cop, n in conn.execute("SELECT ts_hour, outdoor_mean, cop_mean, n_samples FROM cop_hourly "
                                          "WHERE mode = 'heating' AND cop_mean IS NOT NULL AND outdoor_mean IS NOT NULL"):
            hourly[time.strftime("%Y-%m-%d", time.localtime(ts * 3600))].append((t, cop, n))
    return by_day, hourly


BY_DAY, HOURLY = _fixture()
DAYS = sorted(BY_DAY)
VALUES = [v for d in DAYS if all(r["finalised"] for r in BY_DAY[d].values())
          if (v := sv.day_values(d, BY_DAY[d], "nl18")[0]) is not None]


def models_at(day: str) -> sv.Models:
    return rb.trailing_models(BY_DAY, [d for d in DAYS if d < day], day, HOURLY, None)


def _judge_all(base: dict[str, Any], share: float = 0.0) -> list[dict[str, Any]]:
    return [sv.judge(v, base, share) for v in VALUES if v["day"] >= base["freeze_day"]]


def test_prod1_replay_a_small_difference() -> None:
    """prod-1 never ran a blueprint: the own-history baseline (frozen after
    30 qualifying days, once the fit was published) against the 13 judged
    days after it reads a few per cent at an unchanged COP: no figure.
    #698 merge: October's part-time days (outdoor mean of the running hours
    only) leave the fit, so it publishes later: frozen 22 Nov on 37 days.
    #1566: without defrost time as heat the days scatter less, so the fit
    publishes on 19 Nov on 34 days, and 16 days are judged.
    #1918: hot water per kWh of heat halves the scatter of the days; -2.4 % (the
    household used more hot water) becomes +2.0 %, steady enough to be a figure."""
    base = sv.choose(None, VALUES, models_at, first_write_day=None, scheme="nl18", now=0)
    assert base is not None and base["source"] == "own_history" and base["ready"]
    assert base["freeze_day"] == "2026-11-19" and base["days"] == 34
    assert 0.8 < base["heat_scale"] < 1.0                       # #698 merge: the fit is ~11 % high in-sample (0.888)
    blocks = _judge_all(base)
    assert [b["reason"] for b in blocks].count("out_of_range") == 0   # #698 merge: 27 Nov (-2.2 °C) is in the range now
    agg = sv.aggregate(blocks)
    assert agg["days"] == 16 and agg["skipped"] == 0
    assert agg["status"] == "measured" and agg["confidence"] == "medium"
    assert abs(agg["cop_gain"]) <= 0.1 and 0 < agg["saved_pct"] < 3
    weekday = _judge_all({**base, "dhw": {k: v for k, v in base["dhw"].items() if k != "cop"}})    # as before #1918
    old = sv.aggregate(weekday)
    assert old["status"] == "no_difference" and -6 < old["saved_pct"] < 0
    spread = [max(b["saved_pct"] for b in bl) - min(b["saved_pct"] for b in bl) for bl in (weekday, blocks)]
    assert spread[1] < 0.6 * spread[0]
    assert agg["control_days"] == {"blueprint": 0, "mixed": 0, "manual": 16}
    assert agg["room_kwh"] < 0                                  # the room ran cooler than in October


def test_house_model_error_is_not_a_saving() -> None:
    """The heat demand figure stays apart: it moves with the season."""
    base = sv.choose(None, VALUES, models_at, first_write_day=None, scheme="nl18", now=0)
    agg = sv.aggregate(_judge_all(base))
    assert agg["heat_delta_pct"] is not None and abs(agg["heat_delta_pct"]) < 27   # #1566: 25.9 % (fit on mild days only)
    # a fit that has seen frost does better: 8 % when frozen six days later
    later = sv.reset([v for v in VALUES if v["day"] < "2026-11-25"], models_at("2026-11-25"), today="2026-11-25", scheme="nl18", now=1)
    assert abs(sv.aggregate(_judge_all(later))["heat_delta_pct"]) < 10


def test_blueprint_baseline_replaces_own_history() -> None:
    own = sv.choose(None, VALUES, models_at, first_write_day=None, scheme="nl18", now=0)
    bp = sv.choose(own, VALUES, models_at, first_write_day="2026-11-28", scheme="nl18", now=5)
    assert bp["source"] == "blueprint" and bp["freeze_day"] == "2026-11-28" and bp["built_ts"] == 5
    assert sv.choose(bp, VALUES, models_at, first_write_day="2026-12-01", scheme="nl18", now=9) == bp
    # a blueprint from (almost) the start: too few days before it, own history stays
    early = sv.choose(own, VALUES, models_at, first_write_day="2026-10-15", scheme="nl18", now=0)
    assert early == own
    new = sv.choose(None, VALUES, models_at, first_write_day="2026-10-15", scheme="nl18", now=0)
    assert new["source"] == "own_history" and new["controlled_before"] is True
    # blueprint days are reported apart
    blocks = _judge_all(bp, share=1.0)
    assert sv.aggregate(blocks)["control_days"]["blueprint"] == len([b for b in blocks if b["reason"] is None])


def test_no_baseline_yet() -> None:
    assert sv.choose(None, VALUES[:29], models_at, first_write_day=None, scheme="nl18", now=0) is None

    def never(day: str) -> sv.Models:
        return {}, {}, {}
    assert sv.choose(None, VALUES, never, first_write_day=None, scheme="nl18", now=0) is None
    stale = {"v": 0, "source": "own_history"}
    assert sv.choose(stale, VALUES[:5], models_at, first_write_day=None, scheme="nl18", now=0) is None


def test_reset_freezes_today() -> None:
    base = sv.reset(VALUES, models_at("2026-12-05"), today="2026-12-05", scheme="nl18", now=1)
    assert base["source"] == "reset" and base["freeze_day"] == "2026-12-05" and base["last_day"] == "2026-12-04"
    assert sv.reset([], ({}, {}, {}), today="2026-12-05", scheme="nl18", now=1)["ready"] is False


def _mode(data: dict[str, Any], checks: list[str] | None = None) -> dict[str, Any]:
    return {"data": data, "checks": checks or []}


def test_day_values_reasons() -> None:
    ok_all = {"outdoor_mean": 5.0, "runs": 3, "runtime_s": 7200, "degree_days": {"nl18": 12.0}}
    assert sv.day_values("2026-12-01", {}, "nl18") == (None, "no_day")
    assert sv.day_values("2026-12-01", {"all": _mode(ok_all), "cooling": _mode({"el_kwh": 1.0})}, "nl18")[1] == "cooling"
    assert sv.day_values("2026-12-01", {"all": _mode(ok_all, ["no_energy"])}, "nl18")[1] == "checks"
    assert sv.day_values("2026-12-01", {"all": _mode(ok_all), "dhw": _mode({}, ["outlier"])}, "nl18")[1] == "checks"
    assert sv.day_values("2026-12-01", {"all": _mode(ok_all)}, "nl18")[1] == "no_energy"
    heat = _mode({"el_kwh": 2.0, "th_kwh": 9.0})
    assert sv.day_values("2026-12-01", {"all": _mode({}), "heating": heat}, "nl18")[1] == "no_temperature"
    v, why = sv.day_values("2026-12-01", {"all": _mode(ok_all), "heating": heat}, "nl18")
    assert why == "" and v["run_h"] == 2.0 and v["hdd"] == 12.0 and v["dhw_el"] == 0.0 and v["quality"] is None


def test_build_without_degree_days_runtime_or_quality() -> None:
    v = {"day": "2026-12-01", "t_out": 30.0, "t_in": 21.0, "heat_el": 1.0, "heat_th": 50.0, "dhw_el": 1.0, "dhw_th": 0.0,
         "runs": 0, "run_h": 0.0, "buh_min": 0.0, "quality": None, "hdd": None}
    fit = {"ua_w_k": 300.0, "gains_w": 0.0, "published": True, "t_in_mean": 21.0}
    base = sv.build([v], (fit, {"4": {"cop": 4.0}}, {}), source="reset", freeze_day="2026-12-02", scheme="nl18", now=0)
    assert base["starts_per_h"] is None and base["buh_per_hdd"] is None and base["quality"] is None
    assert base["heat_scale"] is None and base["heat_scale_days"] == 0       # no heat need at 30 °C
    empty = sv.build([], ({}, {}, {}), source="reset", freeze_day="2026-12-02", scheme="nl18", now=0)
    assert empty["first_day"] is None and empty["ready"] is False


def test_control_share_and_tags() -> None:
    day0 = dt.datetime(2026, 12, 1, tzinfo=UTC).timestamp()
    ctrls = {"a": {"first_write_ts": day0 + 6 * 3600, "last_ts": day0 + 10 * 3600},
             "b": {"first_write_ts": day0 + 8 * 3600},          # no report since its first write
             "c": {"last_ts": day0}}                            # never wrote
    spans = sv.spans_of(ctrls, now=day0 + 86400 * 3)
    assert spans == [(day0 + 6 * 3600, day0 + 16 * 3600), (day0 + 8 * 3600, day0 + 14 * 3600)]
    assert sv.control_share("2026-12-01", spans, UTC) == round(10 / 24, 3)
    assert sv.control_share("2026-11-30", spans, UTC) == 0.0
    assert sv.first_write_day(ctrls, UTC) == "2026-12-01" and sv.first_write_day({}, UTC) is None
    assert [sv.control_tag(x) for x in (1.0, 0.5, 0.05)] == ["blueprint", "mixed", "manual"]
    assert sv.spans_of(ctrls, now=day0 + 7 * 3600)[0] == (day0 + 6 * 3600, day0 + 7 * 3600)


def _base(**kw: Any) -> dict[str, Any]:
    b = {"v": 1, "freeze_day": "2026-12-01", "ready": True, "days": 30,
         "fit": {"ua_w_k": 300.0, "gains_w": 500.0, "published": True, "t_in_mean": 21.0},
         "cop": {"0": {"cop": 4.0}, "8": {"cop": 5.0}}, "dhw": {"mean": 2.0},
         "heat_scale": 1.0, "starts_per_h": 0.5, "buh_per_hdd": 1.0, "quality": 90.0}
    return {**b, **kw}


def _day(**kw: Any) -> dict[str, Any]:
    v = {"day": "2026-12-02", "weekday": 2, "t_out": 5.0, "t_in": 21.0, "sun_h": None, "day_s": 86400.0,
         "hdd": 13.0, "heat_el": 10.0, "heat_th": 45.0, "dhw_el": 2.0, "dhw_th": 6.0, "runs": 4, "run_h": 10.0,
         "buh_min": 3.0, "quality": 95.0}
    return {**v, **kw}


def test_judge_one_day() -> None:
    b = sv.judge(_day(), _base(), 1.0)
    cop_x = b["cop_base"]
    assert 4.0 < cop_x < 5.0 and b["control"] == "blueprint" and b["reason"] is None
    assert b["el_expected_kwh"] == pytest.approx(45.0 / cop_x + 2.0, abs=0.01)
    assert b["saved_kwh"] == pytest.approx(b["el_expected_kwh"] - 12.0, abs=0.001)
    assert b["starts_avoided"] == 1.0 and b["buh_avoided_min"] == 10.0 and b["quality_delta"] == 5.0
    assert b["room_kwh"] == 0.0 and b["heat_expected_kwh"] > 0
    warm = sv.judge(_day(t_in=22.0), _base(), 1.0)
    assert warm["room_kwh"] > 0                                 # a warmer room is not a loss in saved_kwh
    assert warm["saved_kwh"] == b["saved_kwh"]
    bare = sv.judge(_day(hdd=None, quality=None), _base(heat_scale=None, starts_per_h=None), 0.5)
    assert bare["heat_expected_kwh"] is None and bare["room_kwh"] is None and bare["starts_avoided"] is None
    assert bare["buh_avoided_min"] is None and bare["quality_delta"] is None and bare["control"] == "mixed"
    small = sv.judge(_day(heat_el=0.0, heat_th=0.0, dhw_el=0.3), _base(dhw={"mean": 0.5}), 0.0)
    assert small["saved_pct"] is None and small["cop"] is None


def test_judge_reasons() -> None:
    assert sv.judge(_day(), _base(ready=False), 0)["reason"] == "no_model"
    assert sv.judge(_day(), _base(days=5), 0)["reason"] == "base_collecting"
    assert sv.judge(_day(t_out=-3.0), _base(), 0)["reason"] == "out_of_range"
    assert sv.judge(_day(t_out=11.9), _base(), 0)["reason"] is None          # one band of margin
    assert sv.judge(_day(t_out=12.0), _base(), 0)["reason"] == "out_of_range"
    assert sv.judge(_day(heat_th=0.0), _base(), 0)["reason"] == "no_model"   # no heat measured
    assert sv.in_range({}, 5.0) is False


def _blocks(pcts: list[float]) -> list[dict[str, Any]]:
    return [{"reason": None, "el_expected_kwh": 10.0, "el_kwh": 10.0 * (1 - p / 100), "saved_pct": p,
             "heat_th_kwh": 40.0, "heat_el_kwh": 8.0, "cop": 5.0, "cop_base": 4.8, "control": "manual"} for p in pcts]


def test_aggregate_confidence() -> None:
    assert sv.aggregate(_blocks([10.0] * 6))["status"] == "collecting"
    high = sv.aggregate(_blocks([9.0, 11.0] * 15))
    assert (high["status"], high["confidence"], high["shown"]) == ("measured", "high", True)
    assert high["saved_pct"] == 10.0 and high["cop_gain"] == 0.2 and high["starts_avoided"] is None
    med = sv.aggregate(_blocks([9.0, 11.0] * 8))
    assert (med["confidence"], med["shown"]) == ("medium", True)
    low = sv.aggregate(_blocks([9.0, 11.0] * 4))
    assert (low["status"], low["confidence"], low["shown"]) == ("measured", "low", False)
    noisy = sv.aggregate(_blocks([40.0, -38.0] * 10))
    assert noisy["status"] == "no_difference" and not noisy["shown"]
    empty = sv.aggregate([{"reason": "checks"}])
    assert empty["status"] == "collecting" and empty["saved_kwh"] is None and empty["skipped"] == 1
    assert empty["cop"] is None and empty["heat_delta_pct"] is None


def test_period_report_carries_the_savings() -> None:
    rows = [{"day": "2026-12-02", "data": {"el_kwh": 10.0, "savings": b}, "checks": []} for b in _blocks([5.0] * 8)]
    assert pr.aggregate(rows, n_days_in_period=8)["savings"]["days"] == 8
    plain = [{"day": "2026-12-02", "data": {"el_kwh": 1.0}, "checks": []}]
    assert pr.aggregate(plain, n_days_in_period=1)["savings"] is None


# ---------- in Home Assistant ----------

def _now() -> float:
    """Noon of the fixture's last day."""
    return time.mktime(time.strptime(max(DAYS) + " 12", "%Y-%m-%d %H"))


async def _with_history(hass: HomeAssistant) -> Any:
    entry = await _setup(hass)
    c = entry.runtime_data
    assert c.savings["baseline"] is None and c.savings["status"] == "collecting"   # a new install
    conn = c.db._require()
    for d, modes in BY_DAY.items():
        for m, r in modes.items():
            await conn.execute("INSERT OR REPLACE INTO daily_stats (day, mode, data_json, checks, finalised, updated_ts) "
                               "VALUES (?, ?, ?, ?, ?, 0)", (d, m, json.dumps(r["data"]), ",".join(r["checks"]),
                                                             int(r["finalised"])))
    with closing(load(DB)) as src:
        cols = [r[1] for r in src.execute("PRAGMA table_info(cop_hourly)")]
        await conn.executemany(f"INSERT OR REPLACE INTO cop_hourly ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                               src.execute(f"SELECT {','.join(cols)} FROM cop_hourly").fetchall())
    await conn.commit()
    return c


async def test_replay_in_home_assistant(hass: HomeAssistant) -> None:
    c = await _with_history(hass)
    conn = c.db._require()
    res = await st.async_refresh(hass, c, now=_now())
    base = res["baseline"]
    assert base["source"] == "own_history" and base["freeze_day"] == "2026-11-19"   # #1566 (was 22 Nov)
    assert res["periods"]["since_freeze"]["status"] == "measured"   # #1918 (was no_difference: the hot-water use hid it)
    assert (res["state"] is None) is (not res["periods"]["month"]["shown"])
    assert res["days"][-1]["day"] == "2026-12-04" and set(res["by_control"]) == set(sv.CONTROL_TAGS)
    stored = await c.db.async_get_model_state(st.BASELINE_KEY)
    assert stored["cop"] and stored["fit"]["published"]
    rows = {r["day"]: r["data"] for r in await rb.store.fetch_days(conn, "2026-11-01", "2026-12-06", pr.ALL)}
    assert "savings" not in rows["2026-11-18"] and rows["2026-11-19"]["savings"]["reason"] is None
    assert rows["2026-11-27"]["savings"]["reason"] is None       # #698 merge: -2.2 °C is in the fit's range now
    assert "savings" not in rows["2026-12-05"]                   # not finalised yet
    month = (await rb.store.fetch_periods(conn, "month", ["2026-11"], pr.ALL))[0]
    assert month["data"]["savings"]["days"] == 12                 # 19..30 Nov (#1566; was 22..30)
    again = await st.async_refresh(hass, c, now=_now())          # nothing changes the second time
    assert again["baseline"] == base

    # a blueprint starts writing on 2026-11-28: its baseline replaces own history
    t0 = time.mktime(time.strptime("2026-11-28 09", "%Y-%m-%d %H"))
    c.control.state["controllers"] = {"automation.trim": {"first_write_ts": t0, "last_ts": _now()}}
    res = await st.async_refresh(hass, c, now=_now())
    assert res["baseline"]["source"] == "blueprint" and res["baseline"]["freeze_day"] == "2026-11-28"
    rows = {r["day"]: r["data"] for r in await rb.store.fetch_days(conn, "2026-11-01", "2026-12-06", pr.ALL)}
    assert "savings" not in rows["2026-11-15"] and rows["2026-12-01"]["savings"]["control"] == "blueprint"

    # the service starts measuring again from today
    out = await hass.services.async_call("daikin_cycle_ml", "reset_savings_baseline", {}, blocking=True,
                                         return_response=True)
    assert out["baseline"]["source"] == "reset"
    diag = await st.diagnostics(c)
    assert diag["baseline"]["source"] == "reset" and "days" not in diag["summary"]
    assert await st.diagnostics(SimpleNamespace()) is None


async def test_sensor_and_diagnostics_section(hass: HomeAssistant) -> None:
    """R401: the sensor shows a number only when measured; the per-day and
    per-period attributes stay out of the recorder."""
    from custom_components.daikin_cycle_ml import sensor as sensor_mod
    from custom_components.daikin_cycle_ml.diagnostics import _savings_diagnostics
    c = await _with_history(hass)
    await st.async_refresh(hass, c, now=_now())
    await c.async_refresh()
    await hass.async_block_till_done()
    ent = next(x for x in hass.states.async_all("sensor") if x.entity_id.endswith("_savings"))
    assert ent.state == "unknown" and ent.attributes["status"] in ("collecting", "no_difference", "measured")
    assert ent.attributes["baseline"]["source"] == "own_history" and ent.attributes["periods"]["since_freeze"]["days"] == 16
    assert "savings" in sensor_mod.LARGE_ATTR_SENSORS
    assert {"days", "periods", "by_control"} <= sensor_mod.DaikinCycleMLLargeSensor._unrecorded_attributes
    c.savings = {**c.savings, "state": 42.0}
    await c.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(ent.entity_id).state == "42.0"
    diag = await _savings_diagnostics(c)
    assert diag["baseline"]["cop"] and diag["summary"]["periods"]["month"]["key"] == "2026-12"


async def test_six_hourly_refresh(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    ticks: list[Any] = []
    monkeypatch.setattr(st, "async_track_time_interval", lambda h, fn, every, **kw: ticks.append(fn) or (lambda: None))
    entry = await _setup(hass)
    entry.runtime_data.savings = None
    await ticks[0]()
    assert entry.runtime_data.savings["status"] == "collecting"


async def test_setup_without_a_real_database_and_on_error(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch,
                                                         caplog: pytest.LogCaptureFixture) -> None:
    assert await st.async_setup_savings(hass, SimpleNamespace(db=None)) is None

    async def boom(hass: HomeAssistant, coordinator: Any) -> Any:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(st, "async_setup_savings", boom)
    await _setup(hass)
    assert "savings not started" in caplog.text
