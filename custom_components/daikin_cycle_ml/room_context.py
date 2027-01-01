"""Environmental exclusions for the diagnostic fit only."""
from bisect import bisect_right

from astral import Observer
from astral.sun import elevation

from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util


def contacts(hass, room):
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


def exclusions(hass, ids, start, end, room, step):
    from homeassistant.components.recorder.history import get_significant_states

    observer = Observer(hass.config.latitude, hass.config.longitude)
    light = set(room)
    sun = {t for t in light if elevation(observer, dt_util.utc_from_timestamp(t + step / 2)) > 0}
    if not ids:
        return sun, None
    history = get_significant_states(hass, start, end, ids, no_attributes=True)
    mask = dict.fromkeys(light, 0)
    for entity in ids:
        states = history.get(entity, [])
        times = [s.last_updated.timestamp() for s in states]
        for t in light:
            i = bisect_right(times, t) - 1
            if i < 0 or states[i].state != "off" or (i + 1 < len(times) and times[i + 1] < t + step):
                mask[t] = 1
    return sun, mask
