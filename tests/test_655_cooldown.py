"""#655 part 2: the house's heat storage learned from night cooling.

The cooling curves here come from the physics the engine fits (Newton's
cooling, T = T_out + dT0 e^(-t/tau)); no user's room history is in the
corpus yet, so the replay on a real house is TE VERIFIEREN (R399).
"""
from __future__ import annotations

import datetime as dt
import math
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import cooldown_learner as cl
from custom_components.daikin_cycle_ml.engine import cooldown as cd
from homeassistant.core import HomeAssistant
from tests.test_639_savings import _now, _with_history

H = 3600.0
UTC = dt.UTC
NIGHT0 = dt.datetime(2026, 12, 1, 22, tzinfo=UTC).timestamp()


def _cool(start: float, hours: int, tau: float, t0: float = 21.0, t_out: float = 4.0) -> dict[float, float]:
    return {start + i * H: t_out + (t0 - t_out) * math.exp(-i / tau) for i in range(hours)}


def test_off_spans() -> None:
    runs = [(0.0, H), (2 * H, 3 * H), (7 * H, 8 * H)]
    assert cd.off_spans(runs) == [(3 * H, 7 * H)]                   # the 1 h pause is too short
    assert cd.off_spans(runs[:1]) == []


def test_window_and_fit() -> None:
    room = _cool(NIGHT0, 8, 40.0)
    w = cd.window((NIGHT0 - 0.5 * H, NIGHT0 + 8 * H), room, lambda t: 4.0, UTC)
    assert w is not None and len(w["points"]) == 8 and w["t_out"] == 4.0
    assert cd.fit_tau(w["points"], 4.0) == pytest.approx(40.0, rel=1e-6)
    day = dt.datetime(2026, 12, 2, 10, tzinfo=UTC).timestamp()       # daytime: sun, people
    assert cd.window((day, day + 8 * H), _cool(day, 8, 40.0), lambda t: 4.0, UTC) is None
    assert cd.window((NIGHT0, NIGHT0 + 2 * H), room, lambda t: 4.0, UTC) is None     # too few points
    warm = {**room, NIGHT0 + 3 * H: room[NIGHT0 + 2 * H] + 0.3}                       # it rose: a heater
    assert cd.window((NIGHT0 - H, NIGHT0 + 8 * H), warm, lambda t: 4.0, UTC) is None
    flat = {NIGHT0 + i * H: 21.0 - 0.02 * i for i in range(5)}                         # 0.08 K: no signal
    assert cd.window((NIGHT0 - H, NIGHT0 + 8 * H), flat, lambda t: 4.0, UTC) is None
    assert cd.window((NIGHT0 - H, NIGHT0 + 8 * H), room, lambda t: None, UTC) is None  # no outdoor
    mild = _cool(NIGHT0, 6, 40.0, t0=21.0, t_out=19.0)                                # 2 K above outside
    assert cd.window((NIGHT0 - H, NIGHT0 + 8 * H), mild, lambda t: 19.0, UTC) is None
    assert cd.fit_tau([(0.0, 21.0), (H, 21.5)], 4.0) is None                          # warming
    assert cd.fit_tau([(0.0, 21.0), (H, 15.0)], 4.0) is None                          # tau below 5 h


def test_learn_publishes_after_three_nights() -> None:
    nights = [cd.window((NIGHT0 + k * 86400 - H, NIGHT0 + k * 86400 + 8 * H),
                        _cool(NIGHT0 + k * 86400, 8, tau), lambda t: 4.0, UTC)
              for k, tau in enumerate((30.0, 40.0, 50.0, 45.0))]
    assert all(w is not None for w in nights)
    two = cd.learn(nights[:2], 200.0)  # type: ignore[arg-type]
    assert two["published"] is False and two["tau_h"] is None and two["nights"] == 2
    res = cd.learn(nights, 200.0)  # type: ignore[arg-type]
    assert res["published"] and res["confidence"] == "low" and res["tau_h"] == pytest.approx(42.5, abs=0.1)
    assert res["capacity_kwh_k"] == pytest.approx(8.5, abs=0.1)        # 200 W/K x 42.5 h
    assert res["tau_p25_h"] < res["tau_h"] < res["tau_p75_h"]
    assert res["cools_1k_h"] == pytest.approx(-42.5 * math.log(1 - 1 / 15), abs=0.1)
    assert cd.learn(nights, None)["capacity_kwh_k"] is None
    assert cd.learn(nights * 3, 200.0)["confidence"] == "low"  # type: ignore[arg-type]
    many = [{"points": list(_cool(NIGHT0 + k * 86400, 8, 40.0).items()), "t_out": 4.0}
            for k in range(12)]
    assert cd.learn(many, 200.0)["confidence"] == "high"
    assert cd.learn(many[:6], 200.0)["confidence"] == "medium"


def test_cools_and_keeps_warm() -> None:
    assert cd.cools_h(40.0, 1.0, 0.5) is None
    assert cd.keeps_warm_min(8.0, 2.0) == 240 and cd.keeps_warm_min(None, 2.0) is None
    assert cd.keeps_warm_min(8.0, 0.0) is None


async def test_learner_in_home_assistant(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    from custom_components.daikin_cycle_ml import coordinator as co
    c = await _with_history(hass)
    conn = c.db._require()
    now = _now()
    base = now - 10 * 86400
    base -= base % 86400                                              # midnight UTC
    room: dict[float, float] = {}
    runs = []
    for k in range(4):
        night = base + k * 86400 + 22 * H
        room.update(_cool(night, 8, 40.0 + 5 * k))
        runs.append((night - 2 * H, night - 0.5 * H))
    runs.append((base + 5 * 86400, base + 5 * 86400 + H))
    for s, e in runs:
        await conn.execute("INSERT INTO cycles (start_ts, end_ts, duration_s, mode) VALUES (?, ?, ?, 'heating')",
                           (s, e, e - s))
    await conn.commit()
    outdoor = {t: 4.0 for t in room}

    async def stats(hass: Any, entity: str, days: int) -> list[dict[str, Any]]:
        src = room if entity == "sensor.room" else outdoor
        return [{"start": t, "mean": v} for t, v in src.items()] + [{"start": 0.0, "mean": None}]
    monkeypatch.setattr(co, "_room_statistics", stats)
    res = await cl.async_update(hass, c, conn, by_day={}, tz=UTC, now=now)
    assert res["room_sensor"] is False and res["nights"] == 0           # no room sensor
    c.indoor_temp_entity = "sensor.room"
    c.options = {**c.options, "outdoor_sensor_entity": "sensor.out"}
    c._heat_loss = {"published": True, "ua_w_k": 200.0}
    res = await cl.async_update(hass, c, conn, by_day={}, tz=UTC, now=now)
    assert res["published"] and res["nights"] == 4 and res["tau_h"] == pytest.approx(47.5, abs=0.1)
    assert res["capacity_kwh_k"] == pytest.approx(9.5, abs=0.1) and len(res["windows"]) == 4
    assert c.house_cooldown == res and await c.db.async_get_model_state(cl.STATE_KEY) == res
    # without the outdoor sensor: the day's mean outside temperature
    c.options = {k: v for k, v in c.options.items() if k != "outdoor_sensor_entity"}
    day = dt.datetime.fromtimestamp(base + 22 * H, UTC).date().isoformat()
    by_day = {day: {"all": {"data": {"outdoor_mean": 4.0}}}}
    res = await cl.async_update(hass, c, conn, by_day=by_day, tz=UTC, now=now)
    assert res["nights"] == 1 and res["published"] is False


def test_keeps_warm_from_the_house() -> None:
    from custom_components.daikin_cycle_ml.engine import thermal_battery as tb
    fit = {"published": True, "ua_w_k": 200.0}
    house = {"published": True, "capacity_kwh_k": 9.0, "tau_h": 45.0, "cools_1k_h": 3.1, "nights": 5}
    # radiators: no floor battery, the whole house holds the heat (9 kWh/K / 3 kW = 180 min per K)
    rad = tb.view(tb.new_state(), heat_kw=None, loss_kw=3.0, running=False, cap=None, fit=fit,
                  indoor=20.0, outdoor=5.0, house=house, heating_system="radiators")
    assert rad["keeps_warm_min"] == 180 and rad["keeps_from"] == "house"
    assert rad["house_capacity_kwh_k"] == 9.0 and rad["house_cools_1k_h"] == 3.1 and rad["house_nights"] == 5
    # underfloor: the screed battery stays
    cap = tb.capacity_kwh("underfloor", 120, 7)
    uf = tb.view({"stored_kwh": 7.0, "settled": True}, heat_kw=None, loss_kw=4.0, running=False, cap=cap, fit=fit,
                 indoor=21.0, outdoor=5.0, house=house, heating_system="underfloor")
    assert uf["keeps_warm_min"] == 105 and uf["keeps_from"] == "floor"
    # charging, or not learned yet: no house time
    run = tb.view(tb.new_state(), heat_kw=5.0, loss_kw=3.0, running=True, cap=None, fit=fit,
                  indoor=20.0, outdoor=5.0, house=house, heating_system="mixed")
    assert run["keeps_warm_min"] is None and run["keeps_from"] is None
    early = tb.view(tb.new_state(), heat_kw=None, loss_kw=3.0, running=False, cap=None, fit=fit,
                    indoor=20.0, outdoor=5.0, house={"published": False, "nights": 1}, heating_system="radiators")
    assert early["keeps_warm_min"] is None and early["house_capacity_kwh_k"] is None


async def test_drift_capacity_from_the_house(hass: HomeAssistant) -> None:
    from custom_components.daikin_cycle_ml.storage import report_builder as rb
    c = await _with_history(hass)
    c.options = {**c.options, "heating_system": "underfloor", "floor_area_m2": 100, "screed_cm": 6}
    c._capacity_stored = "unset"
    await c._store_capacity()
    assert await c.db.async_get_model_state(rb.CAPACITY_KEY) == pytest.approx(3.33, abs=0.01)  # screed only
    c.house_cooldown = {"published": True, "capacity_kwh_k": 12.4}
    await c._store_capacity()
    assert await c.db.async_get_model_state(rb.CAPACITY_KEY) == 12.4
    c.house_cooldown = {"published": False, "capacity_kwh_k": None}
    await c._store_capacity()
    assert await c.db.async_get_model_state(rb.CAPACITY_KEY) == pytest.approx(3.33, abs=0.01)
