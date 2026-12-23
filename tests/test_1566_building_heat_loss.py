"""#1566: the heat loss, the stored heat and the Building card on a real house.

``heat_loss_days_1566.json``: the day rows of one installation (fan coils,
22 days measured live, 25 rebuilt from history, dates left out).
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from custom_components.daikin_cycle_ml.const import ATTR_3WAY_VALVE, ATTR_OUTDOOR_AIR_R1T
from custom_components.daikin_cycle_ml.engine import building_day as bd
from custom_components.daikin_cycle_ml.engine import cooldown as cd
from custom_components.daikin_cycle_ml.engine import heat_loss as hl
from tests import test_495_building_card as card
from tests.test_495_building_day import HEAT
from tests.test_495_heat_loss import _house
from tests.test_508_period_reports_coordinator import _coord

ROWS = json.loads((Path(__file__).parent / "fixtures" / "heat_loss_days_1566.json").read_text())
LANGS = ("en", "nl", "fr", "it", "de")


def _fit(rows):
    return hl.fit([(r["age"], r) for r in rows], 9.0)


def test_rebuilt_frosty_days_do_not_raise_the_heat_loss():
    live = _fit([r for r in ROWS if not r.get("building_reconstructed")])
    both = _fit(ROWS)
    assert both["published"] and both["reconstructed_days"] >= 20
    assert both["ua_w_k"] == pytest.approx(live["ua_w_k"], rel=0.05)       # was 350 against 305
    assert both["ua_w_k"] < 320
    # Each rebuilt day agrees with the heat in its own day report.
    frosty = [r for r in ROWS if r.get("building_reconstructed") and r["defrost_min"] > 40]
    assert len(frosty) >= 10
    for r in frosty:
        point, _ = hl.day_point(r)
        if point:
            assert point["p_w"] * .024 == pytest.approx(r["th"], rel=0.07)
    # A day measured live has its defrosts in the signed heat already.
    row = next(r for r in ROWS if not r.get("building_reconstructed"))
    assert hl.day_point(row)[0]["p_w"] == pytest.approx(row["heat_sh_signed_kwh"] / .024)


def test_the_night_check_does_not_follow_the_fit():
    res = hl.night_ua(ROWS)
    assert res == {"ua_night_w_k": 244.0, "nights": 7}
    assert res["ua_night_w_k"] < _fit(ROWS)["ua_w_k"]


def _cooling(ua, gains, cap, t_out, start, hours=8, room=21.0):
    """A house with the compressor off: hourly means, minute steps."""
    out = []
    for h in range(hours):
        vals = []
        for _ in range(60):
            vals.append(room)
            room -= (ua * (room - t_out) - gains) / 1000 / cap / 60
        out.append((start + h * 3600.0, sum(vals) / 60))
    return out


def test_gains_are_not_stored_heat():
    ua, gains, cap = 310.0, 1000.0, 9.0
    first = dt.datetime(2026, 12, 1, 21, tzinfo=dt.UTC).timestamp()
    nights = [{"points": _cooling(ua, gains, cap, t, first + k * 86400), "t_out": t}
              for k, t in enumerate((8.0, 9.0, 6.0, 7.0))]
    res = cd.learn(nights, ua, dt.UTC, gains)
    assert res["capacity_kwh_k"] == pytest.approx(cap, rel=0.08)
    assert cd.learn(nights, ua, dt.UTC)["capacity_kwh_k"] > cap * 1.25      # what it was
    # "Keeps warm" is the time this house really takes for 1 °C.
    loss = (ua * (21 - 8) - gains) / 1000
    trace, minutes = 21.0, 0
    while trace > 20.0:
        trace -= (ua * (trace - 8) - gains) / 1000 / cap / 60
        minutes += 1
    assert cd.keeps_warm_min(res["capacity_kwh_k"], loss) == pytest.approx(minutes, rel=0.12)
    # Gains larger than the loss: no capacity rather than a wrong one.
    assert cd.learn(nights, 60.0, dt.UTC, gains)["capacity_kwh_k"] is None


def _tick(acc, room, src, hours, hour=3):
    for _ in range(int(hours)):
        bd.tick(acc, HEAT, dt_s=3600, indoor=room, indoor_src=src, sun_elevation=None, outdoor=6.0, hour=hour)


def test_a_missing_room_sensor_is_not_replaced_by_the_unit():
    # The sensor was gone from the evening before until 12:30; the unit says 20.0.
    acc = bd.new_acc()
    _tick(acc, 20.0, "controller", 7)
    _tick(acc, 20.0, "controller", 5, hour=9)
    _tick(acc, 22.0, "sensor", 6, hour=15)
    _tick(acc, 20.0, "controller", 1, hour=21)
    _tick(acc, 22.5, "sensor", 5, hour=22)
    day = bd.day_fields({"building": acc})
    assert (day["indoor_s"], day["indoor_drift"], day["indoor_source"]) == (11 * 3600, .5, "sensor")
    assert day["indoor_mean"] == pytest.approx(22.23, abs=.01)
    assert day["night_indoor_mean"] is None and hl.night_point(day) is None
    assert hl.day_point({**day, "outdoor_mean": 6.0})[1] == "no_temperature"
    # Without a room sensor the unit's reading still counts.
    alone = bd.new_acc()
    _tick(alone, 20.0, "controller", 24)
    assert bd.day_fields({"building": alone})["indoor_mean"] == 20.0


def test_todays_forecast_starts_again_with_the_sensor(freezer):
    freezer.move_to("2026-12-21T11:00:00+00:00")
    now = dt.datetime.now(dt.UTC).timestamp()
    c = _coord()
    c.options, c.indoor_temp_entity = {}, "sensor.room"
    state = SimpleNamespace(state="unavailable", attributes={"unit_of_measurement": "°C"})
    c.hass = SimpleNamespace(config=SimpleNamespace(time_zone="UTC"),
                             states=SimpleNamespace(get=lambda e: state if e == "sensor.room" else None))
    from custom_components.daikin_cycle_ml.const import ATTR_INDOOR_AMBIENT_R1T
    view = {**HEAT, ATTR_INDOOR_AMBIENT_R1T: 20.0, ATTR_OUTDOOR_AIR_R1T: 6.0}
    c._tick_building(view, 600, forecast_now=now)
    assert (c._forecast_totals["indoor_sum"], c._forecast_totals["indoor_s"]) == (12000, 600)
    state.state = "22.0"
    c._tick_building(view, 60, forecast_now=now + 60)
    assert (c._forecast_totals["indoor_sum"], c._forecast_totals["indoor_s"]) == (1320, 60)


def test_a_hot_water_run_is_not_compressor_off():
    c = _coord()
    c.options = dict(card.PROFILE)
    c._heat_loss = hl.fit(_house(260.0, 220.0, 0.0))
    c.detector = SimpleNamespace(state="running")
    view = {**HEAT, ATTR_OUTDOOR_AIR_R1T: 7.5, ATTR_3WAY_VALVE: "ON"}
    c._tick_battery(view, 60, 20.2)
    assert (c.thermal_battery["mode"], c.thermal_battery["heat_pump_kw"]) == ("hot_water", 0.0)
    c.detector = SimpleNamespace(state="idle")
    c._tick_battery(view, 60, 20.2)
    assert c.thermal_battery["mode"] == "off"


def test_the_card_says_hot_water():
    cases = {}
    for lang in LANGS:
        cases[lang] = card._card_case(lang if lang in card.OBJ else "en")
        cases[lang]["lang"] = lang
        balance = next(e for e, v in cases[lang]["entities"].items() if v["translation_key"] == "building_heat_balance")
        cases[lang]["states"][balance]["attributes"]["mode"] = "hot_water"
    out = card._run(cases)
    for lang in LANGS:
        words, text = out["i18n"][lang]["battery"], out["cases"][lang]["battery"]
        assert f'class="on">{words["modes"]["hot_water"]}' in text
        assert words["say"]["hot_water"] in card._text(text)
        assert words["modes"]["off"] not in card._text(text)


def test_the_mean_of_both_readings_may_fall_back_to_the_sensor():
    """"Mean of both" uses the sensor alone when the two differ: the same room."""
    acc = bd.new_acc()
    _tick(acc, 21.0, "combined", 3)
    _tick(acc, 23.0, "sensor", 1)
    day = bd.day_fields({"building": acc})
    assert (day["indoor_s"], day["indoor_mean"], day["indoor_drift"]) == (4 * 3600, 21.5, 0.0)
    assert (day["night_indoor_mean"], day["night_indoor_drift"]) == (21.5, 0.0)


def test_a_rebuilt_day_without_heat_stays_incomplete():
    row = next(r for r in ROWS if r.get("building_reconstructed"))
    assert hl.day_point({**row, "heat_sh_signed_kwh": None, "heat_sh_s": 0}) == (None, "low_coverage")
