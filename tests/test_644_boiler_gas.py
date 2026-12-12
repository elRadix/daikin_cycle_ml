"""#644 PR 1: gas per boiler run and the measured boiler efficiency."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import boiler_meter as bm
from custom_components.daikin_cycle_ml.engine import boiler_gas as bg
from homeassistant.core import HomeAssistant
from tests.test_574_blueprint_support import _setup


def _run(state: dict[str, Any], start: float, *, minutes: int, kw: float, m3_per_h: float,
         gas0: float, meter_every: int = 5, tail: int = 30) -> tuple[float, dict[str, Any] | None]:
    """A boiler run of ``minutes`` at ``kw`` burning ``m3_per_h``; the meter
    reports every ``meter_every`` minutes (DSMR)."""
    gas, shown, done = gas0, gas0, None
    for m in range(minutes + tail):
        on = m < minutes
        if on:
            gas += m3_per_h / 60
        if m % meter_every == 0:
            shown = round(gas, 3)
        done = bg.step(state, now=start + m * 60, boiler_on=on, gas=shown, unit="m³", heat_kw=kw) or done
    return gas, done


def test_runs_and_efficiency() -> None:
    st = bg.new_state()
    gas = 1000.0
    for i in range(4):     # 1 h at 10 kW burning 1 m³/h (11 kWh): eta about 0.91
        gas, done = _run(st, i * 86400.0, minutes=60, kw=10.0, m3_per_h=1.0, gas0=gas)
        assert done is not None and done["gas"] == pytest.approx(1.0, abs=0.1)
    assert len(st["runs"]) == 4 and st["open"] is None
    eff = bg.efficiency(st["runs"], 11.0)
    assert eff["eta"] == pytest.approx(10 / 11, abs=0.03) and eff["runs"] == 4
    assert bg.efficiency(st["runs"][:2], 11.0)["reason"] == "few_runs"
    bad = bg.efficiency(st["runs"], 5.0)                       # wrong calorific value
    assert bad["eta"] is None and bad["reason"] == "implausible" and bad["eta_raw"] > 1.15
    assert bg.since(st["runs"], 2 * 86400.0, 11.0)["runs"] == 2


def test_hourly_meter_and_no_meter() -> None:
    st = bg.new_state()
    _gas, done = _run(st, 0.0, minutes=30, kw=8.0, m3_per_h=1.0, gas0=50.0, meter_every=1000, tail=130)
    assert done is not None and done["end_ts"] == 30 * 60    # closed after TAIL_MAX_S
    st = bg.new_state()
    for m in range(25):
        bg.step(st, now=m * 60.0, boiler_on=m < 5, gas=None, unit=None, heat_kw=6.0)
    assert st["runs"][0]["gas"] is None and st["runs"][0]["heat_kwh"] == pytest.approx(0.4, abs=0.01)


def test_restart_within_the_tail_closes_the_first_run() -> None:
    st = bg.new_state()
    bg.step(st, now=0, boiler_on=True, gas=1.0, unit="m³", heat_kw=5)
    bg.step(st, now=60, boiler_on=False, gas=1.0, unit="m³", heat_kw=None)
    bg.step(st, now=120, boiler_on=True, gas=1.1, unit="m³", heat_kw=5)
    assert len(st["runs"]) == 1 and st["open"]["start_ts"] == 120
    assert bg.step(bg.new_state(), now=0, boiler_on=False, gas=1, unit=None, heat_kw=None) is None
    late = bg.new_state()                                     # the meter appears during the run
    bg.step(late, now=0, boiler_on=True, gas=None, unit="m³", heat_kw=5)
    bg.step(late, now=60, boiler_on=True, gas=7.0, unit="m³", heat_kw=5)
    assert late["open"]["gas0"] == 7.0


def test_units_and_normalize() -> None:
    assert bg.to_kwh(1.0, "kWh", 11) == 1.0 and bg.to_kwh(3.6, "MJ", 11) == pytest.approx(1.0)
    assert bg.to_kwh(1.0, None, 10.0) == 10.0 and bg.to_kwh(1.0, "ft³", 11) == pytest.approx(0.3115, abs=1e-3)
    assert bg.to_kwh(1.0, "bar", 11) is None
    st = bg.normalize({"open": "x", "runs": [{"start_ts": 1}, "bad"]})
    assert st["open"] is None and len(st["runs"]) == 1 and bg.normalize(None) == bg.new_state()
    assert bg.efficiency([{"gas": 1.0, "unit": "bar", "heat_kwh": 5}], 11)["runs"] == 0


def test_gas_entity(hass: HomeAssistant) -> None:
    c = SimpleNamespace(energy_setup={"lines": {"gas": {"status": "found", "meter": "sensor.gas_meter"}}})
    assert bm.gas_entity(hass, c) == "sensor.gas_meter"
    assert bm.gas_entity(hass, SimpleNamespace(energy_setup={"lines": {"gas": {"status": "not_used", "from": "user"}}})) is None
    assert bm.gas_entity(hass, SimpleNamespace()) is None
    hass.states.async_set("sensor.p1_gas", "1234.5", {"device_class": "gas", "state_class": "total_increasing"})
    assert bm.gas_entity(hass, SimpleNamespace()) == "sensor.p1_gas"
    assert bm.heat_kw({}) is None


async def test_meter_on_a_hybrid(hass: HomeAssistant) -> None:
    entry = await _setup(hass, {"compressor_rps_threshold": 3, "gas_calorific_kwh_m3": 10.0})
    c = entry.runtime_data
    meter = c.boiler_meter
    assert isinstance(meter, bm.BoilerMeter) and meter.cv() == 10.0
    assert meter.sample(0.0) is None and c.boiler_gas["state"] is None     # not a hybrid
    hass.states.async_set("sensor.p1_gas", "100.0", {"device_class": "gas", "state_class": "total_increasing",
                                                     "unit_of_measurement": "m³"})
    snap = SimpleNamespace(is_hybrid=True, boiler_active=True,
                           attrs={"Flow sensor (l/min)": 15.0, "Leaving water temp. before BUH (R1T)": 45.0,
                                  "Inlet water temp.(R4T)": 35.0})
    c.data = snap
    gas = 100.0
    for day in range(3):
        t0 = day * 86400.0
        for m in range(60):
            snap.boiler_active = True
            gas += 1.0 / 60
            hass.states.async_set("sensor.p1_gas", f"{gas:.3f}", hass.states.get("sensor.p1_gas").attributes)
            meter.sample(t0 + m * 60)
        snap.boiler_active = False
        for m in range(60, 80):
            assert meter.sample(t0 + m * 60) is None or m >= 75
    out = c.boiler_gas
    assert out["runs"] == 3 and out["meter"] == "sensor.p1_gas"
    assert out["state"] is not None and 80 < out["state"] < 105 and len(out["last_runs"]) == 3
    diag = bm.diagnostics(c)
    assert diag is not None and diag["store_runs"] == 3 and "last_runs" not in diag["summary"]
    assert bm.diagnostics(SimpleNamespace()) is None
    hass.states.async_set("sensor.p1_gas", "unavailable", {"device_class": "gas", "state_class": "total_increasing"})
    assert meter._reading() == (None, None)
    c.energy_setup = {"lines": {"gas": {"status": "override", "entity": "sensor.removed"}}}
    assert meter._reading() == (None, None)
    await meter._on_interval()


async def test_broken_store_starts_empty(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    entry = await _setup(hass)
    meter = entry.runtime_data.boiler_meter

    async def boom() -> Any:
        raise ValueError("bad json")

    monkeypatch.setattr(meter._store, "async_load", boom)
    meter.state["runs"].append({"start_ts": 1})
    await meter.async_setup()
    assert meter.state == bg.new_state()
    meter.coordinator.options = {"gas_calorific_kwh_m3": "x"}
    assert meter.cv() == bg.CV_DEFAULT
