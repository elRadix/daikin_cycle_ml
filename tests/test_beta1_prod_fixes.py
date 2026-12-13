"""Two fixes from prod-1 diagnostics on 2.0.0-beta.1 (2026-12-13).

- A fixed contract (EnergyVision "3 jaar vast") whose price sensor also
  carries a price list: every hour has the same value, so the day plan
  called the price ``dynamic``. A list is dynamic only when its values
  differ. The attribute's exact shape on that install is not in the
  diagnostics (TE VERIFIEREN); a generic start / value list stands in.
- The energy-detection report named the first ``weather.*`` entity in
  Home Assistant (the Met.no home forecast) while the user picked another
  forecast under Configure -> Home profile, which every engine reads.
"""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

from custom_components.daikin_cycle_ml import plan_builder as pb
from custom_components.daikin_cycle_ml.engine import energy_detect as ed
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

PRICE = "energyvision_3_jaar_vast_flanders_current_price"


def _flat_list(day0: float, value: float) -> dict[str, object]:
    rows = [{"start": dt.datetime.fromtimestamp(day0 + h * 3600, dt.UTC).isoformat(), "value": value}
            for h in range(24)]
    return {"prices": rows}


async def _kind(hass: HomeAssistant, uid: str, attrs: dict[str, object]) -> tuple[list[tuple[float, float]], str | None]:
    reg = er.async_get(hass).async_get_or_create("sensor", "energyvision", uid, suggested_object_id=f"{PRICE}_{uid}")
    hass.states.async_set(reg.entity_id, "0.2547", attrs)
    coord = SimpleNamespace(energy_setup={"lines": {"import_price": {"entity": reg.entity_id, "kind": "entity"}}},
                            options={})
    day0 = dt.datetime.now(dt.UTC).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    return await pb.prices(hass, coord, day0)


async def test_fixed_contract_with_a_flat_list_is_not_dynamic(hass: HomeAssistant) -> None:
    day0 = dt.datetime.now(dt.UTC).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    pts, kind = await _kind(hass, "flat", _flat_list(day0, 0.2547))
    assert kind == "entity"
    assert pts and {round(v, 4) for _t, v in pts} == {0.2547}


async def test_a_list_that_varies_stays_dynamic(hass: HomeAssistant) -> None:
    day0 = dt.datetime.now(dt.UTC).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    attrs = _flat_list(day0, 0.2547)
    attrs["prices"][5]["value"] = 0.31          # type: ignore[index]
    _pts, kind = await _kind(hass, "vary", attrs)
    assert kind == "dynamic"


def test_weather_line_follows_the_home_profile_choice() -> None:
    ents = [{"entity_id": "weather.forecast_home", "platform": "met", "device_id": None},
            {"entity_id": "weather.open_meteo", "platform": "open_meteo", "device_id": None}]
    ln = ed.detect(None, ents, {}, overrides={"weather_entity": "weather.open_meteo"})["lines"]
    assert ln["weather"] == {"status": "found", "from": "home_profile", "entity": "weather.open_meteo"}
    # nothing chosen: the first weather entity, as before
    ln = ed.detect(None, ents, {})["lines"]
    assert ln["weather"] == {"status": "found", "from": "home_assistant", "entity": "weather.forecast_home"}
    # Configure -> Energy still wins over both
    ln = ed.detect(None, ents, {}, overrides={"weather_entity": "weather.open_meteo",
                                              "energy_weather": "weather.knmi"})["lines"]
    assert ln["weather"]["entity"] == "weather.knmi"
