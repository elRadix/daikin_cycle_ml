"""#641 PR 5: reporting. The advice when no Solar boost blueprint runs
(solar exported while the heat pump took grid power), the green share of
the savings periods (#639 link) and the boost as the plan's next action.
"""
from __future__ import annotations

from typing import Any

import pytest

from custom_components.daikin_cycle_ml import energy_statistics as es
from custom_components.daikin_cycle_ml import savings_tracker as st
from custom_components.daikin_cycle_ml import solar_tracker as so
from custom_components.daikin_cycle_ml.engine import solar_share as ss
from homeassistant.core import HomeAssistant
from tests.test_639_savings import _now, _with_history
from tests.test_641_solar_share import _fake


def _blk(**kw: Any) -> dict[str, Any]:
    return {"v": ss.SOLAR_VERSION, "day": "2026-12-01", "hp_kwh": 10.0, "green_kwh": 2.0, "export_kwh": 6.2, **kw}


def test_missed_solar() -> None:
    m = ss.missed(_blk())
    assert m == {"day": "2026-12-01", "export_kwh": 6.2, "grid_kwh": 8.0, "could_kwh": 6.2, "capped": False}
    # no more than the heat pump took from the grid, nor than the house stores
    assert ss.missed(_blk(export_kwh=12.0))["could_kwh"] == 8.0
    capped = ss.missed(_blk(), cap_kwh=3.1)
    assert capped["could_kwh"] == 3.1 and capped["capped"] is True
    assert ss.missed(_blk(), cap_kwh=0.0)["capped"] is False      # no store known: not capped
    # nothing worth a line, or nothing to say
    assert ss.missed(_blk(export_kwh=0.3)) is None
    assert ss.missed(_blk(green_kwh=9.8)) is None
    assert ss.missed(_blk(green_kwh=None))["grid_kwh"] == 10.0
    assert ss.missed(_blk(export_kwh=None)) is None and ss.missed(_blk(hp_kwh=None)) is None
    assert ss.missed({"v": 0}) is None and ss.missed(None) is None


def _energy(c: Any) -> None:
    c.energy_setup = {"lines": {"import_price": {"status": "found", "number": 0.30},
                                "export_price": {"status": "found", "number": 0.05},
                                "solar": {"status": "found", "entities": ["sensor.pv"]},
                                "grid": {"status": "found", "imports": ["sensor.imp"], "exports": ["sensor.exp"]},
                                "battery": {"status": "found", "ins": ["sensor.bat_in"], "outs": ["sensor.bat_out"]}}}


async def test_missed_and_savings_green_in_home_assistant(hass: HomeAssistant,
                                                          monkeypatch: pytest.MonkeyPatch) -> None:
    c = await _with_history(hass)
    _energy(c)
    monkeypatch.setattr(es, "_hourly", _fake([]))
    sv = await st.async_refresh(hass, c, now=_now())
    # #639 link: every savings period carries the green share of its judged days
    month = sv["periods"]["month"]
    green = month["green"]
    assert green is not None and 1 <= green["days"] <= 31 and green["green_pct"] is not None
    assert set(green) == {"green_kwh", "hp_kwh", "green_pct", "value", "days"}
    assert sv["periods"]["since_freeze"]["green"]["days"] >= green["days"]
    # the advice: yesterday exported 0.5 kWh x 6 sunny hours while the heat pump took grid power
    c.solar_plan = None
    res = await so.async_refresh(hass, c, now=_now())
    assert res["missed"]["export_kwh"] == 3.0 and res["missed"]["could_kwh"] == 3.0
    assert res["missed"]["capped"] is False
    # capped by the heat the house stores at 1 K: 2 kWh/K at COP 4 = 0.5 kWh electric
    c.solar_plan = {"store_kwh_k": 2.0, "cop": 4.0}
    res = await so.async_refresh(hass, c, now=_now())
    assert res["missed"]["could_kwh"] == 0.5 and res["missed"]["capped"] is True
    assert so._cap_kwh(type("C", (), {"solar_plan": {"store_kwh_k": True, "cop": 4.0}})()) is None
    # with a Solar boost blueprint the blueprint's own outcome speaks, not this advice
    c.control.state.setdefault("controllers", {})["automation.sb"] = {"role": "solar_boost", "actions": []}
    res = await so.async_refresh(hass, c, now=_now())
    assert "missed" not in res
    c.control = None
    assert so._has_boost(c) is False


async def test_no_yesterday_and_no_green(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    c = await _with_history(hass)
    _energy(c)

    async def nothing(hass: HomeAssistant, ids: list[str], start: Any, end: Any) -> dict[str, Any]:
        return {}
    monkeypatch.setattr(es, "_hourly", nothing)
    sv = await st.async_refresh(hass, c, now=_now())
    assert sv["periods"]["month"]["green"] is None
    res = await so.async_refresh(hass, c, now=_now())
    assert res["reason"] == "no_days" and res.get("missed") is None
