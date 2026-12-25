"""Is space heating switched on? Read from the heat pump itself (#1535).

Two values say so: the on/off bit and the operation mode of the indoor unit.
When heating was switched off four times on a live install, both changed in the
same second: the mode went from "Heating" to "DHW" and back.

Without ESPAltherma the heat pump's own answer on the P1/P2 bus is used (#1561).
ESPAltherma 1.x sends the same values as attributes of one sensor (#1671).
"""
from __future__ import annotations

from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er

from .native_liveness import current
from .native_provider import require
from .native_unit import is_heating
from .native_unit import heating as valve_heating

SPACE_BIT = "espaltherma_space_heating_operation_onoff"
SPACE_MODE = "espaltherma_iu_operation_mode"
_READINGS = {("binary_sensor", SPACE_BIT), ("sensor", SPACE_MODE)}
# ESPAltherma 1.x: one MQTT sensor, unique ID "espaltherma", state "Online", every value an attribute.
COMBINED = "espaltherma"
SPACE_LABEL, MODE_LABEL = "Space heating Operation ON/OFF", "I/U operation mode"
BOOST_LABEL = "Powerful DHW Operation. ON/OFF"
_MODES = {"heating": "on", "heating + dhw": "on", "dhw": "off", "stop": "off"}


def is_reading(row: er.RegistryEntry | None) -> bool:
    return bool(row and not row.disabled_by and (row.domain, row.unique_id) in _READINGS) or is_combined(row) or is_heating(row)


def is_combined(row: er.RegistryEntry | None) -> bool:
    return bool(row and not row.disabled_by and (row.platform, row.domain, row.unique_id) == ("mqtt", "sensor", COMBINED))


def has_value(hass: HomeAssistant, row: er.RegistryEntry, *labels: str) -> bool:
    """A model without this value cannot confirm."""
    state = hass.states.get(row.entity_id)
    return bool(state and any(label in state.attributes for label in labels))


def bit(state: State, label: str) -> str:
    value = str(state.attributes.get(label)).strip().lower()
    require(value in ("on", "off"), "invalid_readback")
    return value


def _combined_heating(state: State) -> str:
    mode = str(state.attributes.get(MODE_LABEL)).strip().lower()
    if SPACE_LABEL not in state.attributes:
        require(mode in _MODES, "invalid_readback")
        return _MODES[mode]
    value = bit(state, SPACE_LABEL)
    if value == "off" and MODE_LABEL in state.attributes:
        require(_MODES.get(mode) == "off", "feedback_disagrees")
    return value


def preferred(rows: list[er.RegistryEntry]) -> list[er.RegistryEntry]:
    """The on/off bit of ESPAltherma, then its operation mode, then ESPAltherma 1.x or the P1/P2 bus."""
    return ([r for r in rows if r.unique_id == SPACE_BIT] or [r for r in rows if r.unique_id == SPACE_MODE] or rows)


def heating(hass: HomeAssistant, row: er.RegistryEntry, state: State, now: float) -> str:
    """"on" or "off". Heating has stopped only when neither value still says it is on."""
    if is_heating(row):
        return valve_heating(hass, row, state.state)
    if is_combined(row):
        return _combined_heating(state)
    if row.unique_id == SPACE_MODE:
        require(state.state.strip().lower() in _MODES, "invalid_readback")
        return _MODES[state.state.strip().lower()]
    require(state.state in ("on", "off"), "invalid_readback")
    if state.state == "off":
        for peer in er.async_entries_for_device(er.async_get(hass), row.device_id or ""):
            if peer.unique_id == SPACE_MODE and is_reading(peer):
                mode = hass.states.get(peer.entity_id)
                if mode and mode.state not in ("unknown", "unavailable"):
                    require(heating(hass, peer, current(hass, peer.entity_id, now)[0], now) == "off", "feedback_disagrees")
    return state.state
