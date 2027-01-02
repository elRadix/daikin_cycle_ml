"""#644 PR 2: heat from the heat pump or the boiler, at what it cost.

No real hybrid with a gas meter in the diagnostics corpus yet
(blocked-data, R399): the day is built from the boiler meter of PR 1 and
the statistics / price history Home Assistant serves (patched)."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import control_ledger as cl
from custom_components.daikin_cycle_ml import energy_statistics as es
from custom_components.daikin_cycle_ml import hybrid_cost_tracker as ht
from custom_components.daikin_cycle_ml.boiler_meter import BoilerMeter
from custom_components.daikin_cycle_ml.engine import boiler_gas as bg
from custom_components.daikin_cycle_ml.engine import hybrid_cost as hc
from custom_components.daikin_cycle_ml.engine import period_reports as pr
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from tests.test_574_blueprint_support import _setup

H = 3600.0


def test_compare_and_break_even() -> None:
    assert hc.gas_per_kwh(1.1, "m³", 11.0) == pytest.approx(0.1)
    assert hc.gas_per_kwh(None, "m³", 11.0) is None and hc.gas_per_kwh(1.0, "bar", 11.0) is None
    hp = hc.compare(0.30, 0.10, 0.9, 4.0)          # 0.075 vs 0.111 per kWh of heat
    assert hp["cheaper"] == "heat_pump" and hp["break_even_cop"] == 2.7 and hp["hp"] == 0.075
    boiler = hc.compare(0.30, 0.10, 0.9, 2.5)
    assert boiler["cheaper"] == "boiler" and boiler["boiler"] == pytest.approx(0.1111, abs=1e-4)
    assert hc.compare(0.30, 0.10, 0.9, None)["cheaper"] is None
    assert hc.compare(0.30, 0.10, 0.9, 12.0)["cop"] is None            # an implausible COP is not used
    assert hc.compare(None, 0.10, 0.9, 3.0)["boiler"] is None and hc.compare(0.3, 0.0, 0.9, 3)["hp"] is None


def test_runs_hours_and_day() -> None:
    runs = [{"start_ts": 0.0, "heat_kwh": 5.0, "gas": 0.5, "unit": "m³", "t_out": 5.0},   # 5.5 kWh gas
            {"start_ts": H, "heat_kwh": 2.0, "gas": None, "unit": None},                 # no meter: by eta
            {"start_ts": 2 * H, "heat_kwh": 0.1, "gas": 0.01, "unit": "m³"},             # too small
            {"start_ts": 3 * H, "heat_kwh": 3.0, "gas": 0.3, "unit": "m³"}]              # no price
    items = hc.judge_runs(runs, el_at=lambda ts: None if ts == 3 * H else 0.10, gas_at=lambda ts: 0.10, eta=0.9,
                          cop_at=lambda r: 3.0, cv=11.0)
    assert [i["measured"] for i in items] == [True, False]
    assert items[0]["cost"] == pytest.approx(0.55) and items[0]["alt"] == pytest.approx(5 / 3 * 0.10)
    assert items[1]["cost"] == pytest.approx(2 / 0.9 * 0.10)
    hours = {10 * H: (1.0, 3.0, 0.40, 0.10), 11 * H: (1.0, 3.0, 0.20, 0.10), 12 * H: (0.01, 3.0, 0.2, 0.1),
             13 * H: (1.0, None, 0.2, 0.1)}
    hp = hc.judge_hours(hours, eta=0.9)
    assert len(hp) == 2 and hp[0]["cost"] == pytest.approx(0.40) and hp[0]["alt"] == pytest.approx(3 / 0.9 * 0.1)
    day = hc.day_item("2026-12-01", items + hp, eta=0.9, eta_source="assumed")
    assert day["reason"] is None and day["heat_kwh"] == pytest.approx(13.0)
    # right: the 11:00 heat pump hour (0.20 < 0.333); wrong: both boiler runs and the 10:00 hour
    assert day["right_share"] == pytest.approx(3 / 13, abs=1e-3)
    assert day["boiler"]["lost"] == pytest.approx(0.55 - 0.5 / 3 + 2 / 0.9 * 0.1 - 2 / 3 * 0.1, abs=1e-3)
    assert day["heat_pump"]["lost"] == pytest.approx(0.40 - 1 / 3, abs=1e-3) and day["heat_pump"]["n"] == 2
    assert hc.day_item("d", [], eta=0.9, eta_source="assumed")["reason"] == "no_data"
    agg = hc.aggregate([day, {"reason": "no_data"}])
    assert agg["days"] == 1 and agg["right_share"] == pytest.approx(3 / 13, abs=1e-3)
    assert agg["boiler"]["heat_kwh"] == 7.0 and agg["lost"] == pytest.approx(day["lost"], abs=0.01)
    assert hc.aggregate([])["right_share"] is None


def test_boiler_run_keeps_its_outdoor_mean() -> None:
    st = bg.new_state()
    for m, t in enumerate((4.0, 4.0, 6.0)):
        bg.step(st, now=m * 60.0, boiler_on=True, gas=None, unit=None, heat_kw=6.0, t_out=t)
    bg.step(st, now=200.0, boiler_on=True, gas=None, unit=None, heat_kw=6.0)
    for m in range(4, 25):
        bg.step(st, now=m * 60.0, boiler_on=False, gas=None, unit=None, heat_kw=None)
    assert st["runs"][0]["t_out"] == 5.0                     # the first sample opens the run
    bg.step(st, now=3000.0, boiler_on=True, gas=None, unit=None, heat_kw=6.0)
    for m in range(51, 70):
        bg.step(st, now=m * 60.0, boiler_on=False, gas=None, unit=None, heat_kw=None)
    assert "t_out" not in st["runs"][1]


def _hybrid(c: Any) -> None:
    c.data = SimpleNamespace(is_hybrid=True, boiler_active=False, attrs={}, last_record={})


async def test_gas_source_and_live(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    entry = await _setup(hass)
    c = entry.runtime_data
    assert ht.live(hass, c) is None and not ht.is_hybrid(c)
    _hybrid(c)
    hass.states.async_set("sensor.p1_gas", "10", {"unit_of_measurement": "m³"})
    c.energy_setup = {"lines": {"gas": {"meter": "sensor.p1_gas", "price": {"number": 1.1}},
                                "import_price": {"number": 0.30}}}
    assert ht.gas_source(hass, c) == {"kind": "fixed", "number": pytest.approx(0.1), "from": "energy_dashboard"}
    c.energy_setup["lines"]["gas"]["price"] = {"entity": "sensor.gas_price"}
    src = ht.gas_source(hass, c)
    assert src is not None and src["formula"]["a"] == pytest.approx(1 / 11)
    hass.states.async_set("sensor.gas_price", "1.21")
    c._expect_models = {"cop": {"8": {"cop": 3.6}, "10": {"cop": 4.0}}}
    monkeypatch.setattr(type(c), "_outdoor_now", lambda self: 10.0)
    now = ht.live(hass, c)
    assert now is not None and now["eta_source"] == "assumed" and now["cheaper"] == "heat_pump"
    assert now["boiler"] == pytest.approx(0.11 / 0.9, abs=1e-3) and now["t_out"] == 10.0
    c.energy_setup["lines"]["gas"]["price"] = {"entity": "sensor.gas_price"}
    hass.states.async_set("sensor.p1_gas", "10", {"unit_of_measurement": "bar"})
    assert ht.gas_source(hass, c) is None                     # unknown unit: no price per kWh
    c.energy_setup["lines"]["gas"]["price"] = {"number": 1.0}
    assert ht.gas_source(hass, c) is None
    c.energy_setup["lines"]["gas"] = {}
    assert ht.gas_source(hass, c) is None
    c.options = {**c.options, "gas_price_kwh": 0.12}
    assert ht.gas_source(hass, c) == {"kind": "fixed", "number": 0.12, "from": "option"}
    c.boiler_gas = {"eta": 0.95}
    assert ht.eta_of(c) == (0.95, "measured")
    c.energy_setup["lines"]["import_price"] = {"entity": "sensor.spot"}
    assert ht.live(hass, c)["hp"] is None                     # no state for the price entity
    hass.states.async_set("sensor.spot", "0.2")
    now = ht.live(hass, c)
    assert now["hp"] == pytest.approx(0.2 / now["cop"], abs=1e-4) and 3.0 < now["cop"] < 4.0   # between the bands
    c._expect_models = None
    assert ht.live(hass, c)["cop"] is None
    c.boiler_meter = None
    assert ht.gas_source(hass, SimpleNamespace(options=None, energy_setup={"lines": {"gas": {
        "meter": "sensor.p1_gas", "price": {"number": 1.1}}}})) is None   # bar meter, default calorific value


def _final(n: int) -> list[str]:
    today = dt_util.now().date()
    return [(today - dt.timedelta(days=k)).isoformat() for k in range(n, 0, -1)]


async def test_days_judged_from_since(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, freezer: Any) -> None:
    freezer.move_to("2026-11-18 12:00:00+00:00")        # the days before today belong to this year
    entry = await _setup(hass)
    c = entry.runtime_data
    tz = dt_util.get_default_time_zone()
    final = _final(3)
    by_day = {d: {pr.ALL: {"data": {"th_kwh": 30.0, "el_kwh": 10.0}}} for d in final}
    assert (await ht.async_update(hass, c, final=final, by_day=by_day, tz=tz))["reason"] == "not_hybrid"
    assert c.hybrid_cost == {"reason": "not_hybrid"}
    _hybrid(c)
    c.energy_setup = {"lines": {}}
    assert (await ht.async_update(hass, c, final=final, by_day=by_day, tz=tz))["reason"] == "no_price"
    c.energy_setup = {"lines": {"import_price": {"entity": "sensor.spot"}}}
    assert (await ht.async_update(hass, c, final=final, by_day=by_day, tz=tz))["reason"] == "no_gas_price"
    c.options = {**c.options, "gas_price_kwh": 0.10}
    first = await ht.async_update(hass, c, final=final, by_day=by_day, tz=tz)
    assert first["since"] > final[-1] and first["days"] == [] and first["yesterday"] is None
    # the boiler was followed from the first final day on
    await c.db.async_set_model_state(ht.STATE_KEY, {"v": 1, "since": final[0], "days": {}})
    d0 = dt.datetime.combine(dt.date.fromisoformat(final[0]), dt.time(), tzinfo=tz).timestamp()
    meter: BoilerMeter = c.boiler_meter
    meter.state["runs"] = [{"start_ts": d0 + 2 * H, "end_ts": d0 + 3 * H, "heat_kwh": 5.0, "gas": 0.5, "unit": "m³",
                            "t_out": 2.0},
                           {"start_ts": d0 - 5 * H, "heat_kwh": 5.0, "gas": 0.5, "unit": "m³"}]   # the day before

    async def hourly(hass: HomeAssistant, ids: list[str], start: dt.datetime,
                     end: dt.datetime) -> dict[str, dict[float, float]]:
        return {ids[0]: {d0 + h * H: 1.0 for h in (2, 14)}}
    monkeypatch.setattr(es, "_hourly", hourly)

    async def points(hass: HomeAssistant, entity: str, start: float) -> list[tuple[float, float]]:
        return [(start - H, 0.10), (d0 + 12 * H, 0.40)]       # cheap until noon, then 0.40
    monkeypatch.setattr(cl, "_points", points)

    async def cop_rows(**kw: Any) -> list[dict[str, Any]]:
        return [{"ts_hour": int((d0 + 14 * H) // H), "cop_mean": 2.5}, {"ts_hour": 1, "cop_mean": None}]
    monkeypatch.setattr(c.db, "async_query_cop_hourly", cop_rows)
    out = await ht.async_update(hass, c, final=final, by_day=by_day, tz=tz)
    day = out["days"][0]
    assert [d["day"] for d in out["days"]] == final and day["eta_source"] == "assumed"
    # 02:00 boiler run: 0.55 of gas where the heat pump (COP 3 of the day) costs 0.167 -> wrong
    assert day["boiler"]["lost"] == pytest.approx(0.55 - 5 / 3 * 0.10, abs=1e-3)
    # 02:00 heat pump hour right (0.10 vs 0.333); 14:00 at COP 2.5: 0.40 vs 2.5/0.9*0.10 = 0.278 -> wrong
    assert day["heat_pump"]["lost"] == pytest.approx(0.40 - 2.5 / 0.9 * 0.10, abs=1e-3)
    assert day["right_share"] == pytest.approx(3 / 10.5, abs=1e-3)
    assert out["periods"]["year"]["days"] >= 1 and out["yesterday"]["day"] == final[-1]
    c._expect_models = {"cop": {"0": {"cop": 3.5}}}           # the run's outdoor -> the measured band
    stored = await c.db.async_get_model_state(ht.STATE_KEY)
    await c.db.async_set_model_state(ht.STATE_KEY, {**stored, "days": {}})
    again = await ht.async_update(hass, c, final=final, by_day=by_day, tz=tz)
    assert again["days"][0]["boiler"]["lost"] == pytest.approx(0.55 - 5 / 3.5 * 0.10, abs=1e-3)
    assert (await ht.async_update(hass, c, final=final, by_day=by_day, tz=tz))["days"] == again["days"]
    diag = ht.diagnostics(c)
    assert diag is not None and diag["n_days"] == 3 and "days" not in diag
    assert ht.diagnostics(SimpleNamespace()) is None
    assert ht._day_cop({}, "x") is None
    assert ht._num(True) is None and ht._num("x") is None
    await c.db.async_set_model_state(ht.STATE_KEY, {"v": 1, "since": None, "days": {}})
    empty = await ht.async_update(hass, c, final=[], by_day={}, tz=tz)
    assert empty["since"] is None and empty["periods"] == {}


async def test_no_heat_pump_meter(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    entry = await _setup(hass)
    c = entry.runtime_data
    _hybrid(c)
    c.energy_setup = {"lines": {"import_price": {"number": 0.3}}}
    c.options = {**c.options, "gas_price_kwh": 0.10}
    monkeypatch.setattr(es, "meters", lambda hass, coordinator: {"heat_pump": None})
    final = _final(1)
    await c.db.async_set_model_state(ht.STATE_KEY, {"v": 1, "since": final[0], "days": {}})
    out = await ht.async_update(hass, c, final=final, by_day={}, tz=dt_util.get_default_time_zone())
    assert out["days"][0]["reason"] == "no_data"


async def test_sensor_state(hass: HomeAssistant) -> None:
    from custom_components.daikin_cycle_ml import sensor as s
    period = {"right_share": .8125, "days": 1, "currency": "EUR"}
    c = SimpleNamespace(hass=SimpleNamespace(config=SimpleNamespace(currency="EUR")),
                        hybrid_cost={"periods": {"month": period}, "published_periods": {"month": period}},
                        hybrid_cost_now={"cheaper": "boiler", "currency": "EUR", "advice": {"currency": "EUR"}})
    d = next(x for x in s.SENSOR_DEFS if x["key"] == "heat_source_cost")
    assert d["value_fn"](None, c) == 81.2 and d["attr_fn"](None, c)["now"]["cheaper"] == "boiler"
    c.hass.config.currency = "GBP"
    assert d["value_fn"](None, c) is None and d["attr_fn"](None, c)["now"] is None
    assert d["attr_fn"](None, c)["periods"]["month"]["days_unpriced_currency"] == 1
    assert c.hybrid_cost_now["cheaper"] == "boiler" and c.hybrid_cost["periods"]["month"] == period
    assert d["value_fn"](None, SimpleNamespace()) is None


def test_switch_over() -> None:
    def lin(t: float) -> float:                       # COP 2.0 at -10 °C to 4.0 at +10 °C
        return 3.0 + 0.1 * t
    adv = hc.switch_over(lin, el=0.30, gas=0.10, eta=0.9)          # break-even COP 2.7 -> -3 °C
    assert adv["break_even_cop"] == 2.7 and adv["t_switch"] == -3.0 and adv["action"] is None
    assert hc.switch_over(lin, el=0.30, gas=0.10, eta=0.9, setting=3.0)["action"] == "lower"
    assert hc.switch_over(lin, el=0.30, gas=0.10, eta=0.9, setting=-8.0)["action"] == "raise"
    assert hc.switch_over(lin, el=0.30, gas=0.10, eta=0.9, setting=-2.0)["action"] == "keep"
    cheap = hc.switch_over(lambda t: 4.0, el=0.20, gas=0.10, eta=0.9, setting=2.0)
    assert cheap["always"] == "heat_pump" and cheap["action"] == "lowest"
    assert hc.switch_over(lambda t: 4.0, el=0.20, gas=0.10, eta=0.9, setting=-25.0)["action"] == "keep"
    dear = hc.switch_over(lambda t: 2.0, el=0.40, gas=0.08, eta=0.95, setting=2.0)
    assert dear["always"] == "boiler" and dear["t_switch"] is None and dear["action"] is None
    assert hc.switch_over(lin, el=None, gas=0.1, eta=0.9)["reason"] == "no_price"
    assert hc.switch_over(lambda t: None, el=0.3, gas=0.1, eta=0.9)["reason"] == "no_cop"


async def test_switch_over_live(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    entry = await _setup(hass)
    c = entry.runtime_data
    _hybrid(c)
    c.energy_setup = {"lines": {"import_price": {"number": 0.40}}}
    c.options = {**c.options, "gas_price_kwh": 0.10}
    c._expect_models = {"cop": {str(t): {"cop": 3 + .125 * (t + 1)} for t in range(-6, 12, 2)}}
    monkeypatch.setattr(type(c), "_outdoor_now", lambda self: 1.0)
    adv = ht.live(hass, c)["advice"]
    assert adv["el_from"] == "now" and adv["el"] == 0.4 and adv["t_switch"] is not None and adv["setting"] is None
    c.price_cost = {"periods": {"month": {"price_paid": 0.30}}}
    c._p1p2_fields = {"C-03": {"name": "bivalent_activation_temp", "value": 5.0}}
    adv = ht.live(hass, c)["advice"]
    assert adv["el_from"] == "month_paid" and adv["el"] == 0.3 and adv["setting"] == 5.0 and adv["action"] == "lower"
    c._p1p2_fields = {"C-03": "x"}
    assert ht._setting(c) is None
    assert ht._now_price(hass, None) is None
