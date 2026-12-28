"""Is a controller's reading current? One rule for every native route (#1545).

ESPAltherma and P1P2MQTT send a value only when it changes, so an old report
says nothing by itself. The last value holds while the same controller keeps
sending readings of the heat pump. Its own health (Wi-Fi, uptime, statistics) proves
only that the module is alive, not that it still hears the heat pump.
Daikin Onecta is polled every 10 to 60 minutes to stay within its daily limit.
That is enough to recognise a connection. A write waits for the next poll.
"""
from __future__ import annotations

import re
from collections.abc import Iterator

from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .native_provider import require

# In three days of a live install the longest silence was 112 s (ESPAltherma) and 106 s (P1/P2).
ALIVE_S = 120
# The integration can poll every 15 minutes by day and every 59 at night (live install).
POLLED_S = 4500
_HEALTH = re.compile(r"wifi|rssi|free_?mem|heap|uptime|m5vin|m5batv|_stats_|(?:^|_)ip$|firmware|version|reset", re.I)
# P1P2MQTT spreads one bridge over several MQTT devices. These carry readings of the heat pump.
_BUS = ("LWT", "DHW", "Mode", "Sensors")


def _trusted(state: State | None) -> bool:
    return bool(state and state.state not in ("unknown", "unavailable")
                and not any(state.attributes.get(k) for k in ("retained", "assumed_state", "restored")))


def _devices(hass: HomeAssistant, device_id: str, entry_id: str) -> set[str]:
    """The devices of one controller: itself, or the heat pump groups of the same P1/P2 bridge."""
    registry = dr.async_get(hass)
    device = registry.async_get(device_id)
    for domain, name in device.identifiers if device and getattr(device, "model", None) == "P1P2MQTT_bridge" else ():
        bridge, _, group = name.rpartition("_")
        if domain == "mqtt" and bridge and group in _BUS:
            names = {("mqtt", f"{bridge}_{part}") for part in _BUS}
            # An identifier is only unique within one config entry (HA 2026.12), so search this broker's devices.
            return {device_id, *(peer.id for peer in dr.async_entries_for_config_entry(registry, entry_id)
                                 if peer.identifiers & names and getattr(peer, "model", None) == "P1P2MQTT_bridge")}
    return {device_id}


def _peers(hass: HomeAssistant, row: er.RegistryEntry) -> Iterator[float]:
    registry = er.async_get(hass)
    for device in _devices(hass, row.device_id or "", row.config_entry_id or ""):
        for peer in er.async_entries_for_device(registry, device):
            state = hass.states.get(peer.entity_id)
            if (peer.config_entry_id == row.config_entry_id and peer.domain in ("sensor", "binary_sensor")
                    and not _HEALTH.search(peer.unique_id) and _trusted(state)
                    and state is not None and not state.context.user_id and not state.context.parent_id):
                assert state
                yield state.last_reported.timestamp()


def reported(hass: HomeAssistant, state: State, now: float) -> float:
    """When this value was last known to be true: its own report, or else the controller's newest one."""
    own = state.last_reported.timestamp()
    # A clock rollback makes the old report future-dated; a different
    # entity's current report cannot repair that contradictory timestamp.
    if own > now or now - own <= ALIVE_S:
        return own
    row = er.async_get(hass).async_get(state.entity_id)
    if row and row.platform == "mqtt" and row.device_id:
        return max((stamp for stamp in _peers(hass, row) if stamp <= now), default=own)
    return own


def is_current(hass: HomeAssistant, state: State, now: float) -> bool:
    row = er.async_get(hass).async_get(state.entity_id)
    limit = POLLED_S if row and row.platform == "daikin_onecta" else ALIVE_S
    return 0 <= now - reported(hass, state, now) <= limit


def current(hass: HomeAssistant, entity: str, now: float) -> tuple[State, float]:
    """A trusted reading of a controller that is still reporting, and when it was last known true."""
    state = hass.states.get(entity)
    require(_trusted(state), "untrusted_feedback")
    assert state
    require(not state.context.user_id and not state.context.parent_id and is_current(hass, state, now),
            "untrusted_feedback")
    return state, reported(hass, state, now)
