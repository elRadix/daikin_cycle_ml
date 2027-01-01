"""Environmental exclusions for the diagnostic fit only."""
from bisect import bisect_left, bisect_right
from datetime import datetime

from astral import Observer
from astral.sun import elevation

from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .engine.room_shadow import CONTACT_CLOSED, CONTACT_MISSING, CONTACT_OPEN, CONTACT_UNCERTAIN


def contacts(hass: HomeAssistant, room: str) -> list[str]:
    """Use window contacts only when the reference room has a known area."""
    registry = er.async_get(hass)
    entry = registry.async_get(room)
    area = er.async_get_effective_area_id(hass, entry) if entry else None
    if not area:
        return []
    result = []
    for state in hass.states.async_all("binary_sensor"):
        if state.attributes.get("device_class") != "window":
            continue
        row = registry.async_get(state.entity_id)
        if row and er.async_get_effective_area_id(hass, row) == area:
            result.append(state.entity_id)
    return result


def exclusions(hass: HomeAssistant, ids: list[str], start: datetime, end: datetime,
               room: dict[float, float], step: int) -> tuple[set[float], dict[float, int] | None]:
    from homeassistant.components.recorder.history import get_significant_states

    observer = Observer(hass.config.latitude, hass.config.longitude)
    light = set(room)
    sun = {t for t in light if elevation(observer, dt_util.utc_from_timestamp(t + step / 2)) > 0}
    if not ids:
        return sun, None
    history = get_significant_states(hass, start, end, ids, no_attributes=True)
    mask = dict.fromkeys(light, CONTACT_CLOSED)
    for entity in ids:
        states = [s for s in history.get(entity, []) if isinstance(s, State)]
        times = [s.last_updated.timestamp() for s in states]
        for t in light:
            i = bisect_right(times, t) - 1
            end_i = bisect_left(times, t + step)
            # Missing history and an uncertain interval still exclude the bin,
            # but neither proves that a window was open.
            if any(s.state == "on" for s in states[max(i, 0):end_i]):
                evidence = CONTACT_OPEN
            elif i < 0:
                evidence = CONTACT_MISSING
            elif states[i].state != "off" or i + 1 < end_i:
                evidence = CONTACT_UNCERTAIN
            else:
                evidence = CONTACT_CLOSED
            mask[t] = max(mask[t], evidence)
    return sun, mask
