"""Offline advisory exercise through the tank monitor and representative replays."""
import datetime as dt
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

from homeassistant.util import dt as dt_util

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.const import ATTR_DHW_TANK_TEMP
from custom_components.daikin_cycle_ml.dhw_usage import DhwUsage
from custom_components.daikin_cycle_ml.engine import dhw_comfort as engine

NOW = dt.datetime(2026, 12, 14, 8, tzinfo=dt.UTC).timestamp()
H = 3600


def _inputs(now=NOW):
    return dict(now=now, tz=dt.UTC, has_tank=True, tank_c=52.0, tank_ts=now, litres=200,
                loss_kph=0.1, setpoint_c=57.0, hp_max_c=58.0,
                learned={"ready": True, "weekdays": {"monday": {"days": 4, "slots": [
                    {"slot": 18, "kwh_draw": 0.9, "p": 0.8}, {"slot": 20, "kwh_draw": 0.9, "p": 0.75},
                    {"slot": 22, "kwh_draw": 4.0, "p": 0.25},
                ]}}}, schedule={"ts": now, "source": "schedule",
                                "reheats": [{"weekday": "daily", "time_s": 12*H}],
                                "legionella": {"status": "ok", "scheduled": {"enabled": 1, "interval": 3, "start_hour": 3, "duration_min": 40}}})


def test_two_draws_before_native_reheat_and_uncertainty():
    args = _inputs()
    low = engine.plan(**args)
    assert low["status"] == "low" and low["until_ts"] == NOW+2*H
    assert low["next"]["reason"] == "reserve" and low["coverage"]["draw_count"] == 2
    enough = engine.plan(**{**args, "tank_c": 59})
    assert enough["status"] == "enough" and enough["until_ts"] == NOW+4*H
    assert enough["next"]["reason"] == "schedule" and enough["estimated"] is True
    assert engine.plan(**{**args, "tank_ts": NOW-301})["status"] == "unavailable"
    assert engine.plan(**{**args, "has_tank": False})["next"] is None
    assert engine.plan(**{**args, "litres": None})["reason"] == "tank_size_unknown"
    assert engine.plan(**{**args, "loss_kph": None})["reason"] == "model_incomplete"
    assert engine.plan(**{**args, "schedule": {}})["reason"] == "no_schedule"
    quiet = engine.plan(**{**args, "learned": {"ready": True, "weekdays": {}, "away_days": ["2026-12-07"]}})
    assert quiet["status"] == "learning" and quiet["next"]["reason"] == "fallback"
    assert engine.plan(**{**args, "tank_c": 41})["reason"] == "reserve_low"


def test_tariff_and_warmth_only_after_reserve_and_disinfection_checks():
    args = _inputs()
    args["schedule"]["boost_plan"] = {"boost": {"start_ts": NOW+3*H+1800, "end_ts": NOW+4*H,
        "reheat_ts": NOW+4*H, "cop": 4, "reheat_cop": 2}}
    prices = [{"ts": NOW+3*H, "v": 0.1}, {"ts": NOW+4*H, "v": 0.3}]
    opt = {**args, "tank_c": 56, "setpoint_c": 59, "hp_max_c": 60, "prices": prices, "weather_fresh": True}
    assert engine.plan(**args, prices=prices, weather_fresh=True)["next"]["reason"] == "reserve"
    assert engine.plan(**opt)["next"] == {"start_ts": NOW+3.5*H, "target_c": 59.1, "reason": "price"}
    assert engine.plan(**{**opt, "hp_max_c":59})["next"]["reason"] == "schedule"
    assert engine.plan(**{**opt, "prices": [{"ts": p["ts"], "v": 0.3} for p in prices]})["next"]["reason"] == "warmer"
    assert engine.plan(**{**opt, "prices": []})["next"]["reason"] == "schedule"
    assert engine.plan(**{**opt, "hp_max_c": 55})["next"]["reason"] == "schedule"
    args["schedule"]["legionella"] = {"status": "ok", "scheduled": {"enabled": True}}
    guarded = engine.plan(**opt)
    assert guarded["reason"] == "disinfection_guard" and guarded["next"]["reason"] == "schedule"


def test_repeated_local_schedule_only_counts_first_occurrence():
    tz = ZoneInfo("Europe/Brussels")
    now = dt.datetime(2026, 10, 25, 0, tzinfo=tz).timestamp()
    args = _inputs(now)
    args.update(tz=tz, schedule={"ts": now, "reheats": [{"weekday":"daily","time_s": 9000}]},
                learned={"ready": True, "weekdays": {"sunday": {"days":4, "slots":[{"slot":4,"kwh_draw":0.5,"p":0.8}]}}})
    result = engine.plan(**args)
    assert dt.datetime.fromtimestamp(result["next"]["start_ts"], tz).fold == 0
    assert result["coverage"]["draw_count"] == 1


async def test_real_monitor_refresh_never_restamps_a_replayed_tank_value(hass):
    args = _inputs()
    src = "sensor.test_tank"
    snap = SimpleNamespace(attrs={ATTR_DHW_TANK_TEMP: 59.0}, source_entity_ids=(src,), last_sample_ts=NOW,
                           last_success_ts=NOW, state="running", mode="dhw")
    c = SimpleNamespace(entry=MockConfigEntry(domain="daikin_cycle_ml"), source_entity=src, data=snap, dhw_present=True, options={"energy_tank": 200},
                        dhw_schedule=args["schedule"])
    monitor = DhwUsage(hass, c)
    monitor.profile = args["learned"]
    monitor.cache = [(NOW, 59, 0)]
    with patch.object(dt_util, "DEFAULT_TIME_ZONE", dt.UTC), patch(
        "custom_components.daikin_cycle_ml.dhw_usage.dt_.usage", return_value={"kwh_drawn":0,"standing_loss_k_per_h":0.1}
    ):
        hass.states.async_set(src, "ok", {ATTR_DHW_TANK_TEMP: 59}, timestamp=NOW)
        monitor.refresh(NOW)
        assert c.dhw_usage["comfort_plan"]["status"] == "enough"
        assert c.dhw_usage["comfort_plan"]["heating"] is True
        assert c.dhw_usage["weak_use_candidates"] == []
        assert c.dhw_usage["comfort_plan"]["tank_c"] == 59.0
        snap.last_sample_ts = NOW+301
        monitor.advice = {"setpoint_c": 52.0, "setpoint_source": "onecta"}
        monitor.refresh(NOW+301)
        assert c.dhw_usage["comfort_plan"]["scheduled_reheat"]["target_c"] == 52.0
        assert c.dhw_usage["comfort_plan"]["reason"] == "tank_stale"
        assert c.dhw_usage["comfort_plan"]["heating"] is None
        assert c.dhw_usage["comfort_plan"]["tank_c"] is c.dhw_usage["comfort_plan"]["reserve_level"] is None
        assert c.dhw_usage["comfort_plan"]["next"]["reason"] == "fallback"
        hass.states.async_set(src, "unavailable", timestamp=NOW+302)
        snap.last_sample_ts = NOW+302
        monitor.refresh(NOW+302)
        assert c.dhw_usage["comfort_plan"]["reason"] == "tank_stale"
        hass.states.async_set(src, "ok", {ATTR_DHW_TANK_TEMP: 59}, timestamp=NOW+303)
        snap.last_sample_ts = NOW+303
        monitor.refresh(NOW+303)
        assert c.dhw_usage["comfort_plan"]["status"] == "enough"


def test_malformed_and_wrong_weekday_schedule_rows_are_not_native_runs():
    args = _inputs()
    args["schedule"]["reheats"] = [
        {"weekday": "someday", "time_s": 9*H},  # #1820: Tuesday itself is now a known run
        {"weekday": "monday", "time_s": None},
        {"weekday": "daily", "time_s": 86400},
    ]
    assert engine.plan(**args)["reason"] == "no_schedule"


def test_horizon_ending_at_midnight_only_requires_prior_day_profile():
    args = _inputs()
    args["tank_c"] = 59
    args["schedule"]["reheats"] = [{"weekday": "tuesday", "time_s": 0}]
    args["learned"]["weekdays"]["monday"]["slots"].append({"slot": 2, "p": 0.9, "kwh_draw": 5})
    out = engine.plan(**args)
    assert out["status"] == "enough" and out["until_ts"] == NOW+16*H
    assert out["coverage"]["draw_count"] == 2


def test_bad_or_unready_weekday_payload_never_claims_enough():
    args = {**_inputs(), "tank_c": 59}
    args["learned"]["ready"] = False
    assert engine.plan(**args)["reason"] == "learning_pattern"
    args["learned"]["ready"] = True
    args["learned"]["weekdays"]["monday"]["slots"][0]["kwh_draw"] = None
    assert engine.plan(**args)["reason"] == "learning_pattern"


def test_warm_slot_without_schedule_match_or_proven_cop_keeps_schedule():
    args = {**_inputs(), "tank_c": 56, "setpoint_c": 59, "hp_max_c": 60, "weather_fresh": True}
    boost = {"start_ts": NOW+3*H+1800, "end_ts": NOW+4*H,
             "reheat_ts": NOW+5*H, "cop": 4, "reheat_cop": 2}
    args["schedule"]["boost_plan"] = {"boost": boost}
    assert engine.plan(**args)["next"]["reason"] == "schedule"
    boost.update(reheat_ts=NOW+4*H, cop=0)
    assert engine.plan(**args)["next"]["reason"] == "schedule"
    boost.update(cop=4, start_ts=NOW+H+1800, end_ts=NOW+2*H)
    quotes = [{"ts":NOW+H,"v":0.1},{"ts":NOW+4*H,"v":0.3}]
    assert engine.plan(**args, prices=quotes)["next"]["reason"] == "schedule"  # 10:00 draw before native time
    boost.update(start_ts=NOW+3*H, end_ts=NOW+3*H+1800)
    args["tank_c"] = 75  # native target is still reached after two draws
    assert engine.plan(**args)["next"]["reason"] == "schedule"


async def test_tank_freshness_uses_mapped_or_unambiguous_active_entity(hass):
    args = _inputs()
    custom, probe, other = ("sensor.bridge_dhw", "sensor.bridge_r5t", "sensor.other_r5t")
    for entity in (custom,probe,other):
        hass.states.async_set(entity, "59", timestamp=NOW)
    snap = SimpleNamespace(attrs={ATTR_DHW_TANK_TEMP: 59.0}, source_entity_ids=(custom,probe,other),
                           last_sample_ts=NOW, last_success_ts=NOW, state="running", mode="heating")
    c = SimpleNamespace(entry=MockConfigEntry(domain="daikin_cycle_ml"), source_entity="sensor.not_selected", data=snap, dhw_present=True,
                        options={"energy_tank":200}, dhw_schedule=args["schedule"],
                        _source_resolution={"mapping":{"dhw_tank":custom}})
    monitor = DhwUsage(hass,c)
    monitor.profile = args["learned"]
    usage = {"standing_loss_k_per_h": 0.1}
    with patch.object(dt_util, "DEFAULT_TIME_ZONE", dt.UTC):
        assert monitor._comfort(NOW,usage)["heating"] is False
        hass.states.async_set(custom, "55", timestamp=NOW)
        assert monitor._comfort(NOW,usage)["reason"] == "tank_stale"  # not the snapshot's value
        c._source_resolution = {}
        assert monitor._comfort(NOW,usage)["reason"] == "tank_stale"  # two probes ambiguous
        snap.source_entity_ids = (custom,probe)
        assert monitor._comfort(NOW,usage)["status"] == "enough"
        c.source_entity = "sensor.selected_monolithic"
        hass.states.async_set(c.source_entity, "ok", {ATTR_DHW_TANK_TEMP: 59.0}, timestamp=NOW)
        snap.source_entity_ids = (c.source_entity, probe, other)
        c._source_resolution = {"chosen":"monolithic"}
        assert monitor._comfort(NOW,usage)["status"] == "enough"


def test_price_requires_all_adjacent_hours_for_a_mid_hour_boost():
    rows = [{"ts": NOW, "v":0.2}, {"ts":NOW+H,"v":0.4}]
    assert abs(engine._price_at(rows, NOW+1800, NOW+5400) - 0.3) < 1e-8
    assert engine._price_at(rows[:1], NOW+1800, NOW+5400) is None
    assert engine._price_at([rows[0], {"ts":NOW+H,"v":None}], NOW+1800, NOW+5400) is None
    assert engine._price_at([rows[0], {"ts":NOW+2*H,"v":0.4}], NOW+1800, NOW+9000) is None
    assert engine._price_at(rows, NOW, NOW) is None


def test_tank_temperature_is_measured_but_reserve_level_requires_a_credible_cap():
    args = _inputs()
    for temp, level in [(38.0, "low"), (43.9, "low"), (49.0, "medium"),
                        (55.0, "high"), (68.0, "high")]:
        result = engine.plan(**{**args, "tank_c": temp})
        assert result["tank_c"] == temp and result["reserve_level"] == level
    for cap in (None, 42, 75, float("nan")):
        result = engine.plan(**{**args, "hp_max_c": cap})
        assert result["tank_c"] == 52.0 and result["reserve_level"] is None
    no_size = engine.plan(**{**args, "litres": None})
    assert no_size["tank_c"] == 52.0 and no_size["reserve_level"] is None
    for change in ({"tank_ts": NOW-301}, {"tank_ts": None}, {"tank_c": None}, {"has_tank": False}):
        result = engine.plan(**{**args, **change})
        assert result["tank_c"] is result["reserve_level"] is None


def test_repeated_observed_quiet_weekday_is_distinct_from_missing_data():
    from custom_components.daikin_cycle_ml.engine import dhw_profile, dhw_tank

    tz = ZoneInfo("Europe/Brussels")
    today = dt.date(2026, 11, 15)
    quiet = [dt.date(2026,10,25), dt.date(2026,11,1), dt.date(2026,11,8)]
    def stamps(day):
        lo = int(dt.datetime.combine(day,dt.time(),tz).timestamp())
        hi = int(dt.datetime.combine(day+dt.timedelta(days=1),dt.time(),tz).timestamp())
        return range(lo,hi,60)

    observed = [(float(ts), 52.0, dhw_tank.OBSERVED) for day in quiet for ts in stamps(day)]
    assert len(stamps(quiet[0])) == 25*60
    assert dhw_profile.quiet_weekdays(observed, [], today, tz) == {"sunday":3}
    legacy = [(ts,t,0) for ts,t,_ in observed]
    assert dhw_profile.quiet_weekdays(legacy, [], today, tz) == {}
    silence = set(list(stamps(quiet[-1]))[10:20])
    assert dhw_profile.quiet_weekdays([s for s in observed if s[0] not in silence],[],today,tz) == {"sunday":2}
    partial_draw = [{"ts":float(stamps(quiet[-1])[20])}]
    assert dhw_profile.quiet_weekdays(observed,partial_draw,today,tz) == {}
    sparse = [(float(ts), 52.0, dhw_tank.OBSERVED) for ts in list(stamps(quiet[0]))[:300]]
    assert dhw_profile.quiet_weekdays(sparse,[],today,tz) == {}
    now = dt.datetime.combine(today,dt.time(8),tz).timestamp()
    args = {**_inputs(now), "tz":tz, "learned":{"ready":False,"quiet_weekdays":{"sunday":3}}}
    result = engine.plan(**args)
    assert result["status"] == "enough" and result["coverage"]["observed_quiet_days"] == 1
    assert result["coverage"]["draw_count"] == 0 and result["estimated"] is True
    args["learned"]["quiet_weekdays"]["sunday"] = 2
    assert engine.plan(**args)["reason"] == "learning_pattern"


async def test_unexpected_draw_and_sensor_silence_do_not_leak_across_tanks(hass, monkeypatch):
    from unittest.mock import AsyncMock
    from custom_components.daikin_cycle_ml import dhw_usage
    from custom_components.daikin_cycle_ml.engine import dhw_tank

    args = _inputs()
    a, b = "sensor.monitor_a_tank", "sensor.monitor_b_tank"
    def monitor(src):
        snap = SimpleNamespace(attrs={ATTR_DHW_TANK_TEMP: 59.0}, source_entity_ids=(src,),
                               last_sample_ts=NOW, last_success_ts=NOW, state="idle")
        c = SimpleNamespace(entry=MockConfigEntry(domain="daikin_cycle_ml"), source_entity="sensor.unused", data=snap, dhw_present=True, db=SimpleNamespace(path="unused", async_get_model_state=AsyncMock(), async_set_model_state=AsyncMock()),
            options={"energy_tank":200}, dhw_schedule=args["schedule"], _source_resolution={"mapping":{"dhw_tank":src}})
        result = DhwUsage(hass,c)
        result.profile = args["learned"]
        result.last_prune = NOW
        return result

    ma, mb = monitor(a), monitor(b)
    put = AsyncMock(side_effect=lambda _path, _row, on_commit, _pending: on_commit([]))
    monkeypatch.setattr(dhw_usage.ds, "insert_live", put)
    monkeypatch.setattr(DhwUsage, "_conn", lambda _: None)
    usage = {"kwh_drawn":0,"standing_loss_k_per_h":0.1}
    with patch.object(dt_util,"DEFAULT_TIME_ZONE",dt.UTC), patch.object(dhw_usage.dt_,"usage", return_value=usage):
        for src, item in [(a,ma),(b,mb)]:
            hass.states.async_set(src,"59",timestamp=NOW)
            await item.async_sample(NOW)
            assert put.await_args.args[1][2] & dhw_tank.OBSERVED
            assert item.coordinator.dhw_usage["comfort_plan"]["status"] == "enough"
            assert item.coordinator.dhw_usage["weak_use_candidates"] == []
        now = NOW+301
        for item in (ma,mb):
            item.coordinator.data.last_sample_ts = now
        # A large unplanned draw in B's actual telemetry makes B low. A's
        # replayed temperature has no new source observation despite a fresh tick.
        hass.states.async_set(b,"43",timestamp=now)
        mb.coordinator.data.attrs[ATTR_DHW_TANK_TEMP] = 43.0
        await mb.async_sample(now)
        assert mb.coordinator.dhw_usage["comfort_plan"]["status"] == "low"
        assert put.await_args.args[1][2] & dhw_tank.OBSERVED
        await ma.async_sample(now)
        assert ma.coordinator.dhw_usage["comfort_plan"]["reason"] == "tank_stale"
        assert not put.await_args.args[1][2] & dhw_tank.OBSERVED


def test_stale_observation_can_be_shown_without_making_reserve_or_advice_live():
    args = _inputs()
    result = engine.plan(**{**args, "tank_c": 27.3, "tank_ts": NOW-1400, "setpoint_c": None},
                         displayed_setpoint_c=52.0)
    assert result["last_observation"] == {"temp_c": 27.3, "ts": NOW-1400, "reserve_level": "low"}
    assert result["scheduled_reheat"] == {"start_ts": NOW+4*H, "as_of": NOW, "target_c": 52.0}
    assert result["reserve_level"] is None and result["tank_c"] is None
    assert result["status"] == "unavailable" and result["next"]["reason"] == "fallback"
    for context in ({"source": "runs"}, {"current": {"enabled": False}}, {"ts": NOW-7*H}):
        plan = engine.plan(**{**args, "schedule": {**args["schedule"], **context}})
        assert "scheduled_reheat" not in plan
    for sample in (None, NOW+1):
        assert "last_observation" not in engine.plan(**{**args, "tank_ts": sample})
    for litres, max_c in ((None, 53), (230, None), (230, 41)):
        plan = engine.plan(**{**args, "litres": litres, "hp_max_c": max_c})
        assert plan["last_observation"]["reserve_level"] is None


def test_recent_hot_sample_does_not_clear_unknown_disinfection():
    zone = ZoneInfo("Europe/Brussels")
    start = dt.datetime(2027, 1, 3, 10, tzinfo=zone).timestamp()
    leg = {"status": "ok", "last_hot_ts": start - 7 * 86400, "scheduled": None}
    assert not engine.hygiene_clear({"legionella": leg}, start, start + H, zone)
    leg["scheduled"] = {"interval": 7, "enabled": 1, "start_hour": 11, "duration_min": 40}
    assert not engine.hygiene_clear({"legionella": leg}, start, start + H, zone)
    assert engine.hygiene_clear({"legionella": leg}, start + 24 * H, start + 25 * H, zone)
