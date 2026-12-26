"""Read configured Home Assistant temperature sensor states in Celsius."""
from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT, UnitOfTemperature
from homeassistant.core import HomeAssistant, State
from homeassistant.util.unit_conversion import TemperatureConverter


def read_configured_temperature_c(hass: HomeAssistant | None, entity_id: Any) -> float | None:
    """Read an absolute temperature, keeping legacy unitless states in Celsius.

    Explicit unknown units are not guessed. The caller decides what to do
    without a reading; controller-native values never pass through here.
    """
    if hass is None or not isinstance(entity_id, str) or not entity_id:
        return None
    state = hass.states.get(entity_id)
    if state is None:
        return None
    attributes = getattr(state, "attributes", None)
    # During HA startup a restored placeholder can carry a numeric old value.
    if isinstance(attributes, Mapping) and attributes.get("restored") is True:
        return None
    unit = attributes.get(ATTR_UNIT_OF_MEASUREMENT) if isinstance(attributes, Mapping) else None
    return temperature_to_celsius(state.state, unit)


def temperature_to_celsius(raw: Any, unit: Any) -> float | None:
    """Parse a finite absolute Celsius value; a missing unit means legacy Celsius."""
    if isinstance(raw, bool):
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(value):
        return None

    if unit is None:
        return value
    if not isinstance(unit, str) or unit not in TemperatureConverter.VALID_UNITS:
        return None
    return TemperatureConverter.convert(value, unit, UnitOfTemperature.CELSIUS)


def celsius_temperature_action(hass: HomeAssistant, state: State) -> bool:
    """Decline temperature actions unless both service and state units are Celsius."""
    unit = hass.config.units.temperature_unit
    return unit == UnitOfTemperature.CELSIUS and state.attributes.get("temperature_unit", unit) == UnitOfTemperature.CELSIUS
