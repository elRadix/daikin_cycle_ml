"""#1683: Zonneplan lists raw amounts (1e-7 EUR) with a start and no end, so the
Planner blanked every hour. The rows are those zonneplan_one itself builds."""
from __future__ import annotations

import datetime as dt
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import plan_builder as pb
from custom_components.daikin_cycle_ml import plan_tariff_evidence as pe
from custom_components.daikin_cycle_ml.engine import day_plan as dp
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from tests.test_1555_plan_inputs import H, MIDNIGHT, NOW, _coordinator

RAW = [2512345 + 7001 * i for i in range(48)]


def _rows() -> list[dict[str, Any]]:
    starts = [dt.datetime.fromtimestamp(MIDNIGHT + i * H, dt.UTC) for i in range(48)]
    return [{"start_date": t, "datetime": t.isoformat(), "electricity_price": v,
             "electricity_price_excl_tax": v - 1108500, "sustainability_score": 500, "tariff_group": "normal"}
            for t, v in zip(starts, RAW)]


@pytest.mark.parametrize("state,rows,verified", [
    (RAW[2] * 1e-7, _rows(), 24),                                   # the hour of NOW
    (RAW[2] * 1e-5, _rows(), 0),                                    # the sensor does not confirm the scale
    ("n/a", _rows(), 0),
    (RAW[2] * 1e-7, _rows()[:5] + _rows()[6:], 0),                  # a gap is never bridged
])
async def test_zonneplan_hours_are_verified(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch,
                                            state: Any, rows: list[dict[str, Any]], verified: int) -> None:
    monkeypatch.setattr(pb.time, "time", lambda: NOW)
    eid = er.async_get(hass).async_get_or_create("sensor", "zonneplan_one", "current_tariff").entity_id
    hass.states.async_set(eid, str(state), {"unit_of_measurement": "€/kWh", "forecast": rows})
    pr, kind = await pb.prices(hass, _coordinator(eid), MIDNIGHT)
    assert kind == "dynamic"
    hours = [NOW + i * H for i in range(24)]
    quote = pe.snapshot(hass, eid)
    assert quote is not None
    proof = pe.evidence(quote, {"kind": "entity", "entity": eid}, "EUR", pr,
                        {"price": dp.price_row(hours, pr, complete=True)}, NOW)
    assert proof["verified_price_ts"] == hours[:verified]
    assert proof["cost_status"] == ("confirmed" if verified else "unconfirmed")
