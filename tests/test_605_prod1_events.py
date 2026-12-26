"""#605: prod-1 diagnostics of 2026-12-06 09:06 replayed.

- a 4.5 min pause at 05:24 (after a 59 s transient pulse) was alerted when
  the 21 h run after it closed at 03:02 the next night ("after 1 min"), and
  again 35 min later ("after 35 min (less than 5.0 min)");
- the alert dispatch read four 7-day DB views on every tick and waited 26 s
  behind a call that held the database;
- the P1/P2 bridge reported the written offset 20-50 min later on a second
  entity, counted as an external change;
- "starts today" counted the 03:02 DHW split and not the 05:45 start;
- hot water at 03:00-05:35 read as 16.5 % above the expected day so far.
"""
from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace
from unittest.mock import MagicMock
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml import binary_sensor as bs
from custom_components.daikin_cycle_ml import coordinator as co
from custom_components.daikin_cycle_ml import sensor as S
from custom_components.daikin_cycle_ml.coordinator import DataSnapshot
from custom_components.daikin_cycle_ml.engine import control_tracker as ct
from custom_components.daikin_cycle_ml.engine import cycle_events as ce
from custom_components.daikin_cycle_ml.engine import day_forecast as df
from custom_components.daikin_cycle_ml.engine.notification_engine import evaluate_alerts
from custom_components.daikin_cycle_ml.storage import db as dbm
from custom_components.daikin_cycle_ml.storage.store import CycleStore
from tests.test_29_scenarios import _bare_coord

# prod-1 records around the 05:24 pause (diagnostics 12-05 23:41 + 12-06 09:06)
TRANSIENT = {"start_ts": 1796444410.997, "end_ts": 1796444470.997, "duration_s": 59,
             "mode": "heating", "is_transient": 1}
HEATING = {"start_ts": 1796444740.996, "end_ts": 1796522552.386, "duration_s": 77811,
           "mode": "heating", "is_transient": 0, "off_s": 270.0, "ended_by": "split"}
DHW = {"start_ts": 1796522552.386, "end_ts": 1796531123.387, "duration_s": 8571,
       "mode": "dhw", "is_transient": 0, "continued": True}
CLOSE_0302 = 1796522552.4
AGAIN_0337 = 1796524622.4
OPTS = {"short_run_threshold_min": 20, "short_off_threshold_min": 5,
        "alert_aggregation_minutes": 34, "notify_emoji_enabled": False}


def _store(*recs: dict) -> CycleStore:
    st = CycleStore()
    for r in recs:
        st.add_cycle(dict(r))
    return st


@pytest.fixture
def at(monkeypatch: pytest.MonkeyPatch):
    def _set(ts: float) -> None:
        monkeypatch.setattr(co.time, "time", lambda: ts)
        monkeypatch.setattr(bs, "_now", lambda: ts)
    return _set


def test_pause_of_yesterday_is_not_a_short_off(at) -> None:
    # 1.37.0: True at 03:02 and 03:37 (record closed < 1 h ago, transient
    # pulse counted as the short run of the pair)
    c = _bare_coord(options=OPTS, store=_store(TRANSIENT, HEATING))
    for ts in (CLOSE_0302, AGAIN_0337):
        at(ts)
        assert c._alert_binary_states(DataSnapshot(mode="dhw"))["short_off"] is False
        assert bs._is_short_off(DataSnapshot(mode="heating"), c) is False
        assert c._build_alert_context(DataSnapshot())["short_off"]["off_min"] is None


def test_transient_pulse_is_not_the_short_run_of_the_pair() -> None:
    now = HEATING["start_ts"] + 1800
    recent = {**HEATING, "duration_s": 1800, "end_ts": now}
    assert ce.short_off_pause([TRANSIENT, recent], now=now, short_off_s=300, short_run_s=1200) is None
    real_short = {**TRANSIENT, "is_transient": 0}
    assert ce.short_off_pause([real_short, recent], now=now, short_off_s=300, short_run_s=1200) == {
        "off_s": 270.0, "key": HEATING["start_ts"]}


def test_short_off_alert_once_with_the_measured_pause(at) -> None:
    start = 1796500000.0
    prev = {"start_ts": start - 900, "end_ts": start - 120, "duration_s": 780, "mode": "heating"}
    last = {"start_ts": start, "end_ts": start + 600, "duration_s": 600, "mode": "heating", "off_s": 120.0}
    c = _bare_coord(options=OPTS, store=_store(prev, last))
    c.entry = SimpleNamespace(entry_id="prod1", title="Unit 1", data={})
    c._schedule_alert_save = lambda: None
    c._refresh_7d_rollups = _noop
    for ts in (start + 610, start + 610 + 35 * 60):          # close, then past the window
        at(ts)
        asyncio.run(c._async_dispatch_alerts(DataSnapshot(mode="heating")))
    short_off = [
        call.args[2] for call in c.hass.services.async_call.await_args_list
        if call.args[:2] == ("persistent_notification", "create")
        and call.args[2]["notification_id"] == "daikin_cycle_ml_short_off_prod1"
    ]
    assert len(short_off) == 1                               # 1.37.0: 2
    assert "after 2 min" in short_off[0]["message"]           # 1.37.0: time since the close


def test_short_run_alert_once_per_run(at) -> None:
    start = 1796500000.0
    run = {"start_ts": start, "end_ts": start + 600, "duration_s": 600, "mode": "heating"}
    c = _bare_coord(options=OPTS, store=_store(run))
    first = c._alert_binary_states
    at(start + 700)
    assert first(DataSnapshot(mode="heating"))["short_run"] is True
    c._short_run_alerted_key = c._short_run_pending_key
    at(start + 700 + 35 * 60)
    assert c._alert_binary_states(DataSnapshot(mode="heating"))["short_run"] is False
    alerts = evaluate_alerts({"short_run": False}, OPTS, start + 3000)
    assert not alerts


async def _noop() -> None:
    return None


async def test_seven_day_views_every_few_minutes_and_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    c = _bare_coord(options=OPTS, store=CycleStore())
    calls: list[float] = []

    async def _slow() -> None:
        calls.append(time.monotonic())
        await asyncio.sleep(0.3)
    c._refresh_7d_rollups = _slow
    monkeypatch.setattr(co, "REFRESH_TICK_BUDGET_S", 0.05)
    t0 = time.monotonic()
    await c._async_dispatch_alerts(DataSnapshot())
    assert time.monotonic() - t0 < 0.25                      # 1.37.0: waited for the DB
    await c._async_dispatch_alerts(DataSnapshot())           # next tick: cached
    assert len(calls) == 1
    c._rollups_7d_ts -= co.ROLLUPS_7D_EVERY_S
    await asyncio.sleep(0.35)
    await c._async_dispatch_alerts(DataSnapshot())
    assert len(calls) == 2
    await asyncio.sleep(0.35)                                # let the late refresh end


async def test_slow_db_calls_name_the_holder(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dbm, "SLOW_DB_OP_S", 0.0)
    db = dbm.CycleDB(tmp_path / "x.db")
    await db.async_open()
    await db.async_initialize()
    try:
        await asyncio.gather(db.async_daily_summary(days=7), db.async_count_cycles_before(0.0))
        ops = db.slow_ops
        assert [o["op"] for o in ops][-2:] == ["async_daily_summary", "async_count_cycles_before"]
        assert ops[-2]["busy_at_start"] == [] and ops[-1]["busy_at_start"] == ["async_daily_summary"]
    finally:
        await db.async_close()
    assert dbm.CycleDB(tmp_path / "y.db").slow_ops == []


def test_p1p2_readback_is_not_an_external_change() -> None:
    # 22:00 trim step on the bridge climate, the number reports it at 22:53;
    # a person sets -3 at 00:28, reported at 00:51
    st = ct.new_state()
    st["entity_roles"] = {"climate.bridge0_lwt_deviation_heating": "lwt_offset",
                          "number.daikin_leaving_water_offset": "lwt_offset"}
    ct.record_action(st, now=1796505600.6, automation="automation.trim", blueprint="damped_lwt_comfort_trim",
                     entity="climate.bridge0_lwt_deviation_heating", old=-3, new=-2)
    ct.record_change(st, now=1796507594.9, entity="number.daikin_leaving_water_offset", old=-3, new=-2,
                     by="pending")
    ct.record_change(st, now=1796513281.9, entity="climate.bridge0_lwt_deviation_heating", old=-2.0, new=-3,
                     by="user", user_id="u")
    ct.record_change(st, now=1796514680.7, entity="number.daikin_leaving_water_offset", old=-2, new=-3,
                     by="pending")
    ct.record_change(st, now=1796514700.0, entity="number.daikin_leaving_water_offset", old=-3, new=1,
                     by="pending")                                           # a value nobody wrote
    out = ct.summary(st, 1796520000.0)
    assert out["readbacks_24h"] == 2 and out["external_changes_24h"] == 1     # 1.37.0: 3 external
    assert ct._numval("heat/-2.0") == -2.0 and ct._numval("x") is None and ct._numval(True) is None


def test_starts_today_count_starts_not_records(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 1796544389.0                                          # 09:06
    monkeypatch.setattr(S, "_now", lambda: now)
    c = MagicMock()
    c.hass.config.time_zone = "Europe/Brussels"  # captured installation calendar
    c.store.cycles_today.return_value = [dict(DHW)]            # the 03:02 split segment
    c.detector = SimpleNamespace(_continued=False)
    c.last_attrs = {}
    s = DataSnapshot(state="running", mode="heating", cycle_start_ts=1796531723.4)   # 05:45
    a = S._attrs_compressor_starts_today(s, c)
    assert a["computed_count"] == 1 and a["per_mode"] == {"heating": 1, "dhw": 0, "cooling": 0}
    c.detector = SimpleNamespace(_continued=True)              # an open run that continues a split
    assert S._attrs_compressor_starts_today(s, c)["computed_count"] == 0


def test_hot_water_already_run_is_expected_so_far() -> None:
    models = {"fit": {"published": True, "ua_w_k": 400.0, "gains_w": 2500.0, "t_in_mean": 22.0},
              "cop": {"4": {"cop": 5.8}}, "dhw": {"weekday": {str(d): 3.0 for d in range(7)}, "mean": 3.0},
              "recent": {"forecast_wape_pct": 12.0, "forecast_days": 14}}
    hours = {str(h): {"out_s": 3600.0, "out_sum": 5.0 * 3600, "el": 0.9 * (h + 1)} for h in range(9)}
    kw = {"elapsed_s": 9 * 3600, "weekday": 6, "t_in": 22.0, "sun_h": 0.0, "el_so_far": 8.1}
    spread = df.forecast(models, hours, **kw)
    ran = df.forecast(models, hours, **kw, dhw_el_so_far=3.2)
    assert ran["expected_so_far_kwh"] == pytest.approx(spread["expected_so_far_kwh"] - 3.0 * 9 / 24 + 3.0, abs=0.02)
    assert ran["today_el_kwh"] == pytest.approx(spread["today_el_kwh"], abs=0.02)   # the day is the same
    low = df.forecast(models, hours, **kw, dhw_el_so_far=0.1)
    assert low["expected_so_far_kwh"] == spread["expected_so_far_kwh"]


async def test_last_month_report_says_days_and_matched_cop(tmp_path) -> None:
    from tests.test_508_report_services import _close, _coord, _db_with_history
    db = await _db_with_history(tmp_path)
    try:
        c = _coord(db)
        await c.async_refresh_report_summary()
        s = c.last_month_report
        assert s["days_in_period"] >= 28 and 0 < s["days_with_data"] <= s["days_in_period"]
        assert "cop_matched_vs_previous_pct" in s and isinstance(s["verdict_by_vs_previous"], dict)
        assert "good" not in s["verdict_by_vs_previous"].values()
    finally:
        await _close(db)


def test_kmeans_reads_stored_flags_as_numbers() -> None:
    from custom_components.daikin_cycle_ml.ml import kmeans_v2 as km
    rec = {"duration_s": 1800, "mode": "heating", "dT_avg": 4.0, "rps_avg": 30, "cop_avg": 5.0,
           "thermal_kw_avg": 4.0}
    rows = km._train_rows([{**rec, "is_transient": "0"}, {**rec, "is_transient": "1"}, {**rec, "is_transient": "x"}])
    assert len(rows["heating"]) == 2                          # "0" is not a transient


def test_edges_of_the_helpers() -> None:
    from homeassistant.core import State

    from custom_components.daikin_cycle_ml import control
    clim = State("climate.bridge0_lwt_deviation_heating", "heat", {"temperature": -2.0})
    assert control.old_value(clim, "temperature") == -2.0          # 1.37.0: "heat/-2.0"
    assert control.old_value(clim, "hvac_mode") == "heat/-2.0"
    assert control.old_value(None, "temperature") is None
    assert ce._flag("x") is False and ce._flag(None) is False and ce._flag("1") is True
    assert ce.short_off_pause([], now=0, short_off_s=300, short_run_s=1200) is None
    assert ce.short_off_pause(["bad"], now=0, short_off_s=300, short_run_s=1200) is None   # type: ignore[list-item]
    assert ce.pause_for(None, {}, now=0) is None
    assert ce.pause_for(_store(TRANSIENT, HEATING), None, now=CLOSE_0302) is None   # configured threshold
    st = CycleStore()
    st.add_cycle({"start_ts": 1.0, "duration_s": 5, "mode": "heating"})
    assert st.off_time_since_last(10.0) is None                     # no end_ts


def test_starts_today_after_a_restart_rows_from_the_database(monkeypatch: pytest.MonkeyPatch) -> None:
    # #605: rows read back from the DB have no continued key; the 03:02
    # DHW segment (gap 0 to the heating run before it) is still no start
    now = 1796544389.0
    monkeypatch.setattr(S, "_now", lambda: now)
    rows = [{k: v for k, v in r.items() if k not in ("continued", "ended_by", "off_s")} for r in (HEATING, DHW)]
    st = CycleStore(report_tz=ZoneInfo("Europe/Brussels"))
    st.hydrate_from_rows(rows)
    c = SimpleNamespace(store=st, detector=SimpleNamespace(_continued=False), last_attrs={},
                        hass=SimpleNamespace(config=SimpleNamespace(time_zone="Europe/Brussels")))
    s = DataSnapshot(state="running", mode="heating", cycle_start_ts=1796531723.4)
    assert S._attrs_compressor_starts_today(s, c)["computed_count"] == 1     # was 2


def test_continues_by_gap() -> None:
    cap = 48 * 3600.0
    prev = {"start_ts": 0.0, "end_ts": cap, "duration_s": cap}
    assert ce.continues({"start_ts": cap + 30}, prev, cap_s=cap)             # run after the 48 h cap
    assert not ce.continues({"start_ts": cap + 30}, {**prev, "duration_s": 3600}, cap_s=cap)
    assert not ce.continues({"start_ts": cap + 600}, prev, cap_s=cap)
    assert ce.continues({"start_ts": 5.0, "continued": True}, None, cap_s=cap)
    assert not ce.continues({"start_ts": cap, "continued": False}, prev, cap_s=cap)
    assert not ce.continues({"start_ts": 1.0}, None, cap_s=cap)
    assert not ce.continues({"start_ts": None}, prev, cap_s=cap)


@pytest.mark.parametrize(("local", "offset", "day"), [
    ("2026-10-25 23:30", -1, "2026-10-24"),     # 25 h day (DST end): -86400 s read 2026-10-25
    ("2027-03-27 23:30", 1, "2027-03-28"),      # day before a 23 h day: +86400 s read 03-29
    ("2026-12-06 09:06", -1, "2026-12-05"),
])
def test_local_day_across_dst(monkeypatch: pytest.MonkeyPatch, local: str, offset: int, day: str) -> None:
    monkeypatch.setenv("TZ", "Europe/Amsterdam")
    time.tzset()
    try:
        ts = time.mktime(time.strptime(local, "%Y-%m-%d %H:%M"))
        assert co.local_day(ts, offset) == day
        old = time.strftime("%Y-%m-%d", time.localtime(ts + offset * 86400))
        assert old != day or local.startswith("2026-12-06")                # the old arithmetic
    finally:
        monkeypatch.delenv("TZ")
        time.tzset()
