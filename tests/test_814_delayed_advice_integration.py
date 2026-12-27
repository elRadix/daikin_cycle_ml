"""Integration boundaries for the separate #814 advice."""
from __future__ import annotations

import pytest

from custom_components.daikin_cycle_ml import heat_arrival_tracker, plan_builder
from custom_components.daikin_cycle_ml.engine import day_plan, delayed_house_plan
from tests.test_639_savings import _with_history
from tests.test_652_plan_builder import NOON, _wire

H = 3600.0


def _inputs():
    hours = [(i + 1) * H for i in range(8)]
    house = {"target_c": 20.6, "fit": {"ua_w_k": 165.0, "gains_w": 200.0},
             "cooldown": {"capacity_kwh_k": 6.0}, "hp_max_kw": 2.0,
             "cop_at": lambda _outside: 4.0, "supply_c": lambda _outside: 33.0,
             "band_k": (.6, 1.4)}
    arrival = {"room_c": 20.6, "delay_h": 2.0, "pending_kw": (2.6, 2.9), "observed_peak_kw": 7.0}
    prices = [(t, .01 if i < 5 else .8) for i, t in enumerate(hours)]
    return hours, house, arrival, prices


def test_adapter_uses_remaining_tariff_and_never_models_elapsed_heat(monkeypatch):
    hours, house, arrival, prices = _inputs()
    now = hours[0] + H / 2
    prices[0:1] = [(hours[0], 5.0), (now, .01)]
    calls = []
    windows = []

    def weather(start, end):
        windows.append((start, end))
        return 3.0

    def probe(**kwargs):
        calls.append(kwargs)
        return {"hp_kw": [0.0] * len(kwargs["price"])}
    monkeypatch.setattr(delayed_house_plan, "plan", probe)
    result = day_plan.delayed_advice(now=now, hours=hours, prices=prices,
                                    forecast_window=weather, house=house, arrival=arrival)
    assert result and result["basis"] == "modeled_advice_only"
    assert result["measured_cop_only"] is True
    assert result["starts"][0] == now and result["ends"][0] == hours[1]
    assert windows[0] == (now, hours[1]) and windows[1] == (hours[1], hours[2])
    assert calls[0]["price"][0] == .01 and calls[0]["first_step_h"] == .5
    assert calls[0]["pending_kw"] == (2.6, 2.9)
    # 2 kW at COP 3.5 is 7 kW of heat. Asking for that much lowers the COP (#1839).
    assert calls[0]["heat_cap_kw"] == pytest.approx([5.87] * len(hours), abs=0.01)
    assert "next" not in result and "actions" not in result


@pytest.mark.parametrize("reason", ["target", "first", "prices", "weather", "no_plan"])
def test_missing_inputs_use_no_delayed_advice(monkeypatch, reason):
    hours, house, arrival, prices = _inputs()
    house["cop_at"] = None
    house["supply_c"] = None
    if reason == "target":
        house["target_c"] = None
    if reason == "prices":
        prices = []
    monkeypatch.setattr(delayed_house_plan, "plan", lambda **_kw: None)
    now = hours[0] - 1 if reason == "first" else hours[0]
    assert day_plan.delayed_advice(now=now, hours=hours, prices=prices, house=house, arrival=arrival,
                                   forecast_window=lambda _a, _b: None if reason == "weather" else 3.0) is None


async def test_real_native_plan_sensor_keeps_control_plan_unchanged(hass, monkeypatch):
    await hass.config.async_set_time_zone("Europe/Brussels")
    coord = await _with_history(hass)
    await _wire(hass, coord, NOON, monkeypatch)
    before = await plan_builder.async_refresh(hass, coord, now=NOON)

    async def start(*_args, **_kw):
        return heat_arrival_tracker.PlanStart(20.4, 1.0, (3.0, 3.1), 8.0)
    monkeypatch.setattr(heat_arrival_tracker, "async_plan_start", start)
    monkeypatch.setattr(delayed_house_plan, "plan", lambda **_kw: {"hp_kw": [1.0]})
    after = await plan_builder.async_refresh(hass, coord, now=NOON)
    assert after.pop("delayed_heat_advice")["hp_kw"] == [1.0]
    assert after == before

    monkeypatch.setattr(delayed_house_plan, "plan", lambda **_kw: None)
    assert await plan_builder.async_refresh(hass, coord, now=NOON) == before


async def test_planner_card_shows_preview_only_when_fresh_and_valid(hass, monkeypatch):
    from copy import deepcopy
    from tests import test_652_planner_card as card

    base = await card._states(hass, monkeypatch)
    plan_id = next(k for k, v in base["entities"].items() if v["translation_key"] == "plan")
    a = base["states"][plan_id]["attributes"]
    begin = a["ts"]
    a["delayed_heat_advice"] = {"basis": "modeled_advice_only", "starts": [begin], "ends": [begin + H],
                                "room_low_c": [20.1], "room_high_c": [21.2], "hp_kw": [0.75]}
    invalid = deepcopy(base)
    invalid["states"][plan_id]["attributes"]["delayed_heat_advice"]["room_high_c"] = [19.9]
    res = card._node({**{k: {**base, "lang": k, "clock": begin} for k in card.LANGS},
                      "stale": {**base, "lang": "en", "clock": begin + 7200},
                      "invalid": {**invalid, "lang": "en", "clock": begin}})
    for lang, label in {"en": "Heat-delay preview", "nl": "Warmtevertraging",
                        "fr": "Délai de chauffe", "it": "Ritardo termico"}.items():
        text = card._text(res["cases"][lang]["html"]["today"])
        assert label in text
        assert ("0.75 kW" if lang == "en" else "0,75 kW") in text
    for cause in ("stale", "invalid"):
        assert "Heat-delay preview" not in card._text(res["cases"][cause]["html"]["today"])


async def test_native_fallback_when_hourly_weather_has_a_gap(hass, monkeypatch):
    await hass.config.async_set_time_zone("Europe/Brussels")
    coord = await _with_history(hass)
    hours = await _wire(hass, coord, NOON, monkeypatch)
    no_gap = coord._weather["rows"]
    # One missing interval inside the first three future slots. Neither
    # the native timeline nor the delayed solve can treat it as covered.
    coord._weather["rows"] = [row for row in no_gap if row["ts"] != hours[13]]
    before = await plan_builder.async_refresh(hass, coord, now=NOON)
    assert before["t_out"][13] == {"ts": hours[13], "v": None, "src": None}
    assert before["t_out"][14]["src"] == "forecast"
    assert not before["hp_plan"]  # not enough contiguous slots for the native solve

    async def start(*_args, **_kw):
        return heat_arrival_tracker.PlanStart(20.4, 1.0, (3.0, 3.1), 8.0)

    monkeypatch.setattr(heat_arrival_tracker, "async_plan_start", start)
    # This fixture isolates the evidence gate and makes the would-be
    # preview observable even if the actual optimizer finds no savings.
    monkeypatch.setattr(delayed_house_plan, "plan", lambda **_kw: {"hp_kw": [1.0]})
    assert await plan_builder.async_refresh(hass, coord, now=NOON) == before

    coord._weather["rows"] = no_gap
    complete = await plan_builder.async_refresh(hass, coord, now=NOON)
    assert complete["delayed_heat_advice"]["hp_kw"] == [1.0]


async def test_coast_shadow_requires_full_weather_window(hass, monkeypatch):
    await hass.config.async_set_time_zone("Europe/Brussels")
    coord = await _with_history(hass)
    hours = await _wire(hass, coord, NOON, monkeypatch)
    full = coord._weather["rows"]
    now = hours[13] - 900
    seen = []

    async def record_window(*_args, **kwargs):
        forecast_window = kwargs.get("forecast_window")
        if forecast_window is None:
            seen.append(kwargs["forecast"](now + 900))
        else:
            seen.append(forecast_window(now, now + 1800))

    monkeypatch.setattr(plan_builder.planner_coast_tracker, "async_update", record_window)
    coord._weather["rows"] = [row for row in full if row["ts"] != hours[13]]
    await plan_builder.async_refresh(hass, coord, now=now)
    assert seen == [None]

    coord._weather["rows"] = full
    await plan_builder.async_refresh(hass, coord, now=now)
    assert seen[1] is not None
