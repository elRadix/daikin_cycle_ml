"""Is space heating switched on? Read from the heat pump itself (#1535).

Two values say so: the on/off bit and the operation mode of the indoor unit.
When heating was switched off four times on a live install, both changed in the
same second: the mode went from "Heating" to "DHW" and back.

Without ESPAltherma the heat pump's own answer on the P1/P2 bus is used (#1561).
"""
from __future__ import annotations

from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er

from .native_liveness import current
from .native_provider import require
from .native_unit import VALVE, is_answer
from .native_unit import heating as valve_heating

SPACE_BIT = "espaltherma_space_heating_operation_onoff"
SPACE_MODE = "espaltherma_iu_operation_mode"
_READINGS = {("binary_sensor", SPACE_BIT), ("sensor", SPACE_MODE)}
_MODES = {"heating": "on", "heating + dhw": "on", "dhw": "off", "stop": "off"}


def is_reading(row: er.RegistryEntry | None) -> bool:
    return bool(row and not row.disabled_by and (row.domain, row.unique_id) in _READINGS) or is_answer(row, VALVE)


def preferred(rows: list[er.RegistryEntry]) -> list[er.RegistryEntry]:
    """The on/off bit of ESPAltherma, then its operation mode, then the P1/P2 bus."""
    return ([r for r in rows if r.unique_id == SPACE_BIT] or [r for r in rows if r.unique_id == SPACE_MODE] or rows)


def heating(hass: HomeAssistant, row: er.RegistryEntry, state: State, now: float) -> str:
    """"on" or "off". Heating has stopped only when neither value still says it is on."""
    if is_answer(row, VALVE):
        return valve_heating(hass, row, state.state)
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
