"""EMHASS export with optional, explicitly configured runtime sync."""
from __future__ import annotations

import datetime as dt
import json
import logging
import sqlite3
import time
from collections.abc import Mapping, Sequence
from statistics import median
from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.const import EntityCategory
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from . import dhw_usage
from .coordinator import DaikinCycleMLCoordinator, resolve_room_setpoint
from .engine import dhw_profile
from .engine.dhw_comfort import FRESH_S
from .engine.heat_model import tank_capacity_kwh_k
from .engine.timer_health import latest_source_report
from .emhass_bridge import Bridge
from .emhass_history import History
from .emhass_setup import settings
from .entity import DaikinCycleMLEntity
from .storage.cop_provenance import INDEPENDENT_HEAT, STEADY_METER
from .plan_builder import band_k
from .temperature_sensor import temperature_to_celsius

_LOGGER = logging.getLogger(__name__)
_COP_REFRESH_S = 1800
_DAYS = 30
_MAX_ROWS = 12000
_DRAW_STEP = 1800
_CURVE_KEYS = ("curve_heating_low_outdoor", "curve_heating_high_outdoor",
               "curve_heating_low_outdoor_lwt", "curve_heating_high_outdoor_lwt",
               "lwt_heating_min", "lwt_heating_max")


def _number(value: Any, lo: float, hi: float) -> float | None:
    if type(value) not in (int, float) or not lo <= value <= hi:
        return None
    return float(value)


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def heating_curve(settings: Mapping[str, Any]) -> dict[str, float] | None:
    values = [_number(settings.get(key), -40, 85) for key in _CURVE_KEYS]
    if any(v is None for v in values):
        return None
    cold, warm, hot_lwt, cool_lwt, low, high = (v for v in values if v is not None)
    if not (-40 <= cold < warm <= 50 and 15 <= low < high <= 85 and low <= cool_lwt < hot_lwt <= high):
        return None
    # Daikin holds the anchor temperatures beyond their respective outdoor
    # points; the installer-wide safety limits are not endpoints of this curve.
    slope = (hot_lwt - cool_lwt) / (warm - cold)
    return {"slope": slope, "offset": hot_lwt + slope * cold, "min_supply": cool_lwt, "max_supply": hot_lwt}


def carnot_fit(rows: Sequence[Sequence[Any]]) -> dict[str, Any] | None:
    """Fit EMHASS heating COP to outdoor-band medians, with equal band weight."""
    bands: dict[int, list[tuple[float, float, float]]] = {}
    power: list[float] = []
    for outdoor, lwt, cop, watts in rows:
        t, w, y = _number(outdoor, -35, 40), _number(lwt, 15, 80), _number(cop, 1, 8)
        if t is None or w is None or y is None or w - t < 5:
            continue
        bands.setdefault(int(t // 2), []).append((t, (w + 273.15) / (w - t), y))
        if (p := _number(watts, 50, 20000)) is not None:
            power.append(p)
    points = [(median(r[0] for r in band), median(r[1] for r in band), median(r[2] for r in band))
              for band in bands.values() if len(band) >= 5]
    if len(points) < 3:
        return None
    eta = sum(x*y for _, x, y in points) / sum(x*x for _, x, _ in points)
    if not 0 < eta <= 1:
        return None
    error = sum(abs(y - min(8.0, max(1.0, eta*x))) for _, x, y in points) / len(points)
    result: dict[str, Any] = {"carnot_efficiency": eta, "fit_mae_cop": error, "bands": len(points),
                              "outdoor_min_c": min(t for t, _, _ in points),
                              "outdoor_max_c": max(t for t, _, _ in points),
                              "basis": "modeled_clean_meter_paired_heating_bands"}
    if len(power) >= 15:
        result.update(observed_input_low_w=min(power), observed_input_high_w=max(power),
                      input_power_basis="observed_range_not_rated_limits")
    return result


def draw_profile(learned: Mapping[str, Any], now: float, zone: dt.tzinfo) -> dict[str, Any] | None:
    """Next 48 half-hour slots; unknown weekdays or DST fold/gap remain unknown."""
    local = dt.datetime.fromtimestamp(now, zone)
    first = local.replace(minute=local.minute // 30 * 30, second=0, microsecond=0).timestamp()
    if first < now:
        first += _DRAW_STEP
    weekdays = _mapping(learned.get("weekdays"))
    quiet = _mapping(learned.get("quiet_weekdays"))
    start = dt.datetime.fromtimestamp(first, zone)
    profile = []
    for i in range(48):
        slot = dt.datetime.fromtimestamp(first + i * _DRAW_STEP, zone)
        end = dt.datetime.fromtimestamp(first + (i + 1) * _DRAW_STEP, zone)
        if slot.utcoffset() != start.utcoffset() or end.utcoffset() != start.utcoffset() or slot.fold:
            return None
        wd = dhw_profile.WEEKDAYS[slot.weekday()]
        day = _mapping(weekdays.get(wd))
        if learned.get("ready") is True and (_number(day.get("days"), 2, 100) is not None):
            index = slot.hour * 2 + slot.minute // 30
            matches = [r for r in day.get("slots", []) if r["slot"] == index]
            expected = _number(matches[0].get("kwh"), 0, 100) if matches else 0.0
            if expected is None:
                return None
            profile.append(expected)
        elif _number(quiet.get(wd), 2, 100) is not None and not day:
            profile.append(0.0)
        else:
            return None
    return {"start_ts": first, "step_s": _DRAW_STEP, "profile": profile,
            "basis": "modeled_weekday_expected_draw_kwh"}


def export(coordinator: DaikinCycleMLCoordinator, now: float,
           hp_model: Mapping[str, Any] | None) -> dict[str, Any]:
    """Collect only this entry's current measurements and learned parameters."""
    c = coordinator
    fit = _mapping(c.heat_loss)
    cooldown = _mapping(c.house_cooldown)
    ua = _number(fit.get("ua_w_k"), 1, 10000) if fit.get("published") is True and not fit.get("scatter") else None
    mass = _number(cooldown.get("capacity_kwh_k"), 0.1, 1000) if cooldown.get("published") is True else None
    arrival = _mapping(getattr(c, "heat_arrival", None))
    delay = (_number(arrival.get("candidate_delay_h"), 0.1, 24)
             if arrival.get("outcome") == "candidate_improved_all_validation_windows" else None)
    room_id = c.indoor_temp_entity
    st = c.hass.states.get(room_id) if room_id else None
    room = None
    if st is not None and room_id and 0 <= now - latest_source_report(c.hass.states, (room_id,)) <= FRESH_S:
        room = _number(temperature_to_celsius(st.state, st.attributes.get("unit_of_measurement")), 5, 35)
    target, target_basis = resolve_room_setpoint(c.hass, c.options, None)
    coast_k, preheat_k = band_k(c.options)
    house = {"loss_coefficient": ua / 1000 if ua is not None else None, "thermal_mass": mass,
             "start_temperature": room, "target_c": target, "target_basis": target_basis,
             "heat_arrival_time_constant_h": delay,
             "basis": {"loss_coefficient": "published_ua_fit", "thermal_mass": "published_cooldown_fit",
                       "start_temperature": "fresh_home_assistant_room_sensor",
                       "heat_arrival_time_constant_h": "modeled_not_emhass_pure_delay"}}
    usage = _mapping(c.dhw_usage)
    comfort = _mapping(usage.get("comfort_plan"))
    sample_ts = _number(comfort.get("tank_sample_ts"), 1, now)
    tank_temp = _number(comfort.get("tank_c"), 0, 90) if sample_ts and now - sample_ts <= FRESH_S else None
    litres = dhw_usage.known_tank_litres(c)
    loss = _number(usage.get("standing_loss_k_per_h"), 0, 5)
    tank_available = c.dhw_present is not False
    tank = {"volume": litres / 1000 if litres and tank_available else None,
            "start_temperature": tank_temp if tank_available else None,
            "thermal_loss": loss * tank_capacity_kwh_k(litres)
            if loss is not None and litres and tank_available else None,
            "max_supply_temperature": _number(usage.get("hp_max_tank_c"), 20, 90) if tank_available else None,
            "basis": {"volume": "configured_or_known_model", "start_temperature": "fresh_same_tank_telemetry",
                      "thermal_loss": "modeled_fixed_kw_from_standing_loss", "max_supply_temperature": "observed_hp_limit"}}
    # The configured controller curve is optional; do not make up bounds
    # from advice, an unrelated bridge, or a compressor-speed model.
    curve = heating_curve(c.installer_settings)
    speeds = _mapping(c.rps_learned)
    hp = {**(hp_model or {}), "heating_curve": curve, "heating_curve_basis": "p1p2_installer_settings",
          "learned_min_speed_rps": _number(speeds.get("rps_min"), 1, 150),
          "speed_basis": "learned_compressor_speed_not_electrical_power"}
    missing = [k for k, v in (("loss_coefficient", ua), ("thermal_mass", mass), ("room", room),
                               ("target", target), ("heating_curve", curve), ("carnot_fit", hp_model),
                               ("observed_power", hp.get("observed_input_high_w"))) if v is None]
    if getattr(c.data, "is_hybrid", False):
        missing.append("hybrid_requires_manual_topology")
    topology = None
    if not missing and target is not None:
        # A reviewed standalone heating draft. Observed electrical extrema
        # are not manufacturer limits or a validated modulation model.
        topology = {"sources": [{"id": "hp", "type": "heatpump", "nominal_power": hp["observed_input_high_w"],
                                 "treat_as_semi_cont": False, "heating_curve": curve,
                                 "carnot_efficiency": hp["carnot_efficiency"]}],
                    "storage": [{"id": "house", "thermal_mass": mass, "loss_coefficient": house["loss_coefficient"],
                                 "start_temperature": room, "min_temperatures": [target - coast_k] * 48,
                                 "max_temperatures": [target + preheat_k] * 48,
                                 "desired_temperatures": target, "thermal_loss": 0}],
                    "flows": [{"from": "hp", "to": "house"}]}
    return {"schema_version": 1, "status": "ready" if topology else "partial",
            "house": house, "tank": tank, "heat_pump": hp, "heat_topology": topology, "missing": missing,
            "heat_topology_json": json.dumps(topology, separators=(",", ":"), allow_nan=False) if topology else None,
            "topology_step_s": 1800, "topology_slots": 48,
            "draw_profile": draw_profile(_mapping(usage.get("profile")), now, dt_util.get_default_time_zone())
            if tank_available else None}


async def _load_model(c: DaikinCycleMLCoordinator, now: float) -> dict[str, Any] | None:
    # Meter-powered COP pairs only. No raw history is exposed, and the
    # enabled sensor is the only caller. A missing table is not created here.
    # #1222: the legacy power_stable flag was 1 on every source sample; only
    # observed similar meter readings and measured water-side heat qualify.
    async with c.db._require().execute(
        "SELECT outdoor, lwt, cop, power_w FROM cop_samples "
        "WHERE ts >= ? AND ts <= ? AND source = 'interval' AND mode = 'heating' "
        f"AND cop_source = 'computed_power_meter' AND {STEADY_METER} AND {INDEPENDENT_HEAT} "
        "AND is_transition_artifact = 0 AND is_reconstructed = 0 AND boiler_active = 0 AND buh_active = 0 "
        "ORDER BY ts DESC LIMIT ?", (now - _DAYS * 86400, now, _MAX_ROWS)
    ) as cur:
        rows = await cur.fetchall()
    return await c.hass.async_add_executor_job(carnot_fit, [tuple(row) for row in rows])


class EMHASSExportSensor(DaikinCycleMLEntity, SensorEntity):
    """Read-only diagnostic entity, disabled until explicitly enabled."""

    _attr_entity_registry_enabled_default = False
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _unrecorded_attributes = frozenset({"house", "tank", "heat_pump", "heat_topology", "heat_topology_json", "draw_profile", "bridge"})

    def __init__(self, coordinator: DaikinCycleMLCoordinator) -> None:
        super().__init__(coordinator, "emhass")
        self._bridge: Bridge | None = None
        self._model: dict[str, Any] | None = None
        self._updated_at: float | None = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        cfg = await settings(self.hass, self.coordinator.entry)
        if cfg is not None:
            self._bridge = Bridge(self.hass, self.coordinator.entry.entry_id, cfg)
            self.coordinator.emhass_active_bridge = self._bridge
            await self._bridge.history.load()
        # CoordinatorEntity suppresses platform polling, including _attr_should_poll.
        self.async_on_remove(async_track_time_interval(
            self.hass, self._refresh_export, dt.timedelta(minutes=1)
        ))
        await self.async_update()

    def _detach(self) -> History | None:
        bridge = self._bridge
        self._bridge = None
        self.coordinator.emhass_report = None
        self.coordinator.emhass_active_bridge = None
        if bridge is not None:
            bridge.closed = True
            return bridge.history
        return None

    async def async_will_remove_from_hass(self) -> None:
        if (history := self._detach()) is not None:
            await history.retire()
        await super().async_will_remove_from_hass()

    async def _refresh_export(self, _now: dt.datetime) -> None:
        await self.async_update()
        if self.hass is not None:
            self.async_write_ha_state()

    async def async_update(self) -> None:
        now = time.time()
        if self._updated_at is None or not 0 <= now - self._updated_at < _COP_REFRESH_S:
            try:
                self._model = await _load_model(self.coordinator, now)
            except (RuntimeError, sqlite3.Error):
                self._model = None
                _LOGGER.debug("EMHASS export waiting for COP evidence", exc_info=True)
            self._updated_at = now
        payload = export(self.coordinator, now, self._model)
        bridge = self._bridge
        if bridge is not None and not bridge.closed:
            report = await bridge.update(payload["heat_topology"])
            if self._bridge is bridge and not bridge.closed:
                payload["bridge"] = report
                self.coordinator.emhass_report = report
        configured = "bridge" in payload
        payload["bridge_configured"] = configured
        # The device state describes connection setup first, while the
        # unchanged export status and topology remain useful without a bridge.
        self._attr_native_value = payload["status"] if configured else "not_configured"
        self._attr_extra_state_attributes = payload
