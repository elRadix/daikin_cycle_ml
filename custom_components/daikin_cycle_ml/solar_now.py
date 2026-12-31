"""#1982: the solar power to spare right now, from the energy meters. The last check before Solar boost starts."""
from __future__ import annotations

import math
from typing import Any

from homeassistant.const import UnitOfEnergy
from homeassistant.core import HomeAssistant
from homeassistant.util.unit_conversion import EnergyConverter

from . import solar_tracker
from .engine import solar_boost

SPAN_S = 600.0      # compare with a reading at least this old: some meters count in steps of 0.1 kWh
KEEP_S = 1200.0
EVERY_S = 30.0
SIGN = {"export": 1.0, "b_in": 1.0, "import": -1.0, "b_out": -1.0}


def _read(hass: HomeAssistant, entity: str) -> float | None:
    state = hass.states.get(entity)
    unit = state.attributes.get("unit_of_measurement") if state else None
    if state is None or unit not in EnergyConverter.VALID_UNITS:
        return None
    try:
        value = float(state.state)
    except ValueError:
        return None
    return EnergyConverter.convert(value, unit, UnitOfEnergy.KILO_WATT_HOUR) if math.isfinite(value) else None


def spare_kw(coordinator: Any, now: float) -> float | None:
    """Exported and charged, minus bought and discharged. None while that cannot be measured."""
    hass = coordinator.hass
    meters = solar_tracker.meters(hass, coordinator)
    ids = {(entity, sign) for key, sign in SIGN.items() for entity in meters[key]}
    reading = {pair: _read(hass, pair[0]) for pair in ids}
    kept = [row for row in getattr(coordinator, "solar_readings", ()) if now - KEEP_S <= row[0] <= now]
    if not kept or now - kept[-1][0] >= EVERY_S:
        kept.append((now, reading))
    coordinator.solar_readings = kept
    old = next((row for row in reversed(kept) if now - row[0] >= SPAN_S), None)
    if old is None or old[1].keys() != ids or not (meters["export"] or meters["b_in"]):
        return None
    kwh = 0.0
    for pair, value in reading.items():
        before = old[1][pair]
        if value is None or before is None or value < before:      # no reading, or a meter that started again
            return None
        kwh += pair[1] * (value - before)
    return float(kwh * 3600.0 / (now - old[0]))


def shines(coordinator: Any, now: float) -> bool:
    """Enough for the planned boost and for what the plan keeps for the battery."""
    spare = spare_kw(coordinator, now)
    need = solar_boost.start_kw((getattr(coordinator, "solar_plan", None) or {}).get("plan") or {})
    return spare is not None and need is not None and spare >= need
