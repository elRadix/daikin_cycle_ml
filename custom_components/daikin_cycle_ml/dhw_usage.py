"""#651 phase 1: measure the hot-water tank (no control).

Every minute the tank temperature (R5T) is stored with two flags (the heat
pump heats the tank, the electric heater runs); the draws, the standing
loss and the heat pump's own maximum tank temperature are worked out from
the last week (``engine/dhw_tank.py``) into ``coordinator.dhw_usage``,
read by the ``dhw_usage`` sensor. Off without a tank (R5T about -40 °C).

On the first start the series is filled from the recorder history of the
tank temperature (10 days by default), with the reheats taken from the
hot-water runs in the cycles table.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import sqlite3
import time
from bisect import bisect_right
from collections.abc import Callable, Mapping, Sequence
from datetime import date, timedelta
from functools import partial
from typing import Any, cast

import aiosqlite

from homeassistant.const import UnitOfEnergy
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import EnergyConverter

from . import dhw_best_inputs as best_in
from . import dhw_target, emhass_loop
from .const import (
    ATTR_3WAY_VALVE,
    ATTR_BOILER_DHW_DEMAND,
    ATTR_BUH_STEP1,
    ATTR_BUH_STEP2,
    ATTR_DEFROST_OPERATION,
    ATTR_DHW_TANK_TEMP,
    DOMAIN,
    MODE_DHW,
    SOURCE_TYPE_AUTO,
    SOURCE_TYPE_INDIVIDUAL,
    SOURCE_TYPE_MONOLITHIC,
    SOURCE_TYPE_P1P2,
    tolerant_on,
)
from .control_ledger import price_source, tariff
from .dhw_follow import Follow
from .dhw_forecast_evidence import ForecastEvidence
from .dhw_history_prefill import HistoryPrefill
from .dhw_history_repair import HistoryRepair
from .dhw_one_off import DhwOneOff
from .dhw_probe_display import (
    SECOND_ATTRIBUTE,
    companion,
    companion_display,
    documented_layout,
    reported_v2_model,
)
from .dhw_room_tracker import DhwRoom
from .dhw_sources import RunSources
from .dhw_standing_loss import StandingLoss
from .dhw_standing_loss import identity as loss_identity
from .dhw_target_set import TargetChange
from .dhw_target_set import _sources as _tank_setpoint_sources
from .dhw_week import HotWaterWeek
from .engine import dhw_advice as dadv
from .engine import dhw_balance as balance
from .engine import dhw_best_time as best
from .engine import dhw_boost as dboost
from .engine import dhw_comfort as comfort
from .engine import dhw_extra as extra
from .engine import dhw_forecast_evidence as forecast_evidence
from .engine import dhw_learned, dhw_room_advice, dhw_stock
from .engine import dhw_learning as learning
from .engine import dhw_move as dmove
from .engine import dhw_move_log as move_log
from .engine import dhw_probe_validation as probe_validation
from .engine import dhw_profile as dprof
from .engine import dhw_schedule as dsch
from .engine import dhw_tank as dt_
from .engine import dhw_validation as validation
from .engine import weather_forecast as wf
from .engine.model_catalog import model_check, onecta_unit_models, resolve_model_text
from .engine.thermal import dhw_tank_temp_from_attrs
from .engine.timer_health import latest_source_report
from .model_metadata import cylinder_litres
from .native_liveness import is_current, trusted
from .native_schedule import SETTLE_S as ONECTA_SETTLE_S
from .storage import dhw_cop_repair
from .storage import dhw_samples as ds
from .storage.db import DatabaseClosed
from .temperature_sensor import temperature_to_celsius

_LOGGER = logging.getLogger(__name__)
WEEK_S = 7 * 86400
MAX_PENDING_MINUTES = 240
BACKFILL_DAYS = 10
BACKFILL_RETRY_S = 6 * 3600
RECORDER_HOLD_S = 1800
PRUNE_EVERY_S = 86400
COUNTER_KEY = "dhw_usage_counter"      # #1671
OFF_KEY = "dhw_water_off"              # #2032
RUNS_EVERY_S = 900
SCHEDULE_EVERY_S = 6 * 3600
MAX_TANK_C = 60.0            # beta.2: the plan never heats the tank above this
PROFILE_EVERY_S = 6 * 3600   # #651 ph2: relearn the weekly pattern
RUNS_DAYS = 28
END_SAMPLE_MAX_AGE_S = 2 * dt_.STEP_S
ONECTA = "daikin_onecta"
DB_ERRORS = (OSError, ValueError, sqlite3.Error)
ATTR_DHW_SETPOINT = "DHW setpoint"         # #651 ph3: ESPAltherma v1 and v2


def _known_absent_heaters(coordinator: Any) -> frozenset[str]:
    """Only user-saved optional P1/P2 roles explicitly left empty mean not fitted."""
    saved = getattr(coordinator, "p1p2_map", None)
    resolved = getattr(coordinator, "_source_resolution", None) or {}
    if (getattr(coordinator, "source_type", None) != SOURCE_TYPE_P1P2
            or not isinstance(saved, Mapping) or not saved
            or resolved.get("mode") != SOURCE_TYPE_P1P2 or resolved.get("saved_map") is not True
            or resolved.get("mapping") != saved):
        return frozenset()
    return frozenset(label for role, label in (("buh1", ATTR_BUH_STEP1), ("buh2", ATTR_BUH_STEP2))
                     if not saved.get(role))


def _heater_off_known(attrs: Mapping[str, Any], absent: frozenset[str]) -> bool:
    """An unavailable reading is not off; never infer that a booster is absent."""
    for key in (ATTR_BUH_STEP1, ATTR_BUH_STEP2, "BSH"):
        if key != "BSH" and key in absent and key not in attrs:
            continue
        value = attrs.get(key)
        if str(value).strip().lower() not in ("off", "false", "0", "0.0", "no", "inactive"):
            return False
    return not tolerant_on(attrs.get(ATTR_BOILER_DHW_DEMAND))


def sample_of(snap: Any, *, absent_heaters: frozenset[str] = frozenset()) -> tuple[float, int] | None:
    """(tank °C, flags) of a snapshot; None without a tank."""
    attrs: Mapping[str, Any] = getattr(snap, "attrs", None) or {}
    temp = dhw_tank_temp_from_attrs(dict(attrs))
    if temp is None:
        return None
    running = getattr(snap, "state", "") == "running"
    valve = tolerant_on(attrs.get(ATTR_3WAY_VALVE))
    backup = tolerant_on(attrs.get(ATTR_BUH_STEP1)) or tolerant_on(attrs.get(ATTR_BUH_STEP2))
    heating = (running and (getattr(snap, "mode", "") == MODE_DHW or valve)) or (valve and backup)
    heater = heating and (backup or tolerant_on(attrs.get("BSH")))       # #1959: the heater inside the tank too
    defrost = heating and tolerant_on(attrs.get(ATTR_DEFROST_OPERATION))
    proven = heating and not heater and not getattr(snap, "boiler_dhw_active", False) and _heater_off_known(attrs, absent_heaters)
    return float(temp), ((dt_.HEATING if heating else 0) | (dt_.HEATER if heater else 0)
                         | (dt_.DEFROSTING if defrost else 0) | (dt_.HEATER_OFF_PROVEN if proven else 0))


def known_tank_litres(coordinator: Any) -> float | None:
    """Explicit override wins; then detected volume, then entry model codes."""
    line = ((getattr(coordinator, "energy_setup", None) or {}).get("lines") or {}).get("tank") or {}
    opts = getattr(coordinator, "options", None) or {}
    entry = getattr(coordinator, "entry", None)
    data = getattr(entry, "data", None) or {}
    explicit = getattr(entry, "options", None) or {}
    if "tank" in (explicit.get("energy_not_used", opts.get("energy_not_used")) or []):
        return None
    inferred = cylinder_litres(data.get("model_code"), data.get("model"), opts.get("model"))
    for value in (explicit.get("energy_tank"), opts.get("energy_tank"), line.get("litres"), inferred):
        if value is None or isinstance(value, bool):
            continue
        try:
            v = float(value)
        except (TypeError, ValueError):
            continue
        if 30 <= v <= 1000:
            return v
    return _onecta_litres(coordinator, data.get("model"))


def _onecta_litres(coordinator: Any, model: Any) -> float | None:
    """#1671: the outdoor model says nothing about the tank. Onecta names the indoor unit of the same heat pump.

    Unknown when DCM's own source reads another indoor unit."""
    hass: Any = getattr(coordinator, "hass", None)
    outdoor, indoor = onecta_unit_models(hass)
    if not model or model not in resolve_model_text(outdoor).candidates or len(hass.config_entries.async_entries(DOMAIN)) != 1:
        return None
    litres = cylinder_litres(indoor)
    return float(litres) if litres and model_check(hass, model, coord=coordinator).get("matches") else None


def litres_of(coordinator: Any) -> float:
    """Tank volume for legacy usage estimates, else the documented fallback."""
    return known_tank_litres(coordinator) or float(dt_.DEFAULT_LITRES)


def resample(points: Sequence[tuple[float, float | None]], runs: list[tuple[float, float, bool]],
             start: float, end: float) -> list[tuple[float, float, int]]:
    """Recorder points (a value holds until the next one) on the minute
    grid, flagged with the hot-water runs."""
    out: list[tuple[float, float, int]] = []
    pts = sorted(points, key=lambda p: p[0])
    i, val, last_seen = 0, None, float("-inf")
    ts = float(math.ceil(start / dt_.STEP_S) * dt_.STEP_S)
    while ts < end:
        while i < len(pts) and pts[i][0] <= ts:
            last_seen, val = pts[i]
            i += 1
        if val is not None and ts - last_seen < RECORDER_HOLD_S:
            flags = 0
            for a, b, heater in runs:
                if a <= ts <= b:
                    flags = dt_.HEATING | (dt_.HEATER if heater else 0)
                    break
            out.append((ts, val, flags))
        ts += dt_.STEP_S
    return out


def tank_sensors(hass: HomeAssistant) -> list[str]:
    """Every sensor that is named after the tank probe R5T."""
    return [s.entity_id for s in hass.states.async_all("sensor")
            if ("r5t" in s.entity_id or "dhw_tank_temp" in s.entity_id)
            and not s.entity_id.startswith("sensor.daikin_cycle_ml")]


def history_entity(hass: HomeAssistant, coordinator: Any) -> tuple[str, bool] | None:
    """The entity whose history holds the tank temperature: (entity, in an
    attribute of the monolithic sensor) or None."""
    mode = getattr(coordinator, "source_type", None)
    src = getattr(coordinator, "source_entity", None)
    if mode == SOURCE_TYPE_AUTO:
        # The coordinator's actual AUTO choice, not a second heuristic.
        mode = (getattr(coordinator, "_source_resolution", None) or {}).get("chosen")
        if mode not in (SOURCE_TYPE_MONOLITHIC, SOURCE_TYPE_INDIVIDUAL):
            choose = getattr(coordinator, "_resolve_auto_source", None)
            mode = choose().chosen if callable(choose) else SOURCE_TYPE_AUTO
    if mode == SOURCE_TYPE_INDIVIDUAL:
        from .engine.espaltherma_v2.resolver import resolve_attrs
        resolved = resolve_attrs(hass, prefix=coordinator.individual_prefix)
        entity = resolved.entity_ids.get(ATTR_DHW_TANK_TEMP)
        state = hass.states.get(entity) if entity else None
        if entity and entity.startswith("sensor.") and state is not None and state.attributes.get("restored") is not True:
            return entity, False
        return None
    if mode == SOURCE_TYPE_P1P2:
        # The saved role map or the coordinator's selected bridge detection.
        mapping = coordinator._p1p2_mapping(time.time())
        entity = mapping.get("dhw_tank")
        state = hass.states.get(entity) if entity else None
        temp = temperature_to_celsius(state.state, state.attributes.get("unit_of_measurement")) if state else None
        if (entity and entity.startswith("sensor.") and state is not None
                and state.attributes.get("restored") is not True and temp is not None and 0 <= temp <= 90):
            return entity, False
        return None
    if mode not in (None, SOURCE_TYPE_MONOLITHIC):
        return None
    st = hass.states.get(src) if src else None
    if st is not None and dhw_tank_temp_from_attrs(dict(st.attributes)) is not None:
        if mode == SOURCE_TYPE_MONOLITHIC and (st.state in ("unavailable", "unknown")
                                               or st.attributes.get("restored") is True):
            return None
        return str(src), True
    if mode is not None:
        # No local telemetry on the selected source: wait, never borrow a tank.
        return None
    candidates = tank_sensors(hass)
    prefix = getattr(coordinator, "individual_prefix", None)
    if isinstance(prefix, str) and prefix:
        selected = [e for e in candidates if e.startswith(prefix if "." in prefix else f"sensor.{prefix}")]
        if len(selected) == 1:
            return selected[0], False
        if selected:
            return None
    match = _bound_entity(hass, coordinator, candidates)
    return (match, False) if match is not None else None



def history_binding(usage: Any, imported: Mapping[str, Any] | None = None) -> tuple[tuple[str, bool] | None, Any]:
    """Capture the selected historical source and its learning-journal epoch.

    An unavailable startup composite may use its own saved attribute source,
    but a different, live selection must never be replaced by an old marker.
    """
    coordinator = usage.coordinator
    found = history_entity(usage.hass, coordinator)
    if imported and imported.get("attribute") and imported.get("entity") == getattr(coordinator, "source_entity", None):
        mode = getattr(coordinator, "source_type", None)
        chosen = (getattr(coordinator, "_source_resolution", None) or {}).get("chosen")
        if mode is None or (found is None and (mode == SOURCE_TYPE_MONOLITHIC
                             or (mode == SOURCE_TYPE_AUTO and chosen == SOURCE_TYPE_MONOLITHIC))):
            found = (str(imported["entity"]), True)
    evidence = getattr(getattr(usage, "forecast_evidence", None), "state", None) or {}
    return found, evidence.get("generation")


def history_marker_status(marker: Mapping[str, Any], binding: tuple[tuple[str, bool] | None, Any]) -> bool | None:
    """Completed receipt for this exact probe/epoch, False stale, None unknown.

    Legacy receipts remain one-shot. A cold import precedes the first forecast
    observation (None/0 -> generation 1); that initial hydration is not a
    probe change. Established epochs are exact, never wildcard matches.
    """
    if not marker.get("completed"):
        return False
    if "binding" not in marker:
        found = binding[0]
        if marker.get("entity") is not None:
            if found is None:
                return None
            if marker["entity"] != found[0] or ("attribute" in marker and marker["attribute"] != found[1]):
                return False
        return True
    receipt = marker["binding"]
    found, generation = binding
    if not isinstance(receipt, Mapping):
        return False
    if found is None:
        return None
    if (type(receipt.get("attribute")) is not bool
            or (receipt.get("entity"), receipt.get("attribute")) != found):
        return False
    saved = receipt.get("generation")
    if ((saved is not None and (type(saved) is not int or saved < 0))
            or (generation is not None and (type(generation) is not int or generation < 0))):
        return False
    if generation is None and type(saved) is int and saved > 0:
        return None
    if saved is None or saved == 0:
        return generation in (None, 0, 1)
    return saved == generation


def history_marker_binding(usage: Any, marker: Mapping[str, Any]) -> tuple[tuple[str, bool] | None, Any]:
    """Retain the exact old startup attribute fallback only for a valid receipt."""
    receipt = marker.get("binding")
    return history_binding(usage, receipt if isinstance(receipt, Mapping) else None)


async def persist_history_marker(
    db: Any, key: str, result: Mapping[str, Any], binding: tuple[tuple[str, bool] | None, Any],
    current: Callable[[], bool],
) -> dict[str, Any]:
    """Bind completion durably; a crash before correction cannot bless another probe."""
    state = dict(result)
    if state.get("completed"):
        found, generation = binding
        if found is None:
            state.update(completed=False, reason="source_changed")
        else:
            state["binding"] = {"entity": found[0], "attribute": found[1], "generation": generation}
            if not current():
                state.update(completed=False, reason="source_changed")
    await db.async_set_model_state(key, state)
    if state.get("completed") and not current():
        state.update(completed=False, reason="source_changed")
        await db.async_set_model_state(key, state)
    return state


def _bound_entity(hass: HomeAssistant, coordinator: Any, candidates: Sequence[str], *,
                  allow_separate_device: bool = False) -> str | None:
    """Prefer a shared registered device; never borrow from another known device."""
    from homeassistant.helpers import entity_registry as er  # pylint: disable=import-outside-toplevel
    reg = er.async_get(hass)
    src = getattr(coordinator, "source_entity", None)
    source = reg.async_get(src) if isinstance(src, str) else None
    devices = {e.device_id for eid in candidates if (e := reg.async_get(eid)) is not None and e.device_id}
    if source is not None and source.device_id:
        matches = [eid for eid in candidates if (e := reg.async_get(eid)) is not None
                   and e.device_id == source.device_id]
        if matches:
            return matches[0] if len(matches) == 1 else None
        if devices and not allow_separate_device:
            return None
    return candidates[0] if len(candidates) == 1 and len(hass.config_entries.async_entries(DOMAIN)) <= 1 else None


def _attribute_points(hass: HomeAssistant, entity: str, start: float, end: float) -> list[tuple[float, float | None]]:
    """#1530: the tank temperature in every report of a combined sensor. Its own
    state hardly ever changes, so a query for state changes misses the readings.
    One day at a time: each row carries every attribute of the heat pump."""
    from homeassistant.components.recorder import history  # pylint: disable=import-outside-toplevel
    out: list[tuple[float, float | None]] = []
    since = start
    while since < end:
        until = min(since + 86400, end)
        res = history.get_significant_states(
            hass, dt_util.utc_from_timestamp(since), dt_util.utc_from_timestamp(until), [entity],
            include_start_time_state=since == start, significant_changes_only=False)
        for st in cast("list[State]", res.get(entity, [])):
            temp = None if st.state in ("unknown", "unavailable") or st.attributes.get("restored") is True else dhw_tank_temp_from_attrs(dict(st.attributes))
            out.append((st.last_updated.timestamp(), temp))
        since = until
    return out


async def _recorder_points(hass: HomeAssistant, entity: str, attr: bool, start: float,
                           end: float | None = None, *, energy_unit: str | None = None) -> list[tuple[float, float | None]]:
    """Read Celsius temperatures by default, or kWh for a cumulative energy meter."""
    if "recorder" not in hass.config.components:
        return []
    from homeassistant.components.recorder import history  # pylint: disable=import-outside-toplevel
    from homeassistant.helpers.recorder import get_instance  # pylint: disable=import-outside-toplevel
    instance = get_instance(hass)
    if attr:
        points: list[tuple[float, float | None]] = await instance.async_add_executor_job(
            _attribute_points, hass, entity, start, time.time() if end is None else min(end, time.time()))
        return points
    res = await instance.async_add_executor_job(
        lambda: history.state_changes_during_period(
            hass, dt_util.utc_from_timestamp(start), None if end is None else dt_util.utc_from_timestamp(end), entity, False, False, None, True))
    out: list[tuple[float, float | None]] = []
    for st in res.get(entity, []):
        attrs = getattr(st, "attributes", {})
        v = None if attrs.get("restored") is True else (
            _recorded_energy_kwh(st.state, attrs.get("unit_of_measurement", energy_unit))
            if energy_unit is not None else temperature_to_celsius(st.state, attrs.get("unit_of_measurement")))
        if v is not None and v < -20.0:
            v = None
        out.append((st.last_updated.timestamp(), v if v is not None and math.isfinite(v) else None))
    return out


def _recorded_energy_kwh(raw: Any, unit: Any) -> float | None:
    """Convert each historical meter state in its own recorded energy unit."""
    if not isinstance(unit, str) or unit not in EnergyConverter.VALID_UNITS:
        return None
    try:
        value = float(raw)
    except (ValueError, TypeError, OverflowError):
        return None
    return EnergyConverter.convert(value, unit, UnitOfEnergy.KILO_WATT_HOUR)


TANK_STEP_K = 2.0         # the most a tank changes between two ticks


class DhwUsage:
    """One per config entry; set as coordinator.dhw_tank."""

    def __init__(self, hass: HomeAssistant, coordinator: Any) -> None:
        self.hass = hass
        self.coordinator = coordinator
        self.cache: list[tuple[float, float, int]] = []
        self._sample_lock = asyncio.Lock()
        self._interval_stopping = False
        self._interval_unsub: Callable[[], None] | None = None
        self._interval_tasks: set[asyncio.Task[Any]] = set()
        self._interval_drain: asyncio.Future[list[Any]] | None = None
        self._pending_samples: dict[float, ds.Sample] = {}
        self.last_prune = 0.0
        self._runs: list[dict[str, Any]] = []           # #1585: the reheats of the last week
        self._runs_ts = 0.0
        self._counter = self._counter_saved = (0.0, 0.0)       # start of the day, highest state
        self.backfill: dict[str, Any] | None = None
        self.backfill_retry_at = 0.0
        self.migrated = False
        self._schedule_lock = asyncio.Lock()
        self.schedule_ts = 0.0
        self.schedule_raw: Any = None
        self.schedule_error: str | None = None
        self.moved: tuple[float, float] | None = None   # #1865: a run DCM moved in Onecta (its start now, its usual time)
        self.move_log: move_log.Log | None = None       # #1921: best against usual start, per run
        self.profile: dict[str, Any] | None = None
        self.volume_training: dict[str, Any] | None = None
        self.advice: dict[str, Any] | None = None
        self._advised_with: tuple[Any, ...] | None = None
        self._judged_without_forecast = False
        self.learner = learning.Learner()
        self.forecast_evidence = ForecastEvidence(time.time)
        self.meter_change: float | None = None
        self.profile_ts = 0.0
        self._selection: str | None = None
        self._window: dict[str, Any] | None = None
        self._validation_state: dict[str, Any] | None = None
        self.one_off = DhwOneOff(self)
        self.repair = HistoryRepair(self)
        self.prefill = HistoryPrefill(self)             # #1614
        self.sources = RunSources(self)                 # #1616
        self.standing_loss = StandingLoss(hass, coordinator)  # diagnostic only
        self._off: str | None = None                    # the Onecta tank that was last confirmed off (#2032)
        self._off_saved: str | None = None
        self._off_save_lock = asyncio.Lock()
        self._off_save_uncertain = False
        self.target_change = TargetChange(hass, self.publish_target)
        self.follow = Follow(self)                      # #1957
        self.week = HotWaterWeek(self)
        self.stock: dict[str, Any] | None = None
        self.room = DhwRoom(hass, coordinator, _recorder_points)      # #1570

    def _conn(self) -> Any:
        return self.coordinator.db._require()

    async def async_setup(self) -> None:
        conn = self._conn()
        self.migrated = await ds.migrate_v36(conn)
        db = self.coordinator.db
        if self.migrated or not await db.async_get_model_state(ds.MIGRATION_MARKER):
            await db.async_set_model_state(ds.MIGRATION_MARKER, {"completed": True, "created": self.migrated})
        if not await db.async_get_model_state(dhw_cop_repair.MARKER):               # #1570
            await db.async_set_model_state(
                dhw_cop_repair.MARKER, {"completed": True, **await dhw_cop_repair.repair(conn)})
        await self.load_off()
        await self.one_off.async_load()
        await self.follow.async_load()
        await self.week.once.async_load()
        now = time.time()
        await self._maybe_backfill(now)
        self.cache = await ds.fetch(conn, now - WEEK_S, until=now)
        await self._load_runs(now)
        saved = await db.async_get_model_state(COUNTER_KEY) or {}      # #1671: a restart may not lower the meter
        self._counter = self._counter_saved = (_num(saved.get("day")) or 0.0, _num(saved.get("kwh")) or 0.0)
        await self.async_learn(now)
        self.refresh(now)

    def _count(self, day_start: float, res: dict[str, Any]) -> float:
        """The sensor is a meter for today: a better size may raise it, never lower it."""
        before = self._counter[1] if self._counter[0] == day_start else 0.0
        self._counter = (day_start, max(res.pop("kwh_counter", res["kwh_drawn"]), before))
        return self._counter[1]

    async def _load_runs(self, now: float) -> None:
        """#1585: a full reheat tells how much hot water the draws before it took."""
        self._runs = await ds.dhw_cycles(self._conn(), now - WEEK_S, all_runs=True, until=now)
        self._runs_ts = now

    def history_owner(self, binding: tuple[tuple[str, bool] | None, Any]) -> dict[str, Any] | None:
        found, generation = binding
        if found is None:
            return None
        return {"entity": found[0], "attribute": found[1], "generation": generation, "probe": self._probe(found[0])}

    async def _maybe_backfill(self, now: float) -> bool:
        if now < self.backfill_retry_at:
            return False
        db = self.coordinator.db
        marker = await db.async_get_model_state(ds.BACKFILL_MARKER) or {}
        binding = history_binding(self)
        checked = _num(marker.get("checked_ts"))
        if checked is not None and now - checked < BACKFILL_RETRY_S:
            return False
        # Compare even an incomplete receipt left by a source-switch correction.
        # It still identifies the already validated rows, not the new probe.
        receipt_status = history_marker_status({**marker, "completed": True}, binding)
        owner = await db.async_get_model_state(ds.HISTORY_OWNER_KEY)
        desired = self.history_owner(binding)
        prior = owner if isinstance(owner, dict) else marker.get("binding")
        mismatch = isinstance(prior, Mapping) and desired is not None and (
            prior.get("entity") != desired["entity"] or prior.get("attribute") != desired["attribute"]
            or ("probe" in prior and prior["probe"] != desired["probe"]))
        if mismatch or (marker.get("completed") and marker.get("entity") and receipt_status is False and "binding" not in marker):
            self.backfill_retry_at = now + BACKFILL_RETRY_S
            self.backfill = {"rows": 0, "reason": "history_already_bound"}
            if isinstance(prior, Mapping):
                identity = {k: prior[k] for k in ("entity", "attribute", "generation") if k in prior}
                await db.async_set_model_state(ds.BACKFILL_MARKER, {**marker, "completed": False,
                    "checked_ts": now, "reason": "history_already_bound", "binding": identity})
            return False
        if receipt_status is None or (marker.get("completed") and not marker.get("reason")
                                      and receipt_status):
            return False
        self.backfill_retry_at = now + BACKFILL_RETRY_S
        self.backfill = await self.async_backfill(now)
        prior_receipt = {}
        if receipt_status is False and not self.backfill.get("reason") and not self.backfill["rows"]:
            # INSERT OR IGNORE preserved a previous probe's rows. Zero new
            # observations cannot establish a different source's completion.
            self.backfill = {**self.backfill, "reason": "history_already_bound"}
            if isinstance(marker.get("binding"), Mapping):
                prior_receipt = {"binding": marker["binding"]}
            else:
                # A failed empty legacy receipt has no binding. Preserve its
                # old identity so repeated zero-insert retries cannot bless B.
                prior_receipt = {k: marker[k] for k in ("entity", "attribute") if k in marker}

        def current() -> bool:
            return (self.coordinator.db is db and getattr(db, "is_open", True) is not False
                    and history_binding(self) == binding)

        state = await persist_history_marker(db, ds.BACKFILL_MARKER, {
            "completed": not self.backfill.get("reason"), "checked_ts": now, **self.backfill, **prior_receipt,
        }, binding, current)
        if state.get("reason") == "source_changed":
            self.backfill = {**self.backfill, "rows": 0, "reason": "source_changed"}
        return bool(self.backfill["rows"])

    async def async_backfill(self, now: float) -> dict[str, Any]:
        db = self.coordinator.db
        binding = history_binding(self)
        found = binding[0]
        if found is None:
            return {"rows": 0, "reason": "no_tank_entity"}
        entity, attr = found
        start = now - BACKFILL_DAYS * 86400
        pts = await _recorder_points(self.hass, entity, attr, start)
        def current() -> bool:
            return (self.coordinator.db is db and getattr(db, "is_open", True) is not False
                    and history_binding(self) == binding)

        if not current():
            return {"rows": 0, "reason": "source_changed"}
        if not any(value is not None for _, value in pts):
            return {"rows": 0, "entity": entity, "reason": "no_history"}
        conn = self._conn()
        runs = await ds.dhw_runs(conn, start)
        rows = resample(pts, runs, max(start, pts[0][0]), now)
        if not rows:
            return {"rows": 0, "entity": entity, "reason": "no_history"}
        inserted = await ds.insert_history(db.path, rows, [], current, owner=self.history_owner(binding))
        if inserted is None:
            return {"rows": 0, "reason": "source_changed"}
        return {"rows": inserted[0], "entity": entity, "attribute": attr}

    async def async_sample(self, now: float | None = None) -> bool:
        now = time.time() if now is None else now
        got = sample_of(getattr(self.coordinator, "data", None), absent_heaters=_known_absent_heaters(self.coordinator))
        if got is None:
            await self._observe_forecast_source(now, self.tank_entity())
            await self.standing_loss.observe(source=None, litres=None, now=now, report=None, temp=None, quiet=False)
            self.refresh(now)
            return False
        flags = got[1]
        if self._holiday(date.fromisoformat(_day_of(now)[0])):
            flags |= dt_.HOLIDAY
        temp, latest, tank_entity = self._tank_observation()
        volume = known_tank_litres(self.coordinator) if tank_entity and isinstance(self.hass, HomeAssistant) else None
        loss_source = loss_identity(self.hass, self.coordinator, tank_entity, volume)
        snap = getattr(self.coordinator, "data", None)
        attrs = getattr(snap, "attrs", None) or {}
        quiet = (getattr(snap, "state", None) == "idle"
                 or (getattr(snap, "state", None) == "running" and getattr(snap, "mode", None) == "heating"))
        quiet = quiet and not any(tolerant_on(attrs.get(k)) for k in (
            ATTR_3WAY_VALVE, ATTR_BUH_STEP1, ATTR_BUH_STEP2, ATTR_DEFROST_OPERATION,
            ATTR_BOILER_DHW_DEMAND, "BSH"))
        if temp is not None and 0 <= temp <= 90 and latest is not None and 0 <= now - latest <= 2 * dt_.STEP_S:
            flags |= dt_.OBSERVED
        # The positive proof belongs only to a currently observed live sample.
        # History repair and older rows cannot turn missing telemetry into proof.
        observed_at = _num(getattr(snap, "last_success_ts", None))
        if (not dt_.observed(flags) or getattr(snap, "hydraulics_source_unavailable", False)
                or getattr(snap, "retained_individual", False) or observed_at is None
                or not 0 <= now - observed_at <= 2 * dt_.STEP_S):
            flags &= ~dt_.HEATER_OFF_PROVEN
        binding_ok = await self._observe_forecast_source(
            now, tank_entity, establish_training=dt_.observed(flags))
        if not binding_ok and (self._forecast_source(tank_entity) is not None
                               or self.forecast_evidence.startup_unresolved):
            # Never mix observed temperatures with an uncommitted replacement
            # identity. A restart can retry the binding, but not replay this tick.
            raise ds.SampleBusy("tank learning source not durably bound")
        row = (float(int(now) // dt_.STEP_S * dt_.STEP_S), got[0], flags)

        def remember(restored: list[ds.Sample]) -> None:
            if restored:
                self._pending_samples.clear()
                self.cache = [s for s in self.cache if now - WEEK_S <= s[0] < restored[0][0]] + restored
            else:
                self.cache = [s for s in self.cache if s[0] >= now - WEEK_S and s[0] != row[0]] + [row]
                if len(self.cache) > 1 and self.cache[-2][0] > row[0]:
                    self.cache.sort(key=lambda s: s[0])

        async with self._sample_lock:
            try:
                await ds.insert_live(self.coordinator.db.path, row, remember, list(self._pending_samples.values()))
            except ds.SampleBusy:
                # Replay only the frozen measurement. Never replay a tick,
                # a control approval, validation event or failed commit.
                prior = self._pending_samples.get(row[0])
                if prior is None or not dt_.observed(prior[2]) or dt_.observed(row[2]):
                    self._pending_samples[row[0]] = row
                if len(self._pending_samples) > MAX_PENDING_MINUTES:
                    del self._pending_samples[min(self._pending_samples)]
                    _LOGGER.warning("Tank sample queue full, oldest minute discarded")
                raise
        if now - self.last_prune >= PRUNE_EVERY_S:
            opts = getattr(self.coordinator, "options", None) or {}
            days = int(opts.get("cycle_retention_days") or 90)
            await ds.prune(self._conn(), now - days * 86400)
            self.last_prune = now
        self.refresh(now)
        if self._counter != self._counter_saved:
            await self.coordinator.db.async_set_model_state(COUNTER_KEY, dict(zip(("day", "kwh"), self._counter, strict=True)))
            self._counter_saved = self._counter
        await self._record_temperature_validation(now, temp, latest, tank_entity)
        # Recheck the source after persistence; an old observation cannot
        # seed the reference for a replacement probe or changed tank.
        current_entity = self.tank_entity()
        current_litres = known_tank_litres(self.coordinator) if current_entity and isinstance(self.hass, HomeAssistant) else None
        if loss_source != loss_identity(self.hass, self.coordinator, current_entity, current_litres):
            loss_source = None
        usage = getattr(self.coordinator, "dhw_usage", None)
        draw_ts = _num((usage or {}).get("last_draw_ts"))
        no_recent_draw = draw_ts is None or now - draw_ts > dt_.QUIET_MIN_S
        await self.standing_loss.observe(source=loss_source, litres=volume, now=now, report=latest, temp=temp,
                                         quiet=quiet and flags == dt_.OBSERVED and no_recent_draw)
        if usage is not None:
            usage["standing_loss_learning"] = self.standing_loss.public()
        return True

    def _forecast_source(self, tank_entity: str | None) -> str | None:
        c = self.coordinator
        chosen = (getattr(c, "_source_resolution", None) or {}).get("chosen", "")
        return forecast_evidence.fingerprint(tank_entity, known_tank_litres(c), dt_util.get_default_time_zone(), str(chosen))

    def _probe(self, tank_entity: str | None) -> str | None:
        """Who measures the tank. Auto switches between two readings of one unit, so both together are the probe."""
        c = self.coordinator
        if tank_entity and (getattr(c, "_source_resolution", None) or {}).get("mode") == "auto":
            tank_entity = f"auto\0{getattr(c, 'source_entity', None)}\0{getattr(c, 'individual_prefix', None)}"
        return forecast_evidence.probe_id(tank_entity) if tank_entity else None

    def _invalidate_source_learning(self) -> dict[str, Any]:
        """Do not publish old-probe learned advice while a binding is changing."""
        self.profile = {}
        self.follow.days.clear()
        self.advice = {}
        self.volume_training = None
        self.stock = None
        self.meter_change = None
        self.learner = learning.Learner()
        self.week.learned = None
        self.profile_ts = 0.0
        return self.profile

    async def _observe_forecast_source(
        self, now: float, tank_entity: str | None, report: Mapping[str, Any] | None = None,
        observations: learning.History | None = None, *, expected_binding: tuple[str | None, int] | None = None,
        establish_training: bool = False,
    ) -> bool:
        c = self.coordinator
        zone = dt_util.get_default_time_zone()
        source = self._forecast_source(tank_entity)
        before = (self.forecast_evidence.state or {}).get("source_since")
        generation = (self.forecast_evidence.state or {}).get("generation")
        ok = await self.forecast_evidence.record(getattr(c, "db", None), source, now, zone, report, observations,
                                                  expected_binding=expected_binding, establish_training=establish_training,
                                                  probe=self._probe(tank_entity))
        after = (self.forecast_evidence.state or {}).get("source_since")
        if self.profile is not None and (not ok or generation != (self.forecast_evidence.state or {}).get("generation")):
            self.profile.pop("adaptive_reserve_kwh", None)
            self.follow.days.clear()
        if (before != after or self.forecast_evidence.startup_unresolved
                or (not ok and report is None and source is not None)):
            self._invalidate_source_learning()
        return ok

    async def _record_temperature_validation(
        self, now: float, temp: float | None, latest: float | None, tank_entity: str | None,
    ) -> None:
        c = self.coordinator
        db = getattr(c, "db", None)
        if db is None:
            return
        source = hashlib.sha256(tank_entity.encode()).hexdigest() if tank_entity else ""
        loss = _num((getattr(c, "dhw_usage", None) or {}).get("standing_loss_k_per_h"))
        try:
            if self._validation_state is None:
                saved = await db.async_get_model_state(validation.KEY)
                self._validation_state = saved if isinstance(saved, dict) else {}
            updated = validation.advance(
                self._validation_state, now=now, temp=temp, observed_at=latest, source=source, loss_kph=loss,
            )
            paired = self._paired_probe_validation(now, temp, latest, tank_entity, source, updated)
            if paired is not None:
                updated["paired_probe"] = paired
            if updated != self._validation_state:
                await db.async_set_model_state(validation.KEY, updated)
                self._validation_state = updated
        except (*DB_ERRORS, KeyError, TypeError) as err:
            _LOGGER.debug("Hot-water validation evidence not retained: %s", err)

    def _paired_probe_value(self, tank_entity: str | None) -> tuple[bool, float | None]:
        # Only a combined v2 report supplies both readings in one payload.
        if self.hass is None or tank_entity is None:
            return False, None
        st = self.hass.states.get(tank_entity)
        if st is None or SECOND_ATTRIBUTE not in st.attributes or not documented_layout(self.hass, tank_entity):
            return False, None
        return True, _num(st.attributes[SECOND_ATTRIBUTE])

    def _paired_probe_validation(
        self, now: float, temp: float | None, latest: float | None,
        tank_entity: str | None, source: str, state: Mapping[str, Any],
    ) -> dict[str, Any] | None:
        supported, secondary = self._paired_probe_value(tank_entity)
        if not supported:
            return None
        # The secondary probe comes from the current combined state, whereas
        # the primary snapshot can be older. Never backdate a new secondary.
        receipt = latest_source_report(self.hass.states, (str(tank_entity),))
        if receipt != latest:
            secondary = None
        return probe_validation.advance(
            state.get("paired_probe") or {}, now=now, source=source,
            primary=temp, secondary=secondary, observed_at=latest,
        )

    async def validation_summary(self) -> dict[str, Any]:
        """Diagnostic-only evidence; unavailable storage is not zero pairs."""
        db = getattr(self.coordinator, "db", None)
        if db is None:
            return {"status": "storage_unavailable"}
        try:
            saved = await db.async_get_model_state(validation.KEY)
            state = saved if isinstance(saved, dict) else {}
            summary = validation.summarize(state)
            _, _, entity = self._tank_observation()
            if entity is not None and self._paired_probe_value(entity)[0]:
                paired = state.get("paired_probe") or {}
                source = hashlib.sha256(entity.encode()).hexdigest()
                summary["paired_probe"] = probe_validation.summarize(
                    paired if paired.get("source") == source else {})
            return summary
        except (*DB_ERRORS, KeyError, TypeError):
            return {"status": "storage_unavailable"}

    def _tank_measurement(self) -> tuple[float | None, float | None]:
        temp, latest, _ = self._tank_observation()
        return temp, latest

    def _tank_observation(self) -> tuple[float | None, float | None, str | None]:
        c = self.coordinator
        snap = getattr(c, "data", None)
        attrs = getattr(snap, "attrs", None) or {}
        ids = getattr(snap, "source_entity_ids", ()) or ()
        mapped = (getattr(c, "_source_resolution", None) or {}).get("mapping") or {}
        source = getattr(c, "source_entity", None)
        if getattr(c, "source_type", None) in (SOURCE_TYPE_AUTO, SOURCE_TYPE_INDIVIDUAL, SOURCE_TYPE_MONOLITHIC, SOURCE_TYPE_P1P2):
            bound = history_entity(self.hass, c)
            tank_entity = bound[0] if bound and bound[0] in ids else None
        elif mapped.get("dhw_tank") in ids:
            tank_entity = mapped["dhw_tank"]
        elif source in ids and (len(ids) == 1 or (getattr(c, "_source_resolution", None) or {}).get("chosen") == "monolithic"):
            tank_entity = source
        else:
            candidates = [e for e in ids if "r5t" in e or "dhw_tank_temp" in e]
            tank_entity = candidates[0] if len(candidates) == 1 else None
        temp = dhw_tank_temp_from_attrs(dict(attrs))
        state = self.hass.states.get(tank_entity) if tank_entity else None
        report = (latest_source_report(self.hass.states, (tank_entity,))
                  if tank_entity is not None and state is not None and state.state not in ("unknown", "unavailable")
                  and state.attributes.get("restored") is not True else 0.0)
        live_temp = (dhw_tank_temp_from_attrs(dict(state.attributes)) if tank_entity == source and state is not None
                     else temperature_to_celsius(getattr(state, "state", None), state.attributes.get("unit_of_measurement") if state is not None else None))
        if live_temp != temp and not (
                live_temp is not None and temp is not None and abs(live_temp - temp) <= TANK_STEP_K):
            report = 0.0                       # #1570: a tank that heats up reports again within a tick
        # Both the value-producing snapshot and the tank entity itself must be current.
        sampled = _num(getattr(snap, "last_sample_ts", None))
        return temp, min(report, sampled) if report and sampled else None, tank_entity

    def _comfort(self, now: float, usage: Mapping[str, Any]) -> dict[str, Any]:
        c = self.coordinator
        snap = getattr(c, "data", None)
        attrs = getattr(snap, "attrs", None) or {}
        temp, latest, tank_entity = self._tank_observation()
        litres = known_tank_litres(c)
        w = getattr(c, "_weather", None) or {}
        weather_ts = _num(w.get("ok_ts"))
        day = getattr(c, "day_plan", None) or {}
        day_ts = _num(day.get("ts"))
        prices = (day.get("price") or []) if day_ts is not None and 0 <= now - day_ts <= wf.STALE_S else []
        running_dhw = getattr(snap, "state", None) == "running" and getattr(snap, "mode", None) == MODE_DHW
        display_target = _num(attrs.get(ATTR_DHW_SETPOINT))
        if display_target is None and (self.advice or {}).get("setpoint_source") == "onecta":
            display_target = _num((self.advice or {}).get("setpoint_c"))
        advice = comfort.plan(
            now=now, tz=dt_util.get_default_time_zone(),
            has_tank=getattr(c, "dhw_present", True) is not False,
            tank_c=temp, tank_ts=latest, litres=litres, loss_kph=_num(usage.get("standing_loss_k_per_h")),
            setpoint_c=(_num(attrs.get(ATTR_DHW_SETPOINT)) if latest and now - latest <= comfort.FRESH_S else None),
            displayed_setpoint_c=display_target,
            hp_max_c=_num(usage.get("hp_max_tank_c")), learned=self.profile or {},
            schedule=getattr(c, "dhw_schedule", None) or {}, prices=prices,
            stock=dhw_stock.of(litres, usage.get("stock")) if litres else None,
            upper_c=self._upper_probe(now, tank_entity),
            weather_fresh=not running_dhw and weather_ts is not None and 0 <= now - weather_ts <= wf.STALE_S,
        )
        # Animation is an observation, never inferred from an advisory time.
        live_ts = _num(getattr(snap, "last_success_ts", None))
        trusted = (latest is not None and 0 <= now - latest <= comfort.FRESH_S
                   and live_ts is not None and 0 <= now - live_ts <= comfort.FRESH_S
                   and advice["status"] != "unavailable")
        advice["heating"] = running_dhw if trusted else None
        if tank_entity is not None and (reading := companion_display(self.hass, tank_entity)) is not None:
            advice["second_probe_display"] = reading
            if documented_layout(self.hass, tank_entity):
                advice["tank_layout_r8t_upper"] = True
        return advice

    def tank_entity(self) -> str | None:
        return self._tank_observation()[2]

    def target(self) -> dict[str, Any] | None:
        value, source = self.setpoint()
        tank = self.tank_entity()
        found = dhw_target.facts(self.hass, self.coordinator, target_c=value, source=source, tank=tank)
        found = self.target_change.with_request(found, tank)
        return found and {**found, "follow": self.follow.public(found, time.time())}

    def relearn(self) -> None:
        """#2043: another profile counts at once, for the whole week."""
        if "comfort_plan" in (getattr(self.coordinator, "dhw_usage", None) or {}):
            self._refresh_window(time.time())
            self.coordinator.async_update_listeners()

    def publish_target(self) -> None:
        """#1623: show an answer of the unit at once instead of at the next sample."""
        current, found = getattr(self.coordinator, "dhw_usage", None) or {}, self.target()
        if "tank_target" in current and current["tank_target"] != found:
            self.coordinator.dhw_usage = {**current, "tank_target": found}
            self.coordinator.async_update_listeners()

    def _upper_probe(self, now: float, tank_entity: str | None) -> float | None:
        """#1614: the probe near the top, only on a tank with a documented layout and a fresh reading."""
        if tank_entity is None or not documented_layout(self.hass, tank_entity):
            return None
        reading = companion(self.hass, tank_entity) or {}
        seen = reading.get("reported_ts")
        return reading.get("temp_c") if seen is not None and 0 <= now - seen <= comfort.FRESH_S else None

    def extra_boost_preview(self, now: float, *, deadline: float | None = None, look_ahead: bool = False) -> dict[str, Any]:
        """Estimate one extra reheat without arming or changing the native schedule."""
        common = {"can_preview": True, "can_request": False, "can_cancel": False,
                  "act_blocked": "ownership_unavailable"}
        c = self.coordinator
        snap = getattr(c, "data", None)
        attrs = getattr(snap, "attrs", None) or {}
        usage = getattr(c, "dhw_usage", None) or {}
        tank, tank_ts = self._tank_measurement()
        if tank is None or not 0 <= tank <= 90 or tank_ts is None or not 0 <= now - tank_ts <= comfort.FRESH_S:
            return {**common, "state": "unavailable", "reason": "tank_stale"}
        snap_sample = sample_of(snap)
        if snap_sample is not None and snap_sample[1] & dt_.HEATING:
            return {**common, "state": "unavailable", "reason": "dhw_running"}
        if tolerant_on(attrs.get(ATTR_DEFROST_OPERATION)):
            return {**common, "state": "unavailable", "reason": "defrost"}
        litres = known_tank_litres(c)
        setpoint, source = self.setpoint()
        cap = comfort._num(usage.get("hp_max_tank_c"))
        loss = comfort._num(usage.get("standing_loss_k_per_h"))
        if (litres is None or cap is None or loss is None or not 0 <= loss <= 2
                or setpoint is None or source == "observed" or not comfort.MIN_USE_C <= setpoint <= MAX_TANK_C):
            return {**common, "state": "unavailable", "reason": "model_incomplete"}
        schedule = getattr(c, "dhw_schedule", None) or {}
        zone = dt_util.get_default_time_zone()
        # A regular run inferred from past starts is not an authoritative schedule.
        native = (comfort._schedule(now, zone, schedule) if schedule.get("source") == "schedule"
                  and (schedule.get("current") or {}).get("enabled") is not False else None)
        through = native if native is not None else now + extra.MAX_WAIT_S
        pattern = comfort._draws(now, through, zone, self.profile or {})
        if pattern is None:
            return {**common, "state": "unavailable", "reason": "learning_pattern"}
        weather = getattr(c, "_weather", None) or {}
        wx_ts = comfort._num(weather.get("ok_ts"))
        model = schedule.get("cop_model") or {}
        s_ts = comfort._num(schedule.get("ts"))

        def measured_cop(ts: float) -> float | None:
            if (not model or wx_ts is None or not 0 <= now - wx_ts <= wf.STALE_S
                    or s_ts is None or not 0 <= now - s_ts <= comfort.SCHEDULE_FRESH_S):
                return None
            outdoor = wf.t_at(weather.get("rows") or [], ts)
            if outdoor is None or not model["t_min"] <= outdoor <= model["t_max"]:
                return None
            return dsch.cop_at(model, outdoor)

        energy = (getattr(c, "energy_setup", None) or {}).get("lines") or {}
        battery = energy.get("battery") or {}
        return {**common, **extra.preview(
            now=now, tank_c=tank, litres=litres, loss_kph=loss, max_c=min(cap, setpoint),
            draws=pattern[0], native_ts=native, cop_at=measured_cop, deadline=deadline, look_ahead=look_ahead,
            stock=dhw_stock.of(litres, usage.get("stock")), upper_c=self._upper_probe(now, self._tank_observation()[2]),
            spare_kw=extra.surplus(getattr(c, "solar_plan", None) or {}, now,
                                  battery_configured=bool(battery)),
        )}

    def _published_advice(self, usage: Mapping[str, Any]) -> dict[str, Any] | None:
        """Recheck the cached recommendation against this refresh's tank history."""
        cached = self.advice or {}
        target = (cached.get("advice") or {}).get("setpoint_c")
        cap = _num(usage.get("hp_max_tank_c"))
        if target is None or (cap is not None and math.isfinite(cap) and target <= cap):
            return self.advice
        if cap is None or not math.isfinite(cap):
            return {**cached, "advice": None, "needed_c": None, "text": None, "reason": "capacity_unknown"}
        result = {**cached, "advice": None, "reason": "insufficient_capacity", "hp_max_tank_c": cap}
        result["text"] = dadv.text(result, str(self.hass.config.language or "en")[:2])
        return result

    def _small_uses(self, res: Mapping[str, Any], now: float) -> bool:
        """#1735: a day of only washbasins draws too little for a detected draw, but someone is home."""
        return balance.someone_home([row for row in self.cache if row[0] <= now], res.get("draws") or [],
                                    res.get("standing_loss_k_per_h"), now - 86400)

    def refresh(self, now: float) -> None:
        local_date = dt_util.as_local(dt_util.utc_from_timestamp(now)).date()
        day_start = dt_util.start_of_local_day(local_date).timestamp()
        # A rollback can happen after a cycle/cache was already loaded. The
        # SQL data is preserved, but never use a future snapshot as evidence.
        if self.profile_ts > now:
            self._invalidate_source_learning()
        # Schedule responses can refit advice after the last profile update.
        if (_num((self.advice or {}).get("as_of")) or 0.) > now:
            self.advice = {}
            self._advised_with = None
        if self.schedule_ts > now:
            self.schedule_ts = 0.0  # force a fresh schedule read; retain ownership context
            self.coordinator.dhw_schedule = {}
        samples = [row for row in self.cache if row[0] <= now]
        runs = self._runs if self._runs_ts <= now else []
        if not samples:
            self.coordinator.dhw_usage = {
                "state": None, "reason": "no_tank", "comfort_plan": self._comfort(now, {}),
                "tank_installed": getattr(self.coordinator, "dhw_present", None) is True,
                "water_off": (off := self.water_off(now)), "pause_reason": "off" if off else None,
            }
            self.coordinator.dhw_usage["extra_boost"] = self.one_off.public(now)
            return
        volume = known_tank_litres(self.coordinator) or 0.0

        def measured(found: list[dict[str, Any]], loss: float) -> list[dict[str, Any]]:
            return balance.reconcile(found, samples, runs, volume, loss)

        res = dt_.usage(samples, litres_of(self.coordinator), day_start, week_start=now - WEEK_S,
                        size=measured if volume and runs else None)
        counter = self._count(day_start, res)
        # Independent diagnostic only, never included in the observed draws,
        # energy counter, adaptive history, or planned reserve.
        draws = res.get("draws")
        res["weak_use_candidates"] = (balance.weak_use_candidates(
            samples, draws, res.get("standing_loss_k_per_h"), day_start) if isinstance(draws, list) else [])
        res["stock"] = ({**self.stock, "full_c": dhw_stock.last_full(samples, runs, self.stock.get("reference_c"))}
                        if self.stock and self.stock["litres"] == volume and self._runs_ts <= now else None)
        res["water_off"] = self.water_off(now)
        res["pause_reason"] = ("holiday" if samples[-1][2] & dt_.HOLIDAY else "off" if res["water_off"] else
                               "away" if dprof.absent(samples, res.get("last_draw_ts"), now)
                               and not self._small_uses(res, now) else None)
        # #1712: retain the latest genuinely observed earlier activity for
        # presentation only. Never include a previous day in today's runs,
        # energy accounting, forecast, or control evidence.
        prior_reheat = dt_.last_observed_reheat(samples, now - WEEK_S, day_start)
        self.coordinator.dhw_usage = {"state": counter, **res, "profile": self.profile,
                                      "setpoint_advice": self._published_advice(res), "comfort_plan": self._comfort(now, res),
                                      "observed_reheats": self.follow.label_reheats(dt_.observed_reheats(samples, day_start, now)),
                                      "last_observed_reheat": prior_reheat,
                                      "room_recovery": self.room.result,                            # #1570
                                      "standing_loss_learning": self.standing_loss.public(),
                                      "solar_runs": self.sources.result,                            # #1616
                                      "tank_target": self.target(),                                # #1614
                                      "week_plan": self.week.public()}                            # #1619
        self.coordinator.dhw_usage["extra_boost"] = self.one_off.public(now)
        self._refresh_window(now)
        if self.volume_training is not None and self._v2_learning_litres() == self.volume_training["litres"]:
            self.coordinator.dhw_usage["volume_training"] = self.volume_training

    def _refresh_window(self, now: float) -> None:
        self._plan_window(now)
        usage = self.coordinator.dhw_usage
        usage["tank_target"] = found = self.target()
        coming = ((found or {}).get("follow") or {}).get("next")
        if coming and self.follow.state.get("on") is True:      # everything that shows the next run says the same
            usage["comfort_plan"]["scheduled_reheat"]["target_c"] = coming["c"]
        usage["setpoint_advice"] = dadv.for_every_run(usage.get("setpoint_advice"), self.follow.runs(),
                                                      dt_util.get_default_time_zone(), str(self.hass.config.language or "en")[:2],
                                                      self.follow.state.get("on") is True)
        schedule = getattr(self.coordinator, "dhw_schedule", None) or {}
        zone = dt_util.get_default_time_zone()
        volume = known_tank_litres(self.coordinator)
        if self.learner.key[1:3] == (zone, volume):
            summary = learning.live(self.learner.report, usage, usage["comfort_plan"], now,
                                    zone, volume, _num(schedule.get("learned_kw")))
            prospective = self.forecast_evidence.summary()
            usage["learning_v2"] = {**summary, "meter_change": self.meter_change,
                                    "control_adaptive": "adaptive_reserve_kwh" in (self.profile or {}),
                                    "prospective": prospective} if summary else {}
        else:
            usage.pop("learning_v2", None)

    def _plan_window(self, now: float) -> None:
        c = self.coordinator
        usage = c.dhw_usage
        attrs = getattr(getattr(c, "data", None), "attrs", None) or {}
        previous, self._window = self._window, None
        usage["comfort_plan"].pop("learned_window", None)
        usage["comfort_plan"].pop("learned_week", None)
        if (not self.profile or not self.profile.get("ready") or known_tank_litres(c) is None
                or self._selection != self._selected_schedule()
                or not usage.get("litres") or usage.get("extra_boost", {}).get("state") in ("scheduled", "active")
                or any(tolerant_on(attrs.get(k)) for k in (ATTR_BUH_STEP1, ATTR_BUH_STEP2, ATTR_DEFROST_OPERATION))):
            return
        day = getattr(c, "day_plan", None) or {}
        stamp = comfort._num(day.get("ts"))
        energy = (getattr(c, "energy_setup", None) or {}).get("lines") or {}
        from .plan_builder import export_price  # pylint: disable=import-outside-toplevel
        schedule = getattr(c, "dhw_schedule", None) or {}
        forecast = getattr(c, "_weather", None) or {}
        prices = (day.get("price") or []) if stamp is not None and 0 <= now - stamp <= wf.STALE_S else []
        spare = extra.surplus(getattr(c, "solar_plan", None) or {}, now, battery_configured=bool(energy.get("battery")),
                              pending_start=(previous or {}).get("start_ts"))
        rate = comfort._num(export_price(self.hass, c))
        zone = dt_util.get_default_time_zone()
        week: list[dict[str, Any]] = []
        self._window = dhw_learned.choose(
            now=now, zone=zone, water=usage, profile=self.profile, schedule=schedule, forecast=forecast,
            prices=prices, spare=spare, previous=previous or {}, week=week, export_rate=rate,
            comfort_profile=self.follow.profile)
        if week:
            usage["comfort_plan"]["learned_week"] = week
            self.follow.learn(week, now)
        if self._window:
            self._window["later_block"] = dhw_learned.later_block(
                now=now, zone=zone, water=usage, schedule=schedule, forecast=forecast,
                prices=prices, spare=spare, export_rate=rate, window=self._window)
        usage["comfort_plan"]["learned_window"] = self._window

    def _v2_learning_litres(self) -> int | None:
        """A narrow, read-only fallback for documented ETVX12E6V cylinders."""
        c = self.coordinator
        entry = getattr(c, "entry", None)
        opts = getattr(c, "options", None) or {}
        explicit = getattr(entry, "options", None) or {}
        if ("tank" in (explicit.get("energy_not_used", opts.get("energy_not_used")) or [])
                or getattr(c, "dhw_present", None) is False or known_tank_litres(c) is not None):
            return None
        tank_entity = self._tank_observation()[2]
        model = reported_v2_model(self.hass, tank_entity) if tank_entity is not None else ""
        # Daikin's product table lists these exact nameplate variants; do not
        # infer volume from an outdoor-only code, an ECH2O store, or a substring.
        if model not in {"ETVX12S18EJ6V", "ETVX12S18EA6V", "ETVX12S23EJ6V", "ETVX12S23EA6V"}:
            return None
        return cylinder_litres(model)

    async def _measured_draws(self, samples: list[ds.Sample], *, until: float | None = None) -> list[dict[str, Any]]:
        """#1530: the draws, sized by the heat of the reheats when the volume is known."""
        litres = known_tank_litres(self.coordinator)
        self.stock = None
        found = dt_.draws(samples, litres_of(self.coordinator))
        loss = dt_.standing_loss(samples, found)
        if litres is None or loss is None or not samples:
            return found
        runs = await ds.dhw_cycles(self._conn(), samples[0][0], all_runs=True, until=until)
        if (learned := dhw_stock.learn(samples, runs, litres)) is not None:
            self.stock = {**learned, "litres": litres}
        return balance.reconcile(found, samples, runs, litres, dt_.kwh(loss["k_per_h"], litres) * 24)

    async def async_learn(self, now: float | None = None) -> dict[str, Any]:
        """#651 phase 2: the weekly pattern from the last ``WEEKS`` weeks."""
        now = time.time() if now is None else now
        self.profile_ts = now
        entity_at_cutoff = self.tank_entity()
        source_at_cutoff = self._forecast_source(entity_at_cutoff)
        # Load the journal's epoch before awaiting history; an observed A→B→A
        # transition during learning must not masquerade as an unchanged source.
        if (not await self._observe_forecast_source(time.time(), entity_at_cutoff)
                and (source_at_cutoff is not None or self.forecast_evidence.startup_unresolved)):
            return self._invalidate_source_learning()
        training_source = (self.forecast_evidence.state or {}).get("training_source")
        if source_at_cutoff is None and training_source:
            selected = history_binding(self)[0]
            if selected is None or self._probe(selected[0]) != training_source:
                return self._invalidate_source_learning()
        epoch_at_cutoff = (self.forecast_evidence.state or {}).get("generation")
        # A clock rollback or a queued future-dated sample must not make a
        # later refill/calibration available at this learning cutoff.
        since = dprof.history_start(dt_util.as_local(dt_util.utc_from_timestamp(now)).date(),
                                    dt_util.get_default_time_zone())
        source_since = (self.forecast_evidence.state or {}).get("source_since")
        if isinstance(source_since, (int, float)) and math.isfinite(source_since):
            # Untagged history from an earlier probe/configuration is not
            # training evidence for the newly selected source. Keep all raw rows.
            since = max(since, math.ceil(source_since))
        samples = await ds.fetch(self._conn(), since, until=now)
        # Bind existing qualified history even before a forecast can be issued.
        # Untagged legacy history is assigned once to the configured probe.
        if (source_at_cutoff is not None and isinstance(epoch_at_cutoff, int)
                and any(dt_.observed(flags) for _, _, flags in samples)
                and not await self._observe_forecast_source(time.time(), entity_at_cutoff,
                    expected_binding=(source_at_cutoff, epoch_at_cutoff), establish_training=True)):
            return self._invalidate_source_learning()
        today = _day_of(now)[0]
        today_d = dt_util.as_local(dt_util.utc_from_timestamp(now)).date()
        draws = await self._measured_draws(samples, until=now)
        await self.week.async_learn(samples, draws, now)
        if source_since != (self.forecast_evidence.state or {}).get("source_since"):
            return self._invalidate_source_learning()
        zone = dt_util.get_default_time_zone()
        covered = dprof.days_of(samples, _day_of, dt_.STEP_S, zone=zone)

        excluded = {_day_of(ts)[0] for ts, _, flags in samples if flags & dt_.HOLIDAY}
        for day in excluded:
            covered.pop(day, None)

        home = balance.home_days(samples, draws, {d: dprof._day_bounds(date.fromisoformat(d), zone) for d in covered})

        def learn(events: list[dict[str, Any]]) -> dict[str, Any]:
            return dprof.profile(events, covered, _day_of, lambda ts: _sec_of_day(ts) // dprof.SLOT_S,
                                 today=today, week_of=lambda d: dprof.week_age(today_d, d), home=home)

        if "adaptive_reserve_kwh" in (self.profile or {}):
            self.follow.days.clear()
        self.profile = learn(draws)
        self.volume_training = None
        if (volume := self._v2_learning_litres()) is not None:
            candidate = learn(dt_.draws(samples, volume))
            self.volume_training = {
                "basis": "espaltherma_v2_nominal_volume", "litres": volume, "as_of": now,
                "mode": "comparison_only", "days": candidate["days"], "ready": candidate["ready"],
                "reason": candidate["reason"],
                "weekday_kwh": {day: row["kwh_day"] for day, row in candidate["weekdays"].items()},
                "paired_probe_status": "not_validated",
            }
        quiet_samples = [s for s in samples if _day_of(s[0])[0] not in excluded] if excluded else samples
        self.profile["quiet_weekdays"] = dprof.quiet_weekdays(quiet_samples, draws, today_d, zone)
        self.profile["holiday_days"] = len(excluded)
        # Keep the new forecast separate from dispatch authority. A validated
        # shortfall can only increase the existing reserve floor.
        volume_known = known_tank_litres(self.coordinator)
        if volume_known:
            observations = await self.hass.async_add_executor_job(learning.facts, samples, draws, today_d, zone)
            if source_since != (self.forecast_evidence.state or {}).get("source_since"):
                return self._invalidate_source_learning()
            coverage = await self.hass.async_add_executor_job(
                learning.coverage_diagnostics, samples, draws, observations, today_d, zone)
            if source_since != (self.forecast_evidence.state or {}).get("source_since"):
                return self._invalidate_source_learning()
            self.profile["learning_coverage"] = coverage
            report = self.learner.update(observations, today_d, zone, volume_known)
            # Timestamp at actual completion; never backdate a replay into a forecast.
            entity = self.tank_entity()
            source_now = self._forecast_source(entity)
            epoch_now = (self.forecast_evidence.state or {}).get("generation")
            recorded = False
            if source_at_cutoff == source_now and epoch_at_cutoff is not None and epoch_at_cutoff == epoch_now:
                evidence_report = {**report, "observation_cutoff": now,
                                   "prospective_pair": self.learner.replay.next_pair,
                                   "prospective_adaptive_pair": self.learner.replay.next_adaptive_pair,
                                   "policy_outcomes": self.follow.policy_outcomes(dt_.observed_reheats(samples, since, now, all_events=True)),
                                   "pair_labels": forecast_evidence.eligible_labels(observations, draws, now, zone)}
                recorded = await self._observe_forecast_source(time.time(), entity, evidence_report, observations,
                                                           expected_binding=(source_at_cutoff, epoch_at_cutoff))
            else:
                await self._observe_forecast_source(time.time(), entity)
            if source_since != (self.forecast_evidence.state or {}).get("source_since"):
                return self._invalidate_source_learning()
            proof = self.forecast_evidence.state or {}
            if (recorded and report["adaptive"] and source_at_cutoff is not None
                    and proof.get("source") == source_at_cutoff and proof.get("generation") == epoch_at_cutoff
                    and self._forecast_source(self.tank_entity()) == source_at_cutoff
                    and not self.forecast_evidence.dirty and not self.forecast_evidence.startup_unresolved
                    and forecast_evidence.summarize(proof, as_of=now)["adaptive_promotion_ready"] is True):
                self.profile["adaptive_reserve_kwh"] = report["reserve_kwh"]
            bounds = [dprof._day_bounds(today_d - timedelta(days=i), zone)[0] for i in (14, 7, 0)]
            continuous = all(today_d - timedelta(days=i) in observations for i in range(1, 15))
            self.meter_change = None
            if continuous:
                try:
                    self.meter_change = await ds.meter_change(self._conn(), *bounds)
                except DB_ERRORS as err:
                    _LOGGER.debug("DHW meter comparison unavailable: %s", err)
        else:
            self.learner = learning.Learner()
            await self._observe_forecast_source(time.time(), None)
            self.meter_change = None
        advice = await self.async_advise(now, samples)
        if source_since != (self.forecast_evidence.state or {}).get("source_since"):
            return self._invalidate_source_learning()
        if ("adaptive_reserve_kwh" in self.profile and (self._forecast_source(self.tank_entity()) != source_at_cutoff
                or (self.forecast_evidence.state or {}).get("generation") != epoch_at_cutoff)):
            self.profile.pop("adaptive_reserve_kwh", None)
            self.follow.days.clear()
        self.advice = advice
        self.profile_ts = now
        if volume_known:
            # Optional research must not delay the durable incumbent forecast
            # or prevent incumbent advice if an executor worker fails.
            target_profile = self.profile
            research_source = self._forecast_source(self.tank_entity())
            research_epoch = (self.forecast_evidence.state or {}).get("generation")
            # The worker must describe the original snapshot, not a route or
            # journal generation that changed during incumbent advice/evidence.
            if research_source != source_at_cutoff or research_epoch != epoch_at_cutoff:
                return self.profile
            try:
                research = await self.hass.async_add_executor_job(
                    learning.window_shadow, {day: list(events) for day, events in observations.items()},
                    today_d, zone)
            except Exception as err:  # pylint: disable=broad-exception-caught
                _LOGGER.debug("DHW shadow research unavailable: %s", type(err).__name__)
                research = {"mode": "comparison_only", "status": "unavailable"}
            try:
                research["midnight"] = await self.hass.async_add_executor_job(
                    learning.midnight_shadow, tuple(samples), tuple(dict(draw) for draw in draws),
                    {day: list(events) for day, events in observations.items()}, today_d, zone, now)
            except Exception as err:  # pylint: disable=broad-exception-caught
                _LOGGER.debug("DHW midnight research unavailable: %s", type(err).__name__)
                research["midnight"] = {"mode": "comparison_only", "status": "unavailable"}
            if self.profile is not target_profile:
                return self.profile
            if source_since != (self.forecast_evidence.state or {}).get("source_since"):
                return self._invalidate_source_learning()
            if (research_source == self._forecast_source(self.tank_entity())
                    and research_epoch == (self.forecast_evidence.state or {}).get("generation")):
                target_profile["research_shadow"] = research
        return self.profile

    def setpoint(self) -> tuple[float | None, str | None]:
        """#651 ph3: the tank setpoint: ESPAltherma, else the Onecta water
        heater, else the highest temperature a reheat reached."""
        attrs = getattr(getattr(self.coordinator, "data", None), "attrs", None) or {}
        v = _num(attrs.get(ATTR_DHW_SETPOINT))
        if v is not None:
            return v, "espaltherma"
        eid = self._onecta_entity()
        st = self.hass.states.get(eid) if eid else None
        v = _num(st.attributes.get("temperature")) if st is not None and st.state not in ("unknown", "unavailable") else None
        if v is not None:
            return v, "onecta"
        v = _num((getattr(self.coordinator, "dhw_usage", None) or {}).get("hp_max_tank_c"))
        return (v, "observed") if v is not None else (None, None)

    def fresh_setpoint(self, now: float) -> tuple[float | None, str | None]:
        """Current independently read normal target for native mode boosts only.

        Cached canonical attributes and the highest observed reheat cannot prove
        the current normal target. Prefer the selected local pump report, then
        a discrete unit reading bound to its tank, then the bound Onecta tank.
        """
        c = self.coordinator
        snap = getattr(c, "data", None)
        ids = getattr(snap, "source_entity_ids", ()) or ()
        sampled = _num(getattr(snap, "last_sample_ts", None))

        def current(entity: str | None) -> State | None:
            state = self.hass.states.get(entity) if entity else None
            if (state is None or state.state in ("unknown", "unavailable")
                    or any(state.attributes.get(k) for k in ("retained", "assumed_state", "restored"))):
                return None
            reported = latest_source_report(self.hass.states, (state.entity_id,))
            return state if reported > 0 and 0 <= now - reported <= END_SAMPLE_MAX_AGE_S else None

        source = getattr(c, "source_entity", None)
        if source and ids == (source,) and sampled is not None and 0 <= now - sampled <= END_SAMPLE_MAX_AGE_S:
            state = current(source)
            if state is not None and (value := _num(state.attributes.get(ATTR_DHW_SETPOINT))) is not None:
                return value, "espaltherma"

        # A registered, unique ESPAltherma v2 unit sensor on the selected
        # tank device can represent the normal target even if the snapshot's
        # canonical attribute was missing or supplemented from an older source.
        tank = self.tank_entity()
        for entity, attribute in (_tank_setpoint_sources(self.hass, tank, tank) if tank else {}).items():
            if attribute is not None or (state := current(entity)) is None:
                continue
            value = temperature_to_celsius(state.state, state.attributes.get("unit_of_measurement"))
            if value is not None:
                return value, "espaltherma"

        state = current(self._onecta_entity())
        if state is not None:
            unit = state.attributes.get("temperature_unit", self.hass.config.units.temperature_unit)
            value = temperature_to_celsius(state.attributes.get("temperature"), unit)
            if value is not None:
                return value, "onecta"
        return None, None

    def boost_now(self, now: float, attrs: Mapping[str, Any], defrost: bool) -> dict[str, Any]:
        """#642 PR 2: is the planned boost due now (live, for the blueprint)."""
        sched = getattr(self.coordinator, "dhw_schedule", None) or {}
        planned = sched.get("boost_plan")
        target = _num(((planned or {}).get("boost") or {}).get("target_c")) if isinstance(planned, Mapping) else None
        out = dboost.decide(planned, now=now, tank_c=dhw_tank_temp_from_attrs(dict(attrs)),
                            setpoint_c=target if target is not None else _num((self.advice or {}).get("setpoint_c")),
                            defrost=defrost)
        out["target_c"] = target                 # beta.2: heat to the plan's temperature
        return out

    def move_now(self, now: float, attrs: Mapping[str, Any], defrost: bool,
                 held: Mapping[str, Any] | None) -> dict[str, Any]:
        """beta.2: move the reheat in the Onecta schedule, or put it back
        (live, for the blueprint), and the temperature to heat to while the
        moved reheat runs. ``held`` is the control registry."""
        sched = getattr(self.coordinator, "dhw_schedule", None) or {}
        plan = sched.get("move_plan") or {}
        boost = plan.get("boost") if isinstance(plan.get("boost"), Mapping) else None
        cur = sched.get("current") or {}
        es = dmove.entity_schedules(self.schedule_raw)
        row = (held or {}).get(dmove.key(es[0])) if es else None
        if boost and row is None and (cur.get("enabled") is not True or not self.schedule_current()):
            boost = None
        day_start = None
        if boost:
            local = dt_util.as_local(dt_util.utc_from_timestamp(float(boost["reheat_ts"])))
            day_start = dt_util.start_of_local_day(local).timestamp()
        out = dmove.decide(now=now, raw=self.schedule_raw, read_ts=self.schedule_ts or None,
                           mode=cur.get("mode"), sched_id=cur.get("id"), boost=boost, day_start=day_start,
                           held=row, zone=str(dt_util.get_default_time_zone()))
        # while the moved reheat runs: heat to the temperature planned with it (slot, tank hot, defrost)
        mv = out["move"] or {}
        tb = None
        if out["active"] and mv.get("start_ts") is not None:
            start = float(mv["start_ts"])
            tb = {"start_ts": start, "end_ts": start + float(mv.get("minutes") or dboost.BOOST_MIN) * 60.0,
                  "target_c": mv.get("target_c")}
        live = dboost.decide({"boost": tb} if tb else None, now=now,
                             tank_c=dhw_tank_temp_from_attrs(dict(attrs)),
                             setpoint_c=_num((tb or {}).get("target_c")), defrost=defrost)
        out["temp"] = {"want": bool(live["want"] and out["active"]), "reason": live["reason"],
                       "target_c": (tb or {}).get("target_c")}
        out["plan"] = {k: boost.get(k) for k in ("start", "reheat", "weekday", "saving_kwh", "target_c", "text",
                                                  "start_ts", "reheat_ts")} | {"quiet": plan.get("quiet") is True} if boost else None
        out["plan_reason"] = plan.get("reason")
        return out

    def _original_raw(self, raw: Any) -> Any:
        """The schedule response with a moved mode replaced by the original
        Daikin Cycle ML keeps for it, so a move is never planned on itself."""
        es = dmove.entity_schedules(raw)
        held = (getattr(getattr(self.coordinator, "control", None), "state", None) or {}).get("held") or {}
        row = held.get(dmove.key(es[0])) if es else None
        orig = (row or {}).get("normal")
        sched = orig.get("schedules") if isinstance(orig, Mapping) else None
        if es is None or not isinstance(sched, Mapping):
            return raw
        return {es[0]: {"schedules": {**es[1], **sched}}}

    def move_due_soon(self, now: float) -> bool:
        """A planned move starts within the next hour and the last schedule
        read is too old to write from: read Onecta again first."""
        b = ((getattr(self.coordinator, "dhw_schedule", None) or {}).get("move_plan") or {}).get("boost")
        later = (self._window or {}).get("later_block")
        if later and dmove.WRITE_BEFORE_S < later["reheat_ts"] - now <= 3600:
            return bool(now - self.schedule_ts > dmove.FRESH_S / 2)
        if not isinstance(b, Mapping):
            return False
        lead = float(b["start_ts"]) - now
        return dmove.WRITE_BEFORE_S < lead <= 3600.0 and now - self.schedule_ts > dmove.FRESH_S / 2

    async def async_advise(self, now: float, samples: list[tuple[float, float, int]]) -> dict[str, Any]:
        """#651 phase 3: the tank temperature the pattern needs (advice only)."""
        self._advised_with = self._advice_inputs()
        samples = [row for row in samples if row[0] <= now]
        runs = await ds.dhw_cycles(self._conn(), now - RUNS_DAYS * 86400, until=now)
        # Storage returns samples ordered by timestamp. Never fit a run's COP
        # to an earlier run's or a stale tank temperature after a reporting gap.
        for r in runs:
            end = float(r["end_ts"])
            j = bisect_right(samples, end, key=lambda row: row[0]) - 1
            oldest = max(float(r["start_ts"]), end - END_SAMPLE_MAX_AGE_S)
            r["tank_end_c"] = samples[j][1] if j >= 0 and samples[j][0] >= oldest else None
        cops = [(float(r["cop"]), float(r.get("kwh") or 0.1)) for r in runs if r.get("cop") and 0.8 < r["cop"] < 8.0]
        cop = sum(c * w for c, w in cops) / sum(w for _, w in cops) if cops else None
        per_k, basis = dadv.cop_slope(runs)
        sched = getattr(self.coordinator, "dhw_schedule", None) or {}
        reheats: dict[str, list[int]] = {}
        for it in sched.get("reheats") or []:
            reheats.setdefault(str(it["weekday"]), []).append(int(it["time_s"]))
        # A disinfection can supplement an ordinary schedule, but it does not
        # establish when the tank normally reheats. Keep its provenance even
        # when there is no regular schedule to use for advice.
        fixed_reheats = dadv.disinfection_reheats(sched.get("legionella"), runs, _local_weekday_s)
        disinfection = dadv.with_disinfection(reheats, fixed_reheats) if reheats else fixed_reheats
        last = next((ts for ts, _t, f in reversed(samples) if f & dt_.HEATING), None)
        sp, src = self.setpoint()
        res = dadv.advise(self.profile or {}, litres=litres_of(self.coordinator), setpoint_c=sp,
                          loss=getattr(self.coordinator, "dhw_usage", None) or {}, reheats=reheats,
                          last_reheat_s=_sec_of_day(last) if last is not None else None, cop=cop,
                          cop_per_k=per_k, price=_price(self.hass, self.coordinator), disinfection=fixed_reheats,
                          stock=dhw_stock.of(litres_of(self.coordinator), self.stock))
        res.update({"as_of": now, "reheats": sched.get("reheats"), "disinfection": disinfection, "setpoint_source": src,
                    "cop": round(cop, 2) if cop else None, "cop_per_k": per_k,
                    "cop_basis": basis, "text": dadv.text(res, str(self.hass.config.language or "en")[:2])})
        return res

    def _forecast_rows(self) -> list[dict[str, Any]]:
        return (getattr(self.coordinator, "_weather", None) or {}).get("rows") or []

    def _advice_inputs(self) -> tuple[Any, ...]:
        """What the setpoint advice takes from the schedule."""
        sched = getattr(self.coordinator, "dhw_schedule", None) or {}
        leg = sched.get("legionella") or {}
        return sched.get("reheats"), leg.get("status"), leg.get("scheduled"), leg.get("last_hot_ts")

    async def _readvise(self, now: float) -> None:
        """#1526: at startup the pattern is learned before Onecta answers. Advice
        made without the schedule, or with another one, is worked out again now
        instead of at the next relearn (6 h)."""
        if self.advice is None or self._advised_with == self._advice_inputs():
            return
        since = now - dprof.WEEKS * WEEK_S
        source_since = (self.forecast_evidence.state or {}).get("source_since")
        if isinstance(source_since, (int, float)) and math.isfinite(source_since):
            since = max(since, math.ceil(source_since))
        self.advice = await self.async_advise(now, await ds.fetch(self._conn(), since, until=now))
        self.refresh(now)

    def _retire_interval(self) -> asyncio.Future[list[Any]]:
        """Stop admission and cancel only this usage's already-dispatched callbacks."""
        self._interval_stopping = True
        if self._interval_unsub is not None:
            self._interval_unsub()
            self._interval_unsub = None
        if self._interval_drain is None:
            pending = list(self._interval_tasks)
            for task in pending:
                if not task.cancelling():
                    task.cancel()
            self._interval_drain = asyncio.gather(*pending, return_exceptions=True)
        return self._interval_drain

    def stop(self) -> None:
        """HA unload callback; idempotent after the awaited entry stop."""
        self._retire_interval()
        self.target_change.close()
        self.follow.close()

    async def async_stop_interval(self) -> None:
        """Drain cancellation cleanup before the per-entry database closes."""
        # Keep the same drain if the unload caller itself is cancelled.
        await asyncio.shield(self._retire_interval())
        self.stop()

    async def _on_interval(self, _now: Any = None) -> None:
        if self._interval_stopping:
            return
        task = asyncio.current_task()
        assert task is not None
        self._interval_tasks.add(task)
        try:
            await self._process_interval()
        finally:
            self._interval_tasks.discard(task)

    async def _process_interval(self) -> None:
        try:
            await self.async_sample()
            # A missing reading cannot clear a previous storage hold.
            sample_failed = bool(self._pending_samples)
        except DatabaseClosed:
            return
        except ds.SampleBusy as err:
            sample_failed = True
            _LOGGER.warning("Tank write delayed, %d minute(s) queued for retry: %s", len(self._pending_samples), err)
        except DB_ERRORS as err:
            sample_failed = True
            _LOGGER.warning("hot-water tank sample not stored: %s", err)
        try:
            now = time.time()
            await self.room.async_update(self._conn(), now)
            await self.keep_off(now)
            # Keep request bookkeeping alive, but do not grant any new
            # start permission or refresh the plan after a storage failure.
            await self.one_off.async_tick(now, allow_start=not sample_failed)
            await self.week.once.async_tick(now)
            if sample_failed:
                return
            await self.follow.async_tick(now)
            if now < self._runs_ts or now - self._runs_ts >= RUNS_EVERY_S:
                await self._load_runs(now)
                self.refresh(now)
            if await self.sources.async_update(now, dt_util.start_of_local_day().timestamp()):
                self.refresh(now)
            if (await self.repair.async_run(now) or await self._maybe_backfill(now)
                    or await self.prefill.async_run(now)):
                self.cache = await ds.fetch(self._conn(), now - WEEK_S, until=now)
                await self.async_learn(now)
                self.refresh(now)
            if (time.time() < self.schedule_ts or time.time() - self.schedule_ts >= SCHEDULE_EVERY_S or self.move_due_soon(time.time())
                    or best_in.due(self.hass, self.coordinator, self.schedule_ts)
                    or (self._judged_without_forecast and self._forecast_rows())
                    or await self._schedule_changed()):
                await self.async_judge_schedule()
                await self._readvise(time.time())
            if time.time() < self.profile_ts or time.time() - self.profile_ts >= PROFILE_EVERY_S or _day_of(now) != _day_of(self.profile_ts):
                await self.async_learn()
                self.refresh(time.time())
        except DatabaseClosed:
            _LOGGER.debug("hot-water processing stops: the integration unloads")
        except DB_ERRORS as err:
            _LOGGER.warning("hot-water scheduled processing could not finish: %s", err)

    def _holiday(self, today: date) -> bool:
        """Match both Onecta dates on one management point of the bound device."""
        if self.hass is None:
            return False
        from homeassistant.helpers import device_registry as dr  # pylint: disable=import-outside-toplevel
        from homeassistant.helpers import entity_registry as er  # pylint: disable=import-outside-toplevel
        registry = er.async_get(self.hass)
        entity = self._onecta_entity()
        tank = registry.async_get(entity) if entity else None
        if not tank or not tank.device_id:
            return False
        periods: dict[str, dict[str, date]] = {}
        # Onecta registers the tank as a child and the single climate zone
        # on its gateway. Never search unrelated gateways in the account.
        device = dr.async_get(self.hass).async_get(tank.device_id)
        entries = list(er.async_entries_for_device(registry, tank.device_id))
        if gateway := getattr(device, "via_device_id", None):
            entries.extend(er.async_entries_for_device(registry, gateway))
        for entry in entries:
            if entry.platform != ONECTA or entry.domain != "sensor" or entry.config_entry_id != tank.config_entry_id:
                continue
            point, _, field = entry.unique_id.rpartition("_holiday_")
            if point and field in ("start_date", "end_date") and (state := self.hass.states.get(entry.entity_id)):
                if (day := dt_util.parse_date(state.state)) is not None:
                    periods.setdefault(point, {})[field] = day
        return any(pair["start_date"] <= today <= pair["end_date"] for pair in periods.values() if len(pair) == 2)

    def _onecta_entity(self) -> str | None:
        from homeassistant.helpers import entity_registry as er  # pylint: disable=import-outside-toplevel
        ids = [e.entity_id for e in er.async_get(self.hass).entities.values()
               if e.platform == ONECTA and e.domain == "water_heater"]
        return _bound_entity(self.hass, self.coordinator, ids, allow_separate_device=True)

    def water_off(self, now: float) -> bool | None:
        """#2030: whether hot water is switched off on the heat pump. True and False are confirmed, None is not known.

        Off stays off until Onecta itself reports on again: a silent, restored or retained value confirms nothing."""
        entity = self._onecta_entity() if self.hass is not None else None
        state = self.hass.states.get(entity) if entity else None
        known = state is not None and trusted(state) and is_current(self.hass, state, now)
        if known and state is not None and state.state == "off":
            self._off = entity          # also when someone switched it off in Home Assistant a moment ago
        elif known and state is not None and not (
                (state.context.user_id or state.context.parent_id)
                and state.last_reported.timestamp() - state.last_updated.timestamp() < ONECTA_SETTLE_S):
            self._off = None
            return False
        return True if entity and self._off == entity else None

    async def load_off(self) -> None:
        self._off = self._off_saved = (await self.coordinator.db.async_get_model_state(OFF_KEY) or {}).get("entity")

    async def keep_off(self, now: float) -> None:
        """A restart while Onecta is away must not forget that hot water was switched off."""
        self.water_off(now)
        async with self._off_save_lock:
            # At most one catch-up write for a reading that arrived during the
            # first save. Continued changes are reconciled on the next tick.
            for _ in range(2):
                value = self._off
                if value == self._off_saved and not self._off_save_uncertain:
                    break
                # Acknowledge only what was committed. Retry an ambiguous
                # failure/cancellation even if the value changes back.
                self._off_save_uncertain = True
                await self.coordinator.db.async_set_model_state(OFF_KEY, {"entity": value})
                self._off_saved = value
                self._off_save_uncertain = False

    def _selected_schedule(self) -> str | None:
        """Read only the Onecta schedule select paired to this tank management point."""
        from homeassistant.helpers import entity_registry as er  # pylint: disable=import-outside-toplevel
        registry = er.async_get(self.hass)
        entity = self._onecta_entity()
        tank = registry.async_get(entity) if entity else None
        if not tank or not tank.device_id or not tank.config_entry_id:
            return None
        selector = registry.async_get_entity_id("select", ONECTA, tank.unique_id + "_schedule")
        row = registry.async_get(selector) if selector else None
        if not row:
            return None
        state = self.hass.states.get(row.entity_id)
        if (row.device_id != tank.device_id or row.config_entry_id != tank.config_entry_id
                or row.disabled_by or not state or state.state in ("unknown", "off", "unavailable")
                or state.attributes.get("restored")):
            return ""
        return str(state.state)

    def schedule_current(self) -> bool:
        """Check the live selector again at dispatch, even between sample ticks."""
        return (not self._schedule_lock.locked() and self._selection != ""
                and self._selection == self._selected_schedule())

    def _active_schedule(self, parsed: dict[str, Any] | None) -> str | None:
        """Resolve unwrapped schedules without granting control to the first list item."""
        selection = self._selected_schedule()
        modes = [mode for mode in (parsed or {}).values() if mode["schedules"]]
        if len(modes) > 1:
            # Unknown selection blocks moves but does not prove a cancellation.
            for mode in modes:
                mode.update(enabled=False, selection_unverified=True)
        elif modes:
            mode = modes[0]
            matches = [s for s in mode["schedules"] if s["name"] == selection]
            if selection and len(matches) == 1 and mode["current"] in (None, matches[0]["id"]):
                mode.update(current=matches[0]["id"], enabled=mode["enabled"] is not False)
            elif selection is not None or not any(s["id"] == mode["current"] for s in mode["schedules"]):
                mode.update(enabled=False, selection_unverified=True)
        return selection

    def _current_schedule(self, actual: dict[str, Any] | None) -> dict[str, Any] | None:
        """Preserve the distinction between an explicit off and an ambiguous selector."""
        self._active_schedule(actual)
        active = dsch.current(actual)
        if active and any(row.get("selection_unverified") for row in (actual or {}).values()):
            active["selection_unverified"] = True
        return active

    async def _read_onecta(self) -> Any:
        """#642: the Onecta schedules of the hot-water tank, or None."""
        if not self.hass.services.has_service(ONECTA, "get_schedule_data"):
            return None
        from homeassistant.exceptions import HomeAssistantError  # pylint: disable=import-outside-toplevel
        ent = self._onecta_entity()
        st = self.hass.states.get(ent) if ent else None
        if ent is None or st is None or st.state in ("unknown", "unavailable"):
            return None
        try:
            raw = await self.hass.services.async_call(
                ONECTA, "get_schedule_data", {"entity_id": ent}, blocking=True, return_response=True)
        except (HomeAssistantError, ValueError) as err:
            self.schedule_error = str(err)[:160] or type(err).__name__
            return None
        # Never pass another tank through to the parser, planner or move target.
        body = raw.get(ent) if isinstance(raw, Mapping) else None
        if isinstance(body, Mapping):
            self.schedule_error = None
        return {ent: body} if isinstance(body, Mapping) else None

    async def _schedule_changed(self) -> bool:
        """#1630: someone changed the schedule, for example in the Onecta app.

        Onecta's own copy is read, which costs no request at Daikin. No answer is no change."""
        raw = await self._read_onecta()
        return raw is not None and (raw != self.schedule_raw or self._selection != self._selected_schedule())

    async def async_judge_schedule(self, now: float | None = None) -> dict[str, Any]:
        """#642 PR 1: the reheats (Onecta schedule, else learned from the
        runs) judged by the forecast and the hot-water COP; advice only."""
        now = time.time() if now is None else now
        async with self._schedule_lock:
            return await self._judge_snapshot(now)

    async def _log_move(self, move: Mapping[str, Any], now: float) -> dict[str, Any]:
        """#1921: keep what the best start gives against the usual one."""
        db = self.coordinator.db
        if self.move_log is None:
            saved = await db.async_get_model_state(move_log.KEY)
            self.move_log = saved if isinstance(saved, dict) else {}
        log = move_log.update(self.move_log, move.get("compare"), self.moved, now)
        if log != self.move_log:
            await db.async_set_model_state(move_log.KEY, log)
            self.move_log = log
        return move_log.summary(log, now)

    async def _judge_snapshot(self, now: float) -> dict[str, Any]:
        from .plan_builder import export_price  # pylint: disable=import-outside-toplevel
        raw = await self._read_onecta()
        parsed = dsch.parse_onecta(self._original_raw(raw))   # beta.2: plan from the original
        runs = await ds.dhw_cycles(self._conn(), now - RUNS_DAYS * 86400, until=now)
        selection = self._active_schedule(parsed)
        items = dsch.reheats(parsed)
        if not items:
            items = dsch.pattern(runs, lambda ts: dt_util.as_local(dt_util.utc_from_timestamp(ts)).weekday(),
                                 _sec_of_day, zone=dt_util.get_default_time_zone())
        local_date = dt_util.as_local(dt_util.utc_from_timestamp(now)).date()
        today = dt_util.start_of_local_day(local_date)
        tomorrow = dt_util.start_of_local_day(local_date + timedelta(days=1))
        wd = dsch.WEEKDAYS[tomorrow.weekday()]
        next_day = list({it["time_s"]: it for it in items if it["weekday"] in (wd, "daily")}.values())
        model = dsch.cop_model(runs)
        # Lower quartile of observed sustained output. Exclude heater-assisted runs.
        powers = sorted(r["kwh"] * 3600 / (r["end_ts"] - r["start_ts"]) for r in runs
                        if r.get("compressor_only") and r["kwh"] and r["kwh"] > 0
                        and r["end_ts"] - r["start_ts"] >= 1200)
        learned_kw = powers[len(powers) // 4] if len(powers) >= 5 else None
        heat = [float(r["kwh"]) for r in runs if r.get("kwh")]
        rows = self._forecast_rows()
        self._judged_without_forecast = not rows
        kwh_heat = sum(heat) / len(heat) if heat else 2.0
        lang = str(self.hass.config.language or "en")[:2]
        zone = dt_util.get_default_time_zone()
        judged = dsch.judge(next_day, day_start=tomorrow.timestamp(), t_at=lambda ts: wf.t_at(rows, ts),
                            model=model, kwh_heat=kwh_heat, lang=lang, zone=zone)
        # #642 PR 2: the boost before the next reheats (boost-only blueprint)
        days = [(today.timestamp(), dsch.WEEKDAYS[today.weekday()]), (tomorrow.timestamp(), wd)]
        use = getattr(self.coordinator, "dhw_usage", None) or {}
        hp_max = _num(use.get("hp_max_tank_c"))
        sp_c, loss = self.setpoint()[0], _num(use.get("standing_loss_k_per_h"))
        max_c = min(hp_max, MAX_TANK_C) if hp_max is not None else MAX_TANK_C
        boost = dboost.plan(items, days=days, now=now, t_at=lambda ts: wf.t_at(rows, ts), model=model,
                            kwh_heat=kwh_heat, lang=lang, setpoint_c=sp_c, loss_k_per_h=loss, max_c=max_c, zone=zone)
        # beta.2: move mode, the reheat itself moves (one run); needs the Onecta schedule
        if parsed and dsch.reheats(parsed):
            original = dmove.entity_schedules(self._original_raw(raw))
            cur = dsch.current(parsed) or {}
            kwh_k = dadv.kwh_per_k(use["litres"]) if use.get("litres") else 0.0
            own, export = best_in.solar(self.coordinator, now)
            tank_c, seen = self._tank_measurement()
            tank = ({"tank_c": tank_c, "target_c": sp_c, "kwh_k": kwh_k} if kwh_k and tank_c is not None
                    and sp_c is not None and seen is not None and 0 <= now - seen <= comfort.FRESH_S else None)
            move = best.plan(
                items, days=days, now=now, t_at=lambda ts: wf.t_at(rows, ts), model=model, kwh_heat=kwh_heat,
                tank=tank, kw=learned_kw,
                missing=dhw_stock.of(use["litres"], use.get("stock")).missing(tank_c, sp_c)
                if tank is not None and tank_c is not None and sp_c is not None else None,
                solar=own, export=export, price=best_in.price(self.coordinator, now),
                export_rate=_num(export_price(self.hass, self.coordinator)),
                draws=(comfort._draws(now, now + 2 * 86400, zone, self.profile or {}) or ([], 0))[0],
                fits=lambda day, a, b: original is not None and dmove.moved(
                    original[1], mode=str(cur.get("mode")), sched_id=str(cur.get("id")), weekday=day,
                    from_s=a, to_s=b)[0] is not None,
                loss_kw=kwh_k * (loss or 0.0), setpoint_c=sp_c, loss_k_per_h=loss, max_c=max_c, lang=lang,
                currency=str(self.hass.config.currency or ""), zone=zone, moved=self.moved,
                priced=price_source(self.coordinator) is not None,
                wish=partial(emhass_loop.tank_start, self.coordinator, now),
                room_advice=partial(dhw_room_advice.recommend, room=self.room.result,
                                    night=getattr(self.coordinator, "room_night", None), zone=zone,
                                    hygiene=dhw_target.hygiene_schedule(self.hass, self.coordinator, now, self.tank_entity()),
                                    pick=best._pick))
        else:
            move = {"boost": None, "reason": "no_onecta", "next_reheat": None, "compare": None}
        if (span := _later(move)) is not None:
            # #1612: with a low tank a run is postponed only if no use is expected before the later run is done.
            move["quiet"] = comfort.quiet(*span, dt_util.get_default_time_zone(), self.profile or {})
            if (use.get("comfort_plan") or {}).get("status") == "low" and self._original_raw(raw) is raw:
                move["wait"] = "no_use" if move["quiet"] else "tank_low"      # #1610: what Smart hot water will do
        moves = await self._log_move(move, now)
        actual = dsch.parse_onecta(raw)
        actual_current = self._current_schedule(actual)
        out = {"source": "schedule" if parsed and dsch.reheats(parsed) else ("runs" if items else None),
               "reheats": items, "next_day": judged, "cop_model": model, "cop_check": dsch.cop_check(runs), "learned_kw": learned_kw,
               "heat_kwh": round(kwh_heat, 2) if heat else None,
               "learned_cop": dsch.cop_model([r for r in runs if r.get("compressor_only")]),
               "current": actual_current,   # beta.2: as Onecta has it now
               "reason": None if judged else ("no_reheats" if not next_day else
                                              "few_runs" if model is None else "no_forecast"),
               "advice": next((r["advice"] for r in judged if r["advice"]), None),
               "error": self.schedule_error, "ts": now, "boost_plan": boost, "move_plan": move, "move_log": moves,
               "legionella": dsch.legionella(await ds.last_at_or_above(self._conn(), dsch.LEGIONELLA_C, until=now),
                                             (await ds.stats(self._conn()))["first_ts"], now,
                                             dhw_target.hygiene_fields(self.hass, self.coordinator, self.tank_entity()))}
        # No await between publishing the response, its age and the matching plan.
        self.schedule_raw, self.schedule_ts, self._selection = raw, now, selection
        changed = _times(getattr(self.coordinator, "dhw_schedule", None)) != _times(out)
        self.coordinator.dhw_schedule = out
        if changed and callable(hint := getattr(self.coordinator, "plan_hint", None)):
            hint()              # #1608: the plan made before this, for example at a start, does not know these times
        # The schedule changed, not the sampled tank statistics. Refresh the
        # preview without replacing the observations used by the setpoint model.
        usage = self.coordinator.dhw_usage or {}
        self.coordinator.dhw_usage = {**usage, "comfort_plan": self._comfort(now, usage), "week_plan": self.week.public()}
        self._refresh_window(now)
        return out


def _times(sched: Mapping[str, Any] | None) -> tuple[Any, ...]:
    """What the day plan takes from a schedule: the reheats and the best start."""
    found = sched or {}
    compare = (found.get("move_plan") or {}).get("compare") or {}
    return (found.get("source"), found.get("reheats"), compare.get("usual_ts"), compare.get("best_ts"),
            (found.get("move_plan") or {}).get("wait"))


def _later(move: Mapping[str, Any]) -> tuple[float, float] | None:
    """From the usual start until a later best run has heated the tank. None when later is not better."""
    compare = move.get("compare") or {}
    if not compare or compare["best_ts"] <= compare["usual_ts"]:
        return None
    return compare["usual_ts"], compare["best_ts"] + 60.0 * compare["minutes"]


def _num(v: Any) -> float | None:
    if isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError, OverflowError):
        return None
    return x if math.isfinite(x) else None      # #1637: "nan" / "inf" is no reading


def _price(hass: HomeAssistant, coordinator: Any) -> float | None:
    """Import price now: the fixed number or the price entity (#658)."""
    src = price_source(coordinator) or {}
    if src.get("kind") == "fixed":
        return float(src["number"])
    st = hass.states.get(str(src.get("entity") or ""))
    return tariff(src, _num(st.state)) if st is not None else None


def _day_of(ts: float) -> tuple[str, int]:
    loc = dt_util.as_local(dt_util.utc_from_timestamp(ts))
    return loc.date().isoformat(), loc.weekday()


def _local_weekday_s(ts: float) -> tuple[int, int]:
    """Local weekday (Monday 0) and second of the day of a timestamp."""
    t = dt_util.as_local(dt_util.utc_from_timestamp(ts))
    return t.weekday(), t.hour * 3600 + t.minute * 60 + t.second


def _sec_of_day(ts: float) -> int:
    loc = dt_util.as_local(dt_util.utc_from_timestamp(ts))
    return loc.hour * 3600 + loc.minute * 60


async def async_setup_dhw_usage(hass: HomeAssistant, coordinator: Any) -> Callable[[], None] | None:
    """Start the tank series; None without a (real) database."""
    db = getattr(coordinator, "db", None)
    if db is None or not isinstance(getattr(db, "_conn", None), aiosqlite.Connection):
        return None
    usage = DhwUsage(hass, coordinator)
    await usage.async_setup()
    coordinator.dhw_tank = usage
    usage._interval_unsub = async_track_time_interval(hass, usage._on_interval, timedelta(seconds=dt_.STEP_S),
                                                      cancel_on_shutdown=True)
    return usage.stop


async def async_stop_dhw_usage(coordinator: Any) -> None:
    """Stop only a tank sampler actually registered by this entry."""
    usage = getattr(coordinator, "dhw_tank", None)
    if isinstance(usage, DhwUsage):
        await usage.async_stop_interval()


async def diagnostics(coordinator: Any) -> dict[str, Any] | None:
    usage = getattr(coordinator, "dhw_tank", None)
    if not isinstance(usage, DhwUsage):
        return None
    out = dict(getattr(coordinator, "dhw_usage", None) or {})
    out.pop("draws", None)
    prof = out.pop("profile", None) or {}
    out["profile"] = {k: prof.get(k) for k in ("days", "ready", "reason", "away_days")} | {
        "kwh_day": {wd: v["kwh_day"] for wd, v in (prof.get("weekdays") or {}).items()}}
    adv = out.pop("setpoint_advice", None) or {}
    out["setpoint_advice"] = {k: adv.get(k) for k in ("setpoint_c", "setpoint_source", "needed_c", "reason",
                                                       "advice", "late_reheats", "cop", "cop_per_k", "cop_basis")}
    return {"store": await ds.stats(usage._conn()), "backfill": usage.backfill,
            "history_repair": usage.repair.result,                           # #1530
            "history_prefill": usage.prefill.result,                         # #1614
            "migrated_v36": usage.migrated, "litres": litres_of(coordinator), "summary": out,
            "schedule": getattr(coordinator, "dhw_schedule", None),           # #642
            "onecta_schedule_raw": usage.schedule_raw,
            "temperature_validation": await usage.validation_summary()}
