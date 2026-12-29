"""Opt-in passive Onecta/ESPAltherma correlation. No control routes or services."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, State, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_time_interval

from .blueprint_support import (
    _setpoint_of,
    installation_entity_identity,
    installation_source_identity,
)
from .const import CONF_SOURCE_TYPE, SOURCE_SENSOR_ENTITY, SOURCE_TYPE_AUTO, SOURCE_TYPE_MONOLITHIC
from .engine.offset_shadow import AGE, Curve, Monitor, Sample
from .native_journal import digest, encode
from .native_liveness import POLLED_S
from .native_ownership import shared_device
from .native_profiles import identity

KEY = "offset_shadow"
DATA = "daikin_cycle_ml_offset_shadow"
FIELDS = ("cold_out", "mild_out", "cold_water", "mild_water", "minimum_water", "maximum_water")
_LOCAL = {
    "water": ("sensor", {"espaltherma_lw_setpoint_main"}),
    "outdoor": ("sensor", {"espaltherma_outdoor_air_tempr1t", "espaltherma_r1toutdoor_air_temp"}),
    "mode": ("sensor", {"espaltherma_operation_mode"}),
    "defrost": ("binary_sensor", {"espaltherma_defrost_operation"}),
}
# Quiet mode is no condition: it limits the compressor, not the water setpoint. Its two ESPAltherma
# readings are optional, and the step itself has to match anyway (#1439).


def curve_from(settings: dict[str, Any]) -> Curve:
    if any(type(settings.get(key)) not in (int, float) for key in FIELDS):
        raise ValueError("missing configured curve")
    curve = Curve(*(float(settings[key]) for key in FIELDS))
    if not curve.valid():
        raise ValueError("invalid configured curve")
    return curve


@dataclass(frozen=True, slots=True)
class Binding:
    target: str
    wd: str
    local: dict[str, str]
    signature: str
    # Compatibility receipt, never an additional required reading.
    legacy_signature: str | None = field(default=None, compare=False, repr=False)


def bind(hass: HomeAssistant, entry: ConfigEntry, target: str) -> Binding | None:
    """Strictly scope passive readings to the configured MQTT installation and main zone.

    This is still only a user-reviewed physical association, not a control pairing.
    """
    registry = er.async_get(hass)
    source = installation_source_identity(hass, entry)
    row = registry.async_get(target)
    destination = installation_entity_identity(hass, target, "daikin_onecta")
    if (not source or not destination or source == destination or not row
            or row.domain != "number" or row.translation_key != "leaving_water_offset"
            or "climatecontrolmainzone" not in row.unique_id.lower()
            or shared_device(hass, entry.entry_id, source[0]) or shared_device(hass, entry.entry_id, destination[0])):
        return None
    siblings = [r for r in er.async_entries_for_device(registry, destination[0])
                if installation_entity_identity(hass, r.entity_id, "daikin_onecta") == destination]
    mode = [r for r in siblings if r.domain == "sensor" and r.translation_key == "setpointmode"
            and "climatecontrolmainzone" in r.unique_id.lower()]
    if len(mode) != 1 or [r for r in siblings if r.domain == "number" and r.translation_key == "leaving_water_offset"] != [row]:
        return None
    configured = {**entry.data, **entry.options}
    source_mode = configured.get(CONF_SOURCE_TYPE, SOURCE_TYPE_MONOLITHIC)
    sensor = configured.get("source_sensor", SOURCE_SENSOR_ENTITY)
    packet = registry.async_get(sensor)
    # A configured combined packet may provide coherent readings even when the
    # separate MQTT entities suppress unchanged values. Never substitute a
    # different device, or a packet when the auto source is using separate data.
    if (source_mode in (SOURCE_TYPE_MONOLITHIC, SOURCE_TYPE_AUTO) and packet
            and (packet.domain, packet.unique_id) == ("sensor", "espaltherma")
            and installation_entity_identity(hass, sensor, "mqtt") == source
            and (source_mode == SOURCE_TYPE_MONOLITHIC or getattr(
                getattr(entry.runtime_data, "data", None), "source_entity_ids", None) == (sensor,))):
        local = {"packet": sensor}
    else:
        local = {}
        for key, (domain, unique) in _LOCAL.items():
            candidates = [r.entity_id for r in er.async_entries_for_device(registry, source[0])
                          if r.domain == domain and r.unique_id.lower() in unique
                          and installation_entity_identity(hass, r.entity_id, "mqtt") == source]
            if len(candidates) != 1:
                return None
            local[key] = candidates[0]
    facts = [entry.entry_id, source, destination, "main", *[identity(hass, eid) for eid in (target, mode[0].entity_id, *local.values())]]
    legacy_signature = None
    if "packet" not in local:
        # The previous split-source receipt included the quiet sensor. Accept
        # that exact receipt only while all original registry identities can
        # still be proved on this source; do not require its state/report.
        quiet = [r.entity_id for r in er.async_entries_for_device(registry, source[0])
                 if r.domain == "binary_sensor" and r.unique_id.lower() == "espaltherma_low_noise_control"
                 and installation_entity_identity(hass, r.entity_id, "mqtt") == source]
        if len(quiet) == 1:
            legacy_signature = digest(encode([*facts, identity(hass, quiet[0])]))
    return Binding(target, mode[0].entity_id, local, digest(encode(facts)), legacy_signature)


def _fresh(hass: HomeAssistant, entity: str, now: float, *, local: bool = True) -> State:
    state = hass.states.get(entity)
    if (not state or state.state in ("unknown", "unavailable")
            or any(state.attributes.get(k) for k in ("retained", "assumed_state", "restored"))
            or not 0 <= now - state.last_reported.timestamp() <= (AGE if local else POLLED_S)
            or (local and (state.context.user_id or state.context.parent_id))):
        raise ValueError("untrusted or stale reading")
    return state


def sample(hass: HomeAssistant, entry: ConfigEntry, settings: dict[str, Any], now: float) -> tuple[Sample | str, float]:
    """No synthetic peer freshness, cached observations or estimated weather.

    Onecta's number is only an observed intent/echo; it is never readback.
    The configured curve is explicitly not read back from the heat pump.
    Without a sample the first value says why: a status of the setup page.
    """
    blocked = "pairing"
    try:
        route = bind(hass, entry, str(settings["target"]))
        signature = settings["signature"]
        if (route is None or not isinstance(signature, str)
                or signature not in (route.signature, route.legacy_signature)):
            return blocked, now
        blocked = "onecta"
        number = _fresh(hass, route.target, now, local=False)
        wd = _fresh(hass, route.wd, now, local=False)
        if (_setpoint_of(wd.state) != "weather_dependent"
                or number.attributes.get("unit_of_measurement") not in ("°C", "K")):
            return blocked, now
        offset = float(number.state)
        blocked = "stale"
        states = {key: _fresh(hass, entity, now) for key, entity in route.local.items()}
        blocked = "incomplete"
        if "packet" in states:
            packet = states["packet"]
            attrs = packet.attributes
            out_keys = [key for key in ("R1T-Outdoor air temp.", "Outdoor air temp.(R1T)") if key in attrs]
            # Canonical ESPAltherma attributes are Celsius values in the same
            # fresh packet. Missing/conflicting aliases or mode bits fail closed.
            if len(out_keys) != 1:
                return blocked, now
            mode, defrost = str(attrs["Operation Mode"]), str(attrs["Defrost Operation"])
            outdoor, water = float(attrs[out_keys[0]]), float(attrs["LW setpoint (main)"])
            outdoor_at = water_at = packet.last_reported.timestamp()
        else:
            if any(states[key].attributes.get("unit_of_measurement") != "°C" for key in ("outdoor", "water")):
                return blocked, now
            mode, defrost = states["mode"].state, states["defrost"].state
            outdoor, water = float(states["outdoor"].state), float(states["water"].state)
            outdoor_at = states["outdoor"].last_reported.timestamp()
            water_at = states["water"].last_reported.timestamp()
        if mode.lower() != "heating":
            return "not_heating", now
        if defrost.lower() not in ("off", "0"):         # ESPAltherma can also send numbers
            return "defrost", now
        return Sample(now, outdoor_at, water_at, outdoor, water, offset, curve_from(settings)), number.last_changed.timestamp()
    except (ValueError, KeyError, TypeError, OverflowError):
        return blocked, now


def status(hass: HomeAssistant, entry: ConfigEntry) -> tuple[str, int, int]:
    monitor = hass.data.get(DATA, {}).get(entry.entry_id)
    if isinstance(monitor, Monitor):
        return monitor.status, monitor.correlated, monitor.unconfirmed
    return "disabled", 0, 0


@callback
def setup(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Run only on explicit opt-in; no database, commands or additional entities."""
    settings = entry.options.get(KEY)
    if not isinstance(settings, dict) or settings.get("enabled") is not True:
        return
    monitor = Monitor()
    monitors = hass.data.setdefault(DATA, {})
    monitors[entry.entry_id] = monitor

    @callback
    def tick(_now: datetime) -> None:
        monitor.feed(*sample(hass, entry, settings, time.time()))

    stop = async_track_time_interval(hass, tick, timedelta(seconds=10), cancel_on_shutdown=True)

    @callback
    def unload() -> None:
        stop()
        monitors.pop(entry.entry_id, None)

    entry.async_on_unload(unload)
