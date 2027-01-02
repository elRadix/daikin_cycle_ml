"""DataUpdateCoordinator for Daikin Cycle ML."""
from __future__ import annotations

from .model_metadata import effective_supply_phases
from . import split_power_display as _split_power

import asyncio
from asyncio import sleep as _report_retry_sleep
import contextlib
import functools
import json
import logging
import math
import sqlite3
import time
import traceback
from collections import deque
from collections.abc import Callable, Coroutine, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass, field, replace
import datetime
from datetime import timedelta
from typing import TYPE_CHECKING, Any, Concatenate, ParamSpec, TypeVar, cast

from homeassistant.const import ATTR_DEVICE_CLASS, ATTR_UNIT_OF_MEASUREMENT, UnitOfPower, UnitOfTemperature
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceNotFound
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import (
    async_call_later,
    async_track_time_change,
    async_track_time_interval,
)
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import PowerConverter, TemperatureConverter

# v1.4.1 BUG-2 / BUG-3: score wiring + threshold.
from .const import (
    ALERT_STORE_KEY,
    ALERT_STORE_SAVE_DELAY,
    ALERT_STORE_VERSION,
    ATTR_3WAY_VALVE,
    DETECTION_CRITICAL_ATTRIBUTES,
    ATTR_BOILER_DHW_DEMAND,
    ATTR_BOILER_OPERATION_DEMAND,
    ATTR_BUH_STEP1,
    ATTR_BUH_STEP2,
    ATTR_DEFROST_OPERATION,
    ATTR_DHW_TANK_TEMP,
    ATTR_FLOW_SENSOR,
    ATTR_INDOOR_AMBIENT_R1T,
    ATTR_INLET_WATER_R4T,
    ATTR_INV_FREQUENCY_RPS,
    ATTR_LEAVING_WATER_AFTER_BUH,
    ATTR_LEAVING_WATER_BEFORE_BUH,
    ATTR_LW_SETPOINT,
    ATTR_OUTDOOR_AIR_R1T,
    ATTR_TARGET_COND_TEMP,
    ATTR_WATER_PUMP_OPERATION,
    BUH_7D_RATIO_THRESHOLD_DEFAULT,
    CONF_DHW_PRESENT,
    CONF_INDIVIDUAL_PREFIX,
    CONF_SOURCE_TYPE,
    COP_CURVE_RECENT_HOURS,
    COP_CURVE_RECENT_MAX_POINTS,
    COP_LOW_MIN_SAMPLES,
    COP_LOW_THRESHOLD,
    COP_ROLLUP_WINDOW_HOURS,
    COP_SENSOR_ENTITY,
    COP_DS_MIN_SAMPLES,
    DETECTOR_PERSIST_S,
    DB_BUSY_MAX_SKIPS,
    REFRESH_TICK_BUDGET_S,
    PERSIST_TICK_BUDGET_S,
    PERSIST_INLINE_GRACE_S,
    COP_DS_WINDOW_S,
    COP_VS_DATASHEET_LOW_PCT,
    DEFAULT_ADAPTIVE_MIN_SAMPLES,
    DEFAULT_ALERT_RETENTION_DAYS,
    DEFAULT_COMFORT_MAX_C,
    DEFAULT_COMFORT_MIN_C,
    DEFAULT_CYCLE_RETENTION_DAYS,
    DEFAULT_DHW_PENDULUM_CPH,
    DEFAULT_INDIVIDUAL_PREFIX,
    DEFAULT_MODEL_STATE_RETENTION_DAYS,
    DEFROST_7D_COUNT_THRESHOLD_DEFAULT,
    DEFROST_BUH_RECOVERY_S,
    DEGRADATION_BASELINE_DAYS,
    DEGRADATION_REFRESH_THROTTLE_S,
    DEGRADATION_WINDOW_DAYS,
    DHW_PRESENT_ALWAYS,
    DHW_PRESENT_AUTO,
    DHW_PRESENT_NEVER,
    DOMAIN,
    ENERGY_ANOMALY_FLOOR_KWH,
    ENERGY_ANOMALY_MIN_DAYS,
    ENERGY_ANOMALY_SIGMA_THRESHOLD,
    ENERGY_DT_CAP_S,
    ENERGY_DT_WARN_S,
    ENERGY_PERSIST_INTERVAL_S,
    GOOD_CYCLE_MIN_SCORE,
    HIGH_CYCLE_RATE_MULTIPLIER,
    KMEANS_STALE_AFTER_DAYS,
    MAX_COP,
    MIN_SAMPLES_FOR_AVG,
    MODE_DHW,
    MODE_HEATING,
    MODEL_BASISPROFIEL,
    ML_V2_RELEARN_MARKER,
    BUILDING_REBUILD_MARKER,
    BUILDING_ROOM_STATS_MARKER,
    CONF_DESIGN_TEMP_C,
    CONF_FLOOR_AREA_M2,
    CONF_REF_INDOOR_C,
    CONF_ROOM_SETPOINT_C,
    CONF_ROOM_SETPOINT_ENTITY,
    CONF_CALC_HEAT_LOSS_W,
    HOME_PROFILE_KEYS,
    CONF_HEATING_SYSTEM,
    CONF_OUTDOOR_SENSOR,
    CONF_WEATHER_ENTITY,
    CONF_LWT_TRIM_FORECAST,
    CONF_ROOM_SOURCE,
    CONF_SCREED_CM,
    CONF_FLOOR_HEATING_AREA_M2,
    REPORTS_BACKFILL_MARKER,
    COP_SAMPLE_INTERVAL_S,
    OFF_RELEARN_MARKER,
    OPTION_DAILY_SUMMARY_LIVE_ENABLED,
    REQUIRED_ATTRIBUTES,
    SOURCE_SENSOR_ENTITY,
    SOURCE_TYPE_AUTO,
    SOURCE_TYPE_INDIVIDUAL,
    SOURCE_TYPE_P1P2,
    CONF_P1P2_MAP,
    CONF_P1P2_PREFIX,
    P1P2_REDETECT_S,
    V2_STATS_HEAT_KEY,
    V2_STATS_KEY,
    V2_STATS_KEY_TYPO,
    SOURCE_TYPE_MONOLITHIC,
    STEADY_RUN_S,
    STOOKLIJN_MIN_CONFIDENCE,
    STOOKLIJN_MIN_SAVINGS_PCT,
    TEST_ALERT_DELTA,
    TRANSIENT_MAX_DURATION_S,
    TRANSIENT_NEAR_MAX_DT_K,
    TRANSIENT_NEAR_MAX_DURATION_S,
    TRANSIENT_NEAR_MIN_RPS,
    UPDATE_INTERVAL_SECONDS,
    tolerant_on,
)
from .control import control_alerts
from . import defrost_capture
from .engine import energy_evidence as _energy_evidence
from .engine import unpaired_energy
from .engine.action_engine import generate_advice
from .engine.anomaly_engine import AnomalyResult, evaluate_behaviour
from .engine.attribute_compat import build_compat_view
from .engine.attribute_reader import missing_required, read
from .engine import buh_runtime_evidence, defrost_limit, hydraulic_evidence
from .engine.cycle_events import pause_for as _pause_for
from .engine.cycle_events import is_run_segment, short_run_key
from .engine import hmax_learning as _hmax_learning
from .engine import hybrid_activity as _hybrid_stats
from .esp_mqtt_frame import individual_frame_report
from .p1p2_mqtt_receipts import exact_phase_reports
from . import p1p2_telemetry_units
from .engine.heat_uptake import HeatUptake
from .engine.lwt_tracking import MAX_GAP_S as LWT_MAX_GAP_S, LwtMotion, TimeMean, settled_at
from .engine import model_profile as _model_profile
from .engine.physics import datasheet_cop_at as _datasheet_cop_at
from .engine.physics import datasheet_not_judged as _datasheet_not_judged
from .engine.alert_texts import resolve_language
from .engine.notify_format import escape_for_parse_mode
from .engine import p1p2 as _p1p2
from .engine import period_reports as _period_reports
from .storage import report_builder as _report_builder
from .storage import report_query as _report_query
from .storage import reports as _report_sources
from .engine.cop_degradation import (
    analyze_degradation,
    analyze_trend,
    build_dirty_hours,
    mark_event_hour,
    trim_event_hours,
)
from .engine import building_day as _building_day
from .engine import thermal_battery as _thermal_battery
from .engine import day_expect as _day_expect
from .engine import day_forecast as _day_forecast
from .engine import weather_forecast as _weather_forecast
from .engine import lwt_trim_forecast as _lwt_trim
from .engine import heat_loss as _heat_loss_engine
from .storage import building_history as _building_history
from .storage import building_query as _building_query
from .engine.cycle_detector import CycleDetector, classify_mode, detect_compressor_on
from .engine.espaltherma_v2.resolver import resolve_attrs
from .engine.model_datasheets import (
    UserDatasheetError,
)
from .engine.model_datasheets import (
    get_datasheet as _get_datasheet,
)
from .engine.model_datasheets import (
    load_bundled as _load_bundled_datasheets,
)
from .engine.model_datasheets import (
    load_defaults as _load_datasheet_defaults,
)
from .engine.model_datasheets import (
    load_user as _load_user_datasheets,
)
from .engine.model_datasheets import (
    merge as _merge_datasheets,
)
from .engine.model_profiles import defaults_for
from .ha_clock import ha_timezone
from .engine.notification_engine import (
    AlertSpec,
    build_status_message,
    evaluate_alerts,
    passes_filters,
)
from .engine.quality_scorer import (
    CURRENT_QUALITY_VERSION, LEGACY_QUALITY_VERSION, rescore_history, score_breakdown, score_cycle,
)
from .engine.timer_health import latest_source_report
from .engine.status_report import KMEANS_ADVICE_BY_REASON  # I2
from .engine.thermal import (
    bivalent_present_from_attrs as _bivalent_present_from_attrs,
)
from .engine.thermal import (
    boiler_active_from_attrs as _boiler_active_from_attrs,
)
from .engine.thermal import (
    boiler_efficiency_cop_from_attrs as _boiler_efficiency_cop_from_attrs,
)
from .engine.thermal import (
    boiler_heat_active_from_attrs as _boiler_heat_active_from_attrs,
)
from .engine.thermal import (
    boiler_signals_trusted as _boiler_signals_trusted,
)
from .engine.thermal import compute_thermal_power_live as _compute_thermal_power_live
from .engine.thermal import dt_supply_input
from .engine.thermal import dhw_tank_temp_from_attrs as _dhw_tank_temp_from_attrs
from .engine.thermal import dt_from_attrs as _dt_from_attrs
from .engine.thermal import flow_reversed as _flow_reversed
from .engine.thermal import flow_from_attrs as _flow_from_attrs
from .engine.thermal import (
    hybrid_mode_from_attrs as _hybrid_mode_from_attrs,
)
from .engine.thermal import (
    rps_from_attrs as _rps_from_attrs,
)
from .engine.thermal import (
    safe_bool,
)
from .engine.thermal import (
    secondary_rps_from_attrs as _secondary_rps_from_attrs,
)
from .ml.adaptive_thresholds import AdaptiveThresholds
from .ml import kmeans_v2
from .ml.behaviour_baseline import BEHAVIOUR_DIMS, ML_VERSION, BehaviourBaseline, behaviour_values
from .ml.features import extract_feature_vector
from .repairs import async_check_repairs, sync_p1p2_raw_repair, sync_source_stale_repair
from .storage.db import VACUUM_MIN_FREE_RATIO, CycleDB
from .storage.store import CycleStore, _is_transient_int
from .temperature_sensor import read_configured_temperature_c, temperature_to_celsius

_LOGGER = logging.getLogger(__name__)

_KMEANS_STALE_THRESHOLD_S = 25 * 3600
_ALERTS_TODAY_MAX = 30  # cap on alert list in sensor attrs
EVENT_HOURS_KEY = "degradation_event_hours"  # #570: hours with a defrost / BUH tick
_ALERT_MESSAGE_MAX = 1200  # alerts_today is not recorded; cards show the whole text


def _clip_message(msg: str, limit: int = _ALERT_MESSAGE_MAX) -> str:
    """The alert text for alerts_today, cut at a line or word end (never in
    the middle of a word) with an ellipsis when it is longer than limit."""
    if len(msg) <= limit:
        return msg
    cut = msg[:limit]
    end = max(cut.rfind("\n"), cut.rfind(" "))
    return (cut[:end] if end > limit // 2 else cut).rstrip() + "\u2026"


def _alert_texts(raw: Any) -> dict[str, str]:
    """The stored texts of an alert per language; empty for older alerts (#1579)."""
    try:
        data = json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k): _clip_message(v) for k, v in data.items() if isinstance(v, str)}


_KMEANS_BACKFILL_DELAY_S = 300


_PERSISTENT_ALERT_CHANNEL = "persistent_notification"
_ALERT_RETRY_DELAYS_S = (60.0, 120.0)
_ALERT_RETRY_LIFETIME_S = 300.0
REPORTS_TODAY_S = 900.0  # #1557: today's report is at most this old when looked at
_ALERT_RETRY_COOLDOWN_S = 900.0


@dataclass(frozen=True)
class _AlertDelivery:
    succeeded: bool = False
    failed: frozenset[str] = frozenset()


@dataclass
class _AlertRetry:
    alert: AlertSpec
    one_shot_key: float | None
    occurred_at: float
    due_at: float
    delivery: _AlertDelivery
    attempts: int = 0


@dataclass
class DataSnapshot:
    """Latest coordinator payload."""

    attrs: dict[str, Any] = field(default_factory=dict)
    state: str = "idle"
    mode: str = "unknown"
    dhw_label_idle: bool = False     # #1628: the unit says "DHW" while a heating run ends
    last_record: dict[str, Any] | None = None
    missing_attrs: list[str] = field(default_factory=list)
    last_sample_ts: float = 0.0
    last_success_ts: float = 0.0
    cycle_start_ts: float = 0.0
    errors: int = 0
    errors_total: int = 0
    anomaly: Any = None
    advice: list[Any] = field(default_factory=list)
    cluster_id: int | None = None
    stooklijn_advies: dict[str, Any] = field(default_factory=dict)
    cop_today: dict[str, Any] = field(default_factory=dict)
    cop_combined_today: dict[str, Any] = field(default_factory=dict)
    cop_hourly_day: dict[str, Any] = field(default_factory=dict)
    cop_hourly_week: dict[str, Any] = field(default_factory=dict)
    cop_hourly_month: dict[str, Any] = field(default_factory=dict)
    cop_curve_recent: dict[str, Any] = field(default_factory=dict)
    spf_state: dict[str, Any] = field(default_factory=dict)
    power_w: float | None = None
    cop: float | None = None
    cop_source: str = "none"
    cop_sensor_report_ts: float = 0.0
    electrical_power_w: float | None = None
    electrical_power_source: str = "none"
    split_power_display: _split_power.SplitPowerDisplay | None = None
    setpoint_oscillating: bool = False
    datasheet: dict[str, Any] | None = None
    datasheet_model: str | None = None
    cop_normalized_a7w35: float | None = None
    cop_vs_datasheet_pct: float | None = None
    cop_datasheet_ref: dict[str, Any] = field(default_factory=dict)
    cop_degradation_status: str = "none"
    cop_degradation_week_pct: float | None = None
    cop_trend_30d: float | None = None
    alerts_today: dict[str, Any] = field(default_factory=dict)
    cop_degradation_detail: dict[str, Any] = field(default_factory=dict)
    cop_trend_detail: dict[str, Any] = field(default_factory=dict)
    # Hybrid (EVLQ) support — issue #218
    boiler_active: bool = False
    boiler_heat_active: bool = False
    boiler_dhw_active: bool = False
    hybrid_mode: str = ""
    is_hybrid: bool = False
    is_bivalent: bool = False
    boiler_efficiency_cop: float | None = None
    inv_freq_secondary: float | None = None
    quality_live: int | None = None
    quality_live_duration_s: float | None = None
    retained_individual: bool = False
    # Presentation only. Never feed these values to sampling or control.
    report_hold: str | None = None
    display_balance: dict[str, Any] = field(default_factory=dict)
    display_meter_w: float | None = None
    display_buh_meter_w: float | None = None
    display_readings: dict[str, tuple[float, float]] = field(default_factory=dict)
    display_quality: int | None = None
    quality_as_of: float | None = None
    source_entity_ids: tuple[str, ...] | None = None
    # Explicit availability of the selected composite source, not a freshness proof.
    hydraulics_source_unavailable: bool = False
    hydraulics_frozen_stop_observed: bool = False
    unavailable_hydraulic_inputs: tuple[str, ...] = ()
    hydraulic_observation: dict[str, Any] = field(default_factory=dict)


# --- FEAT-2: live thermal power helpers ---

def room_setpoint_from_entity(hass: HomeAssistant | None, entity_id: Any) -> float | None:
    """Read the selected room target in Celsius, not the current room value."""
    if not isinstance(entity_id, str) or not entity_id or hass is None:
        return None
    if entity_id.startswith("climate."):
        st = hass.states.get(entity_id)
        if st is None or st.state in (STATE_UNKNOWN, STATE_UNAVAILABLE) or st.attributes.get("restored") is True:
            return None
        # Newer HA states explicitly identify the presentation unit. Legacy
        # states omit it and use the configured display unit.
        unit = st.attributes.get("temperature_unit", hass.config.units.temperature_unit)
        val = temperature_to_celsius(st.attributes.get("temperature"), unit) if unit in ("°C", "°F") else None
    else:
        val = read_configured_temperature_c(hass, entity_id)
    return val if val is not None and 5.0 <= val <= 35.0 else None


def resolve_room_setpoint(hass: Any, options: Any, controller_sp: Any) -> tuple[float | None, str | None]:
    """#613: the room temperature wanted and where it comes from: the
    *Room setpoint* option, an entity or a fixed value (``entity``), else the Daikin room thermostat's
    RT setpoint (``controller``), else the home profile's reference indoor
    temperature (``profile``); (None, None) when none is known."""
    opts = options if isinstance(options, Mapping) else {}
    entity = opts.get(CONF_ROOM_SETPOINT_ENTITY)
    # an unavailable entity never falls back on the fixed value: that could be another target
    own = room_setpoint_from_entity(hass, entity) if entity else _safe_float_opt(opts.get(CONF_ROOM_SETPOINT_C))
    if own is not None and 5.0 <= own <= 35.0:
        return own, "entity"
    for value, src in ((controller_sp, "controller"), (opts.get(CONF_REF_INDOOR_C), "profile")):
        v = _safe_float_opt(value)
        if v is not None and 5.0 <= v <= 35.0:  # also drops NaN
            return v, src
    return None, None


def _stooklijn_room(attrs: Any) -> dict[str, float | None]:
    """Room temperature and room setpoint from the controller's own values."""
    from .engine.thermal import live_temps_from_view
    from .engine.attribute_compat import build_compat_view
    if not isinstance(attrs, dict):
        return {}
    return live_temps_from_view(build_compat_view(attrs))


OVERHEAT_RECENT_D = 3  # #582: an overheated day this recent still steers the curve advice


def _recent_overheat_k(heat_loss: Any, now: float) -> float | None:
    """#582: the largest excess above the comfort maximum on the last days."""
    over = heat_loss.get("overheating") if isinstance(heat_loss, dict) else None
    if not isinstance(over, dict):
        return None
    since = (dt_util.as_local(dt_util.utc_from_timestamp(now)).date()
             - timedelta(days=OVERHEAT_RECENT_D)).isoformat()
    vals = [float(d["excess_k"]) for d in over.get("days") or []
            if isinstance(d, dict) and str(d.get("day") or "") >= since
            and isinstance(d.get("excess_k"), (int, float))]
    return max(vals) if vals else None


def _safe_float_opt(value: Any) -> float | None:
    """Parse any value to float, or None on failure."""
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _configured_adaptive_min_samples(options: Mapping[str, Any]) -> int:
    return int(options.get("adaptive_min_samples", DEFAULT_ADAPTIVE_MIN_SAMPLES))


# #435: units of a cumulative energy meter, never a power reading
ENERGY_UNITS = frozenset({"Wh", "kWh", "MWh", "GJ", "MJ"})


def _normalize_power_w(value: float | None, unit: str | None) -> float | None:
    """Finite watts; legacy unitless templates use watts, not unknown units."""
    if value is None or not math.isfinite(value):
        return None
    if unit is None:
        return value
    if unit not in PowerConverter.VALID_UNITS:
        return None
    watts = PowerConverter.convert(value, unit, UnitOfPower.WATT)
    return watts if math.isfinite(watts) else None




COP_MIN_TICKS: int = 4


def _cop_confidence(count: int) -> str:
    """Statistical confidence from real sample count (v1.12.5 #133).

    Thresholds based on 95% CI of the mean at 300s sample cadence:
      n < 3:   variance undefined, unusable           -> "none"
      n 3-5:   very noisy, CI ~ +/-90-115%            -> "low"
      n 6-11:  usable for trend, CI ~ +/-60-80%       -> "medium"
      n >= 12: robust, CI < +/-57%                    -> "high"

    Rationale: 12 samples at 300s cadence = 1h steady-state. Independent
    samples are the unit of confidence; duration does not change the math.
    """
    if count < 3:
        return "none"
    if count < 6:
        return "low"
    if count < 12:
        return "medium"
    return "high"



def _apply_cop_sanity_gate(
    cop_avg: float | None, count: int | None, *, cycle_id: int | None = None
) -> tuple[float | None, str]:
    """v1.13.0 #129/#124: reject COP statistical/physical artifacts.

    v19 caveat: features.vector_json[11]=0.0 from downstream NULL->0.0
    is NOT a measurement; v19 must recompute from cop_samples.
    """
    n = count or 0
    if n < MIN_SAMPLES_FOR_AVG:
        return None, "none"
    if cop_avg is not None and cop_avg > MAX_COP:
        _LOGGER.info(
            "cop_avg %.2f > MAX_COP %.2f, nulling (cycle %s, n=%d)",
            cop_avg, MAX_COP, cycle_id, n,
        )
        return None, "none"
    return cop_avg, _cop_confidence(n)

def _weighted_mean_stdev(
    w_sum: float, weight_sum: float, sq_w_sum: float
) -> tuple[float | None, float | None]:
    """Return (power-weighted mean, stdev) from accumulator sums."""
    if weight_sum <= 0.0:
        return None, None
    mean = w_sum / weight_sum
    var = (sq_w_sum / weight_sum) - (mean * mean)
    if var < 0.0:
        var = 0.0
    return mean, var ** 0.5

def _classify_transient(record: dict[str, Any]) -> bool:
    """v1.12.0 (#105): startup-transient classifier.

    Rule (mirrors the SQL backfill in async_initialize):
      transient if duration_s < TRANSIENT_MAX_DURATION_S (120s)
      OR (duration_s < TRANSIENT_NEAR_MAX_DURATION_S (300s)
          AND dT_max < TRANSIENT_NEAR_MAX_DT_K (3.0K)
          AND rps_max >= TRANSIENT_NEAR_MIN_RPS (40.0))
    """
    dur = record.get("duration_s")
    if isinstance(dur, (int, float)) and dur < TRANSIENT_MAX_DURATION_S:
        return True
    if isinstance(dur, (int, float)) and dur < TRANSIENT_NEAR_MAX_DURATION_S:
        dt = record.get("dT_max")
        rps = record.get("rps_max")
        if (
            isinstance(dt, (int, float))
            and dt < TRANSIENT_NEAR_MAX_DT_K
            and isinstance(rps, (int, float))
            and rps >= TRANSIENT_NEAR_MIN_RPS
        ):
            return True
    return False


def _wire_dhw_tank_temp(
    record: dict[str, Any], attrs: dict[str, Any],
) -> None:
    """#289: attach DHW tank temp to DHW cycle records.

    Only DHW cycles have a tank. `dhw_tank_temp_from_attrs` returns
    None for missing sensors or disconnected probes (< -20°C). The
    captured temp drives the legionella BUH-penalty exemption in
    score_cycle (waived when mode=='dhw' AND temp >= 60.0).
    """
    if record.get("mode") != "dhw":
        return
    tank = _dhw_tank_temp_from_attrs(attrs)
    if tank is not None:
        record["dhw_tank_temp"] = float(tank)


def _alias_copies(attrs: Mapping[str, Any]) -> frozenset[str]:
    """#423: alias keys the compat view copied from their canonical label.

    An alias that is the real source key (prod-1 mono: "R1T-Outdoor air
    temp.") is kept; only the copy next to its canonical value is dropped.
    """
    from .engine.attribute_compat import ALIAS_GROUPS  # noqa: PLC0415

    out: set[str] = set()
    for canonical, aliases in ALIAS_GROUPS.items():
        if canonical not in attrs:
            continue
        for alias in aliases:
            if alias in attrs and attrs[alias] == attrs[canonical]:
                out.add(alias)
    return frozenset(out)


def _window_mean(window: Any, min_samples: int) -> float | None:
    """#415: mean of (ts, value) pairs, None below ``min_samples``."""
    if not window or len(window) < min_samples:
        return None
    return float(sum(v for _, v in window)) / len(window)


# #648: a compressor stop the hybrid's boiler covered, up to the defrost hold
BOILER_TURN_MAX_S = 20 * 60.0


def score_and_count(
    record: dict[str, Any],
    options: dict[str, Any] | None,
    store: Any,
    now: float,
) -> None:
    """v1.4.1: compute quality_score + increment good/bad counters.

    Isolated try/except so a scoring failure never aborts the cycle
    pipeline (R191).
    """
    # #415: the pause before this cycle = its start - the previous end.
    # Measured at close (``now``) it also held the cycle's own run time.
    _start = record.get("start_ts")
    _ref = (
        float(_start)
        if isinstance(_start, (int, float)) and not isinstance(_start, bool)
        else now
    )
    try:
        off_s = store.off_time_since_last(_ref)
    except Exception:
        off_s = None
    # #419: a cycle that continues a run (heating <-> DHW split, 48 h cap)
    # had no pause; one that ends in a split is a segment of a longer run.
    # Neither is a short off / short run of the compressor.
    if record.get("continued"):
        off_s = None
    # #648: on a hybrid the gas boiler heated while the compressor was off
    # (it took over in or after a defrost): not a short pause of the heat
    # pump's cycling, as long as it stays within the defrost hold
    _prev = store.last_cycle() if callable(getattr(store, "last_cycle", None)) else None
    if (
        isinstance(_prev, Mapping) and _prev.get("ended_by") == "boiler"
        and isinstance(off_s, (int, float)) and off_s <= BOILER_TURN_MAX_S
    ):
        record["after_boiler_s"] = float(off_s)
        off_s = None
    _segment = bool(record.get("continued")) or record.get("ended_by") in (
        "split", "cap",
    )
    if off_s is not None and isinstance(off_s, (int, float)):
        record["off_s"] = float(off_s)

    # v1.12.0 (#105 wiring): record short run / short off events.
    # Pre-v1.12.0 these store methods had zero callers, so
    # short_runs_today / short_offs_today sensor attributes always
    # showed 0 even when the corresponding binary sensors flagged
    # short events. Each call is isolated so a counter failure
    # cannot block cycle scoring (R378 pattern).
    _opts = options or {}
    _sr_min = int(_opts.get("short_run_threshold_min", 20))
    _so_min = int(_opts.get("short_off_threshold_min", 5))
    _dur = None if _segment else record.get("duration_s")
    # #648: the counters this cycle raised, taken back when a merge absorbs it
    counted: list[str] = []
    record["counted"] = counted
    _dk = getattr(store, "day_key", None)
    record["counted_day"] = _dk() if callable(_dk) else None
    if isinstance(_dur, (int, float)) and _dur < _sr_min * 60:
        try:
            store.record_short_run()
            counted.append("short_runs_today")
        except Exception:
            _LOGGER.warning(
                "record_short_run failed", exc_info=True
            )
    if isinstance(off_s, (int, float)) and off_s < _so_min * 60:
        try:
            store.record_short_off()
            counted.append("short_offs_today")
        except Exception:
            _LOGGER.warning(
                "record_short_off failed", exc_info=True
            )

    # v1.12.0 (#105): compute short-cycle ratio for scorer.
    # Counters updated above, so short_runs_today includes this cycle.
    # cycles_today is incremented by add_cycle AFTER score_and_count
    # runs, so add +1 to include the current cycle in the denominator.
    # +1 makes denominator >= 1 by construction; no zero guard needed.
    # Percent (0-100), matching DEFAULT_SHORT_CYCLE_RATIO (50).
    _short_today = store.get("short_runs_today", 0)
    _cycles_denom = store.get("cycles_today", 0) + 1
    _ratio_pct = round(100.0 * _short_today / _cycles_denom, 2)

    try:
        # #421: proportional penalties; the breakdown explains the score
        _kw: dict[str, Any] = {
            "off_time_s": off_s, "short_cycle_ratio": _ratio_pct,
            "segment": _segment,
        }
        record["quality_version"] = CURRENT_QUALITY_VERSION
        record["quality_penalties"] = score_breakdown(record, options, **_kw)
        record["quality_score"] = score_cycle(record, options, **_kw)
    except Exception:
        _LOGGER.warning("score_cycle failed", exc_info=True)
        record["quality_score"] = None
    qs = record.get("quality_score")
    if isinstance(qs, int) and not _is_transient_int(record.get("is_transient")):
        try:
            key = (
                "good_cycles_today"
                if qs >= GOOD_CYCLE_MIN_SCORE
                else "bad_cycles_today"
            )
            store.increment(key)
            counted.append(key)
        except Exception:
            _LOGGER.warning(
                "cycle counter increment failed", exc_info=True
            )


def rescore_merged(
    keeper: Mapping[str, Any] | None,
    merged: Mapping[str, Any],
    options: Mapping[str, Any] | None,
    short_cycle_ratio: float | None = None,
) -> tuple[int, dict[str, float]]:
    """#648: score of a run a merge made longer.

    Length, dT, backup heater and defrost are judged on the whole run, the
    day's short-run ratio on ``short_cycle_ratio`` when known (today's
    counters). The pause before the run, and the ratio of an earlier day,
    are what they were when the first piece closed (``keeper``: that piece
    as scored, if known).
    """
    old = (keeper or {}).get("quality_penalties")
    old = old if isinstance(old, Mapping) else {}
    pen = score_breakdown(merged, options, segment=bool((keeper or {}).get("continued")),
                          short_cycle_ratio=short_cycle_ratio)
    for key in ("short_off",) if short_cycle_ratio is not None else ("short_off", "short_ratio"):
        v = old.get(key)
        pen[key] = float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0
    return max(0, min(100, int(round(100.0 - sum(pen.values()))))), pen


def _buh_time_ratio(
    rows: list[dict[str, Any]], events: dict[str, dict[str, Any]],
) -> float | None:
    """BUH minutes / compressor minutes over the daily_summary rows.

    None when no day in ``rows`` has stored BUH minutes or there is no
    runtime (caller falls back to the cycle ratio).
    """
    days = {str(r.get("day")) for r in rows if r.get("day")}
    if not days or not any(d in events for d in days):
        return None
    run_s = sum(float(r.get("total_duration_s") or 0) for r in rows)
    if run_s <= 0:
        return None
    buh_s = 0.0
    for d in days:
        ev = events.get(d) or {}
        v = ev.get("buh_min")
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            # BUH during a defrost belongs to the defrost, not to this alert;
            # #667: nor does the legionella cycle's BUH (when waived)
            dfr = 0.0
            for key in ("buh_defrost_min", "buh_legionella_min"):
                bd = ev.get(key)
                dfr += float(bd) if isinstance(bd, (int, float)) and not isinstance(bd, bool) else 0.0
            buh_s += max(0.0, float(v) - dfr) * 60.0
    return round(buh_s / run_s, 3)


def _add_legionella_buh(events: dict[str, dict[str, Any]], runs: list[tuple[float, float]]) -> None:
    """#667: legionella BUH minutes per local day (start day of the run) into ``events``."""
    per: dict[str, float] = {}
    for start, buh_s in runs:
        day = dt_util.as_local(dt_util.utc_from_timestamp(start)).date().isoformat()
        per[day] = per.get(day, 0.0) + buh_s / 60.0
    for day, mins in per.items():
        if day in events:
            events[day]["buh_legionella_min"] = round(mins, 1)


# #189: a detection-critical label the detector can do without while its
# stand-in is published. R2T is only the fallback for the leaving water
# (R1T first, #423); flow only starts a run when there is no compressor
# speed. Altherma HT (ERRQ + ERSQ) publishes neither R2T nor flow.
DETECTION_STAND_INS: dict[str, tuple[str, ...]] = {
    ATTR_LEAVING_WATER_AFTER_BUH: (ATTR_LEAVING_WATER_BEFORE_BUH,),
    ATTR_FLOW_SENSOR: (ATTR_INV_FREQUENCY_RPS,),
}


def _buh_running(attrs: Mapping[str, Any] | None) -> bool:
    """#239: backup heater step 1 or 2 on in the source attributes."""
    if not attrs:
        return False
    view = build_compat_view(attrs)
    return tolerant_on(view.get(ATTR_BUH_STEP1)) or tolerant_on(view.get(ATTR_BUH_STEP2))


def _buh_known_off(attrs: Mapping[str, Any] | None) -> bool:
    """#1570: the heat pump reports the backup heater, and both steps are off."""
    if not attrs:
        return False
    step = build_compat_view(attrs).get(ATTR_BUH_STEP1)
    reported = step is not None and str(step).strip().lower() not in ("", "none", STATE_UNKNOWN, STATE_UNAVAILABLE)
    return reported and not _buh_running(attrs)


def _detection_blocked(
    missing: list[str], attrs: Mapping[str, Any] | None = None,
) -> bool:
    """#435: freeze the detector only when a detection-critical label is gone.

    The #109 guard froze on ANY missing required label, so a unit that
    structurally lacks one (no BUH steps) never detected a single cycle.
    #189: a label whose stand-in is present in ``attrs`` does not freeze.
    """
    view = build_compat_view(attrs) if attrs else {}
    return any(
        a in DETECTION_CRITICAL_ATTRIBUTES
        and not any(view.get(s) is not None for s in DETECTION_STAND_INS.get(a, ()))
        for a in missing
    )


def _open_cycle_from_detector(det: Any) -> dict[str, Any] | None:
    """Running cycle as {"start_ts", "mode"} for the live rollup."""
    try:
        snap = det.snapshot()
    except Exception:
        return None
    if not isinstance(snap, dict):
        return None
    st = snap.get("start_ts")
    if isinstance(st, bool) or not isinstance(st, (int, float)) or st <= 0:
        return None
    return {"start_ts": float(st), "mode": snap.get("mode") or "unknown"}


def _days_covered(open_cycle: dict[str, Any] | None, now: float,
                  tz: datetime.tzinfo | None = None) -> list[str]:
    """Local days from the open cycle's start day up to today (max 3)."""
    today = _report_sources.local_day(now, tz)
    if not open_cycle:
        return [today]
    first = datetime.date.fromisoformat(_report_sources.local_day(min(float(open_cycle["start_ts"]), now), tz))
    days = [(first + timedelta(days=n)).isoformat() for n in range(3)]
    if today in days:
        return days[:days.index(today) + 1]
    return [*days, today]  # > 48 h is force-closed; retain today regardless


def _compute_daily_summary_recent(
    rows: list[dict[str, Any]],
    events_by_day: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """v1.7.1: transform daily_summary rows into recent-window payload.

    Returns a dict with "state" (int, total cycles) + attrs payload.
    Empty rows yields a fully zeroed payload (days=[], totals zeroed).
    Input rows come from db.async_daily_summary (SELECT * + derived fields).

    #400: ``quality_avg`` is None for a row without cycles started that
    day (cross-midnight tail), so cards render "no data" instead of 0 %.
    ``events_by_day`` (from runtime_acc.<day>) carries real per-day
    defrost events and BUH minutes for the event charts.
    """
    totals: dict[str, dict[str, Any]] = {
        "heating": {"days": 0, "cycles": 0, "dur_min": 0.0, "buh": 0, "defrost": 0},
        "dhw": {"days": 0, "cycles": 0, "dur_min": 0.0, "buh": 0, "defrost": 0},
        "cooling": {"days": 0, "cycles": 0, "dur_min": 0.0, "buh": 0, "defrost": 0},
    }
    if not rows:
        return {
            "state": 0,
            "days_available": 0,
            "days_count": 0,
            "latest_day": None,
            "oldest_day": None,
            "days": [],
            "totals_by_mode": totals,
            "events_by_day": dict(events_by_day or {}),
        }
    ordered = sorted(
        rows,
        key=lambda r: (str(r.get("day")), str(r.get("mode") or "unknown")),
        reverse=True,
    )
    days: list[dict[str, Any]] = []
    for r in ordered:
        cycles = int(r.get("cycles") or 0)
        total_s = int(r.get("total_duration_s") or 0)
        dur_max_s = int(r.get("duration_max") or 0)
        q_sum = int(r.get("quality_sum") or 0)
        # #436: runs with time on the day (open run, midnight crossings);
        # rows rolled up before v33 fall back to the cycles started that day
        runs = int(r.get("runs") or 0) or cycles
        days.append({
            "day": str(r.get("day")),
            "mode": str(r.get("mode") or "unknown"),
            "cycles": cycles,
            "runs": runs,
            "dur_min": round(total_s / 60.0, 1),
            "dur_min_avg": round(total_s / runs / 60.0, 1) if runs else 0.0,
            "dur_max": round(dur_max_s / 60.0, 1),
            "quality_avg": round(q_sum / cycles, 1) if cycles else None,
            "quality_version": r.get("quality_version", LEGACY_QUALITY_VERSION),
            # #648: the score of the run that covered a day no cycle started
            "quality_run": r.get("quality_run") if not cycles else None,
            "quality_run_version": r.get("quality_run_version"),
            # #1574: the same day under the current scoring rule
            **{k: r[k] for k in ("quality_now", "quality_run_now") if r.get(k) is not None},
            # #1574: each run's time on the day, and whole runs that started then
            **{k: r[k] for k in ("part_mins", "part_open", "run_mins") if k in r},
            "buh": int(r.get("buh_count") or 0),
            "defrost": int(r.get("defrost_count") or 0),
        })
    for d in days:
        bucket = totals.get(d["mode"])
        if bucket is None:
            continue
        bucket["days"] += 1
        bucket["cycles"] += d["cycles"]
        bucket["dur_min"] = round(bucket["dur_min"] + d["dur_min"], 1)
        bucket["buh"] += d["buh"]
        bucket["defrost"] += d["defrost"]
    day_set = {d["day"] for d in days}
    return {
        "state": sum(d["cycles"] for d in days),
        "days_available": len(day_set),
        "days_count": len(day_set),
        "latest_day": max(day_set),
        "oldest_day": min(day_set),
        "days": days,
        "totals_by_mode": totals,
        "events_by_day": dict(events_by_day or {}),
    }


# #427: measured heating-curve data kept while the advice is suppressed
# (DHW / BUH), so the cards keep showing the curve, buckets and LWT.
_STOOKLIJN_KEEP_KEYS = (
    "huidige_lwt", "optimale_lwt", "betrouwbaarheid", "bucket", "samples",
    "buckets", "setpoint_lwt", "doel_setpoint", "tracking_error",
    "comfort_cap", "slope_delta",
)


def _suppressed_stooklijn(
    base: dict[str, Any], previous: Any,
) -> dict[str, Any]:
    """Suppressed advice ``base`` plus the measured data of ``previous``.

    The advice itself (state, step, delta, savings) stays suppressed; the
    buckets and LWT values of the last real computation are kept (#427).
    A previous result that was itself suppressed is used as is.
    """
    out = dict(base)
    if isinstance(previous, dict):
        for key in _STOOKLIJN_KEEP_KEYS:
            if previous.get(key) not in (None, "", {}):
                out[key] = previous[key]
    return out


def _as_opt_float(v: object) -> float | None:
    """v1.19.9 R643: defensive cast to float|None.

    Used by the classifier wire. Rejects bool (which isinstance-int would
    accept as 1.0/0.0 silently) and non-numeric types. Returns None for
    anything that isn't a real int/float, so caller can safely pass
    classifier and let it decide not_applicable.
    """
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    return None


@dataclass
class _AutoSourceChoice:
    """Resolved AUTO source (v1.20.0 #281 T8b). Internal only."""
    chosen: str  # "monolithic" or "individual"
    mono_state: Any
    mono_attrs: dict[str, Any]
    mono_missing: list[str]
    ind_attrs: dict[str, Any]
    ind_missing: list[str]
    ind_entity_ids: tuple[str, ...]
    mono_cov: int
    ind_cov: int
    reason: str
    ind_attribute_entities: dict[str, str] = field(default_factory=dict)
    unavailable_hydraulic_inputs: tuple[str, ...] = ()


def _instrument_tick(  # MYPY-FIX-V1224
    func: Callable[Concatenate[Any, P], Coroutine[Any, Any, R]],
) -> Callable[Concatenate[Any, P], Coroutine[Any, Any, R]]:  # MYPY-FIX-V1224-C
    """Decorator: async update method with timing + error capture (DIAG-V1224B).

    Preserves method name via functools.wraps so AST contract tests that
    inspect _async_update_data still see the original body.
    """
    @functools.wraps(func)
    async def wrapper(self: Any, *args: P.args, **kwargs: P.kwargs) -> R:
        import time as _t
        if not getattr(self, "_uptime_start_monotonic", 0.0):
            self._uptime_start_monotonic = _t.monotonic()
        _t0 = _t.monotonic()
        self._tick_count = getattr(self, "_tick_count", 0) + 1
        # #353 A3c: per-step attribution of this tick.
        self._tick_phases = {}
        self._tick_mark_t = _t0
        try:
            return await func(self, *args, **kwargs)
        except Exception as exc:
            self._record_exception(exc)
            raise
        finally:
            _dur = (_t.monotonic() - _t0) * 1000
            self._last_tick_duration_ms = _dur
            _max = getattr(self, "_tick_duration_max_ms", 0.0)
            if _dur > _max:
                self._tick_duration_max_ms = _dur
                # #353 A3c: remember when + where the slowest tick was.
                _ph = dict(getattr(self, "_tick_phases", {}) or {})
                _rest = (_t.monotonic() - getattr(self, "_tick_mark_t", _t0)) * 1000
                if _rest >= 1.0:
                    _ph["rest"] = _ph.get("rest", 0.0) + _rest
                self._tick_duration_max_ts = _t.time()
                self._tick_duration_max_tick = self._tick_count
                self._tick_duration_max_phases = {
                    k: round(v, 1)
                    for k, v in sorted(_ph.items(), key=lambda kv: -kv[1])[:3]
                }
            _buf = getattr(self, "_tick_durations_ms", None)
            if _buf is not None:
                _buf.append(_dur)
            try:
                self._record_tick_health()
            except Exception:
                pass
    return cast(  # MYPY-FIX-V1224-D
        Callable[Concatenate[Any, P], Coroutine[Any, Any, R]],
        wrapper,
    )


P = ParamSpec("P")  # MYPY-FIX-V1224
R = TypeVar("R")



def _log_late_refresh(task: asyncio.Future[None]) -> None:
    """A refresh that finished after its tick: log a failure, never raise."""
    if not task.cancelled() and task.exception() is not None:
        _LOGGER.warning("background refresh failed: %s", task.exception())

# #495: "combined" averages the room sensor and the unit's own room reading
# when they are this close (a reading far off is a sensor in another
# climate, a sun spot or a fault: then the room sensor alone)
ROOM_COMBINE_MAX_K = 3.0


async def _room_statistics(hass: Any, entity_id: str, days: int) -> list[Mapping[str, Any]]:
    """Hourly means of ``entity_id`` from the recorder's long-term statistics
    (kept for months, unlike the state history); [] without a recorder."""
    if hass is None or "recorder" not in hass.config.components:
        return []
    from homeassistant.helpers.recorder import get_instance  # pylint: disable=import-outside-toplevel
    from homeassistant.components.recorder.statistics import (  # pylint: disable=import-outside-toplevel
        statistics_during_period,
    )
    start = dt_util.utcnow() - timedelta(days=days)
    res = await get_instance(hass).async_add_executor_job(
        statistics_during_period, hass, start, None, {entity_id}, "hour",
        {TemperatureConverter.UNIT_CLASS: UnitOfTemperature.CELSIUS}, {"mean"})
    return list((res or {}).get(entity_id) or [])


def _pick_room(choice: str, sensor: float | None, unit: float | None,
               configured: bool = False) -> tuple[float | None, str | None]:
    """#495: the room temperature for the building values, by the home
    profile's choice: ``auto`` (the setup's room sensor, else the unit's or
    P1/P2 thermostat's reading), ``sensor``, ``unit`` or ``combined``.
    #1566: a ``configured`` room sensor that is unavailable leaves the room
    unknown: the unit's reading is another place, for a moment or all day."""
    if choice == "unit":
        return unit, ("controller" if unit is not None else None)
    if choice == "sensor":
        return sensor, ("sensor" if sensor is not None else None)
    if choice == "combined" and sensor is not None and unit is not None and abs(sensor - unit) <= ROOM_COMBINE_MAX_K:
        return (sensor + unit) / 2.0, "combined"
    if sensor is not None or configured:
        return sensor, ("sensor" if sensor is not None else None)
    return unit, ("controller" if unit is not None else None)

def local_day(ts: float, offset: int = 0) -> str:
    """#605: the local calendar day ``offset`` days from ``ts``. ``ts`` +/-
    86400 s misses by a day in the last hour of a 25 h day (DST end) and of
    the day before a 23 h day (DST start)."""
    day = datetime.date.fromtimestamp(float(ts)) + datetime.timedelta(days=offset)
    return day.isoformat()


@dataclass(frozen=True)
class _ForecastDay:
    local: datetime.datetime
    today: float
    tomorrow: float
    after: float
    tomorrow_key: str
    zone_key: str


def _forecast_day(hass: HomeAssistant | None, now: float) -> _ForecastDay:
    """Use Home Assistant's calendar and subtract instants, not wall hours."""
    name = getattr(getattr(hass, "config", None), "time_zone", None)
    zone = dt_util.get_time_zone(name) if isinstance(name, str) else None
    effective_zone = zone or dt_util.DEFAULT_TIME_ZONE
    local = datetime.datetime.fromtimestamp(now, effective_zone)
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0, fold=0)
    tomorrow = midnight + timedelta(days=1)
    return _ForecastDay(local, midnight.timestamp(), tomorrow.timestamp(),
                        (midnight + timedelta(days=2)).timestamp(), tomorrow.date().isoformat(), str(effective_zone))


def _weather_unit(hass: HomeAssistant, entity: str) -> str | None:
    """Forecasts use the weather entity's presentation units, not native units."""
    state = hass.states.get(entity)
    unit = state.attributes.get("temperature_unit") if state is not None else None
    if unit is None:
        unit = getattr(getattr(getattr(hass, "config", None), "units", None), "temperature_unit", None)
    return unit if isinstance(unit, str) and unit in {"°C", "°F"} else None


DEFROST_GAP_S = 300.0  # #605: no sample this long: the defrost seen before has ended
ROLLUPS_7D_EVERY_S = 300.0  # #605: 7-day alert aggregates, refreshed every 5 min


def short_off_pause_of(coord: Any, snap: Any, now: float, *, dhw_tail: bool = False) -> dict[str, Any] | None:
    """#605: the short pause before the last closed run, one rule for the
    binary sensor and the alert (threshold in use: learned or configured)."""
    opts = getattr(coord, "options", None) or {}
    so_min: Any = int(opts.get("short_off_threshold_min", 5))
    eff = getattr(coord, "_effective_threshold", None)
    if callable(eff):
        v = eff("short_off_threshold_min", so_min)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            so_min = v
    return _pause_for(
        getattr(coord, "store", None), opts, now=now,
        mode_now=getattr(snap, "mode", None), short_off_min=so_min, dhw_tail=dhw_tail,
    )


if TYPE_CHECKING:
    from .emhass_bridge import Bridge


class DaikinCycleMLCoordinator(DataUpdateCoordinator[DataSnapshot]):
    """Reads the source sensor every UPDATE_INTERVAL_SECONDS."""

    # Batch 14c-2 class-level defaults (R52)
    indoor_temp_entity: str | None = None
    room_night: dict[str, Any] | None = None  # #1642: the night of Room start/stop
    room_night_lead: int = 0  # #1923: minutes it ends earlier, to be warm in time
    room_day_target: float | None = None       # #1912: the target of this part of the day
    room_rules: dict[str, Any] | None = None    # #1912: Room start/stop wants DCM's own plan with these settings
    room_plan: dict[str, Any] | None = None
    room_targets: dict[str, Any] | None = None    # #1912: the settings with several targets a day
    room_compare: dict[str, Any] | None = None    # and what they bring against one target
    _cycle_lwt_sum: float = 0.0
    _cycle_lwt_count: int = 0
    _cycle_indoor_sum: float = 0.0
    _cycle_indoor_count: int = 0
    _cycle_cop_w_sum: float = 0.0
    _cycle_cop_weight_sum: float = 0.0
    _cycle_cop_sq_w_sum: float = 0.0
    _cycle_cop_count: int = 0

    # ---------- v1.6.0-C5/C6: class-level defaults for __new__ tests ----------
    _runtime_day_key: str = ""
    _runtime_unread_day: str | None = None
    _buh_step1_s: float = 0.0
    _buh_meter_kwh: float = 0.0  # #515
    _buh_step2_s: float = 0.0
    _buh_total_s: float = 0.0  # v1.22.7: wall-time (max 1x per tick regardless of step1/step2)
    _buh_defrost_s: float = 0.0  # BUH time during a defrost or its recovery
    _last_defrost_end_ts: float = 0.0
    _prev_defrost: bool = False
    _defrost_start_ts: float | None = None
    _defrost_on_ts: float | None = None
    _defrost_count_today: int = 0
    _defrost_duration_s: float = 0.0
    _defrost_prior_s: float | None = None  # v1.20.0 #280
    _last_defrost_ts: float = 0.0
    _last_runtime_tick_ts: float = 0.0
    _runtime_interval_missing: bool = False
    _defrost_interval_missing: bool = False
    _monolithic_state_known: bool = False
    _previous_buh_steps: tuple[bool, bool] | None = None
    _buh_meter_report_prev: float | None = None
    # #508: whole-day outdoor temperature (time-weighted) + data coverage
    _outdoor_sum: float = 0.0
    _outdoor_s: float = 0.0
    _outdoor_min: float | None = None
    _outdoor_max: float | None = None
    _source_fresh_s: float = 0.0
    _last_month_report: dict[str, Any] | None = None  # #508
    _degree_day_summary: dict[str, Any] | None = None  # #495
    _heat_loss: dict[str, Any] | None = None  # #495
    energy_setup: dict[str, Any] | None = None  # #658: energy auto-detect
    dhw_usage: dict[str, Any] | None = None     # #651: hot-water tank draws / standing loss
    dhw_tank: Any = None                        # #651: the tank sampler (dhw_usage.DhwUsage)
    dhw_schedule: dict[str, Any] | None = None  # #642: reheats judged by forecast + COP
    boiler_gas: dict[str, Any] | None = None    # #644: gas per boiler run, measured efficiency
    boiler_meter: Any = None                    # #644: boiler_meter.BoilerMeter
    hybrid_cost: dict[str, Any] | None = None   # #644 PR 2: heat cost per source per day
    hybrid_cost_now: dict[str, Any] | None = None   # #644 PR 2: the cheaper source now
    curve_2pt: dict[str, Any] | None = None     # #660: two-point heating curve advice
    curve_2pt_points: list[dict[str, Any]] | None = None
    emhass_report: dict[str, Any] | None = None
    emhass_active_bridge: Bridge | None = None
    savings: dict[str, Any] | None = None       # #639: savings against the frozen baseline
    energy_totals: dict[str, Any] | None = None  # #646 §9: statistics totals
    backtest: dict[str, Any] | None = None       # #646 §4: blueprint backtest
    house_cooldown: dict[str, Any] | None = None  # #655: house tau and C from night cooling
    day_plan: dict[str, Any] | None = None        # #652: today's timeline for the Planner card
    plan_hint: Callable[[], None] | None = None   # #1608: asks for a new day plan soon
    _expect_models: dict[str, Any] | None = None  # #547
    _forecast_hours: dict[str, dict[str, float]] | None = None  # #547
    _forecast_start: float | None = None
    _forecast_zone: str | None = None
    _forecast_from_midnight: bool = False
    _forecast_totals: dict[str, float] | None = None
    _weather: dict[str, Any] | None = None  # #547 A PR 4: last hourly weather forecast
    _energy_day_key: str = ""
    _energy_unread_day: str | None = None
    _last_energy_tick_ts: float = 0.0
    _energy_interval_missing: bool = False
    _previous_energy_mode: tuple[str, str, bool] | None = None
    _last_quality_live_ts: float = 0.0
    # #435: last live score + run length, carried into every snapshot
    _quality_live_cache: tuple[int | None, float | None] = (None, None)
    _cop_hourly_cache: dict[str, dict[str, Any]] = {}
    _cop_hourly_cache_ts: float = 0.0
    _cop_degradation_cache: dict[str, Any] = {}
    _cop_degradation_cache_ts: float = 0.0
    # v1.6.0-C6a: persist-throttle timestamps (R52 class defaults)
    _last_runtime_persist_ts: float = 0.0
    _last_energy_persist_ts: float = 0.0

    # R52: class-level defaults so __new__-style tests find these attrs
    _kmeans_centroids: list[Any] = []
    _cluster_labels: dict[int, str] = {}
    _kmeans_v2: dict[str, Any] = {}
    _setpoint_history: deque[Any] | None = None
    _last_setpoint: float | None = None

    _notify_fail_streak: int = 0
    _notify_fail_target: str = ""
    _notify_fail_logged: set[str] = set()
    _db_integrity_ok: bool = True
    _migration_error: str | None = None

    # v1.14.0: class-level default so partial test fixtures
    # (object.__new__ without __init__) do not AttributeError
    # in the _async_update_data except handler.
    _errors_total: int = 0

    # v1.20.0 (#281): source-type dispatch. Class-level defaults so
    # partial test fixtures (object.__new__ without __init__) still
    # work without AttributeError on _async_update_data.
    source_type: str = SOURCE_TYPE_MONOLITHIC
    individual_prefix: str = DEFAULT_INDIVIDUAL_PREFIX
    # #512: P1/P2 MQTT bridge source
    p1p2_map: dict[str, str] = {}
    p1p2_prefix: str | None = None
    _p1p2_detected: dict[str, str] | None = None
    _p1p2_detected_prefix: str | None = None
    _p1p2_detected_ts: float = 0.0
    _p1p2_fields: dict[str, dict[str, Any]] = {}
    _p1p2_fields_ts: float = 0.0
    _p1p2_field_prefix: str | None = None   # #1572: the bridge of this source

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.entry = entry
        self.source_entity: str = entry.data.get(
            "source_sensor", SOURCE_SENSOR_ENTITY
        )
        self.source_type = entry.data.get(
            CONF_SOURCE_TYPE, SOURCE_TYPE_MONOLITHIC
        )
        self.individual_prefix = entry.data.get(
            CONF_INDIVIDUAL_PREFIX, DEFAULT_INDIVIDUAL_PREFIX
        )
        self.p1p2_map = dict(entry.data.get(CONF_P1P2_MAP) or {})
        self.p1p2_prefix = entry.data.get(CONF_P1P2_PREFIX)
        model = entry.data.get("model", MODEL_BASISPROFIEL)
        # v1.19.0 (#241): uppercase model-SKU voor notificatie-subtitle.
        _m_norm = str(model).strip().lower()
        self._full_model_display: str = (
            "" if _m_norm in {"", "basisprofiel", "custom"} else _m_norm.upper()
        )
        self.options: dict[str, Any] = {
            **defaults_for(model),
            **dict(entry.options or {}),
        }
        self.power_sensor: str | None = self.options.get("power_sensor_entity")
        # Optional backup-heater meter on its own circuit: added to the
        # power meter for electrical power / COP, never for compressor
        # detection (BUH power would make an idle compressor look on).
        self.buh_power_sensor: str | None = self.options.get(
            "buh_power_sensor_entity"
        )
        self._last_buh_meter_w: float | None = None
        self.indoor_temp_entity: str | None = self.options.get(
            "indoor_temp_sensor"
        ) or None
        self._cycle_lwt_sum: float = 0.0
        self._cycle_lwt_count: int = 0
        self._cycle_indoor_sum: float = 0.0
        self._cycle_indoor_count: int = 0
        self._cycle_cop_w_sum: float = 0.0
        self._cycle_cop_weight_sum: float = 0.0
        self._cycle_cop_sq_w_sum: float = 0.0
        self._cycle_cop_count: int = 0
        self.dhw_present = True
        self._dhw_present_resolved = False
        self._dhw_present_source: str = "unresolved"
        self.last_attrs: dict[str, Any] = {}
        self.detector = CycleDetector(self.options, dhw_present=self.dhw_present)
        self.store = CycleStore(day_at=self._report_day)
        self._errors_total = 0
        self._notify_fail_streak: int = 0
        self._notify_fail_target: str = ""
        self._notify_fail_logged: set[str] = set()
        self._db_integrity_ok: bool = True
        self._migration_error: str | None = None
        self._last_alert_sent: dict[str, float] = {}
        self._alert_retries: dict[str, _AlertRetry] = {}
        # PR E: 7d rollup cache (refreshed before each dispatch)
        self._defrost_7d_sum: int = 0
        # #463: weather-aware weekly defrost limit (engine/defrost_limit).
        self._defrost_7d: dict[str, Any] = {}
        self._defrost_7d_duration_s: float | None = None
        self._buh_7d_count: int = 0
        self._buh_7d_ratio: float = 0.0
        # I1: db_retention_warning cache (refreshed in _refresh_7d_rollups)
        self._db_retention_stale: dict[str, Any] = {}
        # I2: kmeans_retrain_stale cache (refreshed in _refresh_7d_rollups)
        self._kmeans_stale: dict[str, Any] = {}
        # I6: energy_daily_anomaly cache (refreshed in _refresh_7d_rollups)
        self._energy_daily_anomaly: dict[str, Any] = {}
        # J: avg_duration_7d_min cache (refreshed in _refresh_7d_rollups)
        self._avg_duration_7d_min: int | None = None
        self._alert_store: Any = None
        self._alert_save_unsub: Any = None
        self._setpoint_history: deque[tuple[float, float]] = deque()
        self._last_setpoint: float | None = None
        self._maintenance_unsub: Any = None
        self._baseline_save_unsub: Any = None
        self._kmeans_unsub: Any = None
        self._kmeans_backfill_unsub: Any = None
        self._status_update_unsub: Any = None
        self._stooklijn_unsub: Any = None
        self.baseline = BehaviourBaseline()
        self.adaptive = AdaptiveThresholds(min_samples=_configured_adaptive_min_samples(self.options))
        self._kmeans_centroids: list[list[float]] = []
        self._cluster_labels: dict[int, str] = {}
        self._kmeans_v2: dict[str, Any] = {}
        self.cop_sensor_entity: str = self.options.get(
            "cop_sensor_entity", COP_SENSOR_ENTITY
        )
        self._last_cop_sample_ts: float = 0.0
        self._cop_sample_seed_done: bool = False
        # v1.19.9 #122/#127-Q3: settle window tracking.
        # _last_mode_change_ts = last non-unknown mode transition.
        # 0.0 = bootstrap (allow samples immediately on cold start).
        self._last_mode_change_ts: float = 0.0
        self._auto_last_chosen: str = ""
        self._source_resolution: dict[str, Any] = {}
        self._last_observed_mode: str = ""
        # ---------- v1.22.4 DIAG-V1224B: diagnostics instrumentation ----------
        self._startup_started = time.monotonic()
        self._startup_ms: dict[str, int] = {}
        self._startup_reports: dict[str, float | None] = {}
        self._first_listener_seen = False
        self._tick_count: int = 0
        self._tick_durations_ms: deque[float] = deque(maxlen=200)  # MYPY-FIX-V1224
        self._last_tick_duration_ms: float = 0.0
        self._tick_duration_max_ms: float = 0.0
        # #353 A3c: attribution of the slowest tick (diagnostics).
        self._tick_duration_max_ts: float | None = None
        self._tick_duration_max_tick: int | None = None
        self._tick_duration_max_phases: dict[str, float] = {}
        self._tick_phases: dict[str, float] = {}
        self._tick_mark_t: float = 0.0
        self._tick_timestamps: deque[float] = deque(maxlen=3000)  # MYPY-FIX-V1224
        self._gap_count_24h: int = 0
        self._largest_gap_s: float = 0.0
        self._last_gap_s: float | None = None
        self._duplicate_ts_count: int = 0
        self._non_numeric_attrs: list[str] = []
        self._null_attrs_last_tick: list[str] = []
        self._samples_last_24h: int = 0
        self._samples_window_primed: bool = False  # A3a: True once loaded from DB
        self._samples_expected_since_start: int = 0
        self._samples_expected_24h: int = 2880
        self._last_exception: str | None = None
        self._last_exception_ts: float | None = None
        self._last_exception_traceback: str | None = None
        self._uptime_start_monotonic: float = 0.0
        self._transitions: deque[dict[str, Any]] = deque(maxlen=100)  # MYPY-FIX-V1224
        # v1.19.9 #123: daily reject-tracking for cop_physically_impossible.
        self._cop_rejected_today_count: int = 0
        self._cop_rejected_today_first_ts: float = 0.0
        self._cop_rejected_day_key: str = ""
        self._stooklijn_cache: dict[str, Any] = {}
        self._stooklijn_cache_ts: float = 0.0
        self._cop_today_cache: dict[str, Any] = {}
        self._cop_today_cache_ts: float = 0.0  # A3b: throttle guard
        self._cop_today_cache_day_start: float | None = None
        self._cop_today_dirty: bool = True
        self._cop_today_heating_cache: dict[str, Any] = {}
        self._alerts_today_cache: dict[str, Any] = {}
        self._alerts_today_cache_ts: float = 0.0
        self._alerts_today_dirty: bool = False
        self._cop_hourly_cache: dict[str, dict[str, Any]] = {}
        self._spf_state_cache: dict[str, Any] = {}
        self._datasheet_cache: dict[str, Any] = {}
        # #467: the user's model profile and the learned compressor range,
        # merged into the setup model's datasheet on every refresh.
        self._model_profile: dict[str, Any] = _model_profile.empty_profile()
        self._rps_learned: dict[str, Any] = {}
        # #473: maximum heat per band learned from full-speed samples
        self._hmax_learned: dict[str, Any] = {}
        self._hmax_learned_ts: float = 0.0
        self._cop_ds_window: deque[tuple[float, float]] = deque()
        self._datasheet_merged: dict[str, Any] = {}
        self._datasheet_defaults: dict[str, Any] = {}
        self._datasheet_user: dict[str, Any] = {}
        self._datasheet_user_loaded: bool = False
        self._cop_hourly_cache_ts: float = 0.0
        self._cop_degradation_cache: dict[str, Any] = {}
        self._cop_degradation_cache_ts: float = 0.0
        # v1.6.0-C6a: persist-throttle
        self._last_runtime_persist_ts: float = 0.0
        self._last_energy_persist_ts: float = 0.0
        # ---------- v1.6.0-C5: runtime/BUH/defrost accumulators ----------
        self._runtime_day_key: str = ""
        self._buh_step1_s: float = 0.0
        self._buh_meter_kwh: float = 0.0  # #515
        self._buh_step2_s: float = 0.0
        self._buh_total_s: float = 0.0  # v1.22.7: wall-time
        self._buh_defrost_s: float = 0.0  # BUH time during a defrost or its recovery
        self._last_defrost_end_ts: float = 0.0
        self._prev_defrost: bool = False
        self._defrost_start_ts: float | None = None
        self._defrost_count_today: int = 0
        self._defrost_duration_s: float = 0.0
        self._defrost_prior_s: float | None = None  # v1.20.0 #280
        self._last_defrost_ts: float = 0.0
        self._last_runtime_tick_ts: float = 0.0
        self._outdoor_sum: float = 0.0  # #508
        self._building_acc: dict[str, Any] = _building_day.new_acc()  # #495
        self._outdoor_s: float = 0.0
        self._outdoor_min: float | None = None
        self._outdoor_max: float | None = None
        self._source_fresh_s: float = 0.0
        # ---------- v1.6.0-C6a: energy accumulators ----------
        self._energy_day_key: str = ""
        self._energy_acc: dict[str, dict[str, float]] = {
            "heating": {"th": 0.0, "el": 0.0},
            "dhw":     {"th": 0.0, "el": 0.0},
            "cooling": {"th": 0.0, "el": 0.0},
        }
        # v1.11.3: per-day high-water-mark for total_increasing sensors.
        # Never decreases within a day. Reset only at day rollover.
        self._energy_hwm: dict[str, dict[str, float]] = {
            "heating": {"th": 0.0, "el": 0.0},
            "dhw":     {"th": 0.0, "el": 0.0},
            "cooling": {"th": 0.0, "el": 0.0},
        }
        self._last_energy_tick_ts: float = 0.0
        # ---------- v1.6.0-C6b: cost caches ----------
        self._cost_month_cache: dict[str, Any] = {}
        self._cost_month_cache_ts: float = 0.0

        self.db: Any = None
        self._daily_summary_recent: dict[str, Any] | None = None
        self._hybrid_activity: _hybrid_stats.Activity | None = None
        self._hybrid_activity_saved_ts: float = 0.0
        self._hybrid_mqtt_started = time.monotonic()
        self._esp_frame_clock = (time.time(), time.monotonic())
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=UPDATE_INTERVAL_SECONDS),
        )

    async def async_setup_alert_persistence(self) -> None:
        """Hydrate _last_alert_sent from HA Store."""
        from homeassistant.helpers.storage import Store
        # Legacy shared data stored no entry ID, so even a currently
        # single-entry install cannot safely attribute it to this unit.
        self._alert_store = Store(
            self.hass, ALERT_STORE_VERSION, f"{ALERT_STORE_KEY}.{self.entry.entry_id}",
        )
        raw = await self._alert_store.async_load() or {}
        data = raw.get("data", {}) if isinstance(raw, dict) else {}
        last = data.get("last_sent", {}) if isinstance(data, dict) else {}
        self._last_alert_sent = {
            str(k): float(v)
            for k, v in (last.items() if isinstance(last, dict) else ())
            if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
        }

    async def _async_persist_last_alert_sent(self) -> None:
        """Flush _last_alert_sent to HA Store."""
        if self._alert_store is None:
            return
        await self._alert_store.async_save(
            {"data": {"last_sent": dict(self._last_alert_sent)}}
        )

    def _schedule_alert_save(self) -> None:
        """Debounced save: coalesce writes over ALERT_STORE_SAVE_DELAY."""
        if getattr(self, "_alert_store", None) is None:
            return
        if self._alert_save_unsub is not None:
            self._alert_save_unsub()
        async def _on_fire(_now: Any) -> None:
            await self._async_persist_last_alert_sent()
        self._alert_save_unsub = async_call_later(
            self.hass,
            ALERT_STORE_SAVE_DELAY,
            _on_fire,
        )

    async def async_setup_maintenance(self) -> None:
        """Schedule the daily maintenance pass at 03:00 local."""
        if self._maintenance_unsub is not None:
            return
        self._maintenance_unsub = async_track_time_change(
            self.hass,
            self._async_maintenance_callback,
            hour=3,
            minute=0,
            second=0,
        )
        _LOGGER.info('Maintenance hook scheduled at 03:00 local')

    async def _async_maintenance_callback(self, _now: Any) -> None:
        try:
            await self.async_run_maintenance()
        except Exception:
            _LOGGER.exception('Scheduled maintenance failed')
        await self.async_build_reports()  # #508: yesterday's day + its periods
        # v1.19.3: feed adaptive daily-cycle-count for yesterday
        try:
            if self.db is not None:
                yesterday = local_day(time.time(), -1)
                rows = await self.db.async_daily_summary(days=2)
                total = sum(
                    int(r.get("cycles", 0) or 0)
                    for r in rows
                    if r.get("day") == yesterday
                )
                if total > 0:
                    async with self._model_state_lock():
                        await self._drain_cycle_learning()
                        self.adaptive.observe_day(total)
                    await self.async_save_adaptive_state()
        except Exception:
            _LOGGER.exception('adaptive observe_day failed')

    async def async_run_maintenance(
        self,
        *,
        cycle_retention_days: int | None = None,
        alert_retention_days: int | None = None,
        model_state_retention_days: int | None = None,
        vacuum: bool | None = None,
        force: bool = False,
    ) -> dict[str, Any]:
        """Run retention maintenance with a 20h guard."""
        if self.db is None:
            return {'ok': False, 'reason': 'no_db'}
        opts = self.options or {}
        if not force and not bool(opts.get('retention_enabled', True)):
            return {'ok': False, 'reason': 'retention_disabled'}
        now = time.time()
        last = None
        try:
            last = await self.db.async_get_model_state('last_maintenance_ts')
        except Exception:
            _LOGGER.exception('model_state read failed')
        if (
            not force
            and isinstance(last, (int, float))
            and (now - float(last)) < 20 * 3600
        ):
            return {
                'ok': False,
                'reason': 'too_soon',
                'last_ts': float(last),
                'elapsed_s': now - float(last),
            }
        cdays = (
            int(cycle_retention_days)
            if cycle_retention_days is not None
            else int(opts.get('cycle_retention_days', DEFAULT_CYCLE_RETENTION_DAYS))
        )
        adays = (
            int(alert_retention_days)
            if alert_retention_days is not None
            else int(opts.get('alert_retention_days', DEFAULT_ALERT_RETENTION_DAYS))
        )
        mdays = (
            int(model_state_retention_days)
            if model_state_retention_days is not None
            else int(opts.get(
                'model_state_retention_days',
                DEFAULT_MODEL_STATE_RETENTION_DAYS,
            ))
        )
        dovac = (
            bool(vacuum)
            if vacuum is not None
            else bool(opts.get('vacuum_enabled', True))
        )
        open_cycle = _open_cycle_from_detector(getattr(self, "detector", None))
        try:
            result = await self.db.async_run_maintenance(
                open_cycle_start=float(open_cycle["start_ts"]) if open_cycle else None,
                cycle_retention_days=cdays,
                alert_retention_days=adays,
                model_state_retention_days=mdays,
                vacuum=dovac,
                # #353 A3c: an explicit vacuum request (service) always
                # runs; the nightly default only when space is reclaimable.
                vacuum_min_free_ratio=(
                    0.0 if vacuum is not None else VACUUM_MIN_FREE_RATIO
                ),
            )
        except Exception as err:
            _LOGGER.exception('Maintenance failed: %s', err)
            return {'ok': False, 'reason': 'exception', 'error': str(err)}
        try:
            await self.db.async_set_model_state('last_maintenance_ts', now)
        except Exception:
            _LOGGER.exception('model_state write failed')
        if self.db is not None:  # pragma: no branch
            try:
                self._db_integrity_ok = await self.db.async_integrity_check()
            except Exception:
                self._db_integrity_ok = False
                _LOGGER.warning("integrity_check post-maintenance failed", exc_info=True)
        out = {'ok': True, 'ts': now}
        if isinstance(result, dict):  # pragma: no branch
            out.update(result)
        return out

    # ---------- Batch 11c baseline wiring (#443: BehaviourBaseline) ----------

    async def async_setup_baseline_persistence(self) -> None:
        """Restore baseline from model_state, schedule 6h save."""
        if self.db is not None:
            await self._load_baseline_state()
            await self.async_load_adaptive_state()
            try:
                async with self._model_state_lock():
                    await self._drain_cycle_learning()
            except Exception:
                _LOGGER.exception("Pending cycle learning recovery failed")
            else:
                await self._maybe_relearn_off_samples()
                await self._maybe_ml_v2_relearn()
            await self._restore_detector_once()
            await self._restore_runtime_acc()
            await self._restore_energy_acc()
            await self._restore_forecast_acc(time.time())
            await self._maybe_backfill_daily_summary()
            await self._maybe_repair_midnight_heat()  # #698, before derived reports
            await self._maybe_add_heat_gaps()  # #1566, idem
            await self._maybe_backfill_reports()
            await self._maybe_rebuild_building()  # #495
            await self._maybe_fill_room_statistics()
            try:
                if self.db is not None and hasattr(
                    self.db, "async_ensure_cluster_column"
                ):  # pragma: no branch
                    await self.db.async_ensure_cluster_column()
                await self._load_kmeans_state()
                await self._heal_ml_state()
            except Exception:
                _LOGGER.warning("cluster state setup failed", exc_info=True)
            try:
                await self._maybe_rollup_cop_hourly()
                _LOGGER.debug("Startup cop_hourly rollup complete")
            except Exception:
                _LOGGER.exception("Startup cop_hourly rollup failed")
        if self._baseline_save_unsub is None:
            self._baseline_save_unsub = async_track_time_interval(
                self.hass,
                self._async_baseline_save_callback,
                timedelta(hours=6),
            )

    async def _async_baseline_save_callback(self, _now: Any) -> None:
        try:
            await self.async_save_baseline_state()
        except Exception:
            _LOGGER.exception("Scheduled baseline save failed")
        try:
            await self.async_save_adaptive_state()
        except Exception:
            _LOGGER.exception("Scheduled adaptive save failed")
        try:
            await self._maybe_rollup_cop_hourly()
        except Exception:
            _LOGGER.exception("Scheduled cop_hourly rollup failed")

    async def _maybe_rollup_cop_hourly(
        self, window_hours: int = COP_ROLLUP_WINDOW_HOURS
    ) -> int:
        """Roll up cop_samples into cop_hourly. No-op without db."""
        if self.db is None:
            return 0
        result: int = await self.db.async_rollup_cop_hourly(
            window_hours=window_hours
        )
        return result

    @staticmethod
    def _aggregate_cop_rows(
        rows: list[dict[str, Any]], *, since_ts: float,
    ) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
        """v1.19.8 #237: aggregate pure-HP cop_samples for hybrid."""
        def _valid(r: Any) -> bool:
            if not isinstance(r, dict):
                return False
            ts = r.get("ts")
            cop = r.get("cop")
            if not isinstance(ts, (int, float)) or float(ts) < since_ts:
                return False
            return isinstance(cop, (int, float)) and float(cop) > 0.0

        def _stats(subset: list[dict[str, Any]]) -> dict[str, Any]:
            if not subset:
                return {
                    "n_hours": 0, "n_samples": 0,
                    "cop_mean": None, "cop_p10": None, "cop_p90": None,
                    "cop_min": None, "cop_max": None,
                }
            cops = sorted(float(r["cop"]) for r in subset)
            n = len(cops)
            hours = {int(float(r["ts"]) // 3600) for r in subset}
            def _p(q: float) -> float:
                return cops[min(int(n * q), n - 1)]
            return {
                "n_hours": len(hours),
                "n_samples": n,
                "cop_mean": sum(cops) / n,
                "cop_p10": _p(0.10),
                "cop_p90": _p(0.90),
                "cop_min": cops[0],
                "cop_max": cops[-1],
            }

        filtered = [r for r in rows if _valid(r)]
        stats = _stats(filtered)
        modes = sorted({r["mode"] for r in filtered if r.get("mode")})
        by_mode = {
            m: _stats([r for r in filtered if r.get("mode") == m])
            for m in modes
        }
        return stats, by_mode

    async def _maybe_refresh_quality_live(
        self, now: float, snap: DataSnapshot
    ) -> None:
        """Issue #316: 5-min throttled live quality for open cycle.

        Calls detector.partial_record(now) + score_cycle and stores the
        result on the snapshot. When IDLE both fields stay None so the
        sensor falls back to closed-cycle average only.
        """
        if getattr(self.detector, "state", "idle") != "running":
            snap.quality_live = None
            snap.quality_live_duration_s = None
            self._quality_live_cache = (None, None)
            return
        if (now - self._last_quality_live_ts) < 300.0:
            # #435: every tick builds a new snapshot. Between two scorings
            # the last score is carried over (it was None 9 ticks in 10:
            # live_score null while a 24 h run was open).
            score, dur = getattr(self, "_quality_live_cache", (None, None))
            snap.quality_live = score
            snap.quality_live_duration_s = (
                dur + max(0.0, now - self._last_quality_live_ts)
                if dur is not None else None
            )
            return
        self._last_quality_live_ts = now
        try:
            rec = self.detector.partial_record(now)
            if not rec:
                snap.quality_live = None
                snap.quality_live_duration_s = None
            else:
                # #419: a running cycle is not finished. Its length and its
                # dT_max can only grow, so neither can be judged yet (prod-1:
                # 20 min, start-up dT 2.1 -> live 50 pulled quality_today to
                # 70 while every closed cycle scored 90+).
                snap.quality_live = score_cycle(rec, self.options, running=True)
                snap.quality_live_duration_s = float(rec.get("duration_s") or 0)
        except Exception:
            _LOGGER.warning("live quality refresh failed", exc_info=True)
            snap.quality_live = None
            snap.quality_live_duration_s = None
        self._quality_live_cache = (snap.quality_live, snap.quality_live_duration_s)

    async def _maybe_refresh_cop_hourly(self, now: float) -> None:
        """Refresh day/week/month cop_hourly caches (throttled 300s)."""
        if self.db is None:
            return
        if (now - self._cop_hourly_cache_ts) < 300.0:
            return
        try:
            is_hybrid = self._is_hybrid_install()
            for label, days in (
                ("day", 1), ("week", 7), ("month", 30),
            ):
                since = now - float(days) * 86400.0
                if is_hybrid:
                    # v1.19.8 #237: cop_hourly rollup mixes boiler+HP
                    # in same bucket; bypass, aggregate pure-HP only.
                    rows = await self.db.async_fetch_cop_samples(
                        days=days, include_boiler=False,
                        include_artifacts=False,
                    )
                    stats, by_mode = DaikinCycleMLCoordinator._aggregate_cop_rows(
                        rows, since_ts=since,
                    )
                else:
                    stats = await self.db.async_cop_hourly_stats(
                        since_ts=since
                    )
                    by_mode = await self.db.async_cop_hourly_by_mode(
                        since_ts=since
                    )
                self._cop_hourly_cache[label] = {
                    **stats,
                    "by_mode": by_mode,
                }
            self._cop_hourly_cache_ts = now
        except Exception:
            _LOGGER.exception("cop_hourly cache refresh failed")
            return
        try:
            await self._refresh_cop_curve_recent(now)
        except Exception:
            _LOGGER.exception("cop curve_recent refresh failed")

    async def _refresh_alerts_today(self, now: float) -> None:
        """Refresh alerts_today cache (throttled 60s, dirty bypasses)."""
        if self.db is None:
            return
        try:
            zone = ha_timezone(getattr(self, "hass", None))
            midnight = datetime.datetime.fromtimestamp(now, zone).replace(
                hour=0, minute=0, second=0, microsecond=0, fold=0
            )
            today_start = midnight.timestamp()
            if (not self._alerts_today_dirty
                    and today_start <= self._alerts_today_cache_ts <= now
                    and now - self._alerts_today_cache_ts < 60.0):
                return
            total = await self.db.async_count_alerts_since(today_start)
            rows = await self.db.async_fetch_alerts_since(
                today_start, limit=_ALERTS_TODAY_MAX,
            )
            by_type: dict[str, int] = {}
            by_severity: dict[str, int] = {}
            alerts_out: list[dict[str, Any]] = []
            for r in rows:
                atype = r.get("alert_type") or "unknown"
                sev = r.get("severity") or "unknown"
                by_type[atype] = by_type.get(atype, 0) + 1
                by_severity[sev] = by_severity.get(sev, 0) + 1
                try:
                    local_ts = datetime.datetime.fromtimestamp(float(r.get("ts", 0)), zone)
                    ts_iso = local_ts.replace(tzinfo=None).isoformat(timespec="seconds")
                except (ValueError, TypeError, OSError, OverflowError):
                    ts_iso = None
                alerts_out.append({
                    "time": ts_iso,
                    "type": atype,
                    "severity": sev,
                    "message": _clip_message(r.get("message") or ""),
                    "count": int(r.get("aggregated_count") or 1),
                    "texts": _alert_texts(r.get("texts")),
                })
            self._alerts_today_cache = {
                "since": midnight.replace(tzinfo=None).isoformat(timespec="seconds"),
                "total": int(total),
                "by_type": by_type,
                "by_severity": by_severity,
                "alerts": alerts_out,
                "truncated": int(total) > len(alerts_out),
            }
            self._alerts_today_cache_ts = now
            self._alerts_today_dirty = False
        except Exception:
            _LOGGER.debug("alerts_today refresh failed", exc_info=True)

    async def _maybe_refresh_cop_degradation(self, now: float) -> None:
        """Refresh weather-normalized degradation + 30d trend (C4).

        Throttled to DEGRADATION_REFRESH_THROTTLE_S. Uses heating-only
        hourly rows and cycles-filtered dirty hours. On any failure
        leaves the previous cache intact.
        """
        if self.db is None:
            return
        if (now - self._cop_degradation_cache_ts) < DEGRADATION_REFRESH_THROTTLE_S:
            return
        win_s = float(DEGRADATION_WINDOW_DAYS) * 86400.0
        base_s = float(DEGRADATION_BASELINE_DAYS) * 86400.0
        # The hourly API includes both bucket bounds. Only compare completed,
        # disjoint UTC hours, never the same boundary or current partial hour.
        boundary = (now // 3600) * 3600
        recent_since = boundary - win_s
        prev_since = boundary - 2.0 * win_s
        baseline_since = boundary - (base_s + win_s)
        try:
            recent_rows = await self.db.async_query_cop_hourly(
                since_ts=recent_since, until_ts=boundary - 1, mode="heating"
            )
            prev_rows = await self.db.async_query_cop_hourly(
                since_ts=prev_since, until_ts=recent_since - 1,
                mode="heating",
            )
            baseline_rows = await self.db.async_query_cop_hourly(
                since_ts=baseline_since, until_ts=recent_since - 1,
                mode="heating",
            )
            cycles_all = await self.db.async_fetch_cycles(
                days=DEGRADATION_BASELINE_DAYS + DEGRADATION_WINDOW_DAYS
            )
            cycles_win = [
                c for c in cycles_all
                if c.get("start_ts") is not None
                and float(c["start_ts"]) >= baseline_since
            ]
            dirty = build_dirty_hours(cycles_win, await self._sync_event_hours(now))
            deg = analyze_degradation(
                recent_rows, prev_rows, dirty,
                window_days=DEGRADATION_WINDOW_DAYS, now=now,
            )
            trend = analyze_trend(
                baseline_rows, recent_rows, dirty,
                window_days=DEGRADATION_BASELINE_DAYS,
                baseline_days=DEGRADATION_BASELINE_DAYS,
                recent_days=DEGRADATION_WINDOW_DAYS,
                now=now,
            )
            self._cop_degradation_cache = {
                "degradation": deg, "trend": trend,
            }
            self._cop_degradation_cache_ts = now
        except Exception:
            _LOGGER.exception(
                "cop_degradation cache refresh failed"
            )

    async def _refresh_cop_curve_recent(self, now: float) -> None:
        """Populate _cop_hourly_cache["curve_recent"] with 48h points."""
        if self.db is None:
            return
        since = now - float(COP_CURVE_RECENT_HOURS) * 3600.0
        rows = await self.db.async_query_cop_hourly(since_ts=since)
        # cap to most recent N points
        if len(rows) > COP_CURVE_RECENT_MAX_POINTS:
            rows = rows[-COP_CURVE_RECENT_MAX_POINTS:]
        points: list[dict[str, Any]] = []
        modes_present: set[str] = set()
        for r in rows:
            mode = r.get("mode") or "unknown"
            modes_present.add(mode)
            points.append({
                "ts": int(r["ts_hour"]) * 3600,
                "mode": mode,
                "cop_mean": r.get("cop_mean"),
                "cop_p50": r.get("cop_p50"),
                "cop_p90": r.get("cop_p90"),
                "lwt_mean": r.get("lwt_mean"),
                "outdoor_mean": r.get("outdoor_mean"),
                "n_samples": r.get("n_samples"),
            })
        self._cop_hourly_cache["curve_recent"] = {
            "points": points,
            "n_points": len(points),
            "window_hours": COP_CURVE_RECENT_HOURS,
            "modes_present": sorted(modes_present),
            "updated_ts": now,
        }

    _ml_state_lock: asyncio.Lock | None = None

    def _model_state_lock(self) -> asyncio.Lock:
        """Serialize reads/checkpoints of the per-entry learner state."""
        lock = self._ml_state_lock
        if lock is None:
            self._ml_state_lock = lock = asyncio.Lock()
        return lock

    _unconfirmed_learning: tuple[int, BehaviourBaseline, AdaptiveThresholds, AnomalyResult] | None = None

    def _learning_db(self) -> CycleDB | None:
        db = self.db
        return db if isinstance(db, CycleDB) and db.supports_cycle_learning_journal else None

    def _learning_observation(
        self, record: dict[str, Any], mode: str, cop_avg: float | None, lwt_avg: float | None,
    ) -> dict[str, Any]:
        def measured(item: Any) -> float | None:
            try:
                x = _as_opt_float(item)
            except OverflowError:
                return None
            return x if x is not None and math.isfinite(x) else None

        inputs = {key: measured(record.get(key)) for key in (*BEHAVIOUR_DIMS, "outdoor_temp", "off_s")}
        inputs["is_transient"] = bool(record.get("is_transient"))
        inputs["boiler_contribution_samples"] = int(record.get("boiler_contribution_samples") or 0)
        opts = self.options or {}
        policy: dict[str, int | float | bool] = {
            "short_run_threshold_min": int(opts.get("short_run_threshold_min", 20) or 20),
            "adaptive_thresholds_enabled": bool(opts.get("adaptive_thresholds_enabled")),
        }
        for key in ("anomaly_watch_z", "anomaly_warn_z", "anomaly_critical_z"):
            try:
                value = float(opts[key])
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            if math.isfinite(value):
                policy[key] = value
        return {
            "version": 1, "record": inputs, "mode": mode, "segment": is_run_segment(record),
            "cop_avg": measured(cop_avg), "lwt_avg": measured(lwt_avg),
            "policy": policy,
        }

    _baseline_unread = _adaptive_unread = False

    async def _load_baseline_state(self) -> None:
        if self.db is None:  # pragma: no cover
            return
        self._baseline_unread = True
        try:
            data = await self.db.async_get_model_state("baseline_state")
            self._baseline_unread = False
            if data:
                self.baseline = BehaviourBaseline.from_dict(data)
                if getattr(self.baseline, "_migrated_from_dim", None) is not None:
                    # #443: v1 state (12-dim MultiBaseline); the ML v2
                    # relearn replays the cycles table into it.
                    _LOGGER.info(
                        "Baseline state is v1 (dim=%s): ML v2 relearn",
                        self.baseline._migrated_from_dim,
                    )
                _LOGGER.info(
                    "Baseline restored: modes=%s samples=%s",
                    self.baseline.modes(),
                    self.baseline.total_samples(),
                )
        except Exception:
            _LOGGER.exception("Baseline restore failed")

    async def _drain_cycle_learning(self, through: int | None = None) -> AnomalyResult | None:
        """Caller holds the model lock; staged models never leak before commit."""
        # #1738: every save passes here. Models that could not be read yet are
        # empty in memory and may not replace the stored ones: read them first.
        if self._baseline_unread:
            await self._load_baseline_state()
        if self._adaptive_unread:
            await self.async_load_adaptive_state()
        if self._baseline_unread or self._adaptive_unread:
            raise RuntimeError("stored learning not read yet")
        db = self._learning_db()
        if db is None:
            return None
        result = None
        if self._unconfirmed_learning is not None:
            cid, baseline, adaptive, anomaly = self._unconfirmed_learning
            if await db.async_cycle_learning_ack() == cid:
                self.baseline, self.adaptive = baseline, adaptive
                self._ml_cycle_seen = True
                if cid == through:
                    result = anomaly
            self._unconfirmed_learning = None
        for cid, event in await db.async_pending_cycle_learning():
            if event["version"] != 1:
                raise ValueError("unrecognized pending cycle learning version")
            baseline, adaptive = deepcopy(self.baseline), deepcopy(self.adaptive)
            record, mode, segment = event["record"], event["mode"], event["segment"]
            anomaly = self._ml_score_cycle(
                record, mode, cop_avg=event["cop_avg"], lwt_avg=event["lwt_avg"], segment=segment,
                baseline=baseline, adaptive=adaptive, policy=event["policy"],
            )
            adaptive.observe_cycle(mode, None if segment else record["duration_s"], record["off_s"])
            # Cancellation may arrive after SQLite's commit but before the
            # await returns. Consult the atomically published ID on retry.
            self._unconfirmed_learning = (cid, baseline, adaptive, anomaly)
            if await db.async_finish_cycle_learning(cid, baseline.to_dict(), adaptive.to_dict()):
                self.baseline, self.adaptive = baseline, adaptive
                self._ml_cycle_seen = True
                if cid == through:
                    result = anomaly
            self._unconfirmed_learning = None
        return result

    async def async_save_baseline_state(self) -> bool:
        if self.db is None:
            return False
        try:
            async with self._model_state_lock():
                await self._drain_cycle_learning()
                await self.db.async_set_model_state(
                    "baseline_state", self.baseline.to_dict()
                )
            return True
        except Exception:
            _LOGGER.exception("Baseline save failed")
            return False

    async def async_setup_kmeans(self) -> None:
        """Schedule weekly k-means on Sunday 04:00."""
        if self._kmeans_unsub is not None:
            return
        self._kmeans_unsub = async_track_time_change(
            self.hass,
            self._async_kmeans_callback,
            hour=4,
            minute=0,
            second=0,
        )

    async def _async_kmeans_callback(self, _now: Any) -> None:
        # R46: async_track_time_change has no day_of_week; filter to Sunday here.
        try:
            fire_ts = time.time()
            await self._merge_kmeans_state(
                {"last_scheduled_fire_ts": fire_ts}
            )
            if _now.weekday() != 6:
                return
            result = await self.async_run_kmeans()
            ok = bool(result.get("ok"))
            await self._merge_kmeans_state(
                {
                    "last_scheduled_attempt_ts": fire_ts,
                    "last_scheduled_outcome": (
                        "success" if ok else str(result.get("reason", "unknown"))
                    ),
                    "last_scheduled_cycles_n": result.get("n"),
                }
            )
        except Exception:
            _LOGGER.exception("Scheduled kmeans failed")

    async def _persist_kmeans_attempt(
        self,
        ok: bool,
        reason: str | None = None,
        n: int | None = None,
        k: int | None = None,
        extra: dict[str, Any] | None = None,
        assignments: list[tuple[int, int | None]] | None = None,
    ) -> int | None:
        """Persist a k-means attempt, returning assignments or None on failure.

        Merges into existing kmeans_state so legacy {centroids, labels, ts}
        payloads are preserved. On success also updates last_ok_ts and
        zeroes failure counters; on failure increments consecutive_failures
        and records last_failure_reason.
        """
        _db = getattr(self, "db", None)
        if _db is None:
            return None
        try:
            existing = await _db.async_get_model_state("kmeans_state", default={})
        except Exception:
            _LOGGER.exception("kmeans persist: read failed")
            return None
        state: dict[str, Any] = dict(existing) if isinstance(existing, dict) else {}
        now = time.time()
        state["last_attempt_ts"] = now
        if ok:
            if extra:
                state.update(extra)
            state["last_ok_ts"] = now
            state["consecutive_failures"] = 0
            state["last_failure_reason"] = None
        else:
            prev = state.get("consecutive_failures", 0)
            try:
                prev_i = int(prev)
            except (TypeError, ValueError):
                prev_i = 0
            state["consecutive_failures"] = prev_i + 1
            state["last_failure_reason"] = reason
        try:
            if assignments is not None:
                return int(await _db.async_publish_kmeans(state, assignments))
            await _db.async_set_model_state("kmeans_state", state)
            return 0
        except Exception:
            _LOGGER.exception("kmeans persist: write failed")
            return None

    async def async_run_kmeans(self, days: int = 28) -> dict[str, Any]:
        """#443: retrain the per-mode k-means on the last N days.

        Re-assigns ``cycles.cluster_id`` of every stored cycle so stored
        ids always match the current model (None where no model applies).
        """
        # A cycle completing between the reassignment snapshot and publication
        # would otherwise use the previous in-memory model, and miss the new
        # persisted generation. Serialize with the live cycle learner.
        async with self._model_state_lock():
            return await self._run_kmeans_locked(days)

    async def _run_kmeans_locked(self, days: int) -> dict[str, Any]:
        if self.db is None:
            return {"ok": False, "reason": "no_db"}
        try:
            cycles = await self.db.async_fetch_cycles_for_relearn(days=days, closed_by=time.time())
        except Exception:
            _LOGGER.exception("kmeans fetch failed")
            await self._persist_kmeans_attempt(ok=False, reason="fetch_failed")
            return {"ok": False, "reason": "fetch_failed"}
        try:
            # Consult durable identity even for a manual recompute before
            # startup has loaded the old model into memory.
            previous = await self.db.async_get_model_state("kmeans_state")
            state = kmeans_v2.train(cycles, short_run_min=self._short_run_min(), previous=previous)
        except kmeans_v2.AmbiguousClusterIdentity:
            _LOGGER.warning("kmeans: ambiguous stored mode identity; existing cycle IDs retained")
            await self._persist_kmeans_attempt(ok=False, reason="ambiguous_identity")
            return {"ok": False, "reason": "ambiguous_identity"}
        except Exception:
            _LOGGER.exception("kmeans run failed")
            await self._persist_kmeans_attempt(ok=False, reason="kmeans_failed")
            return {"ok": False, "reason": "kmeans_failed"}
        if not state["modes"]:
            await self._persist_kmeans_attempt(
                ok=False, reason="too_few", n=len(cycles),
            )
            return {"ok": False, "reason": "too_few", "n": len(cycles)}
        # Fetch historical rows for reassignment, not training. Don't
        # publish a generation if some persisted IDs can't be reconciled.
        try:
            stored = await self.db.async_fetch_cycles_for_relearn(days=36500)
        except Exception:
            _LOGGER.warning("kmeans reassign fetch failed", exc_info=True)
            await self._persist_kmeans_attempt(ok=False, reason="reassign_fetch_failed")
            return {"ok": False, "reason": "reassign_fetch_failed"}
        pairs = self._cluster_pairs(stored, model=state)
        payload = dict(state)
        payload["centroids"] = kmeans_v2.centroids(state)
        payload["ts"] = time.time()
        # Drop the v1 per-sample payload (labels list, sizes, inertia).
        payload.update(labels=None, cluster_sizes=None, inertia=None, iterations=None)
        assigned = await self._persist_kmeans_attempt(
            ok=True, n=state["n"], k=state["k"], extra=payload, assignments=pairs,
        )
        if assigned is None:
            return {"ok": False, "reason": "persist_failed"}
        self._apply_kmeans_state(state)
        return {"ok": True, "n": state["n"], "k": state["k"], "assigned": assigned}

    def _short_run_min(self) -> float:
        """Configured short-run threshold in minutes (k-means labels)."""
        try:
            opts = getattr(self, "options", None) or {}
            return float(opts.get("short_run_threshold_min", 20) or 20)
        except (TypeError, ValueError):
            return 20.0

    def _apply_kmeans_state(self, state: dict[str, Any]) -> None:
        self._kmeans_v2 = state
        self._kmeans_centroids = kmeans_v2.centroids(state)
        self._cluster_labels = kmeans_v2.labels(state)

    async def _reassign_clusters(self, cycles: list[dict[str, Any]]) -> int:
        """Write the v2 cluster id of every cycle whose stored id differs.

        None for transients, co-fire cycles and modes without a model.
        Returns the number of rows changed.
        """
        if self.db is None:
            return 0
        return int(await self.db.async_set_cluster_ids(self._cluster_pairs(cycles)))

    def _cluster_pairs(
        self, cycles: list[dict[str, Any]], *, model: dict[str, Any] | None = None,
    ) -> list[tuple[int, int | None]]:
        pairs: list[tuple[int, int | None]] = []
        for rec in cycles:
            cid = rec.get("id")
            if not isinstance(cid, int):
                continue
            want = self._assign_cluster(
                rec.get("mode"),
                behaviour_values(rec, lwt_avg=rec.get("lwt_avg")),
                record=rec, model=model,
            )
            if rec.get("cluster_id") != want:
                pairs.append((cid, want))
        return pairs

    async def _heal_ml_state(self) -> dict[str, Any]:
        """#443: detect stale ML state at startup and repair it.

        Works for any upgrade path (skipped releases, downgrade and
        upgrade, a manual retrain):
        - no v2 k-means model (missing or v1) while cycles are stored:
          retrain;
        - stored cluster ids that do not match the current model (v1 ids,
          ids from an older model): reassign only those rows.
        Never raises.
        """
        if self.db is None:
            return {"action": "none"}
        try:
            cycles = await self.db.async_fetch_cycles_for_relearn(days=36500)
            if len(cycles) < kmeans_v2.MIN_CYCLES_PER_MODE:
                return {"action": "none"}
            if not self._kmeans_v2.get("modes"):
                km = await self.async_run_kmeans()
                _LOGGER.info("ML state: no k-means v2 model, retrained: %s", km)
                return {"action": "retrained", **km}
            fixed = await self._reassign_clusters(cycles)
            if fixed:
                _LOGGER.info("ML state: %s stale cluster ids reassigned", fixed)
            return {"action": "reassigned" if fixed else "ok", "fixed": fixed}
        except Exception:
            _LOGGER.exception("ML state check failed")
            return {"action": "failed"}

    async def _merge_kmeans_state(self, fields: dict[str, Any]) -> None:
        """Read-modify-write kmeans_state. Never raises. Fix D (#125)."""
        _db = getattr(self, "db", None)
        if _db is None:
            return
        try:
            existing = await _db.async_get_model_state("kmeans_state", default={})
            state = dict(existing) if isinstance(existing, dict) else {}
            state.update(fields)
            await _db.async_set_model_state("kmeans_state", state)
        except Exception:
            _LOGGER.debug("kmeans scheduled persist failed", exc_info=True)

    async def _post_migration_retrain_check(self, _db: Any) -> bool:
        """Trigger 1 (#125): post-v1.12.4 one-shot kmeans + baseline.

        True  = handled this session (caller must NOT run Trigger 2).
        False = no migration marker OR both markers present; caller
                may proceed to Trigger 2.
        """
        ms = await _db.async_get_model_state(
            "data_migration_v1_12_4", default=None
        )
        if ms is None:
            return False
        if not (isinstance(ms, dict) and ms.get("completed") is True):
            _LOGGER.debug(
                "post-migration retrain: migration incomplete, deferring"
            )
            return True
        km = await _db.async_get_model_state(
            "post_v1124_retrain_v1125", default=None
        )
        bl = await _db.async_get_model_state(
            "post_v1124_baseline_v1125", default=None
        )
        if km is not None and bl is not None:
            return False
        if km is None:
            _LOGGER.info("post-migration retrain: kmeans")
            r = await self.async_run_kmeans()
            if r.get("ok"):
                await _db.async_set_model_state(
                    "post_v1124_retrain_v1125", {"ts": time.time()}
                )
        if bl is None:
            _LOGGER.info("post-migration retrain: baseline")
            from .services import _do_recompute_baseline
            br = await _do_recompute_baseline(self, 30)
            if br.get("computed"):
                await _db.async_set_model_state(
                    "post_v1124_baseline_v1125", {"ts": time.time()}
                )
        return True

    async def async_setup_kmeans_backfill(self, entry: Any) -> None:
        """Schedule delayed one-shot stale check (Fix B, #125)."""
        if self._kmeans_backfill_unsub is not None:
            return
        self._kmeans_backfill_unsub = async_call_later(
            self.hass,
            _KMEANS_BACKFILL_DELAY_S,
            self._run_kmeans_backfill_check,
        )
        entry.async_on_unload(self._kmeans_backfill_unsub)

    async def _run_kmeans_backfill_check(self, _now: Any) -> None:
        """One-shot: retrain if kmeans_state is stale (>25h)."""
        self._kmeans_backfill_unsub = None
        _db = getattr(self, "db", None)
        if _db is None:
            return
        # Trigger 1 — post-migration one-shot
        try:
            handled = await self._post_migration_retrain_check(_db)
        except Exception:
            _LOGGER.exception("post-migration retrain check failed")
            handled = False
        if handled:
            return
        # Trigger 2 — staleness safety net (Fix B)
        try:
            state = await _db.async_get_model_state("kmeans_state", default={})
        except Exception:
            _LOGGER.exception("kmeans backfill: read failed")
            return
        if not isinstance(state, dict):
            return
        last_ok = state.get("last_ok_ts")
        try:
            last_ok_f = float(last_ok) if last_ok is not None else None
        except (TypeError, ValueError):
            last_ok_f = None
        if last_ok_f is not None:
            age_s = time.time() - last_ok_f
            if age_s <= _KMEANS_STALE_THRESHOLD_S:
                return
            _LOGGER.info(
                "kmeans backfill: stale (age=%.1fh), retraining",
                age_s / 3600.0,
            )
        else:
            _LOGGER.info("kmeans backfill: no last_ok_ts, retraining")
        try:
            await self.async_run_kmeans()
        except Exception:
            _LOGGER.exception("kmeans backfill: run failed")

    def _read_power(self) -> float | None:
        ps = getattr(self, "power_sensor", None)
        if not ps:
            return None
        state = self.hass.states.get(ps)
        if state is None:
            return None
        try:
            return float(state.state)
        except (TypeError, ValueError):
            return None

    _unpaired_power_state: Any = None
    _unpaired_ledger: unpaired_energy.Ledger | None = None

    def _read_power_w(self) -> float | None:
        """FEAT-2: read power sensor and normalize to Watt."""
        self._unpaired_power_state = None
        ps = getattr(self, "power_sensor", None)
        if not ps:
            return None
        state = self.hass.states.get(ps)
        self._unpaired_power_state = state
        if state is None:
            return None
        try:
            raw = float(state.state)
        except (TypeError, ValueError):
            return None
        unit = state.attributes.get("unit_of_measurement")
        return _normalize_power_w(raw, unit)

    def _read_cop(self) -> float | None:
        """FEAT-2: read COP sensor value (dimensionless)."""
        if not self.cop_sensor_entity:
            return None
        state = self.hass.states.get(self.cop_sensor_entity)
        if state is None:
            return None
        try:
            return float(state.state)
        except (TypeError, ValueError):
            return None

    def _detect_v2_stats(self, attrs: dict[str, Any] | None) -> bool:
        """v1.14.0: ESPAltherma 2.0 'Stats:' section detection."""
        if not attrs:
            return False
        from .const import V2_STATS_KEY, V2_STATS_KEY_TYPO
        return V2_STATS_KEY in attrs or V2_STATS_KEY_TYPO in attrs

    def _v2_stats_active(
        self, now: float, attrs: dict[str, Any] | None
    ) -> bool:
        """v1.14.0: v2 detection with 300s hysteresis (R507)."""
        from .const import V2_STATS_HYSTERESIS_S
        if self._detect_v2_stats(attrs):
            self._last_v2_stats_ts = now
            return True
        last = getattr(self, "_last_v2_stats_ts", 0.0)
        return (now - last) < V2_STATS_HYSTERESIS_S

    def _compute_electrical_power(
        self, now: float, attrs: dict[str, Any] | None
    ) -> tuple[float | None, str]:
        """v1.14.0: raomin-aligned cascade (Discussion #599)."""
        self._backup_off = _buh_known_off(attrs)
        pw = self._power_from_meter()
        if pw is not None:
            return pw, "power_meter"
        pw = self._power_from_v2_stats(now, attrs)
        if pw is not None:
            return pw, "espaltherma_v2_stats"
        pw = self._power_from_inverter(attrs)
        if pw is not None:
            return pw, "inverter_estimated_v1"
        return None, "none"

    def _power_from_meter(self) -> float | None:
        """Configured power meter in W, or None (reason in power_meter_status).

        #435: a kW meter is converted to W; an energy meter (kWh, Wh,
        device_class energy) is not a power reading and is skipped, once
        logged, instead of being read as watts.
        """
        ps = getattr(self, "power_sensor", None)
        if not ps:
            return self._meter_skip(None, "not_configured")
        st = self.hass.states.get(ps)
        if st is None or st.state in (None, "unknown", "unavailable", ""):
            return self._meter_skip(st, "unavailable")
        unit = st.attributes.get("unit_of_measurement")
        if unit in ENERGY_UNITS or st.attributes.get("device_class") == "energy":
            if not getattr(self, "_meter_energy_warned", False):
                self._meter_energy_warned = True
                _LOGGER.warning(
                    "power_sensor_entity %s is an energy sensor (%s), not a "
                    "power sensor (W / kW): it is ignored, the ESPAltherma "
                    "estimate is used. Pick the meter's power entity.",
                    ps, unit or "device_class energy",
                )
            return self._meter_skip(st, "energy_sensor")
        try:
            pw = _normalize_power_w(float(st.state), unit)
        except (TypeError, ValueError):
            return self._meter_skip(st, "not_numeric")
        if pw is None or pw <= 0:
            return self._meter_skip(st, "zero")
        self._meter_status = {"used": True, "unit": unit, "reason": None}
        buh_w = self._power_from_buh_meter()
        self._last_buh_meter_w = buh_w
        return pw + buh_w if buh_w else pw

    def _meter_skip(self, st: Any, reason: str) -> float | None:
        """Record why the meter is not used; returns None for the caller."""
        unit = st.attributes.get("unit_of_measurement") if st is not None else None
        self._meter_status = {"used": False, "unit": unit, "reason": reason}
        return None

    @property
    def power_meter_status(self) -> dict[str, Any]:
        """#435: diagnostics: is the configured meter used, and if not why."""
        return dict(getattr(self, "_meter_status", None)
                    or {"used": False, "unit": None, "reason": "not_read_yet"})

    def _power_from_buh_meter(self) -> float | None:
        """Instantaneous backup-heater power in W, None if unset/invalid."""
        bs = getattr(self, "buh_power_sensor", None)
        if not bs or bs == getattr(self, "power_sensor", None):
            return None
        state = self.hass.states.get(bs)
        return DaikinCycleMLCoordinator._buh_meter_w_from_state(state, off=getattr(self, "_backup_off", False) is True)

    def _fresh_buh_meter_report(self, now: float) -> tuple[float, float] | None:
        """Use a new-enough independent HA report for BUH display and accounting."""
        meter = getattr(self, "buh_power_sensor", None)
        if not meter or meter == getattr(self, "power_sensor", None):
            return None
        state = self.hass.states.get(meter)
        reported = getattr(state, "last_reported", None)
        if not isinstance(reported, datetime.datetime):
            return None
        stamp = reported.timestamp()
        if not 0 <= now - stamp <= ENERGY_DT_CAP_S:
            return None
        watts = self._buh_meter_w_from_state(state, off=getattr(self, "_backup_off", False) is True)
        return (watts, stamp) if watts is not None else None

    @staticmethod
    def _buh_meter_w_from_state(st: Any, *, off: bool = False) -> float | None:
        """Watts; ``off``: the heat pump reports the heater off this tick (#1570)."""
        if st is None:
            return None
        # A legacy template can omit class/units (watts). An explicit energy
        # counter or incompatible unit cannot be treated as a power reading.
        if st.attributes.get(ATTR_DEVICE_CLASS) not in (None, "power"):
            return None
        unit = st.attributes.get(ATTR_UNIT_OF_MEASUREMENT, UnitOfPower.WATT)
        if unit is None:
            unit = UnitOfPower.WATT
        if not isinstance(unit, str) or unit not in PowerConverter.VALID_UNITS:
            return None
        try:
            raw = float(st.state)
        except (TypeError, ValueError, OverflowError):
            return None
        watts = _split_power.backup_zero(PowerConverter.convert(raw, unit, UnitOfPower.WATT), off=off)
        return watts if math.isfinite(watts) and watts >= 0 else None

    def _buh_power_w(self, attrs: Mapping[str, Any] | None) -> float | None:
        """#605: the backup heater's power now: its own meter when one is
        set (the real value), else step 1 / step 2 x the kW set in Configure
        (an estimate). None when no step is on and there is no meter."""
        if getattr(self, "buh_power_sensor", None):
            meter = self._power_from_buh_meter()
            if meter is not None:
                return meter
        from .const import buh_step_kw_for_model, configured_buh_kw
        a = attrs or {}
        on1, on2 = tolerant_on(a.get(ATTR_BUH_STEP1)), tolerant_on(a.get(ATTR_BUH_STEP2))
        if not (on1 or on2):
            return None
        entry = getattr(self, "entry", None)
        data = getattr(entry, "data", None)
        model = data.get("model") if isinstance(data, Mapping) else None
        d1, d2 = buh_step_kw_for_model(model if isinstance(model, str) else None)
        opts = getattr(self, "options", None) or {}
        kw = (configured_buh_kw(opts.get("buh_step1_kw"), d1) if on1 else 0.0) + (
            configured_buh_kw(opts.get("buh_step2_kw"), d2) if on2 else 0.0)
        return kw * 1000.0

    def _power_from_v2_stats(
        self, now: float, attrs: dict[str, Any] | None
    ) -> float | None:
        from .const import V2_STATS_KEY, V2_STATS_KEY_TYPO
        if not attrs or not self._v2_stats_active(now, attrs):
            return None
        try:
            v = attrs.get(V2_STATS_KEY)
            if v is None:
                v = attrs.get(V2_STATS_KEY_TYPO)
            if v is None:
                return None
            pw = float(v) * 1000.0
        except (TypeError, ValueError):
            return None
        return pw if pw > 0 else None

    def _power_from_inverter(
        self, attrs: dict[str, Any] | None
    ) -> float | None:
        """v1.14.0: v1 fallback — INV current + BUH + offset (R507)."""
        from .const import (
            BUH_STEP1_KEY,
            BUH_STEP1_KW_DEFAULT,
            BUH_STEP2_KEY,
            BUH_STEP2_KW_DEFAULT,
            ELECTRICAL_OFFSET_W_V1,
            INV_PRIMARY_CURRENT_KEY,
                VOLTAGE_NOMINAL_V,
        )
        if not attrs:
            return None
        try:
            inv_a = float(attrs.get(INV_PRIMARY_CURRENT_KEY) or 0)
        except (TypeError, ValueError):
            inv_a = 0.0
        if inv_a <= 0:
            return None
        opts = getattr(self, "options", None) or {}
        phases = effective_supply_phases(opts, (getattr(getattr(self, "entry", None), "data", None) or {}).get("model"))
        base_w = inv_a * VOLTAGE_NOMINAL_V * phases
        buh_w = 0.0
        if self._is_on(attrs.get(BUH_STEP1_KEY)):
            buh_w += float(opts.get("buh_step1_kw", BUH_STEP1_KW_DEFAULT)) * 1000.0
        if self._is_on(attrs.get(BUH_STEP2_KEY)):
            buh_w += float(opts.get("buh_step2_kw", BUH_STEP2_KW_DEFAULT)) * 1000.0
        return base_w + buh_w + ELECTRICAL_OFFSET_W_V1

    @staticmethod
    def _is_on(v: Any) -> bool:
        """v1.20.0 #280 + #308: delegate to tolerant_on."""
        return tolerant_on(v)

    def _read_cop_effective(
        self, now: float, attrs: dict[str, Any] | None
    ) -> tuple[float | None, str]:
        """v1.14.0: COP source cascade (sensor > computed)."""
        sensor_cop = self._read_cop()
        if sensor_cop is not None and sensor_cop > 0:
            # #388: same validity gate as the computed path. A user COP
            # sensor reporting > MAX_COP or inf falls through to the
            # computed COP instead of inflating thermal power/energy.
            if math.isfinite(sensor_cop) and sensor_cop <= MAX_COP:
                return sensor_cop, "cop_sensor"
            _LOGGER.debug(
                "#388 cop_sensor value %s rejected (non-finite or > MAX_COP "
                "%s); using computed COP", sensor_cop, MAX_COP,
            )
        if not attrs:
            return None, "none"
        # R272: defrost invalidates thermal measurement (compressor short-cycles,
        # R2T/R4T oscillate). Return None so caller skips energy accumulation.
        # User's COP sensor (checked above) still wins if configured.
        if tolerant_on(attrs.get(ATTR_DEFROST_OPERATION)):
            return None, "defrost_active"
        power_w, power_src = self._compute_electrical_power(now, attrs)
        if power_w is None or power_w <= 0:
            return None, "no_power"

        from .const import V2_STATS_HEAT_KEY
        raw_heat = attrs.get(V2_STATS_HEAT_KEY)

        thermal_kw = None
        _tsrc = ""

        if raw_heat is not None:
            # R272: explicit "unknown"/"unavailable" → do not fall back to V1
            # (ESP32 is telling us it cannot compute thermal right now, e.g.
            # during mode transition or defrost edge). Distinct from
            # "invalid_data" which still falls back to V1.
            if isinstance(raw_heat, str) and raw_heat.strip().lower() in (
                "unknown", "unavailable"
            ):
                return None, "heat_unknown"
            try:
                thermal_kw = float(raw_heat)
                if math.isnan(thermal_kw) or math.isinf(thermal_kw):
                    thermal_kw = None
                    _tsrc = ""
                else:
                    _tsrc = "espaltherma_heat_output"
            except (TypeError, ValueError):
                pass

        if thermal_kw is None or thermal_kw <= 0:
            from .engine.attribute_compat import build_compat_view
            from .engine.thermal import compute_thermal_power_live, dt_from_attrs
            compat = build_compat_view(attrs)
            dt_k = dt_from_attrs(compat)
            if dt_k is None or dt_k <= 0:
                return None, "no_dt"
            try:
                flow_lmin = float(compat.get("Flow sensor (l/min)") or 0)
            except (TypeError, ValueError):
                flow_lmin = 0.0
            try:
                rps = float(compat.get("INV frequency (rps)") or 0)
            except (TypeError, ValueError):
                rps = 0.0
            mode = "heating"
            data_obj = getattr(self, "data", None)
            dm = getattr(data_obj, "mode", None) if data_obj else None
            if dm:
                mode = str(dm)
            thermal_kw, _tsrc = compute_thermal_power_live(
                power_w=None, cop=None,
                flow_lmin=flow_lmin if flow_lmin > 0 else None,
                dt_k=dt_k,
                rps=rps if rps > 0 else None,
                mode=mode,
            )

        if thermal_kw is None or thermal_kw <= 0:
            return None, "no_thermal"

        cop = thermal_kw * 1000.0 / power_w
        if math.isnan(cop) or math.isinf(cop) or cop <= 0 or cop > MAX_COP:
            return None, "cop_out_of_range"
        cop_r = round(cop, 4)
        if cop_r <= 0:
            # Tiny positive cop rounds to 0.0 -- reject (R643)
            return None, "cop_out_of_range"
        # v1.20.0 #281: return explicit source tag when v2 heat output was
        # used (pre-existing bug: _tsrc was assigned but never returned, so
        # snap.cop_source always showed "computed_*" even when the ESP32
        # pre-calculated heat output was the actual source).
        # Backward-compatible: only promote the v2-specific tag; all other
        # paths keep the existing "computed_<power_src>" format (2 existing
        # tests still expect that format for V1 fallback).
        _src = (
            "espaltherma_heat_output"
            if _tsrc == "espaltherma_heat_output"
            else f"computed_{power_src}"
        )
        return cop_r, _src

    def _same_telemetry_device(self, individual_ids: tuple[str, ...]) -> bool:
        """Only borrow data when HA links all contributing readings to one device."""
        if not individual_ids:
            return False
        registry = er.async_get(self.hass)
        mono = registry.async_get(self.source_entity)
        if mono is None or mono.device_id is None:
            return False
        return all(
            (entry := registry.async_get(entity_id)) is not None and entry.device_id == mono.device_id
            for entity_id in individual_ids
        )

    def _espaltherma_v2_discovery_pair(self, individual_ids: tuple[str, ...]) -> bool:
        """Recognize the two device records emitted by one ESPAltherma MQTT namespace.

        The upstream discovery contract uses the board's MQTT namespace ID as
        the aggregate unique ID and for the split device and entity IDs. Only
        select the complete frame; this is not control pairing or permission to
        combine readings from the two devices.
        """
        entities = er.async_get(self.hass)
        mono = entities.async_get(self.source_entity)
        if not individual_ids or mono is None or mono.platform != "mqtt" or not mono.config_entry_id:
            return False
        namespace = mono.unique_id
        if not namespace or not namespace.isascii() or not all(
            c.isdigit() or "a" <= c <= "z" or c == "_" for c in namespace
        ):
            return False
        devices = dr.async_get(self.hass)
        board = devices.async_get(mono.device_id) if mono.device_id else None
        board_id = "ESPAltherma" if namespace == "espaltherma" else f"ESPAltherma-{namespace}"
        if board is None or ("mqtt", board_id) not in board.identifiers:
            return False
        split_id = ("mqtt", f"{namespace}-mqtt-discovery")
        first = entities.async_get(individual_ids[0])
        split = devices.async_get(first.device_id) if first is not None and first.device_id else None
        if split is None or split.id == board.id or split_id not in split.identifiers:
            return False
        return all(
            (entry := entities.async_get(eid)) is not None
            and entry.platform == "mqtt"
            and entry.config_entry_id == mono.config_entry_id
            and entry.device_id == split.id
            and entry.unique_id.startswith(f"{namespace}_")
            for eid in individual_ids
        )

    def _resolve_auto_source(self, now: float | None = None) -> _AutoSourceChoice:
        """Coverage-based AUTO source resolution (#281 T8b).

        Prefer a current complete frame for a verified ESPAltherma v2 split pair.
        Q2 (user): freeze when both empty (preserve GAP-4 stale alert).
        Q3 (user): INFO on first choice, WARNING on switch.
        Q4 (user): populate _source_resolution for diagnostics.
        """
        mono_state = self.hass.states.get(self.source_entity)
        mono_attrs: dict[str, Any] = {}
        mono_missing: list[str] = []
        if mono_state is not None:
            cmap = (
                self.options.get("custom_attribute_map")
                or self.entry.data.get("custom_attribute_map")
                or self.entry.data.get("attribute_map")
            )
            mono_attrs = read(mono_state, custom_map=cmap)
            mono_missing = missing_required(mono_attrs)
            mono_cov = len(REQUIRED_ATTRIBUTES) - len(mono_missing)
        else:
            # v1.20.0 #281 T8b fix: non-existent monolithic entity means
            # 0 coverage, NOT full coverage. Without this, mono_cov would
            # default to 12 (missing=[]), incorrectly beating a partial
            # v2 source and freezing the coordinator in AUTO mode.
            mono_cov = 0

        ind = resolve_attrs(self.hass, prefix=self.individual_prefix)
        ind_attrs = dict(ind.attrs)
        ind_entity_ids = tuple(dict.fromkeys(getattr(ind, "entity_ids", {}).values()))
        ind_missing = list(ind.missing_required)
        ind_cov = len(REQUIRED_ATTRIBUTES) - len(ind_missing)

        if mono_cov == 0 and ind_cov == 0:
            chosen = "monolithic"
            reason = (
                f"both empty (mono {mono_cov}/{len(REQUIRED_ATTRIBUTES)}, "
                f"v2 {ind_cov}/{len(REQUIRED_ATTRIBUTES)}); freeze"
            )
        elif ind_cov >= mono_cov:
            chosen = "individual"
            reason = (
                f"v2 {ind_cov}/{len(REQUIRED_ATTRIBUTES)} >= "
                f"mono {mono_cov}/{len(REQUIRED_ATTRIBUTES)}"
            )
        else:
            chosen = "monolithic"
            reason = (
                f"mono {mono_cov}/{len(REQUIRED_ATTRIBUTES)} > "
                f"v2 {ind_cov}/{len(REQUIRED_ATTRIBUTES)}"
            )

        if now is None:
            now = time.time()
        paired = bool(mono_attrs) and self._same_telemetry_device(ind_entity_ids)
        mono_current = False
        split_fallback = False
        if paired:
            report = latest_source_report(self.hass.states, (self.source_entity,))
            age_limit = 4 * UPDATE_INTERVAL_SECONDS
            mono_available = getattr(mono_state, "state", None) not in (STATE_UNKNOWN, STATE_UNAVAILABLE)
            mono_current = mono_available and report > 0 and 0 <= now - report <= age_limit
            times = self._individual_report_times(ind_attrs, getattr(ind, "entity_ids", {}))
            if chosen == "individual" and mono_current and not _detection_blocked(mono_missing, mono_attrs):
                if any(t > 0 and not 0 <= now - t <= age_limit for t in times.values()):
                    chosen = "monolithic"
                    reason = "v2 reports outside freshness window; same-device composite is current"
            elif (chosen == "monolithic"
                  and (not mono_available or report > 0 and not mono_current)
                  and not _detection_blocked(ind_missing, ind_attrs)
                  and times and all(t > 0 and 0 <= now - t <= age_limit for t in times.values())):
                chosen = "individual"
                split_fallback = True
                reason = "composite unavailable or outside freshness window; same-device v2 is current"

        if (chosen == "individual" and not paired and mono_cov > 0 and not mono_missing
                and mono_state is not None
                and getattr(mono_state, "state", None) not in (None, STATE_UNKNOWN, STATE_UNAVAILABLE)
                and self._espaltherma_v2_discovery_pair(ind_entity_ids)
                and 0 <= now - mono_state.last_updated.timestamp() <= 4 * UPDATE_INTERVAL_SECONDS):
            # Every field comes from one published frame. Do not mix it with
            # individual reports or oscillate back when their values change.
            chosen = "monolithic"
            reason = "complete current ESPAltherma v2 MQTT frame"

        # v2 wins on other coverage ties unless the same-device fallback is needed.
        # Preserve native counters when both sources are verified to
        # be the same unit. An unregistered or separate device cannot
        # supplement the individual source, even on a coverage tie.
        supplemented = 0
        unavailable_hydraulic_inputs: list[str] = []
        if chosen == "individual" and paired and not split_fallback:
            stale_power = () if mono_current else (V2_STATS_HEAT_KEY, V2_STATS_KEY, V2_STATS_KEY_TYPO)
            extra = {k: v for k, v in mono_attrs.items() if k not in ind_attrs and k not in stale_power}
            supplemented = len(extra)
            ind_attrs = {**extra, **ind_attrs}
            # Keep raw fallback telemetry and the detector unchanged. Mark
            # only the actual hydraulic inputs borrowed from this unavailable
            # source, not a split reading or an unused composite alias.
            if getattr(mono_state, "state", None) in (STATE_UNKNOWN, STATE_UNAVAILABLE):
                if ATTR_FLOW_SENSOR in extra:
                    unavailable_hydraulic_inputs.append("flow")
                if ATTR_INLET_WATER_R4T in extra:
                    unavailable_hydraulic_inputs.append("return")
                if (supply := dt_supply_input(ind_attrs)) is not None and supply[0] in extra:
                    unavailable_hydraulic_inputs.append("supply")

        if chosen != self._auto_last_chosen:
            if self._auto_last_chosen:
                _LOGGER.warning(
                    "source auto: switched %s -> %s (%s)",
                    self._auto_last_chosen, chosen, reason,
                )
            else:
                _LOGGER.info("source auto: chose %s (%s)", chosen, reason)
            self._auto_last_chosen = chosen

        self._source_resolution = {
            "mode": "auto",
            "mono_coverage": mono_cov,
            "v2_coverage": ind_cov,
            "required_total": len(REQUIRED_ATTRIBUTES),
            "chosen": chosen,
            "reason": reason,
            "supplemented_from_mono": supplemented,
        }

        return _AutoSourceChoice(
            chosen=chosen, mono_state=mono_state, mono_attrs=mono_attrs,
            mono_missing=mono_missing, ind_attrs=ind_attrs,
            ind_missing=ind_missing, ind_entity_ids=ind_entity_ids,
            mono_cov=mono_cov, ind_cov=ind_cov, reason=reason,
            ind_attribute_entities=dict(getattr(ind, "entity_ids", {})),
            unavailable_hydraulic_inputs=tuple(unavailable_hydraulic_inputs),
        )

    async def _resolve_dhw_present(self) -> bool:
        override = self.options.get(CONF_DHW_PRESENT, DHW_PRESENT_AUTO)
        if override == DHW_PRESENT_ALWAYS:
            self._dhw_present_source = "override_always"
            return True
        if override == DHW_PRESENT_NEVER:
            self._dhw_present_source = "override_never"
            return False
        attrs = getattr(self, 'last_attrs', {}) or {}
        if ATTR_3WAY_VALVE in attrs or ATTR_DHW_TANK_TEMP in attrs:
            self._dhw_present_source = "tier1_attrs"
            return True
        db = getattr(self, 'db', None)
        if db is not None and hasattr(db, 'async_get_dhw_cycle_count'):
            if await db.async_get_dhw_cycle_count() > 0:
                self._dhw_present_source = "tier3_history"
                return True
        self._dhw_present_source = "tier4_default"
        return False

    async def _async_ensure_dhw_present(self, snap: Any) -> None:
        """#328: resolve dhw_present once per entry lifetime (resets on reload)."""
        new_attrs = dict(getattr(snap, "attrs", None) or {})
        if new_attrs:
            self.last_attrs = new_attrs
        if getattr(self, '_dhw_present_resolved', False):
            return
        override = self.options.get(CONF_DHW_PRESENT, DHW_PRESENT_AUTO)
        if override == DHW_PRESENT_AUTO and not new_attrs:
            # No source data and no override — wait for next tick
            return
        try:
            self.dhw_present = await self._resolve_dhw_present()
        except Exception:
            _LOGGER.exception("dhw_present resolve failed — defaulting to True")
            self.dhw_present = True
            self._dhw_present_source = "fallback_on_error"
        self.detector._dhw_present = self.dhw_present
        self._dhw_present_resolved = True
        _LOGGER.info("dhw_present resolved: %s (source=%s)",
                     self.dhw_present, self._dhw_present_source)

    def _startup_mark(self, name: str) -> None:
        """Bounded milestones since entry creation, independent of wall clock changes."""
        if not hasattr(self, "_startup_started"):
            return
        self._startup_ms[name] = round((time.monotonic() - self._startup_started) * 1000)

    @callback
    def async_add_listener(
        self, update_callback: Callable[[], None], context: Any = None,
    ) -> Callable[[], None]:
        """Charge setup time to HA's first poll only, without adding a timer."""
        interval = self.update_interval
        if self._tick_count != 1 or self._first_listener_seen or interval is None:
            return super().async_add_listener(update_callback, context)
        self._first_listener_seen = True
        elapsed = time.monotonic() - self._uptime_start_monotonic
        seconds = interval.total_seconds()
        delay = min(seconds, max(5.0, seconds - elapsed))
        self._startup_mark("first_listener")
        self._startup_ms["first_poll_delay"] = round(delay * 1000)
        # HA schedules synchronously on the first subscription. HA still owns
        # cancellation, disabled polling, retry delays and the refresh lock.
        try:
            self.update_interval = timedelta(seconds=delay)
            return super().async_add_listener(update_callback, context)
        finally:
            self.update_interval = interval

    def _tick_mark(self, phase: str) -> None:
        """#353 A3c: attribute time since the previous mark to ``phase``."""
        t = time.monotonic()
        last = getattr(self, "_tick_mark_t", t)
        phases = getattr(self, "_tick_phases", None)
        if isinstance(phases, dict):
            phases[phase] = phases.get(phase, 0.0) + (t - last) * 1000
        self._tick_mark_t = t

    _individual_reports: dict[str, float] | None = None

    def _break_individual_interval(self, now: float) -> None:
        self._individual_reports = None
        self._last_runtime_tick_ts = self._last_energy_tick_ts = now
        self._buh_meter_report_prev = None
        self._energy_evidence_previous = None
        self._break_unpaired()
        self.detector.interrupt_interval()

    def _individual_report_times(
        self, attrs: dict[str, Any], entities: Mapping[str, str],
    ) -> dict[str, float]:
        # A fresh stop must still reach the detector if production sensors go quiet.
        roles = [ATTR_INV_FREQUENCY_RPS]
        if _rps_from_attrs(attrs) != 0 or _buh_running(attrs):
            roles.extend((ATTR_FLOW_SENSOR, ATTR_INLET_WATER_R4T, V2_STATS_KEY, V2_STATS_KEY_TYPO))
            roles.append(ATTR_LEAVING_WATER_BEFORE_BUH if ATTR_LEAVING_WATER_BEFORE_BUH in entities
                         else ATTR_LEAVING_WATER_AFTER_BUH)
            roles.extend(k for k in (ATTR_BUH_STEP1, ATTR_BUH_STEP2, ATTR_DEFROST_OPERATION)
                         if tolerant_on(attrs.get(k)))
        return {eid: latest_source_report(self.hass.states, (eid,))
                   for role in roles if (eid := entities.get(role))}

    def _accept_individual_sample(
        self, snap: DataSnapshot, entities: Mapping[str, str],
    ) -> bool:
        """One observation per set of HA reports. Never reuse a retained hydraulic input."""
        now = snap.last_sample_ts
        previous = self._individual_reports
        # Bound both endpoints, even when there were no intervening polls.
        age_limit = 4 * UPDATE_INTERVAL_SECONDS
        frame = None
        if getattr(self, "source_type", None) == SOURCE_TYPE_INDIVIDUAL and (clock := getattr(self, "_esp_frame_clock", None)):
            mono_now = time.monotonic()
            if abs((now - clock[0]) - (mono_now - clock[1])) > 2:
                # A wall-clock correction must not make an old receipt fresh.
                clock = self._esp_frame_clock = (now, mono_now)
            frame = individual_frame_report(self.hass, entities, snap.attrs, clock=clock, now=now, ttl=age_limit)
            if frame and _detection_blocked(snap.missing_attrs, snap.attrs):
                frame = 0.0
            # Preserve the existing stop-only path if a live zero-speed
            # packet arrived but an unrelated production projection did not.
            # Do not use partial packets when any other signal indicates heat.
            if (frame == 0.0 and _rps_from_attrs(snap.attrs) == 0
                    and not _buh_running(snap.attrs)
                    and not detect_compressor_on(build_compat_view(snap.attrs), self.options, self._read_power_w())
                    and individual_frame_report(
                        self.hass, {ATTR_INV_FREQUENCY_RPS: entities.get(ATTR_INV_FREQUENCY_RPS, "")},
                        snap.attrs, clock=clock, now=now, ttl=age_limit,
                    )):
                frame = None
        if frame is None:
            reports = self._individual_report_times(snap.attrs, entities)
        else:
            reports = {"mqtt_frame": frame}
            self._source_resolution["report_evidence"] = "shared_mqtt_frame" if frame else "shared_mqtt_frame_held"
            snap.last_success_ts = frame or getattr(getattr(self, "data", None), "last_success_ts", 0.0)
        if not reports:
            self._break_individual_interval(now)
            snap.retained_individual = True
            snap.report_hold = "missing_reports"
            return False
        valid = all(t > 0 and 0 <= now - t <= age_limit for t in reports.values())
        if (previous is None or previous.keys() != reports.keys() or not valid
                or any(not 0 <= now - t <= age_limit for t in previous.values())):
            self._break_individual_interval(now)
        if not valid or (previous and any(t <= previous.get(eid, 0) for eid, t in reports.items())):
            snap.report_hold = ("reports_out_of_window" if not valid else
                                "repeated_report" if reports == previous else "mixed_reports")
            # A second poll of the same recent report can still display its
            # power and COP. Never carry them across a gap or mixed update.
            prior = getattr(self, "data", None)
            if valid and reports == previous and isinstance(prior, DataSnapshot) and prior.attrs == snap.attrs:
                snap.power_w, snap.cop, snap.cop_source = prior.power_w, prior.cop, prior.cop_source
                snap.electrical_power_w = prior.electrical_power_w
                snap.electrical_power_source = prior.electrical_power_source
                if frame is not None:
                    snap.stooklijn_advies = prior.stooklijn_advies
            snap.retained_individual = True
            return False
        self._individual_reports = reports
        return True

    _stopped_buh_loop: buh_runtime_evidence.StoppedLoop | None = None

    def _skip_inline_buh_runtime(self, snap: DataSnapshot, state: Any) -> bool:
        """Skip runtime booking only; never clear raw request/safety bits."""
        evidence = self._stopped_buh_loop
        report = getattr(state, "last_reported", None)
        raw = getattr(state, "attributes", None)
        if (
            self.source_type not in (SOURCE_TYPE_MONOLITHIC, SOURCE_TYPE_AUTO)
            or snap.source_entity_ids != (self.source_entity,) or snap.hydraulics_source_unavailable
            or not isinstance(raw, Mapping) or not isinstance(report, datetime.datetime)
            or self.hass.states.get(self.source_entity) is not state
            or self.buh_power_sensor or snap.is_hybrid or snap.is_bivalent
            or self.options.get("custom_attribute_map")
            or self.entry.data.get("custom_attribute_map") or self.entry.data.get("attribute_map")
            or self._prev_defrost
            or (self._last_defrost_end_ts
                and snap.last_sample_ts - self._last_defrost_end_ts <= DEFROST_BUH_RECOVERY_S)
        ):
            if evidence is not None:
                evidence.reset()
            return False
        if evidence is None:
            evidence = self._stopped_buh_loop = buh_runtime_evidence.StoppedLoop()
        return evidence.observe(
            self.source_entity, raw, reported=report.timestamp(),
            now=snap.last_sample_ts, ttl=2 * UPDATE_INTERVAL_SECONDS,
        )

    async def _frozen_source_snapshot(
        self, snap: DataSnapshot, *, sample_present: bool = True,
    ) -> DataSnapshot:
        """Keep the live cycle and evaluate source health without a detector tick."""
        self._energy_evidence_previous = None
        self._break_unpaired()
        # A retained split report is not a lost observation. A missing or
        # partial source, however, cannot support paired energy integration
        # until a new qualified interval starts (#1965).
        if not snap.retained_individual:
            self._energy_interval_missing = True
        sample_present = sample_present and bool(snap.attrs)
        if self._stopped_buh_loop is not None:
            self._stopped_buh_loop.reset()
        # An open cycle can persist while an unrelated critical role is absent.
        # Only an explicitly stopped, unassisted selected composite can veto
        # the card's live flow warning; unknown and borrowed signals cannot.
        def explicitly_off(value: Any) -> bool:
            return value is False or isinstance(value, str) and value.strip().upper() == "OFF"

        # Older and partial composites may not supply all of these roles.
        snap.hydraulics_frozen_stop_observed = (
            sample_present
            and getattr(self, "source_type", None) in (SOURCE_TYPE_MONOLITHIC, SOURCE_TYPE_AUTO)
            and snap.source_entity_ids == (getattr(self, "source_entity", None),)
            and not snap.hydraulics_source_unavailable
            and _rps_from_attrs(snap.attrs) == 0
            and classify_mode(snap.attrs) == "heating"
            and all(explicitly_off(snap.attrs.get(key)) for key in (
                ATTR_WATER_PUMP_OPERATION, ATTR_3WAY_VALVE, ATTR_DEFROST_OPERATION,
                ATTR_BUH_STEP1, ATTR_BUH_STEP2, ATTR_BOILER_OPERATION_DEMAND, ATTR_BOILER_DHW_DEMAND,
            ))
        )
        frozen = self.detector.snapshot()
        snap.state = self.detector.state
        snap.dhw_label_idle = self.detector.ramp_down(snap.last_sample_ts)
        snap.mode = frozen.get("mode", "unknown")
        snap.cycle_start_ts = float(frozen.get("start_ts") or 0.0)
        # Partial readings can still supply BUH/defrost telemetry. With no
        # source entity, advance only the clock so a recovered reading is
        # not counted across the outage.
        if sample_present:
            self._tick_buh_and_defrost(snap.attrs, snap.last_sample_ts)
        elif not snap.retained_individual:
            if getattr(self, "_individual_reports", None) is not None:
                self._break_individual_interval(snap.last_sample_ts)
            self._last_runtime_tick_ts = self._last_energy_tick_ts = snap.last_sample_ts
            self._runtime_interval_missing = True
            self._previous_buh_steps = None
            self._buh_meter_report_prev = None
        await self._async_dispatch_alerts(snap, source_only=True)
        return snap

    async def _frozen_with_history(
        self, snap: DataSnapshot, *, sample_present: bool = True,
        composite: _AutoSourceChoice | None = None,
    ) -> DataSnapshot:
        """Keep database reports available without advancing acquisition (#1269)."""
        now = snap.last_sample_ts
        snap.report_hold = snap.report_hold or ("partial_source" if sample_present else "missing_source")
        await self._frozen_source_snapshot(snap, sample_present=sample_present)
        # #1632: a split source without a new report is normal, anything else ends the evidence
        self.heat_uptake_now().hold(now, lost=snap.report_hold not in ("repeated_report", "mixed_reports"))
        defrost_capture.hold(self, now, lost=snap.report_hold not in ("repeated_report", "mixed_reports"))
        if getattr(self, "entry", None) is None:
            # Accumulator recovery can run before entry-scoped reporting is ready.
            return snap
        await self._refresh_db_views(now, snap)
        self._publish_cop_history(now, snap)
        await self._refresh_datasheet_state(now, None, None, None)
        snap.datasheet = self._datasheet_cache.get("datasheet")
        snap.datasheet_model = self._datasheet_cache.get("model")
        await self._bounded_refresh("alerts_today", self._refresh_alerts_today(now))
        if self._report_day(self._alerts_today_cache_ts) == self._report_day(now):
            snap.alerts_today = self._alerts_today_cache
        prior = getattr(self, "data", None)
        if (isinstance(prior, DataSnapshot) and snap.state == "running"
                and prior.cycle_start_ts == snap.cycle_start_ts > 0
                and self._report_day(prior.last_sample_ts) == self._report_day(now)):
            snap.display_quality = prior.quality_live if prior.quality_live is not None else prior.display_quality
            if snap.display_quality is not None:
                snap.quality_as_of = prior.quality_as_of or prior.last_sample_ts
        if snap.report_hold == "repeated_report":
            snap.display_balance = dict(self.thermal_battery or {})
        self._display_during_hold(snap, composite)
        self._publish_split_power_display(snap)
        return snap

    def _publish_split_power_display(self, snap: DataSnapshot, *, same_tick: bool = False) -> None:
        backup = getattr(self, "buh_power_sensor", None)
        if not isinstance(backup, str) or not backup:
            return
        if buh_report := DaikinCycleMLCoordinator._fresh_buh_meter_report(self, snap.last_sample_ts):
            snap.display_buh_meter_w = buh_report[0]       # with this tick's heater state (#1570)
        primary = getattr(self, "power_sensor", None)
        cop_entity = getattr(self, "cop_sensor_entity", None)
        states = self.hass.states
        snap.split_power_display = _split_power.observe(
            now=snap.last_sample_ts,
            primary=states.get(primary) if primary else None,
            backup=states.get(backup),
            external=states.get(cop_entity) if cop_entity and snap.cop_source == "cop_sensor" else None,
            external_report=snap.cop_sensor_report_ts, cop=snap.cop, cop_source=snap.cop_source,
            computed_watts=snap.electrical_power_w, computed_source=snap.electrical_power_source,
            source_report=snap.last_success_ts, same_tick=same_tick, backup_off=getattr(self, "_backup_off", False) is True,
        )

    def _display_during_hold(self, snap: DataSnapshot, composite: _AutoSourceChoice | None) -> None:
        """Use independent instruments for display only, never integrate across a gap."""
        def recent(entity: str | None) -> bool:
            if not entity:
                return False
            ts = latest_source_report(self.hass.states, (entity,))
            return ts > 0 and 0 <= snap.last_sample_ts - ts <= 4 * UPDATE_INTERVAL_SECONDS

        if (meter := getattr(self, "power_sensor", None)) and recent(meter) and (not self.buh_power_sensor or (
                recent(self.buh_power_sensor) and self._power_from_buh_meter() is not None)):
            watts = self._power_from_meter()
            if watts is not None and math.isfinite(watts):
                snap.display_meter_w = watts
                snap.display_readings["input_power_w"] = (
                    watts, latest_source_report(self.hass.states, (meter,)),
                )

        # A complete, independently reported frame from the same registered
        # unit can supply an instantaneous balance. Never splice partial frames.
        if (composite is None or composite.mono_missing or not recent(self.source_entity)
                or getattr(composite.mono_state, "state", None) in (None, STATE_UNKNOWN, STATE_UNAVAILABLE)
                or not self._same_telemetry_device(composite.ind_entity_ids)):
            return
        frame = build_compat_view(composite.mono_attrs)
        if (classify_mode(frame) != "heating" or tolerant_on(frame.get(ATTR_DEFROST_OPERATION))
                or (_rps_from_attrs(frame) or 0) <= 0):
            return
        heat = _building_day.space_heat_kw(frame)
        if heat is None or not math.isfinite(heat):
            return
        room = getattr(self, "indoor_temp_entity", None)
        sensor = read_configured_temperature_c(self.hass, room) if recent(room) else None
        indoor, _ = _pick_room(self.options.get(CONF_ROOM_SOURCE) or "auto", sensor,
                               _safe_float_opt(frame.get(ATTR_INDOOR_AMBIENT_R1T)), bool(room))
        outside = self.options.get(CONF_OUTDOOR_SENSOR)
        outdoor = self._building_outdoor(frame) if recent(outside) else _safe_float_opt(frame.get(ATTR_OUTDOOR_AIR_R1T))
        if indoor is not None and not math.isfinite(indoor):
            indoor = None
        if outdoor is not None and not math.isfinite(outdoor):
            outdoor = None
        loss = _thermal_battery.house_loss_kw(getattr(self, "_heat_loss", None) or {}, indoor, outdoor)
        snap.display_balance = {
            "source": "same_device_composite", "heat_pump_kw": round(heat, 2),
            "house_loss_kw": loss, "balance_kw": round(heat - loss, 2) if loss is not None else None,
        }

    @_instrument_tick
    async def _async_update_data(self) -> DataSnapshot:
        now = time.time()
        if self._tick_count <= 2:
            self._startup_mark(f"refresh_{self._tick_count}")
        previous = getattr(self, "data", None)
        # A failed, missing or frozen sample breaks the acquisition interval.
        window = getattr(self, "_hydraulic_window", None)
        self._hydraulic_window: hydraulic_evidence.Window | None = None
        timing_scope = (self.source_type, self.source_entity)
        if getattr(self, "_hydraulic_timing_scope", None) != timing_scope:
            self._hydraulic_timing_scope = timing_scope
            self._monolithic_state_known = False
            self._hydraulic_input_watermarks: hydraulic_evidence.InputWatermarks | None = None
            window = None
        snap = DataSnapshot(
            last_sample_ts=now,
            last_success_ts=getattr(previous, "last_success_ts", 0.0),
            # Installation type is known even before telemetry arrives.
            is_hybrid=self._is_hybrid_install(),
        )
        if self._fresh_buh_meter_report(now) is None:
            self._buh_meter_report_prev = None
        # #1570: the heater state of the last tick proves nothing about this one
        self._backup_off = False
        if buh_report := self._fresh_buh_meter_report(now):
            snap.display_buh_meter_w = buh_report[0]
        self.store.daily_reset_if_needed(now)
        # v1.6.0-C6a: persist OLD-day accumulators BEFORE reset
        _day_now = self._report_day(now)
        if self._runtime_day_key and self._runtime_day_key != _day_now:
            await self._persist_runtime_acc()
        if self._energy_day_key and self._energy_day_key != _day_now:
            await self._persist_energy_acc()
        # v1.9.1 I9: retry restore if startup restore was skipped/failed
        if not self._energy_day_key and self.db is not None:
            await self._restore_energy_acc()
        if not self._runtime_day_key and self.db is not None:
            await self._restore_runtime_acc()
        self._maybe_reset_daily_accumulators(now)
        await self._prepare_unpaired(now)
        # #417: restore a running cycle BEFORE the first detection. The
        # restore ran after the first refresh, whose tick had already
        # opened (and persisted) a new cycle: every HA restart during a
        # run dropped the part before the restart.
        await self._restore_detector_once()
        if self._tick_count == 1:
            self._startup_mark("detector_restored")
        if self._detector_restore_read_failed:
            # Never open and checkpoint a new cycle over unread persisted state.
            raise UpdateFailed("Cycle state temporarily unavailable; retrying recovery")
        self._tick_mark("day_rollover")
        try:
            state: Any = None
            attrs: dict[str, Any] = {}
            p1p2_run_signal_lost = False
            individual: Mapping[str, str] = {}
            p1_values: Mapping[str, Any] = {}
            composite: _AutoSourceChoice | None = None

            if self.source_type == SOURCE_TYPE_AUTO:
                # v1.20.0 #281 T8b: coverage-based AUTO selection.
                choice = self._resolve_auto_source(now)
                if choice.chosen == "individual":
                    composite = choice
                    attrs = choice.ind_attrs
                    individual = choice.ind_attribute_entities
                    await self._report_esp_activity(attrs, now, individual=choice.ind_attribute_entities)
                    snap.attrs = attrs
                    snap.missing_attrs = list(choice.ind_missing)
                    snap.source_entity_ids = choice.ind_entity_ids
                    snap.unavailable_hydraulic_inputs = choice.unavailable_hydraulic_inputs
                    report = latest_source_report(self.hass.states, snap.source_entity_ids)
                    if report:
                        snap.last_success_ts = report
                    _should_freeze = len(attrs) == 0
                else:
                    snap.source_entity_ids = (self.source_entity,)
                    if choice.mono_state is None:
                        await self._report_esp_activity({}, now)
                        return await self._frozen_with_history(snap, sample_present=False)
                    state = choice.mono_state
                    attrs = choice.mono_attrs
                    snap.hydraulics_source_unavailable = getattr(choice.mono_state, "state", None) in (
                        STATE_UNKNOWN, STATE_UNAVAILABLE,
                    )
                    await self._report_esp_activity({} if snap.hydraulics_source_unavailable else attrs, now)
                    snap.attrs = attrs
                    snap.missing_attrs = list(choice.mono_missing)
                    snap.last_success_ts = latest_source_report(self.hass.states, snap.source_entity_ids) or now
                    _should_freeze = _detection_blocked(snap.missing_attrs, attrs)
            elif self.source_type == SOURCE_TYPE_INDIVIDUAL:
                # v1.20.0 #281: ESPAltherma v2 individual entities.
                result = resolve_attrs(self.hass, prefix=self.individual_prefix)
                attrs = dict(result.attrs)
                entities = getattr(result, "entity_ids", {})
                individual = dict(entities)
                await self._report_esp_activity(attrs, now, individual=entities)
                snap.attrs = attrs
                snap.missing_attrs = list(result.missing_required)
                snap.source_entity_ids = tuple(dict.fromkeys(entities.values()))
                report = latest_source_report(self.hass.states, snap.source_entity_ids)
                if report:
                    snap.last_success_ts = report
                _should_freeze = len(attrs) == 0
                # #339 A6: diagnostics show the source for every source type
                self._source_resolution = {
                    "mode": "individual", "prefix": self.individual_prefix,
                    "discovered": result.discovered_count,
                    "missing_required": len(snap.missing_attrs),
                }
            elif self.source_type == SOURCE_TYPE_P1P2:
                # #512: P1/P2 MQTT bridge entities, translated per role
                p1 = self._read_p1p2(now)
                p1_values = p1.values
                # Use actual reports from resolved bridge entities rather
                # than restamping cached MQTT state whenever the poll runs.
                mapping = self._source_resolution.get("mapping") or {}
                try:
                    await self._tick_hybrid_activity(p1, mapping, now)
                except Exception:
                    _LOGGER.debug("Hybrid activity update failed", exc_info=True)
                snap.source_entity_ids = tuple(dict.fromkeys(
                    entity_id for role, entity_id in mapping.items() if role in p1.values
                ))
                attrs = dict(p1.attrs)
                snap.attrs = attrs
                snap.missing_attrs = list(p1.missing_required)
                report = latest_source_report(self.hass.states, snap.source_entity_ids)
                if report:
                    snap.last_success_ts = report
                _should_freeze = _detection_blocked(snap.missing_attrs, attrs)
                # With a mapped On/Off signal, losing that reading is not
                # evidence of a stop while an existing cycle is running.
                p1p2_run_signal_lost = (
                    self.detector.state == "running"
                    and bool(mapping.get("compressor_on"))
                    and "compressor_on" not in p1.values
                    and ATTR_INV_FREQUENCY_RPS not in attrs
                )
            else:  # SOURCE_TYPE_MONOLITHIC
                snap.source_entity_ids = (self.source_entity,)
                state = self.hass.states.get(self.source_entity)
                if state is None:
                    await self._report_esp_activity({}, now)
                    return await self._frozen_with_history(snap, sample_present=False)
                custom_map = (
                    self.options.get("custom_attribute_map")
                    or self.entry.data.get("custom_attribute_map")
                    or self.entry.data.get("attribute_map")
                )
                attrs = read(state, custom_map=custom_map)
                snap.hydraulics_source_unavailable = getattr(state, "state", None) in (
                    STATE_UNKNOWN, STATE_UNAVAILABLE,
                )
                await self._report_esp_activity({} if snap.hydraulics_source_unavailable else attrs, now)
                snap.attrs = attrs
                snap.missing_attrs = missing_required(attrs)
                snap.last_success_ts = latest_source_report(self.hass.states, snap.source_entity_ids) or now
                _should_freeze = _detection_blocked(snap.missing_attrs, attrs)
                self._source_resolution = {
                    "mode": "monolithic", "entity": self.source_entity,
                    "attributes": len(attrs), "custom_map": bool(custom_map),
                    "missing_required": len(snap.missing_attrs),
                }
            source_status = getattr(state, "state", None)
            # Some legacy (e.g. HT) composite sensors always have an unknown
            # scalar state but still publish complete attributes. Only an
            # explicit unavailable state, or loss of a previously known state,
            # establishes that this selected composite has lost its source.
            if source_status not in (None, STATE_UNKNOWN, STATE_UNAVAILABLE):
                self._monolithic_state_known = True
            if source_status == STATE_UNAVAILABLE or (
                    source_status == STATE_UNKNOWN and self._monolithic_state_known):
                snap.last_success_ts = getattr(previous, "last_success_ts", 0.0)
                return await self._frozen_with_history(snap, sample_present=False, composite=composite)
            if individual:
                if not self._accept_individual_sample(snap, individual):
                    # A split stream can refresh one instrument at a time.
                    # Never borrow an AUTO supplement or derive a joint measurement.
                    for role, key in (
                        (ATTR_INV_FREQUENCY_RPS, "input_rps"),
                        (ATTR_FLOW_SENSOR, "input_flow_lmin"),
                        (ATTR_LEAVING_WATER_BEFORE_BUH, "lwt_c"),
                        (ATTR_LEAVING_WATER_AFTER_BUH, "lwt_c"),
                        (ATTR_INLET_WATER_R4T, "return_c"),
                        (ATTR_OUTDOOR_AIR_R1T, "outdoor_c"),
                        (ATTR_LW_SETPOINT, "lw_setpoint_c"),
                        (V2_STATS_HEAT_KEY, "reported_heat_kw"),
                    ):
                        entity = individual.get(role)
                        value = _safe_float_opt(attrs.get(role))
                        if entity and key not in snap.display_readings and value is not None and math.isfinite(value):
                            reported = latest_source_report(self.hass.states, (entity,))
                            if 0 <= now - reported <= 4 * UPDATE_INTERVAL_SECONDS:
                                snap.display_readings[key] = (value, reported)
                    return await self._frozen_with_history(
                        snap, sample_present=False, composite=composite,
                    )
            elif self._individual_reports is not None:
                self._break_individual_interval(now)

            raw = getattr(state, "attributes", None)
            metadata = raw.get(hydraulic_evidence.KEY) if isinstance(raw, Mapping) else None
            input_watermarks = getattr(self, "_hydraulic_input_watermarks", None)
            if metadata is not None and input_watermarks is None:
                input_watermarks = self._hydraulic_input_watermarks = hydraulic_evidence.InputWatermarks()
            if state is not None and input_watermarks is not None:
                if input_watermarks.has_timed_inputs and (
                    not isinstance(metadata, Mapping) or metadata.get("source") != self.source_entity
                ):
                    # No valid timestamps in this composite frame; not a legacy source.
                    snap.hydraulic_observation = {"valid_until": {}}
                    metadata = None
                else:
                    metadata = input_watermarks.qualify(snap, self.source_entity, metadata)
            if _should_freeze:
                if metadata is not None:
                    snap.hydraulic_observation = hydraulic_evidence.Window().update(snap, self.source_entity, metadata)
                # v1.12.1 (#109): freeze detector when source publishes
                # partial attrs. Post-restart ESPAltherma may not be ready;
                # advancing detector with empty rps treats the compressor
                # as off and force-closes the running cycle -> phantom
                # ~60s off-gap -> short_off alert. last_success_ts is
                # intentionally NOT frozen so source_stale still tracks
                # real sensor liveness.
                return await self._freeze_with_unpaired_meter(snap, state)
            if p1p2_run_signal_lost:
                snap.power_w = self._read_power_w()
                if snap.power_w is not None and not math.isfinite(snap.power_w):
                    snap.power_w = None
                if not detect_compressor_on(build_compat_view(attrs), self.options, snap.power_w):
                    return await self._frozen_with_history(snap)
            await self._async_ensure_dhw_present(snap)
            self._track_setpoint(attrs)
            if not p1p2_run_signal_lost:
                snap.power_w = self._read_power_w()
            captured_meter = self._unpaired_power_state
            snap.cop, _cop_src = self._read_cop_effective(now, attrs)
            snap.cop_source = _cop_src
            if _cop_src == "cop_sensor" and self.cop_sensor_entity:
                snap.cop_sensor_report_ts = latest_source_report(self.hass.states, (self.cop_sensor_entity,))
            snap.electrical_power_w, snap.electrical_power_source = self._compute_electrical_power(now, attrs)
            self._publish_split_power_display(snap, same_tick=True)
            # Hybrid (EVLQ) fields — issue #218
            _compat_hybrid = build_compat_view(attrs)
            # #288: bivalent (HP + external boiler) opt-in via the source.
            snap.is_bivalent = _bivalent_present_from_attrs(_compat_hybrid)
            # v1.17.2: boiler_* fields are functional on ALL installs
            # (supplementary electric boiler possible on non-EVLQ units).
            snap.boiler_active = _boiler_active_from_attrs(_compat_hybrid)
            snap.boiler_dhw_active = safe_bool(_compat_hybrid.get(ATTR_BOILER_DHW_DEMAND))
            snap.boiler_heat_active = _boiler_heat_active_from_attrs(_compat_hybrid)
            # v1.17.2: pure hybrid-only indicators are gated on is_hybrid.
            # Non-EVLQ units may still publish these attrs (ESPAltherma
            # template drift), which previously leaked into diagnostics
            # (e.g. 'Hybrid Op. Mode: H/P only' on EPRA/ERLA installs).
            if snap.is_hybrid:
                snap.hybrid_mode = _hybrid_mode_from_attrs(_compat_hybrid)
                snap.boiler_efficiency_cop = _boiler_efficiency_cop_from_attrs(_compat_hybrid)
                snap.inv_freq_secondary = _secondary_rps_from_attrs(_compat_hybrid)
            snap.setpoint_oscillating = self._compute_setpoint_oscillating()
            prev_detector_state = self.detector.state
            # R317: use unit-normalised power (kW->W) so the fallback
            # threshold compares in watts regardless of source sensor unit.
            record = self.detector.update(
                attrs, now=now, power_w=snap.power_w if p1p2_run_signal_lost else self._read_power_w(),
                # v1.17.2: R561 boiler-only close guard needs trusted boiler
                # signals (hybrid, or #288 bivalent opt-in); non-EVLQ
                # template drift would otherwise close running HP cycles.
                boiler_active=snap.boiler_active if _boiler_signals_trusted(snap) else False,
                boiler_heat_active=snap.boiler_heat_active if _boiler_signals_trusted(snap) else False,
                boiler_dhw_active=snap.boiler_dhw_active if _boiler_signals_trusted(snap) else False,
            )
            # #417: also persist when a mode split replaced the running
            # cycle (state stays "running") and every DETECTOR_PERSIST_S
            # while running, so a restore keeps the right start + samples.
            if (
                self.detector.state != prev_detector_state
                or record is not None
                or (
                    self.detector.state == "running"
                    and now - getattr(self, "_detector_persist_ts", 0.0)
                    >= DETECTOR_PERSIST_S
                )
            ):
                self._detector_persist_ts = now
                await self._persist_detector_state()
            self._accumulate_cycle_samples(
                attrs,
                snap=snap,
                boiler_on=(
                    snap.boiler_active is True
                    and _boiler_signals_trusted(snap)
                ),
            )
            self._tick_mark("read_detect")
            if record is not None:
                # v1.12.0 (#105): classify transient before scoring/insert
                record["is_transient"] = int(_classify_transient(record))
                # v1.20.1 #289: capture DHW tank temp for legionella
                # BUH exemption (see _wire_dhw_tank_temp docstring).
                _wire_dhw_tank_temp(record, attrs)
                score_and_count(record, self.options, self.store, now)
                self.store.add_cycle(record)
                snap.last_record = record
                await self._process_new_cycle(record, snap)
                self._tick_mark("cycle_close")
            snap.state = self.detector.state
            snap.dhw_label_idle = self.detector.ramp_down(now)
            snap.mode = self.detector.snapshot().get("mode", "unknown")
            # v1.19.9 #122: track mode transitions for SETTLE_S gate.
            self._track_mode_transition(snap, now)
            snap.cycle_start_ts = float(
                self.detector.snapshot().get("start_ts") or 0.0
            )
            self._tick_buh_and_defrost(
                attrs, now, skip_buh_runtime=self._skip_inline_buh_runtime(snap, state), sample=snap,
            )
            point = self._unpaired_endpoint(now, snap, captured_meter, state)
            self._tick_energy(
                attrs, now,
                mode=snap.mode,
                power_w=snap.power_w,
                cop=snap.cop,
                boiler_on=snap.boiler_active is True and _boiler_signals_trusted(snap),
                **self._energy_observation_flags(now, snap, meter_state=captured_meter, source_state=state),
                unpaired_point=point,
                backup_w=self._last_buh_meter_w if getattr(self, "buh_power_sensor", None) else None,
                cop_source=snap.cop_source,
            )
            await defrost_capture.observe(self, snap, state, individual, captured_meter, p1_values)
            self._tick_mark("accumulate")
            if hasattr(self, "_startup_reports") and len(self._startup_reports) < 2:
                key = f"accumulator_{len(self._startup_reports) + 1}"
                self._startup_mark(key)
                self._startup_reports[key] = latest_source_report(self.hass.states, snap.source_entity_ids or ())
            await self._persist_accumulators_bounded(now)
            self._tick_mark("persist_acc")
            await self._maybe_collect_cop_sample(now, snap)
            self._tick_mark("cop_sample")
            await self._refresh_db_views(now, snap)
            await self._maybe_refresh_quality_live(now, snap)
            self._tick_mark("quality_live")
            await self._maybe_rollup_today_live(time.time())
            self._tick_mark("rollup_today")
            # #570: bounded like the DB views; prod-1 waited 33 s here
            # behind a write that held the database
            await self._bounded_refresh("alerts_today", self._refresh_alerts_today(now))
            self._tick_mark("alerts_today")
            self._publish_cop_history(now, snap)
            snap.alerts_today = self._alerts_today_cache
            snap.stooklijn_advies = self._stooklijn_cache
            snap.errors_total = self._errors_total
            await self._refresh_datasheet_state(
                now,
                self._resolve_lwt_for_datasheet(snap),
                self._resolve_outdoor_temp(snap),
                self._resolve_cop_for_datasheet(snap),
            )
            snap.datasheet = self._datasheet_cache.get("datasheet")
            snap.datasheet_model = self._datasheet_cache.get("model")
            snap.cop_normalized_a7w35 = self._datasheet_cache.get(
                "cop_normalized_a7w35"
            )
            snap.cop_vs_datasheet_pct = self._datasheet_cache.get(
                "cop_vs_datasheet_pct"
            )
            snap.cop_datasheet_ref = {
                k: self._datasheet_cache[k]
                for k in ("cop_datasheet_live", "reference_point",
                          "reference_distance_k", "reference_points_used",
                          "defrost_dip", "lwt_ref")
                if k in self._datasheet_cache
            }
            # #569: an estimate or a unit far below its rated output is
            # shown, not judged: the alert's window only takes judged values
            _not_judged = self._datasheet_not_judged(snap)
            snap.cop_datasheet_ref["not_judged"] = _not_judged
            self._track_cop_ds_pct(
                now, None if _not_judged else snap.cop_vs_datasheet_pct)
            self._record_lwt_motion(now, snap)
            self._record_heat_uptake(now, snap)
            self._tick_mark("datasheet")
            await self._async_dispatch_alerts(snap)
            self._tick_mark("alerts_dispatch")
            await async_check_repairs(
                self.hass, self.entry.entry_id, snap, self
            )
            self._tick_mark("repairs")
            if metadata is not None:
                window = window or hydraulic_evidence.Window()
                snap.hydraulic_observation = window.update(snap, self.source_entity, metadata)
                self._hydraulic_window = window
        except Exception as err:
            self._break_unpaired()
            # A failure before acquisition breaks continuity; a later
            # display/reporting failure must not discard a completed tick.
            if self._last_runtime_tick_ts != now:
                self._runtime_interval_missing = True
                self._previous_buh_steps = None
                self._buh_meter_report_prev = None
            if self._last_energy_tick_ts != now:
                self._energy_interval_missing = True
            snap.errors = 1
            self._errors_total += 1
            snap.errors_total = self._errors_total
            self.heat_uptake_now().hold(now, lost=True)
            defrost_capture.hold(self, now, lost=True)
            _LOGGER.exception("Coordinator update failed: %s", err)
        return snap

    @property
    def daily_summary_recent(self) -> dict[str, Any] | None:
        """v1.7.1: cached recent daily-summary payload (public)."""
        stored = self._daily_summary_recent
        activity = getattr(self, "_hybrid_activity", None)
        if activity is not None:
            now = time.time()
            today = _forecast_day(getattr(self, "hass", None), now)
            if activity.zone == today.zone_key and activity.day == today.local.date().isoformat():
                return {**(stored or {}), "hybrid_activity": activity.summary(now)}
        return stored

    def _hybrid_report_fresh(self, entity: str, now: float) -> bool:
        report = latest_source_report(self.hass.states, (entity,))
        return report > 0 and 0 <= now - report <= _hybrid_stats.EVIDENCE_TTL_S

    async def _report_esp_activity(
        self, attrs: Mapping[str, Any], now: float, *, individual: Mapping[str, str] | None = None,
    ) -> None:
        """Read only explicitly measured ESP signals from the selected source."""
        try:
            if not self._is_hybrid_install():
                return
            if individual is None:
                source = ("esp-monolithic", self.source_entity)
                valid = attrs if self._hybrid_report_fresh(self.source_entity, now) else {}
            else:
                source = ("esp-individual", self.individual_prefix)
                valid = {
                    label: attrs[label] for label in _hybrid_stats.ESP_LABELS
                    if label in attrs and (eid := individual.get(label)) and self._hybrid_report_fresh(eid, now)
                }
            await self._record_hybrid_activity(source, _hybrid_stats.esp_values(valid), now, "demand_proxy")
        except Exception:
            _LOGGER.debug("ESP hybrid activity update failed", exc_info=True)

    async def _tick_hybrid_activity(self, p1: _p1p2.Resolved, mapping: Mapping[str, str], now: float) -> None:
        """Use individually fresh, explicitly mapped hybrid bridge signals only."""
        if not self._is_hybrid_install():
            self._hybrid_activity = None
            return
        source = _hybrid_stats.source_key(mapping)
        if source is None:
            self._source_resolution["hybrid_phase_evidence"] = {
                "poll_ts": now, "status": "incomplete_or_ambiguous_source",
            }
            self._hybrid_activity = None
            return
        values: dict[str, Any] = {}
        evidence: dict[str, dict[str, Any]] = {}
        started = getattr(self, "_hybrid_mqtt_started", None)
        receipt_status: dict[str, str] = {}
        receipts = exact_phase_reports(
            self.hass, mapping, p1.values, now=now, mono_now=time.monotonic(),
            started=started, ttl=_hybrid_stats.EVIDENCE_TTL_S, receipt_status=receipt_status,
        ) if started is not None else {}
        for role in (*_hybrid_stats.ROLES, "op_heating", "op_cooling", "threeway_valve"):
            eid = mapping.get(role)
            report = latest_source_report(self.hass.states, (eid,)) if eid else 0.0
            age = now - report if report > 0 else None
            receipt = receipts.get(role)
            supplemental = False
            if receipt is not None and (age is None or age > _hybrid_stats.EVIDENCE_TTL_S):
                report, age = receipt, now - receipt
                supplemental = True
            if not eid:
                status = "not_mapped"
            elif role not in p1.values:
                status = "invalid_value" if role in p1.rejected else "no_value"
            elif age is None:
                status = "no_report"
            elif age < 0:
                status = "future_report"
            elif age > _hybrid_stats.EVIDENCE_TTL_S:
                status = "stale"
            else:
                status = "fresh"
                values[role] = p1.values[role]
            evidence[role] = {"status": status, "last_reported_ts": report or None, "age_s": age}
            if supplemental:
                evidence[role]["source"] = "exact_mqtt_receipt"
            elif status in ("stale", "no_report") and role in receipt_status:
                evidence[role]["receipt_status"] = receipt_status[role]
        if values.get("op_cooling") == "ON" or values.get("threeway_valve") == "ON":
            values["op_heating"] = "OFF"
        compressor, phase = _hybrid_stats.evidence(values)
        self._source_resolution["hybrid_phase_evidence"] = {
            "poll_ts": now, "status": "sampled", "max_report_age_s": _hybrid_stats.EVIDENCE_TTL_S,
            "compressor_verified": compressor is not None, "phase": phase,
            "heating_mode": values.get("op_heating"), "roles": evidence,
        }
        await self._record_hybrid_activity(source, values, now, "bridge_status")

    _hybrid_others: Sequence[Mapping[str, Any]] = ()

    async def _record_hybrid_activity(
        self, source: tuple[str, ...], values: Mapping[str, Any], now: float, boiler_evidence: str,
    ) -> None:
        today = _forecast_day(self.hass, now)
        day = today.local.date().isoformat()
        acc = getattr(self, "_hybrid_activity", None)
        if acc is None or (acc.day, acc.zone, acc.source) != (day, today.zone_key, source):
            try:
                rows: list[Mapping[str, Any]] = []
                if acc is not None:
                    # The live snapshot already contains more recent observations than
                    # disk. Never replace it with an older row after a failed write.
                    rows = [acc.dump(), *self._hybrid_others]
                    await self._persist_hybrid_activity(now)
                elif self.db is not None:
                    saved = await self.db.async_get_model_state("hybrid_activity_v1")
                    if isinstance(saved, dict):
                        rows = [saved, *(saved.get("others") or ())]
                acc = _hybrid_stats.Activity(day, today.zone_key, source, boiler_evidence=boiler_evidence)
                # #1742: a dropout can move AUTO to its other source. Keep the day of both.
                others = [
                    {k: v for k, v in row.items() if k != "others"} for row in rows
                    if row.get("source") != list(source) and (row.get("day"), row.get("zone")) == (day, today.zone_key)
                ][:_hybrid_stats.MAX_OTHERS]
                acc.restore(next((row for row in rows if row.get("source") == list(source)), None),
                            today.today, today.tomorrow)
            except Exception:
                _LOGGER.debug("Hybrid activity restore failed", exc_info=True)
                self._hybrid_activity = None       # read again next time, before anything is saved
                return
            self._hybrid_activity = acc
            self._hybrid_others = others
            self._hybrid_activity_saved_ts = now
        starts_before = acc.compressor_starts
        acc.tick(now, values)
        if (acc.compressor_starts != starts_before
                or now - self._hybrid_activity_saved_ts >= 300.0):
            await self._persist_hybrid_activity(now)

    async def _persist_hybrid_activity(self, now: float | None = None) -> None:
        activity = getattr(self, "_hybrid_activity", None)
        if self.db is None or activity is None:
            return
        self._hybrid_activity_saved_ts = time.time() if now is None else now
        try:
            await self.db.async_set_model_state(
                "hybrid_activity_v1", {**activity.dump(), "others": self._hybrid_others})
        except Exception:
            _LOGGER.debug("Hybrid activity save failed", exc_info=True)

    async def _refresh_daily_summary_recent(self) -> None:
        """v1.7.1: refresh cached recent daily-summary payload (all days)."""
        if self.db is None:
            return
        try:
            rows = await self.db.async_daily_summary(days=36500)
        except Exception:
            _LOGGER.exception("daily_summary recent refresh failed")
            return
        try:
            await self.db.async_quality_now(rows, getattr(self, "options", None) or {})  # #1574
        except (sqlite3.Error, RuntimeError):
            _LOGGER.warning("day scores under the current rule unavailable", exc_info=True)
        events: dict[str, dict[str, Any]] = {}
        try:
            ev = await self.db.async_runtime_events_by_day(preserve_unknown_defrost=True)
            if isinstance(ev, dict):
                events = ev
        except Exception:
            _LOGGER.warning("runtime events by day failed", exc_info=True)
        payload = _compute_daily_summary_recent(rows, events)
        today = datetime.date.fromisoformat(self._report_day(time.time()))
        # Match the Daily Summary card's largest window: today plus 29 prior
        # report-calendar days, independently of when the oldest cycle began.
        payload["_event_window"] = (
            (today - timedelta(days=29)).isoformat(), today.isoformat()
        )
        self._daily_summary_recent = payload

    @property
    def runtime_snapshot(self) -> dict[str, float]:
        """Read-only snapshot of runtime/BUH/defrost accumulators (R216)."""
        payload: dict[str, Any] = {
            "buh_step1_s": self._buh_step1_s,
            "buh_step2_s": self._buh_step2_s,
            "buh_total_s": self._buh_total_s,  # v1.22.7: wall-time
            "buh_defrost_s": self._buh_defrost_s,
            "buh_meter_kwh": self._buh_meter_kwh,  # #515
            "defrost_count": float(self._defrost_count_today),
            "defrost_duration_s": self._defrost_duration_s,
            "last_defrost_ts": self._last_defrost_ts,
            "defrost_start_ts": self._defrost_start_ts,  # v1.20.0 #280
            "prev_defrost": self._prev_defrost,  # v1.20.0 #280
            "defrost_prior_s": self._defrost_prior_s,  # v1.20.0 #280
        }
        return payload

    @property
    def energy_snapshot(self) -> dict[str, dict[str, float]]:
        """Read-only snapshot of energy accumulators (R216).

        v1.11.3: returns the high-water-mark, not the live accumulator.
        Guarantees the total_increasing contract the recorder enforces:
        a value reported once must never be reported lower within the
        same day. The live accumulator can transiently dip (e.g. a
        throttled DB persist being restored over a newer in-memory value),
        but the HWM never does. Day rollover resets both together, which
        the recorder correctly interprets as a new accumulation period.
        """
        self._ensure_energy_acc()  # guarantees _energy_hwm exists too
        return {mode: dict(vals) for mode, vals in self._energy_hwm.items()}

    def _unattributed_heat_modes(self) -> set[str]:
        modes: set[str] = self.__dict__.setdefault("_energy_unattributed_heat_modes", set())
        return modes

    def _restore_unattributed_heat_modes(self, payload: dict[str, Any]) -> None:
        self._unattributed_heat_modes().update(
            m for m in ("heating", "dhw", "cooling")
            if payload.get(f"{m}_boiler_heat_unattributed") is True
        )

    def _ensure_energy_acc(self) -> dict[str, dict[str, float]]:
        """Return the instance-owned energy accumulator dict.

        Lazy-init: needed because __new__-based tests skip __init__.
        Without this, _tick_energy would mutate a class-shared dict.

        v1.11.3: also lazy-inits _energy_hwm (high-water-mark) so
        __new__-based tests and restored-from-DB paths always have it.
        """
        acc = self.__dict__.get("_energy_acc")
        if acc is None:
            acc = {
                "heating": {"th": 0.0, "el": 0.0},
                "dhw":     {"th": 0.0, "el": 0.0},
                "cooling": {"th": 0.0, "el": 0.0},
            }
            self._energy_acc = acc
        hwm = self.__dict__.get("_energy_hwm")
        if hwm is None:
            self._energy_hwm = {
                "heating": {"th": 0.0, "el": 0.0},
                "dhw":     {"th": 0.0, "el": 0.0},
                "cooling": {"th": 0.0, "el": 0.0},
            }
        return acc

    def _report_zone(self) -> datetime.tzinfo | None:
        return _report_sources.report_zone(getattr(self, "hass", None))

    def _report_day(self, now: float) -> str:
        return _report_sources.local_day(now, self._report_zone())

    def _maybe_reset_daily_accumulators(self, now: float) -> None:
        """Reset runtime + energy accumulators on local-day boundary.

        Persist-before-reset is done by _async_update_data.
        Throttled persist after each tick via _maybe_persist_accumulators.
        """
        day = self._report_day(now)
        # I8: decoupled gates — runtime and energy resets are independent so
        # that a failed restore in one subsystem cannot wipe the other.
        if self._runtime_day_key != day:
            self._runtime_day_key = day
            # v1.19.9 #123: reset cop reject counter on day boundary.
            self._cop_rejected_today_count = 0
            self._cop_rejected_today_first_ts = 0.0
            self._cop_rejected_day_key = day
            self._buh_step1_s = 0.0
            self._buh_step2_s = 0.0
            self._buh_total_s = 0.0  # v1.22.7
            self._buh_defrost_s = 0.0
            self._buh_meter_kwh = 0.0  # #515
            # Midnight resets totals, but a recent observed ON is not a
            # second start. Open the new day's duration only on its first
            # ON sample; do not infer duration across an unobserved boundary.
            seen = self._defrost_on_ts or self._defrost_start_ts
            self._prev_defrost = (
                self._prev_defrost and seen is not None
                and 0 <= now - seen <= DEFROST_GAP_S
            )
            self._defrost_on_ts = seen if self._prev_defrost else None
            self._defrost_start_ts = None
            self._defrost_count_today = 0
            self._defrost_duration_s = 0.0
            self._defrost_prior_s = None  # v1.20.0 #280
            self._outdoor_sum = 0.0  # #508
            self._building_acc = _building_day.new_acc()  # #495
            self._outdoor_s = 0.0
            self._outdoor_min = None
            self._outdoor_max = None
            self._source_fresh_s = 0.0
        if self._energy_day_key != day:
            self._energy_evidence = None
            self._energy_evidence_previous = None
            self._unattributed_heat_modes().clear()
            self._energy_day_key = day
            self._energy_acc = {
                "heating": {"th": 0.0, "el": 0.0},
                "dhw":     {"th": 0.0, "el": 0.0},
                "cooling": {"th": 0.0, "el": 0.0},
            }
            self._energy_hwm = {
                "heating": {"th": 0.0, "el": 0.0},
                "dhw":     {"th": 0.0, "el": 0.0},
                "cooling": {"th": 0.0, "el": 0.0},
            }

    async def _persist_runtime_acc(self) -> None:
        """Persist runtime accumulators to model_state. Never raises.

        v1.9.1 I9: self-healing guard. Same rationale as _persist_energy_acc.
        """
        if self.db is None or not self._runtime_day_key:
            return
        try:
            existing = await self.db.async_get_model_state(
                f"runtime_acc.{self._runtime_day_key}"
            )
            unread = self._runtime_unread_day == self._runtime_day_key
            if unread:
                self._runtime_unread_day = None  # the previous row was read, even if it is absent
            if (
                isinstance(existing, dict)
                and existing.get("day") == self._runtime_day_key
            ):
                # Durations overlap and a new process may run for longer than
                # the stored portion of an unread day. A summed duration is
                # not proof that the stored history was already restored.
                memory = {
                    "buh_step1_s": self._buh_step1_s,
                    "buh_step2_s": self._buh_step2_s,
                    "buh_total_s": self._buh_total_s,
                    "buh_defrost_s": self._buh_defrost_s,
                    "buh_meter_kwh": self._buh_meter_kwh,
                    "defrost_count": self._defrost_count_today,
                    "defrost_duration_s": self._defrost_duration_s,
                    "outdoor_s": self._outdoor_s,
                    "source_fresh_s": self._source_fresh_s,
                }
                if unread or any(float(existing.get(key) or 0.0) > value for key, value in memory.items()):
                    _LOGGER.warning("runtime_acc: refusing overwrite of unread or ahead day; restoring from DB")
                    self._buh_step1_s = float(existing.get("buh_step1_s", 0.0))
                    self._buh_step2_s = float(existing.get("buh_step2_s", 0.0))
                    # v1.22.7: backfill for pre-v1.22.7 payloads (no buh_total_s key)
                    self._buh_total_s = float(existing.get(
                        "buh_total_s",
                        max(self._buh_step1_s, self._buh_step2_s),
                    ))
                    self._buh_meter_kwh = float(existing.get("buh_meter_kwh", 0.0))
                    self._buh_defrost_s = float(existing.get("buh_defrost_s", 0.0))
                    self._defrost_count_today = int(existing.get("defrost_count", 0))
                    self._defrost_duration_s = float(
                        existing.get("defrost_duration_s", 0.0)
                    )
                    self._last_defrost_ts = float(
                        existing.get("last_defrost_ts", 0.0)
                    )
                    self._restore_report_acc(existing)  # #508
                    return
            await self.db.async_set_model_state(
                f"runtime_acc.{self._runtime_day_key}",
                {
                    "day": self._runtime_day_key,
                    "buh_step1_s": self._buh_step1_s,
                    "buh_step2_s": self._buh_step2_s,
                    "buh_total_s": self._buh_total_s,  # v1.22.7
                    "buh_defrost_s": self._buh_defrost_s,
                    "buh_meter_kwh": self._buh_meter_kwh,  # #515
                    "defrost_count": self._defrost_count_today,
                    "defrost_duration_s": self._defrost_duration_s,
                    "last_defrost_ts": self._last_defrost_ts,
                    "defrost_start_ts": self._defrost_start_ts,
                    "defrost_on_ts": self._defrost_on_ts,
                    "prev_defrost": self._prev_defrost,
                    "defrost_prior_s": self._defrost_prior_s,
                    **self._report_acc_payload(),  # #508
                },
            )
        except Exception:
            _LOGGER.exception("runtime_acc persist failed")

    async def _persist_energy_acc(self) -> None:
        """Persist energy accumulators to model_state. Never raises.

        v1.9.1 I9: self-healing guard. If the DB already contains a higher
        total than memory (typically after a failed restore zeroed memory
        but the DB still holds real data), restore from DB instead of
        overwriting. Prevents the boot-wipe loop where every restart
        silently destroys the day's accumulated energy.
        """
        self._ensure_energy_acc()  # guarantees _energy_hwm on __new__-tests
        if self.db is None or not self._energy_day_key:
            return
        try:
            existing = await self.db.async_get_model_state(
                f"energy_acc.{self._energy_day_key}"
            )
            unread = self._energy_unread_day == self._energy_day_key
            if unread:
                self._energy_unread_day = None
            if (
                isinstance(existing, dict)
                and existing.get("day") == self._energy_day_key
            ):
                self._restore_unattributed_heat_modes(existing)
                # Heating, DHW, cooling and electrical/thermal totals are
                # independent. A larger new DHW total is not evidence that
                # the previous heating total was restored.
                restore = unread or any(
                    float(existing.get(f"{m}_{k}_kwh") or 0.0) > self._energy_acc[m][k]
                    for m in ("heating", "dhw", "cooling")
                    for k in ("th", "el")
                )
                if restore:
                    _LOGGER.warning("energy_acc: refusing overwrite of unread or ahead day; restoring from DB")
                    self._energy_acc = {
                        m: {
                            "th": float(existing.get(f"{m}_th_kwh") or 0.0),
                            "el": float(existing.get(f"{m}_el_kwh") or 0.0),
                        }
                        for m in ("heating", "dhw", "cooling")
                    }
                for m in ("heating", "dhw", "cooling"):
                    for k in ("th", "el"):
                        loaded_hwm = float(
                            existing.get(f"{m}_{k}_hwm_kwh") or 0.0
                        )
                        self._energy_hwm[m][k] = max(
                            self._energy_hwm[m][k],
                            loaded_hwm,
                            self._energy_acc[m][k],
                        )
                if restore:
                    self._energy_evidence = _energy_evidence.load(existing.get(_energy_evidence.KEY))
                    self._energy_evidence_previous = None
                    new_markers = {
                        f"{mode}_boiler_heat_unattributed": True
                        for mode in self._unattributed_heat_modes()
                        if existing.get(f"{mode}_boiler_heat_unattributed") is not True
                    }
                    if new_markers:
                        await self.db.async_set_model_state(
                            f"energy_acc.{self._energy_day_key}", {**existing, **new_markers}
                        )
                    return
            payload: dict[str, Any] = {"day": self._energy_day_key}
            if self._energy_evidence is not None:
                payload[_energy_evidence.KEY] = self._energy_evidence
            for mode in ("heating", "dhw", "cooling"):
                payload[f"{mode}_th_kwh"] = self._energy_acc[mode]["th"]
                payload[f"{mode}_el_kwh"] = self._energy_acc[mode]["el"]
                payload[f"{mode}_th_hwm_kwh"] = self._energy_hwm[mode]["th"]
                payload[f"{mode}_el_hwm_kwh"] = self._energy_hwm[mode]["el"]
                if mode in self._unattributed_heat_modes():
                    payload[f"{mode}_boiler_heat_unattributed"] = True
            await self.db.async_set_model_state(
                f"energy_acc.{self._energy_day_key}", payload
            )
        except Exception:
            _LOGGER.exception("energy_acc persist failed")

    async def _restore_runtime_acc(self) -> bool:
        """R310: rehydrate runtime accumulators. Never raises."""
        if self.db is None:
            return False
        try:
            now = time.time()
            today = self._report_day(now)
            self._runtime_unread_day = today
            payload = await self.db.async_get_model_state(
                f"runtime_acc.{today}"
            )
            self._runtime_unread_day = None
            # A restart just after midnight may have no row for today.
            # Only recover the previous day's edge, never its totals. A
            # current row (including an observed OFF) takes precedence.
            previous_day = self._report_day(now - DEFROST_GAP_S)
            if (
                payload is None and previous_day != today
                and isinstance(previous := await self.db.async_get_model_state(
                    f"runtime_acc.{previous_day}"
                ), dict)
                and previous.get("day") == previous_day
                and previous.get("prev_defrost") is True
            ):
                # #1452 (from main): before the HA-calendar cutover the host
                # owned this key and the cycle start was the only persisted
                # ON timestamp.
                legacy = "defrost_on_ts" not in previous
                last_on = _safe_float_opt(previous.get(
                    "defrost_start_ts" if legacy else "defrost_on_ts"
                ))
                if last_on is not None and 0 <= now - last_on <= DEFROST_GAP_S:
                    edge_day = (
                        datetime.date.fromtimestamp(last_on).isoformat()
                        if legacy else self._report_day(last_on)
                    )
                    if edge_day == previous_day:
                        self._prev_defrost = True
                        self._defrost_on_ts = last_on
                        return False  # no accumulator row for today
            if not isinstance(payload, dict):
                _LOGGER.warning(
                    "runtime_acc restore: payload not dict (type=%s)",
                    type(payload).__name__,
                )
                return False
            if payload.get("day") != today:
                _LOGGER.warning(
                    "runtime_acc restore: day mismatch (db=%s today=%s)",
                    payload.get("day"), today,
                )
                return False
            self._buh_step1_s = float(payload.get("buh_step1_s", 0.0))
            self._buh_step2_s = float(payload.get("buh_step2_s", 0.0))
            self._buh_total_s = float(payload.get(
                "buh_total_s",
                max(self._buh_step1_s, self._buh_step2_s),
            ))  # v1.22.7: wall-time counter; migration backfills via max()
            self._buh_meter_kwh = float(payload.get("buh_meter_kwh", 0.0))  # #515
            self._buh_defrost_s = float(payload.get("buh_defrost_s", 0.0))
            self._defrost_count_today = int(payload.get("defrost_count", 0))
            self._defrost_duration_s = float(
                payload.get("defrost_duration_s", 0.0)
            )
            self._last_defrost_ts = float(
                payload.get("last_defrost_ts", 0.0)
            )
            self._defrost_start_ts = payload.get("defrost_start_ts")  # v1.20.0 #280
            self._prev_defrost = bool(payload.get("prev_defrost", False))  # v1.20.0 #280
            self._defrost_prior_s = payload.get("defrost_prior_s")  # v1.20.0 #280
            seen = _safe_float_opt(payload.get("defrost_on_ts"))
            self._defrost_on_ts = None
            if self._prev_defrost and seen is not None and 0 < seen <= now:
                # Keep the observed edge, but start a new duration segment
                # only after the next observation. Downtime is not measured.
                self._defrost_on_ts = seen
                self._defrost_start_ts = None
                self._defrost_prior_s = None
            self._restore_report_acc(payload)  # #508
            self._runtime_day_key = today
            _LOGGER.info(
                "runtime_acc restored: day=%s buh_s1=%.1f buh_s2=%.1f defrost_n=%d",
                today, self._buh_step1_s, self._buh_step2_s,
                self._defrost_count_today,
            )
            return True
        except Exception:
            _LOGGER.exception("runtime_acc restore failed")
            return False

    async def _maybe_backfill_daily_summary(self) -> None:
        """v1.7.0: one-shot backfill of daily_summary on startup."""
        if self.db is None:
            return
        try:
            await self.db.async_backfill_daily_summary()
        except Exception:
            _LOGGER.exception("daily_summary backfill failed")
            return
        await self._refresh_daily_summary_recent()

    async def _restore_energy_acc(self) -> bool:
        """R310: rehydrate energy accumulators. Never raises."""
        if self.db is None:
            return False
        try:
            # v1.11.3: guarantees _energy_hwm exists even on __new__-based
            # tests (which skip __init__). Same lazy-init pattern as
            # _ensure_energy_acc for _energy_acc itself.
            self._ensure_energy_acc()
            today = self._report_day(time.time())
            unread = self._energy_unread_day == today
            self._energy_unread_day = today
            payload = await self.db.async_get_model_state(
                f"energy_acc.{today}"
            )
            self._energy_unread_day = None
            if not isinstance(payload, dict):
                _LOGGER.warning(
                    "energy_acc restore: payload not dict (type=%s)",
                    type(payload).__name__,
                )
                return False
            if payload.get("day") != today:
                _LOGGER.warning(
                    "energy_acc restore: day mismatch (db=%s today=%s)",
                    payload.get("day"), today,
                )
                return False
            loaded = {
                "heating": {
                    "th": float(payload.get("heating_th_kwh", 0.0)),
                    "el": float(payload.get("heating_el_kwh", 0.0)),
                },
                "dhw": {
                    "th": float(payload.get("dhw_th_kwh", 0.0)),
                    "el": float(payload.get("dhw_el_kwh", 0.0)),
                },
                "cooling": {
                    "th": float(payload.get("cooling_th_kwh", 0.0)),
                    "el": float(payload.get("cooling_el_kwh", 0.0)),
                },
            }
            same_day = (self._energy_day_key == today)
            if not same_day or unread or self._energy_evidence is None:
                self._energy_evidence = _energy_evidence.load(payload.get(_energy_evidence.KEY))
                self._energy_evidence_previous = None
            if not same_day:
                self._unattributed_heat_modes().clear()
            self._restore_unattributed_heat_modes(payload)
            for m in ("heating", "dhw", "cooling"):
                for k in ("th", "el"):
                    if same_day and not unread:
                        # v1.11.3: merge, never lower. DB is up to 300s stale.
                        self._energy_acc[m][k] = max(
                            self._energy_acc[m][k], loaded[m][k]
                        )
                    else:
                        self._energy_acc[m][k] = loaded[m][k]
                    loaded_hwm = float(
                        payload.get(f"{m}_{k}_hwm_kwh") or 0.0
                    )
                    if same_day:
                        self._energy_hwm[m][k] = max(
                            self._energy_hwm[m][k], loaded_hwm
                        )
                    else:
                        self._energy_hwm[m][k] = loaded_hwm
                    if self._energy_acc[m][k] > self._energy_hwm[m][k]:
                        self._energy_hwm[m][k] = self._energy_acc[m][k]
            self._energy_day_key = today
            _LOGGER.info(
                "energy_acc restored: day=%s heating_el=%.3f heating_th=%.3f dhw_el=%.3f dhw_th=%.3f",
                today,
                self._energy_acc["heating"]["el"],
                self._energy_acc["heating"]["th"],
                self._energy_acc["dhw"]["el"],
                self._energy_acc["dhw"]["th"],
            )
            return True
        except Exception:
            _LOGGER.exception("energy_acc restore failed")
            return False

    def _cop_combined_from_energy(self, now: float) -> dict[str, Any]:
        """Today's COP from the day's heat and electricity, as reports do (#1881).

        The mean of the samples stays where the heat may include a boiler's.
        """
        cache = self._cop_today_cache
        if ("cop" not in cache or self._energy_day_key != self._report_day(now)
                or self._is_hybrid_install() or self._unattributed_heat_modes()):
            return cache
        energy = self.energy_snapshot.values()
        el, th = (sum(m[k] for m in energy) for k in ("el", "th"))
        return {**cache, "cop": round(th / el, 2)} if el >= 0.1 and th > 0 else cache

    def _publish_cop_history(self, now: float, snap: DataSnapshot) -> None:
        """Publish recorded values independently of live acquisition (#1267)."""
        # A busy DB or a late refresh can span local midnight.
        if self._cop_today_cache_day_start == _forecast_day(self.hass, now).today:
            snap.cop_today = self._cop_today_heating_cache
            snap.cop_combined_today = self._cop_combined_from_energy(now)
        snap.spf_state = self._spf_state_cache
        snap.cop_hourly_day = self._cop_hourly_cache.get("day", {})
        snap.cop_hourly_week = self._cop_hourly_cache.get("week", {})
        snap.cop_hourly_month = self._cop_hourly_cache.get("month", {})
        snap.cop_curve_recent = self._cop_hourly_cache.get(
            "curve_recent", {}
        )
        _deg = self._cop_degradation_cache.get("degradation", {})
        _tr = self._cop_degradation_cache.get("trend", {})
        snap.cop_degradation_status = _deg.get("severity", "none")
        snap.cop_degradation_week_pct = _deg.get("week_pct")
        snap.cop_trend_30d = _tr.get("trend_30d")
        snap.cop_degradation_detail = _deg
        snap.cop_trend_detail = _tr

    async def _refresh_db_views(self, now: float, snap: DataSnapshot | None = None) -> None:
        """#515: the database reads of a tick (COP today, heating curve,
        hourly COP, degradation, SPF). Skipped while the accumulator write
        still holds the database; each may hold the tick REFRESH_TICK_BUDGET_S,
        a slower one finishes in the background (prod: 4-17 s ticks)."""
        if self._db_write_pending():
            self._tick_mark("db_busy")
            return
        for phase, fn in (
            ("cop_today", self._refresh_cop_today),
            ("stooklijn", self._maybe_refresh_stooklijn if snap is None else
             lambda ts: self._maybe_refresh_stooklijn(ts, snapshot=snap)),
            ("cop_hourly", self._maybe_refresh_cop_hourly),
            ("cop_degradation", self._maybe_refresh_cop_degradation),
            ("spf", self._maybe_refresh_spf if snap is None or not snap.report_hold else
             lambda ts: self._maybe_refresh_spf(ts, persist=False)),
        ):
            if phase == "stooklijn" and snap is not None and snap.report_hold:
                continue  # Live heating-curve advice needs an accepted observation.
            await self._bounded_refresh(phase, fn(now))
            self._tick_mark(phase)

    async def _async_stop_bounded_refreshes(self) -> None:
        """Retire only this entry's refreshes before its database is closed.

        A refresh may have left its calling tick after the time budget. Stop
        admission first and wait for cancellation cleanup, not just cancel().
        """
        self._refresh_stopping = True
        tasks: dict[str, asyncio.Future[None]] = getattr(self, "_refresh_tasks", {})
        drain: asyncio.Future[list[None | BaseException]] | None = getattr(self, "_refresh_stop_task", None)
        if drain is None:
            pending = [task for task in tasks.values() if not task.done()]
            for task in pending:
                task.cancel()
            # Retain this drain across caller cancellation. A retried unload
            # must not cancel the same child a second time during its cleanup.
            drain = asyncio.gather(*pending, return_exceptions=True)
            self._refresh_stop_task = drain
        await asyncio.shield(drain)
        tasks.clear()

    async def _bounded_refresh(self, name: str, coro: Coroutine[Any, Any, None]) -> None:
        """Run one refresh; past the budget it goes on in the background and
        the same refresh is not started again until it is done."""
        if getattr(self, "_refresh_stopping", False):
            coro.close()
            return
        tasks: dict[str, asyncio.Future[None]] | None = getattr(self, "_refresh_tasks", None)
        if tasks is None:
            tasks = {}
            self._refresh_tasks = tasks
        pending = tasks.get(name)
        if pending is not None and not pending.done():
            coro.close()
            return
        task = asyncio.ensure_future(coro)
        tasks[name] = task
        t0 = time.monotonic()
        # M7.5: asyncio.wait, not wait_for(shield()): on Python 3.13+ a shielded
        # task that fails after the timeout is also logged by asyncio as
        # "Error doing job ... exception in shielded future" (an ERROR next to
        # our warning). asyncio.wait never cancels nor wraps the task.
        done, _ = await asyncio.wait({task}, timeout=REFRESH_TICK_BUDGET_S)
        if done:
            if task.cancelled() and getattr(self, "_refresh_stopping", False):
                return              # only the entry's intentional retirement
            task.result()           # a failure inside the budget raises here, as before
            return
        task.add_done_callback(_log_late_refresh)
        task.add_done_callback(self._late_task_timer(name, t0))
        _LOGGER.debug("%s slower than %.0fs; tick continues", name, REFRESH_TICK_BUDGET_S)

    def _late_task_timer(self, name: str, t0: float) -> Callable[[asyncio.Future[None]], None]:
        """#570: record how long a step that outran its tick budget took in
        total (diagnostics ``coordinator_timing.late_tasks``): a slow tick
        names the step that waited, this names the step that held the DB."""
        def done(_task: asyncio.Future[None]) -> None:
            late: dict[str, dict[str, Any]] = getattr(self, "_late_tasks", None) or {}
            self._late_tasks = late
            dur = round(time.monotonic() - t0, 2)
            prev = late.get(name) or {}
            late[name] = {"count": int(prev.get("count") or 0) + 1, "last_s": dur,
                          "max_s": max(dur, float(prev.get("max_s") or 0.0)),
                          "max_ts": time.time() if dur >= float(prev.get("max_s") or 0.0)
                          else prev.get("max_ts")}
        return done

    def _db_write_pending(self) -> bool:
        """#515: the accumulator write still holds the database. After
        DB_BUSY_MAX_SKIPS ticks in a row the refreshes run anyway."""
        pending = getattr(self, "_persist_task", None)
        if pending is None or pending.done():
            self._db_busy_skips = 0
            return False
        skips = int(getattr(self, "_db_busy_skips", 0)) + 1
        if skips > DB_BUSY_MAX_SKIPS:
            self._db_busy_skips = 0
            return False
        self._db_busy_skips = skips
        return True

    async def _persist_accumulators_bounded(self, now: float) -> None:
        """Allow fast checkpoints to finish before reading DB views.

        Hand off slow writes after a short grace period. Keep one task so the
        following tick cannot overlap it and shutdown can drain it in order.
        """
        pending = getattr(self, "_persist_task", None)
        if pending is not None and not pending.done():
            return
        task = asyncio.ensure_future(self._maybe_persist_accumulators(now))
        self._persist_task = task
        t0 = time.monotonic()
        done, _ = await asyncio.wait({task}, timeout=min(PERSIST_INLINE_GRACE_S, PERSIST_TICK_BUDGET_S))
        if done:
            task.result()
            return
        task.add_done_callback(_log_late_refresh)
        task.add_done_callback(self._late_task_timer("persist_acc", t0))

    async def _maybe_persist_accumulators(self, now: float) -> None:
        """Persist runtime + energy accumulators throttled at 30s.

        Called from _async_update_data after each tick. Without this,
        accumulators are lost on HA restart (C5a known gap).

        v1.12.0: interval reduced 300s -> 30s to align with the tick.
        Bounds hard-crash loss to at most one tick instead of up to
        five minutes. Write amplification is negligible in WAL mode.
        """
        interval = ENERGY_PERSIST_INTERVAL_S
        if (now - self._last_runtime_persist_ts) >= interval:
            await self._persist_runtime_acc()
            await self._persist_forecast_acc()
            self._last_runtime_persist_ts = now
        if (now - self._last_energy_persist_ts) >= interval:
            await self._persist_energy_acc()
            await self._persist_unpaired()
            self._last_energy_persist_ts = now
        await self._maybe_refresh_weather(now)  # #547 A PR 4 (hourly)

    def _p1p2_mapping(self, now: float) -> dict[str, str]:
        """#512: the saved role map, else the detected one (refreshed every 10 min)."""
        if self.p1p2_map:
            return self.p1p2_map
        if self._p1p2_detected is None or now - self._p1p2_detected_ts >= P1P2_REDETECT_S:
            prefix = self.p1p2_prefix if self.p1p2_prefix is not None else self._p1p2_detected_prefix
            det = _p1p2.detect(self.hass.states.async_entity_ids(), prefix)
            self._p1p2_detected = det.mapping
            self._p1p2_detected_prefix = det.prefix
            self._p1p2_detected_ts = now
        return self._p1p2_detected or {}

    @property
    def installer_settings(self) -> dict[str, Any]:
        """#512: field settings read from the P1/P2 bridge (empty otherwise)."""
        return _p1p2.field_summary(self._p1p2_fields) if self.source_type == SOURCE_TYPE_P1P2 else {}

    def _read_p1p2(self, now: float) -> _p1p2.Resolved:
        """#512: read the bridge's entities as ESPAltherma attributes. Never raises."""
        mapping = self._p1p2_mapping(now)

        def state_of(eid: str) -> Any:
            st = self.hass.states.get(eid)
            return st.state if st is not None else None

        units = p1p2_telemetry_units.targets(mapping)
        res = _p1p2.resolve(
            mapping, lambda eid: p1p2_telemetry_units.value(self.hass.states.get(eid), units.get(eid, set())),
        )
        prefix = self._p1p2_detected_prefix if not self.p1p2_map else self.p1p2_prefix
        if prefix is None and self.p1p2_map:
            # Infer only from this user's mapped entities, never other bridges.
            prefix = _p1p2.detect(mapping.values()).prefix
        self._p1p2_field_prefix = prefix
        if not self._p1p2_fields_ts or now - self._p1p2_fields_ts >= P1P2_REDETECT_S:
            # the installer's field settings change rarely: read every 10 min
            self._p1p2_fields = _p1p2.field_settings(
                {eid: state_of(eid) for eid in self.hass.states.async_entity_ids()
                 if "fieldsettings_" in eid},
                prefix,
            ) if prefix is not None else {}
            self._p1p2_fields_ts = now
        heat = res.attrs.get(V2_STATS_HEAT_KEY)
        el = res.attrs.get(V2_STATS_KEY)
        own = res.values.get("cop_realtime")
        self._source_resolution = {
            "mode": "p1p2", "saved_map": bool(self.p1p2_map), "prefix": prefix,
            "roles": len(mapping), "read": len(res.values),
            "unmapped_required": list(res.unmapped),
            "missing_required": list(res.missing_required),
            "rejected": dict(res.rejected),
            "no_tank": res.no_tank,
            "mapping": dict(mapping),
            # the bridge computes its own COP: shown next to heat / electrical
            "cop_bridge": own,
            "cop_from_power": round(heat / el, 2) if heat and el else None,
            "bridge_power": _p1p2.power_diagnostics(mapping, res, prefix),
            "telemetry": res.telemetry_diagnostics(),
            # #512 PR3: the installer's settings as the bridge reads them
            "field_settings_read": len(self._p1p2_fields),
            "field_settings": _p1p2.field_summary(self._p1p2_fields),
        }
        return res

    def _tick_report_acc(
        self, attrs: dict[str, Any], dt_s: float, now: float, *, sample: DataSnapshot | None = None,
    ) -> None:
        """#508: whole-day outdoor mean / min / max and seconds with data."""
        if not attrs:
            return
        self._source_fresh_s += dt_s
        view = build_compat_view(attrs)
        self._tick_building(view, dt_s, forecast_now=now, sample=sample)  # #495
        self._tick_forecast_hours(view, dt_s, now)  # #547
        t_out = _safe_float_opt(view.get(ATTR_OUTDOOR_AIR_R1T))
        if t_out is None or not -50.0 <= t_out <= 60.0:
            return
        self._outdoor_sum += t_out * dt_s
        self._outdoor_s += dt_s
        self._outdoor_min = t_out if self._outdoor_min is None else min(self._outdoor_min, t_out)
        self._outdoor_max = t_out if self._outdoor_max is None else max(self._outdoor_max, t_out)

    def _forecast_acc(self, day: _ForecastDay) -> dict[str, float]:
        """Do not borrow the host-day totals from reporting or energy sensors."""
        if (self._forecast_start, self._forecast_zone) != (day.today, day.zone_key) or self._forecast_totals is None:
            self._forecast_start = day.today
            self._forecast_zone = day.zone_key
            self._forecast_from_midnight = False
            self._forecast_hours = _day_forecast.new_hours()
            self._forecast_totals = dict.fromkeys(("el", "th", "dhw", "cooling", "indoor_sum", "indoor_s", "sun_h",
                                                     "heat_sh_kwh", "heat_sh_s", "heat_el_s"), 0.0)
        return self._forecast_totals

    def _tick_forecast_hours(self, view: Mapping[str, Any], dt_s: float, now: float) -> None:
        """Book only the elapsed part of this tick in HA's current day."""
        day = _forecast_day(getattr(self, "hass", None), now)
        acc = self._forecast_acc(day)
        hours = self._forecast_hours
        assert hours is not None
        t_out = self._building_outdoor(view)
        _day_forecast.tick_hours(
            hours, day.local.hour, dt_s=min(dt_s, now - day.today),
            t_out=t_out if t_out is not None and -50.0 <= t_out <= 60.0 else None,
            el_total=acc["el"], th_total=acc["th"])

    def _record_forecast_energy(self, now: float, dt_s: float, mode: str, *, el: float, th: float = 0.0,
                                el_known: bool = True) -> None:
        day = _forecast_day(getattr(self, "hass", None), now)
        acc = self._forecast_acc(day)
        share = min(dt_s, now - day.today) / dt_s
        acc["el"] += el * share
        acc["th"] += th * share
        if mode == "heating" and el_known and math.isfinite(el) and el >= 0.0 and "heat_el_s" in acc:
            acc["heat_el_s"] += dt_s * share
        if mode in ("dhw", "cooling") and mode in acc:
            acc[mode] += el * share
        # The weather tick records the hour even when the pump is idle.
        hours = self._forecast_hours
        assert hours is not None
        _day_forecast.tick_hours(hours, day.local.hour, dt_s=0.0, t_out=None,
                                 el_total=acc["el"], th_total=acc["th"])

    _forecast_unread = False

    async def _persist_forecast_acc(self) -> None:
        db = getattr(self, "db", None)
        if db is None or self._forecast_start is None:
            return
        if self._forecast_unread:              # never save over a day that could not be read yet
            await self._restore_forecast_acc(time.time())
            if self._forecast_unread:
                return
        try:
            await db.async_set_model_state("forecast_acc", {
                "start": self._forecast_start, "zone": self._forecast_zone, "totals": self._forecast_totals,
                "hours": self._forecast_hours, "from_midnight": self._forecast_from_midnight,
            })
        except Exception:
            _LOGGER.debug("forecast progress not saved", exc_info=True)

    async def _restore_forecast_acc(self, now: float) -> None:
        db = getattr(self, "db", None)
        if db is None:
            return
        day = _forecast_day(getattr(self, "hass", None), now)
        try:
            payload = await db.async_get_model_state("forecast_acc")
            energy = await db.async_get_model_state(f"energy_acc.{day.local.date().isoformat()}")
        except Exception:
            self._forecast_unread = True
            _LOGGER.debug("forecast progress not restored", exc_info=True)
            return
        self._forecast_unread = False
        if not isinstance(payload, dict) or (payload.get("start"), payload.get("zone")) != (day.today, day.zone_key):
            return
        totals = payload.get("totals")
        if not isinstance(totals, dict):
            return
        acc = self._forecast_acc(day)
        unknown = False
        for key in tuple(acc):
            value = _safe_float_opt(totals.get(key))
            if value is not None and math.isfinite(value):
                acc[key] = value
            elif key == "cooling":
                unknown = True          # saved before #1663: that day's cooling is not zero but unknown
            elif key in ("heat_sh_kwh", "heat_sh_s", "heat_el_s"):
                del acc[key]           # older payload cannot reconstruct this day's building heat
        if unknown:
            # the day's energy counters did split it already
            cooling = _safe_float_opt(energy.get("cooling_el_kwh")) if isinstance(energy, dict) else None
            if cooling is not None and math.isfinite(cooling):
                acc["cooling"] = cooling
            else:
                del acc["cooling"]
        self._forecast_hours = _day_forecast.restore_hours(payload.get("hours"))
        self._forecast_from_midnight = payload.get("from_midnight") is True

    @property
    def heat_forecast(self) -> dict[str, Any]:
        """Today's planned electricity, current progress and tomorrow."""
        now = time.time()
        return self._heat_forecast_at(now, _forecast_day(getattr(self, "hass", None), now))

    def _heat_forecast_at(self, now: float, day: _ForecastDay, *, for_logging: bool = False) -> dict[str, Any]:
        # A read racing local midnight must never display previous-day actuals.
        same_day = (self._forecast_start, self._forecast_zone) == (day.today, day.zone_key)
        acc = (self._forecast_totals or {}) if same_day else {}
        hours = (self._forecast_hours or {}) if same_day else {}
        indoor_s = acc.get("indoor_s", 0.0)
        res = _day_forecast.forecast(
            getattr(self, "_expect_models", None), hours,
            elapsed_s=now - day.today, weekday=day.local.weekday(), day_s=day.tomorrow - day.today,
            t_in=acc.get("indoor_sum", 0.0) / indoor_s if indoor_s else None,
            sun_h=acc.get("sun_h"), el_so_far=acc.get("el", 0.0),
            weather=self._weather_windows(now, day=day, for_planning=not for_logging),
            tomorrow_s=day.after - day.tomorrow,
            dhw_el_so_far=acc.get("dhw"), cooling_el_so_far=acc.get("cooling"))
        complete = same_day and self._forecast_from_midnight
        res["actual_since_midnight"] = complete
        # Same hydraulic building evidence as the UA/floor model; never the
        # whole-unit monotonic thermal counter. A restart or a missed report
        # leaves a hole on nearly every day: show what was measured from
        # MIN_HEAT_COVERAGE on, with its coverage (#1736). A verdict needs it all.
        elapsed = now - day.today
        observed = acc.get("heat_sh_kwh")
        coverage = acc.get("heat_sh_s")
        res["heating_thermal_coverage_pct"] = (round(100.0 * min(1.0, coverage / elapsed), 1)
                                                if complete and coverage is not None and elapsed > 0 else None)
        res["heating_thermal_so_far_kwh"] = (round(observed, 2)
            if complete and observed is not None and coverage is not None and coverage > 0
            and _heat_loss_engine.MIN_HEAT_COVERAGE * elapsed <= coverage <= elapsed + 1e-6 else None)
        if not complete:
            # Partial observed usage must not look like a daily total, nor
            # produce a savings verdict or a misleading cumulative chart.
            for key in ("actual_so_far_kwh", "delta_kwh", "delta_pct",
                        "heating_so_far_kwh", "heating_delta_pct", "dhw_so_far_kwh"):
                res[key] = None
            for row in res.get("hourly", ()):
                row["el"] = row["cum_el"] = None
        # Building electricity is recorded/inferred, not automatically a
        # metered total. A missing heating observation cannot become zero.
        el_coverage = acc.get("heat_el_s")
        # Any measured part is shown with its coverage; only the comparison needs the full day (#1879).
        el_shown = complete and el_coverage is not None and 0 < el_coverage <= elapsed + 1e-6
        el_complete = el_shown and el_coverage is not None and elapsed - UPDATE_INTERVAL_SECONDS <= el_coverage
        res["building_heating_so_far_kwh"] = res.get("heating_so_far_kwh") if el_shown else None
        res["building_heating_delta_pct"] = res.get("heating_delta_pct") if el_complete else None
        res["heating_electricity_coverage_pct"] = (round(100.0 * min(1.0, el_coverage / elapsed), 1)
                                                  if complete and el_coverage is not None and elapsed > 0 else None)
        w = getattr(self, "_weather", None) or {}
        res["weather_entity"] = w.get("entity")
        res["weather_error"] = w.get("error")
        if w.get("identity"):
            res["weather_cache_status"] = self._weather_aligned(now, for_planning=True).get("cache_status")
        return res

    def _weather_aligned(self, now: float, *, for_planning: bool = False) -> dict[str, Any]:
        """#596: the forecast shifted to the local outdoor sensor (smoothed
        sensor - forecast now); the raw forecast while no shift is known."""
        w = getattr(self, "_weather", None)
        if not w:
            return {}
        if w.get("identity"):
            current = (getattr(self, "options", None) or {}).get(CONF_WEATHER_ENTITY)
            day = _forecast_day(self.hass, now)
            if current != w.get("entity") or self._weather_identity(current) != w["identity"]:
                return {}
            rows = _weather_forecast.merge_day_rows(w.get("rows"), [], start=day.today, end=day.after, now=now)
            state = self.hass.states.get(str(current))
            outage = bool(w.get("error")) or state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN)
            status = _weather_forecast.cache_status(rows, now, w.get("ok_ts"), outage=outage)
            if not for_planning:
                rows = ([r for r in rows if r["received_ts"] == w.get("ok_ts")]
                        if status["status"] in ("fresh", "partial") else [])
            value = {**w, "rows": rows, "cache_status": status}
            if status["status"] == "fresh":
                _weather_forecast.update_bias(w, self._outdoor_now(), now)
                value.update({k: w[k] for k in ("bias_k", "bias_ts") if k in w})
            return _weather_forecast.aligned(value, now)
        if not w.get("rows"):
            return dict(w)
        _weather_forecast.update_bias(w, self._outdoor_now(), now)
        return _weather_forecast.aligned(w, now)

    def _weather_identity(self, entity: str | None) -> list[str | None] | None:
        """Tie snapshots to the registered provider, not just an entity name."""
        hass = getattr(self, "hass", None)
        if not entity or not isinstance(hass, HomeAssistant):
            return None
        rec = er.async_get(hass).async_get(entity)
        if rec is None:
            return None
        identity = [rec.id, rec.platform, rec.config_entry_id]
        entry = hass.config_entries.async_get_entry(rec.config_entry_id or "")
        if entry is not None:
            # The same entity can point to a different forecast location.
            identity.append(entry.modified_at.isoformat())
        return identity

    async def _weather_from_db(self, entity: str, identity: list[str | None],
                               day: _ForecastDay, now: float) -> dict[str, Any]:
        db = self.db
        if db is None:
            return {}
        try:
            data = await db.async_get_model_state(_weather_forecast.CACHE_KEY)
        except (OSError, ValueError, sqlite3.Error):
            return {}
        if not isinstance(data, dict) or (data.get("entity"), data.get("identity"), data.get("zone")) != (
                entity, identity, day.zone_key):
            return {}
        rows = _weather_forecast.merge_day_rows(data.get("rows"), [], start=day.today, end=day.after, now=now)
        return {"entity": entity, "identity": identity, "zone": day.zone_key, "rows": rows}

    def _outdoor_now(self) -> float | None:
        """#596: the outdoor temperature the heat-loss model learned from:
        the home profile's outdoor sensor when set, else the unit's R1T."""
        attrs = getattr(getattr(self, "data", None), "attrs", None) or {}
        return self._building_outdoor(build_compat_view(attrs) if isinstance(attrs, dict) else {})

    def _weather_windows(self, now: float, *, day: _ForecastDay | None = None,
                         for_planning: bool = False) -> dict[str, Any]:
        """#547 A PR 4: the forecast's rest of today and tomorrow (local days),
        when a weather entity is set and its last good read is fresh
        (#596: aligned to the local outdoor sensor)."""
        w = self._weather_aligned(now, for_planning=for_planning)
        rows = w.get("rows") or []
        allow_cache = for_planning and w.get("identity")
        if not rows or (not allow_cache and now - float(w.get("ok_ts") or 0.0) > _weather_forecast.STALE_S):
            return {}
        day = day or _forecast_day(getattr(self, "hass", None), now)
        return {"rest": _weather_forecast.window(rows, now, day.tomorrow),
                "tomorrow": _weather_forecast.window(rows, day.tomorrow, day.after)}

    async def _maybe_refresh_weather(self, now: float) -> None:
        """#547 A PR 4: read the hourly forecast once an hour, then log
        tomorrow's forecast (the last one made before the day starts is the
        honest day-ahead forecast the day row is judged by). Never raises."""
        ent = (getattr(self, "options", None) or {}).get(CONF_WEATHER_ENTITY)
        hass = getattr(self, "hass", None)
        if not ent or hass is None:
            self._weather = None
            return
        w = getattr(self, "_weather", None) or {}
        identity = self._weather_identity(ent)
        day = _forecast_day(hass, now)
        cached = w if w.get("entity") == ent and w.get("identity") == identity and (
            identity is None or w.get("zone") == day.zone_key) else {}
        if not cached and identity is not None:
            cached = await self._weather_from_db(ent, identity, day, now)
        unit = _weather_unit(hass, ent)
        state = hass.states.get(ent) if identity is not None else None
        if identity is not None and (state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN)):
            self._weather = {**cached, "entity": ent, "identity": identity, "zone": day.zone_key,
                             "unit": unit, "ts": now, "error": "weather_unavailable"}
            return
        if unit is None:
            self._weather = {"entity": ent, "ts": now, "error": "unknown_temperature_unit"}
            return
        source_updated = state.last_updated.timestamp() if state is not None else None
        elapsed = now - float(cached.get("ts") or 0.0)
        state_changed = source_updated != cached.get("source_updated") and elapsed >= 60.0
        if (cached and cached.get("unit") == unit and cached.get("error") != "weather_unavailable"
                and not state_changed and elapsed < _weather_forecast.REFRESH_S):
            return
        try:
            async with asyncio.timeout(_weather_forecast.PROVIDER_TIMEOUT_S):
                resp = await hass.services.async_call(
                    "weather", "get_forecasts", {"type": "hourly"}, target={"entity_id": ent},
                    blocking=True, return_response=True)
        except (HomeAssistantError, OSError, ValueError, KeyError) as err:
            self._weather = {**cached, "entity": ent, "unit": unit, "ts": now, "error": str(err)[:120] or type(err).__name__}
            if identity is not None:
                self._weather.update({"identity": identity, "zone": day.zone_key, "source_updated": source_updated})
            return
        if _weather_unit(hass, ent) != unit:
            self._weather = {"entity": ent, "ts": now, "error": "changed_temperature_unit"}
            return
        if (getattr(self, "options", None) or {}).get(CONF_WEATHER_ENTITY) != ent:
            return
        if self._weather_identity(ent) != identity:
            return
        rows = _weather_forecast.parse(resp, ent, temperature_unit=unit)
        # #596: the smoothed local shift carries over a new read
        keep = {k: cached[k] for k in ("bias_k", "bias_ts", "sensor_c", "forecast_now_c") if k in cached}
        self._weather = {**keep, "entity": ent, "unit": unit, "ts": now, "ok_ts": now if rows else cached.get("ok_ts"),
                         "rows": rows or cached.get("rows") or [], "error": None if rows else "empty_forecast"}
        if identity is not None:
            bounded = _weather_forecast.merge_day_rows(cached.get("rows"), rows, start=day.today, end=day.after, now=now)
            self._weather.update({"identity": identity, "zone": day.zone_key, "rows": bounded,
                                  "source_updated": source_updated})
            if rows and self.db is not None:
                try:
                    await self.db.async_set_model_state(_weather_forecast.CACHE_KEY,
                        {"entity": ent, "identity": identity, "zone": day.zone_key, "rows": bounded})
                except (OSError, ValueError, sqlite3.Error) as err:
                    _LOGGER.debug("weather forecast cache not written: %s", err)
        await self._log_day_ahead(now)

    async def _log_day_ahead(self, now: float) -> None:
        """#547 A PR 4: ``forecast_log.<tomorrow>`` from the weather forecast."""
        if self.db is None:
            return
        day = _forecast_day(getattr(self, "hass", None), now)
        f = self._heat_forecast_at(now, day, for_logging=True)
        if f.get("tomorrow_source") != "forecast" or f.get("tomorrow_el_kwh") is None:
            return
        try:
            await self.db.async_set_model_state(f"forecast_log.{day.tomorrow_key}", {
                "el_kwh": f["tomorrow_el_kwh"], "heat_kwh": f.get("tomorrow_heat_kwh"),
                "t_out": f.get("tomorrow_t_out"), "cloud_pct": f.get("tomorrow_cloud_pct"),
                "made_ts": now, "entity": (getattr(self, "_weather", None) or {}).get("entity")})
        except (OSError, ValueError, sqlite3.Error) as err:
            _LOGGER.debug("forecast log not written: %s", err)

    def _lwt_trim_inputs(self, now: float) -> dict[str, Any]:
        """#596: what the forecast trim advice reads (all live values)."""
        from .binary_sensor import _is_source_stale
        from .blueprint_support import live_flags
        from .control import tracker_of
        snap = getattr(self, "data", None)
        live = live_flags(snap, self) if snap is not None else {}
        target = live.get("room_setpoint_c")
        target_source = live.get("room_setpoint_source")
        tracker = tracker_of(self)
        for ctrl in (tracker.state.get("controllers") or {}).values() if tracker is not None else ():
            if ctrl.get("role") == "lwt_offset" and _safe_float_opt(ctrl.get("target")) is not None:
                target = ctrl["target"]
                target_source = "trim_controller"
                break
        opts = getattr(self, "options", None) or {}
        cfg = getattr(getattr(self, "hass", None), "config", None)
        weather = self._weather_aligned(now)
        outdoor = self._outdoor_now() if snap is not None else live.get("outdoor_c")
        outdoor_source: str | None = "sensor"
        if _safe_float_opt(outdoor) is None:
            # no outdoor reading: the forecast's temperature for this hour
            outdoor = _weather_forecast.t_at(weather.get("rows") or [], now)
            outdoor_source = "forecast" if outdoor is not None else None
        return {
            "fit": getattr(self, "_heat_loss", None) or {},
            "weather": weather, "outdoor_source": outdoor_source,
            "mode": str(live.get("mode") or ""),
            "defrost": live.get("defrost"),
            "source_stale": bool(_is_source_stale(snap, self)) if snap is not None else True,
            "curve_advice": live.get("curve_advice"),
            "room_c": live.get("room_c"), "target_c": target, "target_source": target_source,
            "lwt_c": live.get("lw_setpoint_c"), "outdoor_c": outdoor,
            "heating_system": opts.get(CONF_HEATING_SYSTEM), "screed_cm": opts.get(CONF_SCREED_CM),
            "lat": getattr(cfg, "latitude", None), "lon": getattr(cfg, "longitude", None),
        }

    @property
    def lwt_trim_advice(self) -> dict[str, Any]:
        """#596: the forecast-aware trim advice (opt-in, shadow mode).

        Evaluated at most every ``EVAL_S`` and kept on the coordinator, so a
        value carries between refreshes; ``off`` computes nothing."""
        opts = getattr(self, "options", None) or {}
        mode = str(opts.get(CONF_LWT_TRIM_FORECAST) or "off")
        if mode not in ("advise", "follow"):
            return {"state": None, "enabled": False, "shadow": True, "mode": "off", "reason_unknown": "disabled"}
        st = getattr(self, "_lwt_trim_state", None)
        if st is None:
            st = self._lwt_trim_state = _lwt_trim.new_state()
        now = time.time()
        if not st.get("eval_ts") or now - float(st["eval_ts"]) >= _lwt_trim.EVAL_S:
            try:
                _lwt_trim.step(st, self._lwt_trim_inputs(now), now)
            except (AttributeError, KeyError, TypeError, ValueError, ZeroDivisionError):
                _LOGGER.debug("lwt trim advice not computed", exc_info=True)
                st["eval_ts"] = now
        # follow (#596 PR 2): the comfort trim blueprint steps towards it
        return {**_lwt_trim.view(st), "enabled": True, "mode": mode, "shadow": mode != "follow"}

    def _surely_no_tank(self) -> bool:
        """#1513: set by the user or reported by the P1/P2 bridge. A tank that is
        not readable now is not "no tank"."""
        if (getattr(self, "options", None) or {}).get(CONF_DHW_PRESENT) == DHW_PRESENT_NEVER:
            return True
        return bool((getattr(self, "_source_resolution", None) or {}).get("no_tank"))

    def _tick_building(
        self, view: Mapping[str, Any], dt_s: float, *, forecast_now: float | None = None,
        sample: DataSnapshot | None = None,
    ) -> None:
        """#495: room, signed space heat and sun for the building's day row,
        from what the integration already reads: the configured room sensor
        (else the indoor unit's own reading), the source values and ``sun.sun``."""
        hass = getattr(self, "hass", None)
        sensor = read_configured_temperature_c(hass, getattr(self, "indoor_temp_entity", None))
        # the unit's (or P1/P2 thermostat's) own room reading
        unit = _safe_float_opt(view.get(ATTR_INDOOR_AMBIENT_R1T))
        choice = (getattr(self, "options", None) or {}).get(CONF_ROOM_SOURCE) or "auto"
        indoor, src = _pick_room(choice, sensor, unit, bool(getattr(self, "indoor_temp_entity", None)))
        sun = hass.states.get("sun.sun") if hass is not None else None
        elev = (getattr(sun, "attributes", None) or {}).get("elevation")
        # Do not qualify this tick's hydraulic readings with the last
        # published snapshot's boiler state at a transition.
        snap = sample if sample is not None else getattr(self, "data", None)
        boiler = bool(getattr(snap, "boiler_heat_active", False)) and _boiler_signals_trusted(snap)
        acc = getattr(self, "_building_acc", None)
        if acc is None:
            acc = self._building_acc = _building_day.new_acc()
        outdoor = self._building_outdoor(view)
        forecast_fields = ("indoor_sum", "indoor_s", "sun_h", "heat_sh_kwh", "heat_sh_s")
        before = {key: acc[key] for key in forecast_fields}
        sample_ts = time.time() if forecast_now is None else forecast_now
        local_hour = datetime.datetime.fromtimestamp(sample_ts, self._report_zone()).hour
        _building_day.tick(acc, view, dt_s=dt_s, indoor=indoor, indoor_src=src,
                           sun_elevation=elev, boiler=boiler,
                           boiler_in_loop=getattr(snap, "is_hybrid", False) is True,
                           no_tank=self._surely_no_tank(), outdoor=outdoor,
                           hour=local_hour)
        if forecast_now is not None:
            day = _forecast_day(hass, forecast_now)
            totals = self._forecast_acc(day)
            share = min(dt_s, forecast_now - day.today) / dt_s
            if acc["indoor_s"] < before["indoor_s"]:
                # #1566: the room sensor came back and the day's room started again
                for key in ("indoor_sum", "indoor_s"):
                    totals[key] = before[key] = 0.0
            for key in forecast_fields:
                if key in totals:
                    totals[key] += (acc[key] - before[key]) * share
            # Cooling is explicitly not room heating. Count the known zero
            # only in the Building card's forecast coverage, not the UA fit.
            if ("heat_sh_s" in totals and not boiler and classify_mode(view) == "cooling"
                    and acc["heat_sh_s"] == before["heat_sh_s"]):
                totals["heat_sh_s"] += dt_s * share
        self._tick_battery(view, dt_s, indoor, outdoor)

    def _building_outdoor(self, view: Mapping[str, Any]) -> float | None:
        """#495: the home profile's outdoor sensor when set (no sun or defrost
        bias), else the unit's own R1T."""
        ent = (getattr(self, "options", None) or {}).get(CONF_OUTDOOR_SENSOR)
        hass = getattr(self, "hass", None)
        val = read_configured_temperature_c(hass, ent)
        if val is not None:
            return val
        return _safe_float_opt(view.get(ATTR_OUTDOOR_AIR_R1T))

    def _tick_battery(self, view: Mapping[str, Any], dt_s: float, indoor: float | None,
                      outdoor: float | None = None) -> None:
        """#495 PR 7: live heat balance and the floor's stored heat."""
        running = getattr(getattr(self, "detector", None), "state", None) == "running"
        heat = _building_day.space_heat_kw(view) if running else 0.0
        if heat is None and _building_day.heat_known_off(view):
            heat = 0.0
        if outdoor is None:
            outdoor = _safe_float_opt(view.get(ATTR_OUTDOOR_AIR_R1T))
        fit = getattr(self, "_heat_loss", None) or {}
        opts = getattr(self, "options", None) or {}
        cap = _thermal_battery.capacity_kwh(opts.get(CONF_HEATING_SYSTEM), opts.get(CONF_FLOOR_AREA_M2),
                                            opts.get(CONF_SCREED_CM), opts.get(CONF_FLOOR_HEATING_AREA_M2))
        loss = _thermal_battery.house_loss_kw(fit, indoor, outdoor)
        st = getattr(self, "_battery_state", None)
        if st is None:
            st = self._battery_state = _thermal_battery.new_state()
        if loss is not None and heat is not None:
            _thermal_battery.step(st, heat_kw=heat, loss_kw=loss,
                                  cap_kwh=cap["kwh"] if cap else None, dt_s=dt_s)
        self._battery_view = _thermal_battery.view(st, heat_kw=heat, loss_kw=loss, running=running, cap=cap,
                                                   fit=fit, indoor=indoor, outdoor=outdoor,
                                                   house=getattr(self, "house_cooldown", None),
                                                   heating_system=opts.get(CONF_HEATING_SYSTEM),
                                                   tank=_building_day.to_tank(view))

    @property
    def thermal_battery(self) -> dict[str, Any] | None:
        """#495 PR 7: the last tick's heat balance and floor battery."""
        return getattr(self, "_battery_view", None)

    def _report_acc_payload(self) -> dict[str, Any]:
        return {
            "outdoor_sum": self._outdoor_sum,
            "outdoor_s": self._outdoor_s,
            "outdoor_min": self._outdoor_min,
            "outdoor_max": self._outdoor_max,
            "source_fresh_s": self._source_fresh_s,
            "building": dict(getattr(self, "_building_acc", None) or _building_day.new_acc()),  # #495
            "battery": dict(getattr(self, "_battery_state", None) or _thermal_battery.new_state()),  # #495
        }

    def _restore_report_acc(self, payload: Mapping[str, Any]) -> None:
        self._outdoor_sum = float(payload.get("outdoor_sum") or 0.0)
        self._outdoor_s = float(payload.get("outdoor_s") or 0.0)
        self._outdoor_min = _safe_float_opt(payload.get("outdoor_min"))
        self._outdoor_max = _safe_float_opt(payload.get("outdoor_max"))
        self._source_fresh_s = float(payload.get("source_fresh_s") or 0.0)
        self._building_acc = _building_day.restore(payload)  # #495
        self._battery_state = _thermal_battery.restore(payload.get("battery"))  # #495 PR 7

    def _report_build_lock(self) -> asyncio.Lock:
        lock = getattr(self, "_reports_lock", None)
        if lock is None:
            self._reports_lock = lock = asyncio.Lock()
        return lock

    async def async_refresh_reports_today(self) -> None:
        """Current reports refresh every 15 minutes after a successful build.

        Serialize concurrent card refreshes and ordinary builds. A failed
        refresh gets only a short backoff, not a fictional 15-minute success.
        """
        async with self._report_build_lock():
            now = time.monotonic()
            if (now - getattr(self, "_reports_built_at", -math.inf) >= REPORTS_TODAY_S
                    and now - getattr(self, "_reports_failed_at", -math.inf) >= 5.0):
                await self._build_reports_locked()

    async def async_build_reports(self, full: bool = False) -> dict[str, Any] | None:
        """#508: build the day / week / month / year / season reports. Never raises."""
        async with self._report_build_lock():
            return await self._build_reports_locked(full=full)

    async def _build_reports_locked(self, full: bool = False) -> dict[str, Any] | None:
        if self.db is None:
            return None
        from .storage.safe_connection import is_busy  # pylint: disable=import-outside-toplevel
        db = self.db
        for attempt in range(2):
            try:
                stats = await _report_builder.build_reports(
                    db,
                    today=self._report_day(time.time()),
                    full=full,
                    season_start_month=_period_reports.season_start_month(self.options),
                    sample_interval_s=COP_SAMPLE_INTERVAL_S,
                    tz=self._report_zone(),
                )
            except Exception as err:
                # SafeConnection has already rolled back a refused implicit
                # write. Never roll back someone else's shared transaction;
                # only replay the idempotent report build after a busy refusal.
                if (not attempt and isinstance(err, sqlite3.OperationalError) and is_busy(err)
                        and self.db is db and db.is_open and not db._require().in_transaction):
                    await _report_retry_sleep(0.1)
                    if self.db is not db or not db.is_open or db._require().in_transaction:
                        return None
                    continue
                self._reports_failed_at = time.monotonic()
                _LOGGER.exception("period reports build failed")
                return None
            if self.db is not db or not db.is_open:
                return None
            self._reports_built_at = time.monotonic()
            await self.async_refresh_report_summary()
            return stats
        return None  # pragma: no cover - every final attempt returns

    @property
    def degree_day_scheme(self) -> str:
        """#508: the option, or the preset of the Home Assistant country."""
        chosen = str((self.options or {}).get("degree_day_scheme") or "auto")
        if chosen in _period_reports.DD_SCHEMES:
            return chosen
        hass = getattr(self, "hass", None)
        return _period_reports.default_scheme(getattr(getattr(hass, "config", None), "country", None))

    @property
    def last_month_report(self) -> dict[str, Any] | None:
        return self._last_month_report

    @property
    def heat_loss(self) -> dict[str, Any]:
        """#495 PR 4: UA fit, peak load and specific load (home profile)."""
        res = dict(self._heat_loss or {})
        opts = self.options or {}
        design = _safe_float_opt(opts.get(CONF_DESIGN_TEMP_C))
        ref = _safe_float_opt(opts.get(CONF_REF_INDOOR_C))
        peak = _heat_loss_engine.peak_load(
            res, design_c=design if design is not None else _heat_loss_engine.DEFAULT_DESIGN_C,
            ref_indoor_c=ref if ref is not None else _heat_loss_engine.DEFAULT_REF_INDOOR_C)
        res["peak"] = peak
        res["specific"] = _heat_loss_engine.specific_load(res, peak, _safe_float_opt(opts.get(CONF_FLOOR_AREA_M2)))
        res["installer"] = _heat_loss_engine.installer_check(peak, _safe_float_opt(opts.get(CONF_CALC_HEAT_LOSS_W)))
        entry = getattr(self, "entry", None)
        model = entry.data.get("model") if entry is not None else None
        model_code = entry.data.get("model_code") if entry is not None else None
        res["turnover_advice"] = _heat_loss_engine.turnover_advice(res, model, model_code=model_code)
        res["profile"] = {k: opts.get(k) for k in HOME_PROFILE_KEYS}
        return res

    @property
    def degree_days(self) -> dict[str, Any]:
        """#495: today's degree days (live) next to the stored summary."""
        out = dict(self._degree_day_summary or {})
        out["scheme"] = self.degree_day_scheme
        s = float(getattr(self, "_outdoor_s", 0.0) or 0.0)
        mean = float(getattr(self, "_outdoor_sum", 0.0)) / s if s else None
        today = self._report_day(time.time())
        all_dd = _building_query.today_dd(
            today, mean, getattr(self, "_outdoor_min", None),
            getattr(self, "_outdoor_max", None), out.pop("prev_means", None))
        out["today_all"] = all_dd
        out["today"] = (all_dd or {}).get(out["scheme"])
        out["outdoor_mean_today"] = round(mean, 1) if mean is not None else None
        return out

    async def async_refresh_report_summary(self) -> None:
        """#508: headline of the last finished month (sensor). Never raises."""
        if self.db is None:
            return
        try:
            today = self._report_day(time.time())
            self._last_month_report = await _report_query.last_month_summary(
                self.db._require(), self.degree_day_scheme, today,
            )
            self._degree_day_summary = await _building_query.summary(  # #495
                self.db._require(), self.degree_day_scheme, today,
                _period_reports.season_start_month(self.options),
            )
            await self._store_capacity()  # #570: heat-loss points corrected for stored heat
            self._heat_loss = await _building_query.heat_loss(
                self.db._require(), today,
                comfort_max_c=_safe_float_opt(self.options.get("comfort_max_c", DEFAULT_COMFORT_MAX_C)))
            models = await _report_builder.expect_models(self.db._require(), today, self._report_zone())  # #547
            rps_min = _safe_float_opt((getattr(self, "_rps_learned", None) or {}).get("rps_min"))
            pmin = await _building_query.pmin(self.db._require(), today, rps_min, tz=self._report_zone())
            self._heat_loss["pmin"] = pmin
            models["pmin"] = pmin  # #570: the forecast's floor
            self._expect_models = models
            self._heat_loss["turnover_c"] = _heat_loss_engine.turnover(self._heat_loss, pmin)
        except Exception:
            _LOGGER.exception("period report summary failed")

    async def _store_capacity(self) -> None:
        """#570: the floor's heat per K from the home profile, for the fits in
        storage (written when it changed); #655: the whole house's heat per K
        once it is learned from night cooling."""
        opts = getattr(self, "options", None) or {}
        cap = _thermal_battery.capacity_kwh_per_k(opts.get(CONF_HEATING_SYSTEM), opts.get(CONF_FLOOR_AREA_M2),
                                                  opts.get(CONF_SCREED_CM), opts.get(CONF_FLOOR_HEATING_AREA_M2))
        house = getattr(self, "house_cooldown", None)
        if isinstance(house, dict) and house.get("published") and isinstance(house.get("capacity_kwh_k"), (int, float)):
            cap = float(house["capacity_kwh_k"])  # #655: the whole house, learned from night cooling
        if cap != getattr(self, "_capacity_stored", "unset"):
            await self.db.async_set_model_state(_report_builder.CAPACITY_KEY, cap)
            self._capacity_stored = cap

    async def _maybe_backfill_reports(self) -> bool:
        """#508: build the reports once from all history kept so far."""
        if self.db is None:
            return False
        try:
            marker = await self.db.async_get_model_state(REPORTS_BACKFILL_MARKER)
            if isinstance(marker, dict) and marker.get("completed"):
                # after an update or a night Home Assistant was down: catch up
                # now instead of at 03:00 (#542 day reports of earlier days,
                # missed nightly builds), as the Reports card promises
                state = await self.db.async_get_model_state(_report_builder.REPORTS_STATE_KEY) or {}
                today = datetime.date.fromisoformat(self._report_day(time.time()))
                yesterday = (today - datetime.timedelta(days=1)).isoformat()
                if (state.get("rebuild_pending") is True or not state.get("day_periods") or str(state.get("last_day") or "") < yesterday
                        or state.get("expect_v") != _day_expect.EXPECT_VERSION   # #547: backfill once
                        or state.get("checks_v") != _period_reports.CHECKS_VERSION  # #570: recheck once
                        or not state.get(_report_builder.RUNTIME_WEATHER_REPAIR_KEY)
                        or not state.get(_report_builder.RUNTIME_EVENTS_REPAIR_KEY)
                        or _report_builder.season_refresh_needed(state, _period_reports.season_start_month(self.options))):
                    await self.async_build_reports()
                else:
                    await self.async_refresh_report_summary()
                return False
        except Exception:
            _LOGGER.exception("period reports marker read failed")
            return False
        stats = await self.async_build_reports(full=True)
        if stats is None:
            return False
        await self.db.async_set_model_state(
            REPORTS_BACKFILL_MARKER, {"completed": True, **stats}
        )
        _LOGGER.info("Period reports backfilled (#508): %s", stats)
        return True

    async def async_recompute_building(self) -> dict[str, Any] | None:
        """#495: fill days still missing building values from the history
        kept, then refit the heat loss now (service recompute_building)."""
        if self.db is None:
            return None
        try:
            stats = await _building_history.rebuild(self.db._require(), tz=self._report_zone())
            await self.db.async_set_model_state(BUILDING_REBUILD_MARKER, {"completed": True, **stats})
            stats["room_days"] = await self._fill_room_statistics()
        except Exception:
            _LOGGER.exception("building recompute failed")
            return None
        if stats.get("days") or stats["room_days"]:
            await self._rejudge_days()
        else:
            await self.async_refresh_report_summary()
        res = self.heat_loss
        return {"rebuilt_days": stats.get("days", 0), "room_days": stats["room_days"], "valid_days": res.get("valid_days"),
                "published": bool(res.get("published")), "ua_w_k": res.get("ua_w_k"),
                "reason": res.get("reason"), "ua_night_w_k": res.get("ua_night_w_k")}

    async def _fill_room_statistics(self) -> int:
        """Room means for days without one, from the recorder's long-term
        statistics of the configured room sensor; returns the days filled."""
        ent = getattr(self, "indoor_temp_entity", None)
        if not ent or self.db is None:
            return 0
        rows = await _room_statistics(getattr(self, "hass", None), ent, _building_query.HEAT_LOSS_DAYS + 1)
        return await _building_history.fill_room(
            self.db._require(), _building_history.room_from_statistics(rows, self._report_zone()),
            replace_unit=(getattr(self, "options", None) or {}).get(CONF_ROOM_SOURCE) != "unit")

    async def _maybe_fill_room_statistics(self) -> bool:
        """Room temperature from the statistics for rebuilt days (#495): once,
        and again whenever the room sensor changed (an options change reloads
        the entry, so the next start reads the new sensor's statistics)."""
        if self.db is None:
            return False
        try:
            marker = await self.db.async_get_model_state(BUILDING_ROOM_STATS_MARKER)
            ent = getattr(self, "indoor_temp_entity", None)
            if isinstance(marker, dict) and marker.get("completed") and marker.get("entity") == ent:
                return False
            conn = self.db._require()
            if asyncio.iscoroutine(conn):  # a mocked database (tests)
                conn.close()
                return False
            days = await self._fill_room_statistics()
            await self.db.async_set_model_state(BUILDING_ROOM_STATS_MARKER,
                                                {"completed": True, "days": days, "entity": ent})
            if days:
                await self._rejudge_days()   # the heat loss and the days' expectations
        except Exception:
            _LOGGER.exception("room statistics fill failed")
            return False
        _LOGGER.info("Room temperature filled from statistics for %s days (#495)", days)
        return True

    async def _maybe_repair_midnight_heat(self) -> None:
        """#698: reallocate proven historical heat intervals before re-scoring."""
        if self.db is None:
            return
        try:
            rebuilt = await self.db.async_get_model_state(BUILDING_REBUILD_MARKER)
            if not isinstance(rebuilt, dict) or not rebuilt.get("completed") or rebuilt.get("midnight_split"):
                return  # the initial reconstruction already splits at midnight
            stats = await _building_history.repair_midnight_heat(
                self.db._require(), _report_builder.REPORTS_STATE_KEY, tz=self._report_zone())
        except Exception:
            _LOGGER.exception("historical midnight heat repair failed")
            return
        if stats["repaired_days"]:
            _LOGGER.info("Historical midnight heat repair (#698): %s", stats)

    async def _maybe_add_heat_gaps(self) -> None:
        """#1566: where a defrost can be in the heat of days rebuilt earlier."""
        if self.db is None:
            return
        try:
            rebuilt = await self.db.async_get_model_state(BUILDING_REBUILD_MARKER)
            if not isinstance(rebuilt, dict) or not rebuilt.get("completed"):
                return  # the reconstruction notes the gaps itself
            stats = await _building_history.add_heat_gaps(self.db._require(), _report_builder.REPORTS_STATE_KEY, tz=self._report_zone())
        except Exception:
            _LOGGER.exception("sample gaps of rebuilt days failed")
            return
        if stats["days"] or stats["unproven"]:
            _LOGGER.info("Sample gaps of rebuilt days (#1566): %s", stats)

    async def _maybe_rebuild_building(self) -> bool:
        """#495 PR 2: room and signed space heat for days before the live
        accumulator, rebuilt once from cop_samples and cycle features."""
        if self.db is None:
            return False
        try:
            marker = await self.db.async_get_model_state(BUILDING_REBUILD_MARKER)
            if isinstance(marker, dict) and marker.get("completed"):
                return False
            conn = self.db._require()
            if asyncio.iscoroutine(conn):  # a mocked database (tests)
                conn.close()
                return False
            stats = await _building_history.rebuild(conn, tz=self._report_zone())
            await self.db.async_set_model_state(
                BUILDING_REBUILD_MARKER, {"completed": True, "midnight_split": True, **stats})
            if stats.get("days"):
                await self._rejudge_days()
        except Exception:
            _LOGGER.exception("building history rebuild failed")
            return False
        _LOGGER.info("Building day values rebuilt (#495): %s", stats)
        return True

    async def _rejudge_days(self) -> None:
        """#583: the days' expected-against-actual blocks were built before
        their room temperature and space heat were rebuilt (the reports are
        built first at the first start): build them again, with their
        periods, instead of keeping "no_fit" / "no_temperature" for good."""
        if self.db is None:
            return
        state = await self.db.async_get_model_state(_report_builder.REPORTS_STATE_KEY)
        if not isinstance(state, dict) or not state:
            await self.async_refresh_report_summary()
            return
        await self.db.async_set_model_state(_report_builder.REPORTS_STATE_KEY, {**state, "expect_v": None})
        await self.async_build_reports()

    def _mark_event_hour(self, now: float) -> None:
        """#570: the hour of a defrost / BUH tick, for the degradation's
        dirty hours (a long run keeps its other hours)."""
        hours = getattr(self, "_event_hours", None)
        if hours is None:
            hours = set()
            self._event_hours = hours
        if mark_event_hour(hours, now):
            self._event_hours_dirty = True

    async def _sync_event_hours(self, now: float) -> set[int]:
        """#570: load the stored event hours once, store them when they
        changed. Returns the hours of the degradation window."""
        hours: set[int] = getattr(self, "_event_hours", None) or set()
        if not getattr(self, "_event_hours_loaded", False):
            stored = await self.db.async_get_model_state(EVENT_HOURS_KEY)
            if isinstance(stored, list):
                hours |= {int(h) for h in stored if isinstance(h, (int, float))}
            self._event_hours_loaded = True
            self._event_hours_dirty = True
        hours = trim_event_hours(hours, now)
        self._event_hours = hours
        if getattr(self, "_event_hours_dirty", False):
            await self.db.async_set_model_state(EVENT_HOURS_KEY, sorted(hours))
            self._event_hours_dirty = False
        return hours

    def _tick_buh_and_defrost(
        self, attrs: dict[str, Any], now: float, *, skip_buh_runtime: bool = False,
        sample: DataSnapshot | None = None,
    ) -> None:
        """Accumulate BUH-runtime + defrost-events for one tick. Never raises."""
        try:
            last = self._last_runtime_tick_ts or now
            raw_dt = now - last
            dt_s = max(0.0, min(raw_dt, ENERGY_DT_CAP_S))
            self._last_runtime_tick_ts = now
            interrupted = self._runtime_interval_missing
            self._runtime_interval_missing = False
            if interrupted:
                dt_s = 0.0
                self._defrost_interval_missing = True
            previous_steps = self._previous_buh_steps
            step1_on = tolerant_on(attrs.get(ATTR_BUH_STEP1))
            step2_on = tolerant_on(attrs.get(ATTR_BUH_STEP2))
            self._previous_buh_steps = (step1_on, step2_on)
            self._backup_off = _buh_known_off(attrs)
            # A fresh reading can update the live diagnostic immediately.
            # Only book energy if the previous observed meter report is
            # also still qualified: the first recovery cannot fill a gap.
            if getattr(self, "buh_power_sensor", None):
                report = self._fresh_buh_meter_report(now)
                previous = self._buh_meter_report_prev
                self._buh_meter_report_prev = report[1] if report is not None else None
                self._last_buh_meter_w = report[0] if report is not None else None
                if report is not None and previous is not None and 0 <= now - previous <= ENERGY_DT_CAP_S:
                    self._buh_meter_kwh += report[0] * dt_s / 3_600_000.0
            if raw_dt > ENERGY_DT_WARN_S:
                _LOGGER.warning(
                    "buh tick gap %.1fs exceeds %.0fs threshold; applied %.1fs (limit %.0fs)",
                    raw_dt, ENERGY_DT_WARN_S, dt_s, ENERGY_DT_CAP_S,
                )
            if dt_s > 0.0:
                self._tick_report_acc(attrs, dt_s, now, sample=sample)  # #508
            elif not interrupted and (raw_dt != 0.0 or not self._prev_defrost or self._defrost_start_ts is not None):
                return
            # After a restart, the first definite ON or OFF must update a
            # restored edge even though no runtime interval has elapsed.
            def _is_valid_state(val: Any) -> bool:
                if val is None:
                    return False
                return not (isinstance(val, str) and val.strip().lower() in ("unknown", "unavailable"))

            # A newly ON step after an abnormally long tick cannot establish
            # that it was ON throughout the gap. Stable ON retains the cap.
            booked_step1, booked_step2 = step1_on, step2_on
            if raw_dt > ENERGY_DT_WARN_S and previous_steps is not None:
                booked_step1 = step1_on and previous_steps[0]
                booked_step2 = step2_on and previous_steps[1]
            # Keep raw-event exclusion for COP degradation/learning even
            # when strongly contrary telemetry rules out runtime booking.
            if step1_on or step2_on:
                self._mark_event_hour(now)
            if booked_step1 and not skip_buh_runtime:
                self._buh_step1_s += dt_s
            if booked_step2 and not skip_buh_runtime:
                self._buh_step2_s += dt_s
            # v1.22.7: wall-time counter — one dt_s per tick regardless of
            # step1+step2 both ON. Fixes 2x inflation (60s per 30s wall-time).
            if (booked_step1 or booked_step2) and not skip_buh_runtime:
                self._buh_total_s += dt_s
                # the unit runs the backup heater to protect the water during
                # a defrost and to win back the heat it took: part of the
                # defrost, not a capacity or settings problem
                d_raw = attrs.get(ATTR_DEFROST_OPERATION)
                d_now = tolerant_on(d_raw) if _is_valid_state(d_raw) else self._prev_defrost
                if d_now or self._prev_defrost or (
                        self._last_defrost_end_ts and now - self._last_defrost_end_ts <= DEFROST_BUH_RECOVERY_S):
                    self._buh_defrost_s += dt_s
            defrost_raw = attrs.get(ATTR_DEFROST_OPERATION)
            if not _is_valid_state(defrost_raw):
                # v1.20.0 #280 + v1.22.5 #308: partial attrs or sensor dropout.
                # Preserve last known state; do not falsely close an in-flight defrost.
                return
            defrost_interrupted = self._defrost_interval_missing
            self._defrost_interval_missing = False
            defrost_on = tolerant_on(defrost_raw)
            if defrost_on:
                self._mark_event_hour(now)
            # #605: a defrost seen before a gap in the source (dropout: the
            # defrost state is kept, #308) ended at the last tick it was seen
            # on; the gap is not defrost time
            seen = getattr(self, "_defrost_on_ts", None) or self._defrost_start_ts
            if (self._prev_defrost and isinstance(seen, (int, float))
                    and (defrost_interrupted or now - float(seen) > DEFROST_GAP_S)):
                if self._defrost_start_ts is not None:
                    dur = max(0.0, float(seen) - float(self._defrost_start_ts))
                    base = self._defrost_prior_s if self._defrost_prior_s is not None else self._defrost_duration_s
                    self._defrost_duration_s = max(float(base) + dur, 0.0)
                self._defrost_start_ts = None
                self._defrost_prior_s = None
                self._last_defrost_end_ts = float(seen)
                # A confirmed interruption does not establish a new event
                # when the first recovered frame is still ON.
                self._prev_defrost = defrost_interrupted and defrost_on
            if defrost_on:
                self._defrost_on_ts = now
            prior = self._defrost_prior_s
            if defrost_on and not self._prev_defrost:
                self._defrost_count_today += 1
                self._defrost_prior_s = self._defrost_duration_s
                self._defrost_start_ts = now
                self._last_defrost_ts = now
            elif not defrost_on and self._prev_defrost:
                if self._defrost_start_ts is not None:
                    dur = max(0.0, now - self._defrost_start_ts)
                    if prior is not None:
                        self._defrost_duration_s = prior + dur
                    else:
                        self._defrost_duration_s += dur
                self._defrost_start_ts = None
                self._defrost_prior_s = None
                self._last_defrost_end_ts = now
            elif defrost_on:
                if self._defrost_start_ts is None:
                    # First observed ON of a new duration segment, not
                    # a new equipment event.
                    self._defrost_prior_s = self._defrost_duration_s
                    self._defrost_start_ts = now
                else:
                    # Running tally while defrost continues (live view).
                    dur = max(0.0, now - self._defrost_start_ts)
                    if prior is not None:
                        self._defrost_duration_s = prior + dur
                    else:
                        self._defrost_duration_s = max(
                            self._defrost_duration_s, dur
                        )
            self._prev_defrost = defrost_on
        except Exception:
            _LOGGER.exception("BUH/defrost tick failed")

    _energy_evidence: dict[str, Any] | None = None
    _energy_evidence_previous: tuple[float, str, str] | None = None

    @property
    def unpaired_energy_snapshot(self) -> dict[str, dict[str, float]]:
        ledger = self._unpaired_ledger
        if ledger is None:
            return {}
        day = _forecast_day(getattr(self, "hass", None), time.time())
        if (ledger.day, ledger.start, ledger.end) != (day.local.date().isoformat(), day.today, day.tomorrow):
            return {}
        return {mode: dict(values) for mode, values in (ledger.committed or {}).get("modes", {}).items()}

    def _break_unpaired(self) -> None:
        if self._unpaired_ledger is not None:
            self._unpaired_ledger.previous = None

    async def _prepare_unpaired(self, now: float) -> None:
        if not getattr(self, "power_sensor", None) or self.db is None:
            self._break_unpaired()
            return
        day = _forecast_day(self.hass, now)
        existing = self._unpaired_ledger
        key = day.local.date().isoformat()
        if existing and (existing.day, existing.start, existing.end) == (key, day.today, day.tomorrow):
            return
        if existing is not None:
            await self._persist_unpaired()
        self._unpaired_ledger = None
        try:
            raw = await self.db.async_get_model_state("unpaired_energy_acc." + key)
        except Exception:
            return
        data = unpaired_energy.payload_for_day(raw, key, day.zone_key)
        if raw is not None and data is None:
            return  # do not overwrite malformed or differently scoped history
        self._unpaired_ledger = unpaired_energy.Ledger(key, day.zone_key, day.today, day.tomorrow, data)

    async def _persist_unpaired(self) -> None:
        ledger = self._unpaired_ledger
        if self.db is None or ledger is None or ledger.payload == ledger.committed or not ledger.payload["modes"]:
            return
        value = ledger.payload
        try:
            if await self.db.async_commit_unpaired_energy("unpaired_energy_acc." + ledger.day, ledger.committed, value):
                ledger.committed = value
        except Exception:
            _LOGGER.debug("Unpaired meter checkpoint failed", exc_info=True)

    async def _freeze_with_unpaired_meter(
        self, snap: DataSnapshot, source_state: Any,
    ) -> DataSnapshot:
        """Only hydraulic-partial frames can independently own electricity.

        Leave detector, paired thermal/COP, runtime, control and the frozen
        display contract unchanged. Advancing the paired integrator clock
        only on a booked correction prevents it later claiming that interval.
        """
        ledger = self._unpaired_ledger
        allowed_missing = {ATTR_FLOW_SENSOR, ATTR_INLET_WATER_R4T, ATTR_LEAVING_WATER_AFTER_BUH}
        point = None
        previous = ledger.previous if ledger is not None else None
        now = snap.last_sample_ts
        if (
            ledger is not None
            and self.source_type in (SOURCE_TYPE_MONOLITHIC, SOURCE_TYPE_AUTO)
            and snap.missing_attrs
            and set(snap.missing_attrs).issubset(allowed_missing)
            and snap.attrs.get(ATTR_WATER_PUMP_OPERATION) in (True, "ON")
        ):
            frozen = self.detector.snapshot()
            meter = getattr(self, "power_sensor", None)
            meter_state = self.hass.states.get(meter) if meter else None
            raw_read = unpaired_energy.trusted(meter_state, meter, now) if meter else None
            if raw_read is not None:
                # The normal freeze path does not populate operating flags
                # or a live scalar, so derive a private candidate from the
                # selected frame; never publish this synthetic snapshot.
                compat = build_compat_view(snap.attrs)
                candidate = replace(
                    snap, state=self.detector.state, mode=frozen.get("mode", "unknown"),
                    cycle_start_ts=float(frozen.get("start_ts") or 0.0),
                    is_bivalent=_bivalent_present_from_attrs(compat),
                    boiler_active=_boiler_active_from_attrs(compat),
                    power_w=raw_read.watts,
                )
                point = self._unpaired_endpoint(now, candidate, meter_state, source_state)
        result = await self._frozen_with_history(snap)
        if ledger is not None and ledger is self._unpaired_ledger and point is not None:
            # _frozen_source_snapshot erased continuity for all holds.
            # Restore only this independently qualified partial frame's exact
            # predecessor; never reconstruct an endpoint after a full outage.
            if previous is not None and self._last_energy_tick_ts <= previous.now:
                ledger.previous = previous
            before = ledger.payload
            ledger.observe(point, True)
            if ledger.payload is not before:
                self._last_energy_tick_ts = now
                # Independent exact meter endpoints establish the next
                # interval boundary; do not discard the normal recovery tick.
                self._energy_interval_missing = False
                # No per-frame writes faster than the existing checkpoint
                # cadence. A failed write is retried at normal cadence or
                # normal shutdown; committed-only views stay monotonic.
                if now - getattr(self, "_last_unpaired_hold_persist_ts", 0.0) >= ENERGY_PERSIST_INTERVAL_S:
                    self._last_unpaired_hold_persist_ts = now
                    await self._persist_unpaired()
        return result

    def _unpaired_endpoint(
        self, now: float, snap: DataSnapshot, state: Any, source_state: Any,
    ) -> unpaired_energy.Endpoint | None:
        if self._unpaired_ledger is None or getattr(self, "buh_power_sensor", None):
            return None
        if snap.state != "running" or snap.mode != "heating" or snap.is_hybrid or snap.is_bivalent:
            return None
        if not snap.cycle_start_ts or snap.source_entity_ids != (self.source_entity,):
            return None
        if classify_mode(snap.attrs) != "heating":
            return None
        # A real zero speed contradicts compressor operation; unlike a
        # missing optional frequency it must never be treated as fallback.
        rps = _rps_from_attrs(snap.attrs)
        if rps is not None and rps <= 0:
            return None
        if not (_rps_from_attrs(snap.attrs) or 0) > 0 and not (
            snap.attrs.get(ATTR_WATER_PUMP_OPERATION) is True
            or snap.attrs.get(ATTR_WATER_PUMP_OPERATION) == "ON"
        ):
            return None
        def explicitly_off(value: Any) -> bool:
            return value is False or isinstance(value, str) and value.strip().upper() == "OFF"
        if not all(explicitly_off(snap.attrs.get(key)) for key in (ATTR_BUH_STEP1, ATTR_BUH_STEP2, ATTR_DEFROST_OPERATION)):
            return None
        if snap.boiler_active is True:
            return None
        # Bind the timestamp to the exact selected composite frame, not
        # a later source state published while the detector was awaiting I/O.
        if getattr(source_state, "entity_id", None) != self.source_entity:
            return None
        if source_state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
            return None
        reported = getattr(source_state, "last_reported", None)
        if not isinstance(reported, datetime.datetime) or not 0 <= now - reported.timestamp() <= unpaired_energy.MAX_GAP:
            return None
        meter = self.power_sensor
        if not meter:
            return None
        observed = unpaired_energy.trusted(state, meter, now)
        if observed is None or observed.watts != snap.power_w:
            return None
        # With missing frequency, require the same configured meter threshold
        # used by the running detector, and an explicitly active pump above.
        if rps is None:
            from .const import DEFAULT_FALLBACK_POWER_THRESHOLD_W
            if observed.watts <= float(self.options.get(
                "fallback_power_threshold_w", DEFAULT_FALLBACK_POWER_THRESHOLD_W
            )):
                return None
        return unpaired_energy.Endpoint(now, observed, self.source_entity, snap.mode, snap.cycle_start_ts)

    def _fresh_energy_meter(self, now: float, watts: float | None, state: Any = ...) -> bool:
        """Only explicit power units and a recent source report count."""
        entity = getattr(self, "power_sensor", None)
        if not entity or watts is None or not math.isfinite(watts) or watts <= 0:
            return False
        if state is ...:
            state = self.hass.states.get(entity)
        if state is None or getattr(state, "entity_id", None) != entity:
            return False
        unit = state.attributes.get("unit_of_measurement")
        if not isinstance(unit, str) or unit not in PowerConverter.VALID_UNITS:
            return False
        try:
            if _normalize_power_w(float(state.state), unit) != watts:
                return False
        except (TypeError, ValueError, OverflowError):
            return False
        reported = getattr(state, "last_reported", None)
        return isinstance(reported, datetime.datetime) and 0 <= now - reported.timestamp() <= ENERGY_DT_CAP_S

    def _energy_observation_flags(
        self, now: float, snap: DataSnapshot, *, meter_state: Any = ..., source_state: Any = ...,
    ) -> dict[str, bool]:
        """Keep optional evidence failures out of the main sample path."""
        try:
            # Individual roles do not share one monolithic freshness timestamp.
            reported = None
            if snap.source_entity_ids == (self.source_entity,):
                if source_state is ...:
                    reported = latest_source_report(self.hass.states, snap.source_entity_ids)
                elif getattr(source_state, "entity_id", None) == self.source_entity:
                    reported = latest_source_report({self.source_entity: source_state}, snap.source_entity_ids)
            return {
                "meter_observed": self._fresh_energy_meter(now, snap.power_w, meter_state),
                "thermal_observed": reported is not None and 0 < reported and 0 <= now - reported <= ENERGY_DT_CAP_S,
            }
        except Exception:
            self._energy_evidence_previous = None
            _LOGGER.debug("Could not classify energy evidence", exc_info=True)
            return {}

    def _record_energy_evidence(
        self, now: float, day: _ForecastDay, electrical: str, thermal: str
    ) -> None:
        previous = self._energy_evidence_previous
        if previous is not None and now <= previous[0]:
            return
        self._energy_evidence_previous = (now, electrical, thermal)
        if previous is None or now - previous[0] > ENERGY_DT_CAP_S or previous[0] < day.today:
            return
        day_seconds = day.tomorrow - day.today
        if self._energy_evidence is not None and (
            self._energy_evidence["day_s"] != day_seconds
            or previous[0] - day.today < self._energy_evidence["through_s"]
        ):
            return
        self._energy_evidence = _energy_evidence.add(
            self._energy_evidence, now - previous[0], day_seconds, now - day.today,
            electrical if electrical == previous[1] else "unverified",
            thermal if thermal == previous[2] else "unverified",
        )

    def _tick_energy(
        self,
        attrs: dict[str, Any],
        now: float,
        mode: str,
        power_w: float | None,
        cop: float | None,
        *,
        boiler_on: bool = False,
        meter_observed: bool | None = None,
        thermal_observed: bool = False,
        unpaired_point: unpaired_energy.Endpoint | None = None,
        backup_w: float | None = None,
        cop_source: str | None = None,
    ) -> None:
        """Accumulate thermal + electrical kWh for one tick. Never raises.

        ``backup_w``: the backup heater on its own meter, not in ``power_w``.

        R286: skip standby/idle/cooldown. Only count ticks where the compressor
        is running or the BUH is active, to prevent standby power (e.g. 21 W
        controller draw) from being booked as heating consumption.

        R287: no fallback to "heating" for unknown modes. Unknown means the
        detector has not classified the cycle yet; those ticks are skipped.
        """
        observed_day: _ForecastDay | None = None
        electrical = thermal = "unverified"
        active_heating = False
        rejected = False
        heat_w = power_w
        if backup_w and power_w is not None and power_w > 0.0:
            power_w += backup_w
            if cop_source != "cop_sensor":  # the computed COP divides by both meters
                heat_w = power_w
        try:
            last = self._last_energy_tick_ts or now
            raw_dt = now - last
            dt_s = max(0.0, min(raw_dt, ENERGY_DT_CAP_S))
            self._last_energy_tick_ts = now
            signature = (mode, getattr(getattr(self, "detector", None), "state", "unknown"), _buh_running(attrs))
            previous_mode = self._previous_energy_mode
            self._previous_energy_mode = signature
            interrupted = self._energy_interval_missing
            self._energy_interval_missing = False
            if interrupted or (
                    raw_dt > ENERGY_DT_WARN_S and previous_mode is not None and previous_mode != signature):
                dt_s = 0.0
                # Preserve independent, exact electricity endpoints when
                # hydraulic-only holds were qualified by the unpaired ledger.
                rejected = True
                active_heating = mode == "heating"
            if raw_dt > ENERGY_DT_WARN_S:
                _LOGGER.warning(
                    "energy tick gap %.1fs exceeds %.0fs threshold; applied %.1fs (limit %.0fs)",
                    raw_dt, ENERGY_DT_WARN_S, dt_s, ENERGY_DT_CAP_S,
                )
            if dt_s <= 0.0:
                return
            day = _forecast_day(getattr(self, "hass", None), now)
            observed_day = day
            forecast_acc = self._forecast_acc(day)
            if now - dt_s <= day.today:
                self._forecast_from_midnight = True
            # Known non-space modes contribute zero room-heating electricity.
            if mode in ("dhw", "cooling") and "heat_el_s" in forecast_acc:
                forecast_acc["heat_el_s"] += min(dt_s, now - day.today)
            if mode not in ("heating", "dhw", "cooling"):
                if (getattr(getattr(self, "detector", None), "state", None) == "idle"
                        and not (tolerant_on(attrs.get(ATTR_BUH_STEP1)) or tolerant_on(attrs.get(ATTR_BUH_STEP2)))
                        # the pump often keeps running between two runs: a stopped compressor is enough
                        and (_building_day.heat_known_off(attrs) or _rps_from_attrs(attrs) == 0.0)
                        and "heat_el_s" in forecast_acc):
                    forecast_acc["heat_el_s"] += min(dt_s, now - day.today)
                return
            try:
                compressor_on = self.detector.state == "running"
            except Exception:
                compressor_on = False
            # #605: ESPAltherma sends "ON" / "1", not True: the backup heater
            # alone (compressor off) was never booked
            buh_on = tolerant_on(attrs.get(ATTR_BUH_STEP1)) or tolerant_on(attrs.get(ATTR_BUH_STEP2))
            if not (compressor_on or buh_on):
                if (mode == "heating" and "heat_el_s" in forecast_acc
                        and getattr(getattr(self, "detector", None), "state", None) == "idle"):
                    forecast_acc["heat_el_s"] += min(dt_s, now - day.today)
                return
            m = mode
            active_heating = m == "heating"
            if buh_on and not compressor_on:
                # #605: the backup heater alone. Its heat is not heat-pump
                # output (no thermal, R286b); its electricity is the meter's
                # reading, else the BUH meter, else step 1 / step 2 x kW.
                # Before, a flow x dT reading of the BUH's own heat sent this
                # tick down the heat-pump path, which booked no electricity.
                buh_w = power_w if power_w is not None and power_w > 0.0 else self._buh_power_w(attrs)
                if buh_w is not None and buh_w > 0.0:
                    electrical = (
                        ("meter" if meter_observed else "unverified")
                        if power_w is not None and power_w > 0 else "unverified"
                    )
                    acc = self._ensure_energy_acc()
                    el = (buh_w / 1000.0) * dt_s / 3600.0
                    acc[m]["el"] += el
                    self._record_forecast_energy(now, dt_s, m, el=el)
                    if acc[m]["el"] > self._energy_hwm[m]["el"]:
                        self._energy_hwm[m]["el"] = acc[m]["el"]
                return
            if boiler_on or _boiler_demand_unverified(attrs, m, hybrid=self._is_hybrid_install()):
                # The shared water loop/COP may include gas heat. No supported
                # thermal source independently meters HP output during co-fire or
                # when gas contribution is not known.
                self._unattributed_heat_modes().add(m)
                if power_w is not None and math.isfinite(power_w) and power_w > 0.0:
                    electrical = "meter" if meter_observed else "unverified"
                    acc = self._ensure_energy_acc()
                    el = (power_w / 1000.0) * dt_s / 3600.0
                    acc[m]["el"] += el
                    self._record_forecast_energy(now, dt_s, m, el=el)
                    self._energy_hwm[m]["el"] = max(self._energy_hwm[m]["el"], acc[m]["el"])
                return
            kw_th, _src = _compute_thermal_power_live(
                power_w=heat_w,
                cop=cop,
                flow_lmin=_flow_from_attrs(attrs),
                dt_k=_dt_from_attrs(attrs),
                rps=_rps_from_attrs(attrs),
                mode=m,
                reversed_flow=_flow_reversed(attrs, m),  # #570: defrost cools the water
            )
            if kw_th is None:
                rejected = not buh_on
                # R286b: BUH-only fallback — BUH is resistive, treat as
                # 100 percent efficient electrical-to-thermal for the
                # electrical accumulator only. Skip thermal to avoid mixing
                # with compressor COP-derived values.
                if buh_on and power_w is not None and power_w > 0.0:
                    electrical = "meter" if meter_observed else "unverified"
                    acc = self._ensure_energy_acc()
                    el = (power_w / 1000.0) * dt_s / 3600.0
                    acc[m]["el"] += el
                    self._record_forecast_energy(now, dt_s, m, el=el)
                    # #605: the sensors read the high-water mark
                    if acc[m]["el"] > self._energy_hwm[m]["el"]:
                        self._energy_hwm[m]["el"] = acc[m]["el"]
                return
            kw_el: float | None = None
            if power_w is not None and power_w > 0.0:
                kw_el = power_w / 1000.0
                electrical = "meter" if meter_observed else "unverified"
            elif cop is not None and cop > 0.0:
                kw_el = kw_th / cop
                electrical = "inferred"
            if math.isfinite(kw_th) and kw_th > 0:
                if _src == "flow_dt":
                    thermal = "flow_dt" if thermal_observed and not buh_on else "unverified"
                else:
                    thermal = "inferred"
            acc = self._ensure_energy_acc()
            th = kw_th * dt_s / 3600.0
            el = kw_el * dt_s / 3600.0 if kw_el is not None else 0.0
            self._record_forecast_energy(now, dt_s, m, el=el, th=th, el_known=kw_el is not None and kw_el > 0)
            acc[m]["th"] += th
            if acc[m]["th"] > self._energy_hwm[m]["th"]:
                self._energy_hwm[m]["th"] = acc[m]["th"]
            if kw_el is not None:
                acc[m]["el"] += el
                if acc[m]["el"] > self._energy_hwm[m]["el"]:
                    self._energy_hwm[m]["el"] = acc[m]["el"]
        except Exception:
            self._energy_evidence_previous = None
            active_heating = False
            _LOGGER.exception("energy tick failed")
        finally:
            if self._unpaired_ledger is not None:
                self._unpaired_ledger.observe(unpaired_point, rejected and active_heating)
            if meter_observed is not None:
                if active_heating and observed_day is not None:
                    try:
                        self._record_energy_evidence(now, observed_day, electrical, thermal)
                    except Exception:
                        self._energy_evidence_previous = None
                        _LOGGER.debug("Could not record energy evidence", exc_info=True)
                else:
                    self._energy_evidence_previous = None

    @staticmethod
    def _cop_sensor_report_fresh(snap: DataSnapshot, now: float) -> bool:
        from .binary_sensor import SOURCE_STALE_FACTOR
        report = snap.cop_sensor_report_ts
        return report > 0 and 0 <= now - report <= SOURCE_STALE_FACTOR * UPDATE_INTERVAL_SECONDS

    def _accumulate_cycle_samples(
        self, attrs: dict[str, Any], *, boiler_on: bool = False,
        snap: DataSnapshot | None = None,
    ) -> None:
        """Add LWT + indoor temp to running sums while cycle is active.

        #443: ``boiler_on`` (trusted hybrid / bivalent boiler signal) keeps
        co-fire ticks out of the cycle COP: the source COP then counts the
        boiler's heat as heat-pump output (+53..94 % in the simulation).
        """
        try:
            is_active = self.detector.state != "idle"
        except Exception:
            return
        if not is_active:
            return
        lwt = None
        # #443: ESPAltherma labels first (the short keys were never sent,
        # so lwt_avg stayed 0.0 and k-means / the baseline lost LWT).
        for k in (
            ATTR_LEAVING_WATER_AFTER_BUH, ATTR_LEAVING_WATER_BEFORE_BUH,
            "lwt", "leaving_water_temp", "leaving_temp", "R2T",
        ):
            v = attrs.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                lwt = float(v)
                break
        if lwt is not None:
            self._cycle_lwt_sum += lwt
            self._cycle_lwt_count += 1
        indoor = read_configured_temperature_c(getattr(self, "hass", None), self.indoor_temp_entity)
        if indoor is not None:
            self._cycle_indoor_sum += indoor
            self._cycle_indoor_count += 1


        if boiler_on:
            return
        mode = self._resolve_cop_sample_mode(snap) if snap is not None else classify_mode(attrs)
        if _boiler_demand_unverified(attrs, mode, hybrid=(
            _boiler_signals_trusted(snap) or self._is_hybrid_install()
        )):
            return
        if snap is None:
            cop = self._read_cop()
        elif snap.cop_source == "cop_sensor" and self._cop_sensor_report_fresh(snap, snap.last_sample_ts):
            cop = snap.cop
        else:
            return
        if cop is None or cop <= 0.0:
            return
        power_w = self._read_power_w()
        if power_w is not None and power_w > 0.0:
            weight = power_w
        else:
            weight = 1.0
        self._cycle_cop_w_sum += cop * weight
        self._cycle_cop_weight_sum += weight
        self._cycle_cop_sq_w_sum += (cop * cop) * weight
        self._cycle_cop_count += 1
    async def _collect_cycle_averages(
        self, record: dict[str, Any]
    ) -> tuple[float | None, float | None, float | None]:
        """Return (cop_avg, lwt_avg, indoor_temp_avg) for a closed cycle.

        v1.12.5 #133: cop_sample_count = real COUNT(*) from cop_samples,
        mode-filtered. cop_avg remains power-weighted from live ticks
        (thermodynamically correct: sum Q / sum P over cycle). Falls
        back to DB AVG only when no live ticks are available.
        """
        lwt_avg: float | None = None
        if self._cycle_lwt_count > 0:
            lwt_avg = self._cycle_lwt_sum / float(self._cycle_lwt_count)
        indoor_avg: float | None = None
        if self._cycle_indoor_count > 0:
            indoor_avg = self._cycle_indoor_sum / float(self._cycle_indoor_count)
        self._cycle_lwt_sum = 0.0
        self._cycle_lwt_count = 0
        self._cycle_indoor_sum = 0.0
        self._cycle_indoor_count = 0

        pw_avg, pw_stdev = _weighted_mean_stdev(
            self._cycle_cop_w_sum,
            self._cycle_cop_weight_sum,
            self._cycle_cop_sq_w_sum,
        )
        tick_count = self._cycle_cop_count
        self._cycle_cop_w_sum = 0.0
        self._cycle_cop_weight_sum = 0.0
        self._cycle_cop_sq_w_sum = 0.0
        self._cycle_cop_count = 0

        # v1.12.5 #133: real DB count (mode-filtered) replaces tick counter
        db_avg: float | None = None
        db_count: int | None = None
        start_ts = record.get("start_ts")
        end_ts = record.get("end_ts")
        mode = record.get("mode")
        if (
            self.db is not None
            and isinstance(start_ts, (int, float))
            and isinstance(end_ts, (int, float))
            and isinstance(mode, str)
        ):
            try:
                db_avg, db_count = await self.db._sample_aggregates(
                    float(start_ts), float(end_ts), mode=mode
                )
            except Exception:
                _LOGGER.debug(
                    "sample_aggregates failed for cycle close", exc_info=True
                )

        if pw_avg is not None:
            cop_avg: float | None = pw_avg
            cop_stdev: float | None = pw_stdev
        elif db_avg is not None:
            cop_avg = db_avg
            cop_stdev = None
        else:
            cop_avg = None
            cop_stdev = None

        if db_count is not None:
            cop_sample_count: int | None = db_count if db_count > 0 else None
        elif tick_count > 0:
            cop_sample_count = tick_count
        else:
            cop_sample_count = None

        cop_avg, _cop_conf = _apply_cop_sanity_gate(
            cop_avg, cop_sample_count, cycle_id=record.get("id")
        )
        record["cop_avg"] = cop_avg
        record["cop_sample_count"] = cop_sample_count
        record["cop_sample_stdev"] = cop_stdev
        record["cop_confidence"] = _cop_conf
        return cop_avg, lwt_avg, indoor_avg

    # ---------- Batch 7c ML pipeline ----------
    async def _rescore_merged_keeper(self, keeper: dict[str, Any] | None) -> None:
        """#648: score the merged run on its full length (DB + store + counters).

        A first piece that closed as a short run is no longer one: its
        short-run count is taken back and today's ratio recomputed.
        """
        merged = self.store.last_cycle()
        if (
            self.db is None or not merged or not keeper
            or merged.get("start_ts") != keeper.get("start_ts")
            or not isinstance(merged.get("id"), int)
        ):
            return
        counted = keeper.get("counted")
        counted = list(counted) if isinstance(counted, list) else None
        today = counted is not None and keeper.get("counted_day") == self.store.day_key()
        ratio: float | None = None
        if today and counted is not None:
            sr_s = float(self.options.get("short_run_threshold_min", 20)) * 60
            dur = merged.get("duration_s")
            if "short_runs_today" in counted and isinstance(dur, (int, float)) and dur >= sr_s:
                self.store.increment("short_runs_today", -1)
                counted.remove("short_runs_today")
            ratio = round(100.0 * self.store.get("short_runs_today", 0)
                          / max(1, self.store.get("cycles_today", 0)), 2)
        score, pen = rescore_merged(keeper, merged, self.options, ratio)
        old = merged.get("quality_score")
        if score != old:
            await self.db.async_set_cycle_quality(merged["id"], score)
            if today and counted is not None and isinstance(old, int):
                was = "good_cycles_today" if old >= GOOD_CYCLE_MIN_SCORE else "bad_cycles_today"
                now = "good_cycles_today" if score >= GOOD_CYCLE_MIN_SCORE else "bad_cycles_today"
                if was != now and was in counted:
                    self.store.increment(was, -1)
                    self.store.increment(now)
                    counted = [now if k == was else k for k in counted]
        self.store.update_last_cycle({
            "quality_penalties": pen, "quality_score": score,
            "counted": counted, "counted_day": keeper.get("counted_day"),
        })

    async def _process_new_cycle(
        self, record: dict[str, Any], snap: DataSnapshot
    ) -> None:
        """Update baseline, detect anomaly, generate advice, persist."""
        async with self._model_state_lock():
            await self._process_new_cycle_locked(record, snap)

    async def _process_new_cycle_locked(
        self, record: dict[str, Any], snap: DataSnapshot
    ) -> None:
        # v1.6.0-C6a: clamp duration to guard ML/DB against clock jumps.
        _raw_dur = record.get("duration_s")
        if _raw_dur is not None:
            # 4h clamp removed: relying on detector safety net (48h)
            record["duration_s"] = int(round(float(_raw_dur)))
        cop_avg, lwt_avg, indoor_avg = await self._collect_cycle_averages(
            record
        )

        # v1.12.0 (#103): DB-first persist. Cycle row must be durable
        # BEFORE the ML pipeline runs. Pre-v1.12.0 the cycle insert
        # happened AFTER ML, so any ML exception or slow await widened
        # the crash-loss window for this cycle.
        cid: int | None = None
        learner_db = self._learning_db()
        absorbed = 0
        enrolled = False
        if self.db is not None:  # pragma: no branch
            try:
                if learner_db is None or record.get("is_transient"):
                    cid = await self.db.async_insert_cycle(record)
                else:
                    try:
                        mode = record.get("mode") or snap.mode or "unknown"
                        observation = self._learning_observation(record, mode, cop_avg, lwt_avg)
                        cid, absorbed = await learner_db.async_insert_cycle_with_learning(record, observation)
                        enrolled = cid is not None and not absorbed
                    except Exception:
                        # Keep raw history durable even when canonicalization or
                        # observation serialization fails. Do not guess whether
                        # this raw-only row qualifies for model training.
                        _LOGGER.exception("Cycle learning enrollment failed; retrying raw history only")
                        cid = await learner_db.async_insert_cycle(record)
                if cid is None:
                    # An ignored insert is not itself proof of a duplicate.
                    # Confirm the existing row by SQLite's unique cycle key.
                    start_ts = record.get("start_ts")
                    if isinstance(start_ts, (int, float)):
                        prior = await self.db.async_get_cycle_by_start_ts(start_ts)
                        if prior is not None or (
                            learner_db is not None and await learner_db.async_cycle_learning_absorbed(start_ts)
                        ):
                            # A duplicate raw row may still own a pending event
                            # after interruption. Drain it but never score twice.
                            try:
                                await self._drain_cycle_learning()
                            except Exception:
                                _LOGGER.exception("Pending cycle learning recovery failed")
                            return
            except Exception:
                _LOGGER.exception("DB persist cycle failed")
                cid = None

        # v1.12.9 (#131 PR-2): forward bridge-merge. If the just-inserted
        # cycle can be absorbed into a preceding same-mode non-transient
        # cycle (directly adjacent OR bridged over a transient, gap<120s),
        # fold it into the keeper and roll back the in-memory store entries.
        # Mirrors v18 R446b semantics on the live 30s hot path so the #131
        # pattern (189/190/191) cannot recur post-migration.
        if cid is not None and not record.get("is_transient"):
            try:
                if learner_db is None:
                    absorbed = await self.db.async_merge_cycle_forward(cid)
                if absorbed > 0:
                    rolled = self.store.rollback_last_cycles(absorbed)
                    keeper = self.store.last_cycle()
                    # #329b: sync in-memory store with extended keeper in DB
                    await self.store.sync_last_cycle_from_db(self.db)
                    await self._rescore_merged_keeper(keeper)
                    _LOGGER.debug(
                        "cycle %s forward-merged (%d deleted, %d rolled back)",
                        cid, absorbed, rolled,
                    )
                    # v1.19.8 #262: forward-merge extends the keeper's
                    # end_ts and duration_s. Must re-rollup daily_summary
                    # BEFORE the early return -- pre-fix this skipped
                    # _maybe_rollup_day, leaving daily_summary frozen on
                    # the pre-merge snapshot. Real prod 2026-11-05: upd
                    # 00:59:30 stale, max=11.7h vs actual 17.84h.
                    if self.db is not None:  # pragma: no branch - cid implies db
                        await self._maybe_rollup_day(record)
                    return
            except Exception:
                _LOGGER.warning(
                    "forward merge failed for cycle %s",
                    cid, exc_info=True,
                )

        # v1.12.0 (#103): features block. Always includes thermal_kw_avg
        # so the stored feature vector matches the ML pipeline's view.
        # Pre-v1.12.0 this call was missing thermal_kw_avg, producing a
        # different feature row than ML saw — latent drift.
        if cid is not None:  # pragma: no branch
            try:
                vec = extract_feature_vector(
                    record,
                    cop_avg=cop_avg,
                    lwt_avg=lwt_avg,
                    indoor_temp_avg=indoor_avg,
                    thermal_kw_avg=record.get("thermal_kw_avg") or 0.0,
                )
                await self.db.async_insert_features(cid, vec)
                try:
                    cid_val = self._assign_cluster(
                        record.get("mode"),
                        behaviour_values(record, cop_avg=cop_avg, lwt_avg=lwt_avg),
                        record=record,
                    )
                    if cid_val is not None:
                        snap.cluster_id = cid_val
                        await self.db.async_update_cycle_cluster(
                            cid, cid_val
                        )
                except Exception:
                    _LOGGER.warning(
                        "cluster assign failed", exc_info=True
                    )
            except Exception:
                _LOGGER.exception("DB features persist failed")

        # ML pipeline (best-effort, never blocks cycle durability).
        try:
            mode = record.get("mode") or snap.mode or "unknown"
            # #419: split / cap segments are not compressor runs
            _seg = is_run_segment(record)
            if learner_db is not None and not record.get("is_transient"):
                snap.anomaly = await self._drain_cycle_learning(cid) if enrolled else None
            else:
                # The current cycle must not change its own adaptive duration gate.
                observed = False
                try:
                    snap.anomaly = self._ml_score_cycle(
                        record, mode, cop_avg=cop_avg, lwt_avg=lwt_avg,
                        segment=_seg,
                    )
                finally:
                    if not record.get("is_transient"):
                        self._ml_cycle_seen = True
                        try:
                            self.adaptive.observe_cycle(
                                mode,
                                None if _seg else record.get("duration_s"),
                                record.get("off_s"),
                            )
                        except Exception:
                            _LOGGER.warning(
                                "adaptive observe_cycle failed", exc_info=True
                            )
                        else:
                            observed = True
                if observed and cid is not None and self.db is not None:  # pragma: no branch - cid requires DB
                    # Checkpoint completed observations without waiting for a
                    # timer or graceful shutdown. The raw cycle is already durable.
                    try:
                        await self.db.async_publish_relearn_models(
                            self.baseline.to_dict(), self.adaptive.to_dict()
                        )
                    except Exception:
                        _LOGGER.warning(
                            "Live ML checkpoint failed; the cycle remains stored",
                            exc_info=True,
                        )
            result = snap.anomaly
            if result is not None and self.options.get("action_advice_enabled", True):
                snap.advice = generate_advice(
                    result, record, mode=snap.mode, options=self.options
                )
        except Exception:
            _LOGGER.exception("ML pipeline failed")

        # Daily rollup only when DB available (matches pre-v1.12.0
        # `if self.db is None: return` behaviour before rollup).
        if self.db is not None:  # pragma: no branch
            await self._maybe_rollup_day(record)
            try:
                await self._maybe_rollup_cop_hourly(window_hours=48)
            except Exception:
                _LOGGER.exception("Post-cycle cop_hourly rollup failed")

    async def _maybe_rollup_day(
        self, record: dict[str, Any]
    ) -> None:
        """v1.7.0: live daily-summary rollup on cycle close (idempotent)."""
        if not (self.options or {}).get(
            OPTION_DAILY_SUMMARY_LIVE_ENABLED, True
        ):
            return
        if self.db is None:
            return
        end_ts = record.get("end_ts")
        if not isinstance(end_ts, (int, float)):
            return
        try:
            tz = _report_sources.report_zone(getattr(self, "hass", None))
            end_day = _report_sources.local_day(float(end_ts), tz)
            await self.db.async_rollup_day(end_day)
            # A run can span three local dates even within the 48 h
            # limit. Rebuild middle dates too if live rollups were missed.
            start_ts = record.get("start_ts")
            if isinstance(start_ts, (int, float)):
                for day in _days_covered({"start_ts": start_ts}, float(end_ts), tz):
                    if day != end_day:
                        await self.db.async_rollup_day(day)
        except Exception:
            _LOGGER.exception("live daily rollup failed")
            return
        await self._refresh_daily_summary_recent()

    async def _maybe_rollup_today_live(
        self, now: float
    ) -> None:
        """R782: refresh today's daily_summary while a cycle is still open.

        #262 added open-cycle SQL support (end_ts IS NULL) to
        async_rollup_day, but the only caller was _maybe_rollup_day
        (cycle close). An open 20-hour heating cycle therefore left
        daily_summary stale for its entire duration.

        Prod evidence (issue #316, ed-vanleeuwen 2026-11-10):
        daily_summary(2026-11-10, heating).updated_ts stayed frozen at
        17:00 (last cycle close) while a 5851s heating cycle ran. The
        18:00 tick called _refresh_7d_rollups (caches only), not
        async_rollup_day, so the row stayed stale all night.

        Throttled to once per 15 min. Only fires while a cycle is
        open, so idle periods cost nothing.
        """
        if not (self.options or {}).get(
            OPTION_DAILY_SUMMARY_LIVE_ENABLED, True
        ):
            return
        db = getattr(self, "db", None)
        if db is None:
            return
        det = getattr(self, "detector", None)
        if det is None or getattr(det, "state", None) != "running":
            return
        last = getattr(self, "_last_rollup_today_ts", 0.0)
        if now - last < 900.0:
            return
        self._last_rollup_today_ts = now
        try:
            # Cycle rows are written on close: hand the running cycle to
            # the rollup so it is visible on every day it covers (a run
            # crossing midnight shows on both days while still going).
            open_cycle = _open_cycle_from_detector(det)
            tz = _report_sources.report_zone(getattr(self, "hass", None))
            for day in _days_covered(open_cycle, now, tz):
                await db.async_rollup_day(day, open_cycle=open_cycle)
        except sqlite3.OperationalError as err:
            # #1557: another save held the database. Try again next minute.
            self._last_rollup_today_ts = now - 840.0
            _LOGGER.warning("live daily rollup postponed: %s", err)
            return
        except Exception:
            _LOGGER.exception("live daily rollup failed")
            return
        refresh = getattr(self, "_refresh_daily_summary_recent", None)
        if refresh is not None:
            await refresh()

    def _is_hybrid_install(self) -> bool:
        """True if the configured model belongs to the EVLQ hybrid family."""
        entry = getattr(self, 'entry', None)
        if entry is None:
            return False
        model = (getattr(entry, 'data', None) or {}).get("model", "")
        if not model:
            return False
        try:
            from .const import family_for_model
            return family_for_model(model) == "evlq"
        except Exception:
            return False

    def _boiler_kwargs_for_alerts(self) -> dict[str, Any]:
        """Return boiler_active / hp_running / boiler_dhw_active for evaluate_alerts.

        B4 fix (v1.15.0): previously the production dispatch path never
        passed these kwargs, so boiler-only alert suppression was silently
        a no-op (defaults False/True made 'boiler_active AND NOT hp_running'
        always False).

        DEFENSIVE: bool isinstance guards. bool(MagicMock()) is True, and
        bool(1) / bool("true") are True -- any truthy non-bool would silently
        suppress real HP-cycle alerts. Safety principle: NEVER silence alerts
        on an ambiguous signal. Only accept real booleans from the snapshot.
        Anything else (Mock, int, str, None) -> treated as inactive.
        """
        snap = getattr(self, 'data', None)
        if snap is None:
            return {
                "boiler_active": False,
                "hp_running": True,
                "boiler_dhw_active": False,
            }
        _st = getattr(snap, 'state', '')
        # v1.17.2 / #288: boiler-alert suppression needs trusted boiler
        # signals (hybrid or bivalent opt-in); template drift otherwise.
        if not _boiler_signals_trusted(snap):
            return {
                "boiler_active": False,
                "hp_running": isinstance(_st, str) and _st == 'running',
                "boiler_dhw_active": False,
            }
        _ba = getattr(snap, 'boiler_active', False)
        _bd = getattr(snap, 'boiler_dhw_active', False)
        return {
            "boiler_active": _ba if isinstance(_ba, bool) else False,
            "hp_running": isinstance(_st, str) and _st == 'running',
            "boiler_dhw_active": _bd if isinstance(_bd, bool) else False,
        }

    async def _refresh_cop_today(self, now: float) -> None:
        if self.db is None:
            return
        try:
            today_start = _forecast_day(getattr(self, "hass", None), now).today
        except Exception:
            self._cop_today_cache = {}
            self._cop_today_heating_cache = {}
            return
        # A3b: throttle within one HA day, never across its midnight.
        # Defensive getattr: safe under __new__ in tests and partial init.
        cached_day = getattr(self, "_cop_today_cache_day_start", None)
        if cached_day == today_start:
            if (not getattr(self, "_cop_today_dirty", True)
                    and 0 <= now - getattr(self, "_cop_today_cache_ts", 0.0) < 60.0):
                return
        else:
            # Even if this read fails, yesterday's result is no longer "today".
            self._cop_today_cache = {}
            self._cop_today_heating_cache = {}
        # Empty reads must update the throttle as well.
        self._cop_today_cache_day_start = today_start
        self._cop_today_cache_ts = now
        self._cop_today_dirty = False
        try:
            rows = await self.db.async_fetch_cop_samples(
                days=1, include_artifacts=False, start_ts=today_start, end_ts=now,
            )
        except Exception:
            return
        if not isinstance(rows, list) or not rows:
            self._cop_today_cache = {}
            self._cop_today_heating_cache = {}
            return
        try:
            try:
                week = await self.db.async_fetch_cop_samples(
                    days=7, include_artifacts=False,
                )
            except Exception:
                week = rows

            def _build(mode: str | None) -> dict[str, Any]:
                # Boiler share and pure-HP COP use the identical local-day
                # query and mode; only the mean excludes co-fire.
                all_todays = [
                    r for r in rows
                    if isinstance(r.get('ts'), (int, float))
                    and today_start <= float(r['ts']) <= now
                    and isinstance(r.get('cop'), (int, float))
                    and float(r['cop']) > 0.0
                    and (mode is None or r.get('mode') == mode)
                ]
                todays = [r for r in all_todays if not r.get('boiler_active')]
                if not all_todays:
                    return {}  # no samples at all for this mode
                _boiler_n = sum(
                    1 for r in all_todays if r.get('boiler_active')
                )
                _boiler_pct = round(_boiler_n / len(all_todays) * 100.0, 1)
                if not todays:
                    # all samples were co-fire, no pure HP → boiler_pct only
                    return {'boiler_pct': _boiler_pct}
                cops = [float(r['cop']) for r in todays]
                avg = sum(cops) / len(cops)
                week_cops = [
                    float(r['cop']) for r in week
                    if isinstance(r.get('cop'), (int, float))
                    and float(r['cop']) > 0.0
                    and not r.get('boiler_active')  # pure HP only
                    and (mode is None or r.get('mode') == mode)
                ]
                base = sum(week_cops) / len(week_cops) if week_cops else avg
                loss = 0.0
                if base > 0:  # pragma: no branch
                    loss = round(max(0.0, (base - avg) / base * 100.0), 1)
                result = {
                    'cop': round(avg, 2),
                    'samples_today': len(cops),
                    'cop_min': round(min(cops), 2),
                    'cop_max': round(max(cops), 2),
                    'baseline_cop_verlies_pct': loss,
                }
                if self._is_hybrid_install():
                    result['boiler_pct'] = _boiler_pct
                return result

            self._cop_today_cache = _build(None)
            self._cop_today_heating_cache = _build('heating')
        except Exception:
            self._cop_today_cache = {}
            self._cop_today_heating_cache = {}

    async def _maybe_refresh_spf(self, now: float, *, persist: bool = True) -> None:
        """Refresh hourly, retrying empty windows after the first daily COP arrives."""
        if self.db is None:
            return
        last = self._spf_state_cache.get("updated_ts", 0) if self._spf_state_cache else 0
        # A first poll can precede the first sample or a history import.
        # Avoid three expensive scans per tick if the database stays empty.
        daily = getattr(self, "_cop_today_cache", {})
        retry = daily.get("cop") is not None and any(
            self._spf_state_cache.get(key) is None for key in ("spf_season", "spf_ytd", "scop_365d")
        )
        if self._spf_state_cache and 0 <= now - float(last) < (60.0 if retry else 3600.0):
            return
        await self._refresh_spf_state(now, persist=persist)

    async def _refresh_spf_state(self, now: float, *, persist: bool = True) -> None:
        """Compute SPF / SCOP over season, YTD and rolling 365d windows.

        NOTE: SPF is defined per EN14825 as heat output / electric input.
        Without per-sample power data we approximate it by the arithmetic
        mean of per-sample COP values (same approach as cop_today).
        """
        if self.db is None:
            return
        try:
            opts = self.options or {}
            start_month = int(opts.get("season_start_month", 10))
            if not (1 <= start_month <= 12):
                start_month = 10
        except Exception:
            start_month = 10

        zone = ha_timezone(getattr(self, "hass", None))
        today = datetime.datetime.fromtimestamp(now, zone).date()
        season_year = today.year if today.month >= start_month else today.year - 1
        season_start = datetime.datetime(season_year, start_month, 1, tzinfo=zone).timestamp()
        ytd_start = datetime.datetime(today.year, 1, 1, tzinfo=zone).timestamp()
        rolling_start = now - 365.0 * 86400.0

        try:
            means = await self.db.async_mean_cop_since((season_start, ytd_start, rolling_start), now)
        except Exception:
            means = [(None, 0)] * 3
        (spf_s, n_s), (spf_y, n_y), (spf_r, n_r) = means

        self._spf_state_cache = {
            "season_start_month": start_month,
            "spf_season": spf_s, "spf_season_n": n_s,
            "spf_ytd": spf_y, "spf_ytd_n": n_y,
            "scop_365d": spf_r, "scop_365d_n": n_r,
            "updated_ts": now,
        }
        if not persist:
            return
        try:
            await self.db.async_set_model_state("spf_state", self._spf_state_cache)
        except Exception:
            _LOGGER.exception("spf_state write failed")

    async def async_reload_user_datasheets(self) -> None:
        """Reload user datasheet Store and rebuild merged view.

        Raises UserDatasheetError if the Store is corrupt or has an
        unsupported version. Caller (setup_entry or _refresh) decides
        whether to surface a Repair or fall back to bundled-only.
        """
        self._datasheet_user = await _load_user_datasheets(
            self.hass, self.entry.entry_id
        )
        _bundled = await asyncio.get_running_loop().run_in_executor(
            None, _load_bundled_datasheets
        )
        self._datasheet_merged = _merge_datasheets(
            _bundled, self._datasheet_user
        )
        self._datasheet_cache = {}
        self._datasheet_user_loaded = True
        await self.async_reload_model_profile()

    async def async_reload_model_profile(self) -> None:
        """#467: (re)load the model profile; the next refresh uses it."""
        try:
            self._model_profile = await _model_profile.load(self.hass, self.entry.entry_id)
        except (OSError, ValueError, TypeError):  # R366: never swallow NameError
            _LOGGER.warning("model profile store unreadable; datasheet values only", exc_info=True)
            self._model_profile = _model_profile.empty_profile()
        self._datasheet_cache = {}

    async def _refresh_hmax_learned(self, db: Any, *, every_s: float = 6 * 3600.0) -> None:
        """#473: learn the maximum heat per band from full-speed samples
        (at most every 6 h) and keep it in model_state."""
        now = time.time()
        if now - float(getattr(self, "_hmax_learned_ts", 0.0) or 0.0) < every_s:
            return
        fetch = getattr(db, "async_hmax_samples", None)
        if fetch is None:
            return
        rows = await fetch(now - _hmax_learning.LEARN_DAYS * 86400.0)
        if rows is None:
            return  # the previous result is still authoritative; retry next rollup
        entry = getattr(self, "entry", None)
        model = str(entry.data.get("model") or "") if entry is not None else ""
        ds = _get_datasheet(getattr(self, "_datasheet_merged", {}), model)
        top, source = _model_profile.max_speed_reference(
            ds, getattr(self, "_model_profile", None), model, getattr(self, "_rps_learned", None))
        zone = ha_timezone(getattr(self, "hass", None))
        # Learned days are Home Assistant days, not the host clock's.
        share = _hmax_learning.NEAR_TOP if source == _model_profile.SRC_LEARNED else _hmax_learning.FULL_SPEED
        res = {**_hmax_learning.learn_hmax(rows, top, share=share, localtime=lambda ts: datetime.datetime.fromtimestamp(ts, zone).timetuple()),
               "rps_max_source": source}
        setter = getattr(db, "async_set_model_state", None)
        if setter is not None:
            await setter("hmax_learned", {**res, "updated_ts": now})
        self._hmax_learned = res
        self._hmax_learned_ts = now

    @property
    def hmax_learned(self) -> dict[str, Any]:
        """#473: learned maximum heat per band (public, R216)."""
        return dict(getattr(self, "_hmax_learned", None) or {})

    @property
    def model_profile(self) -> dict[str, Any]:
        """#467: the stored model profile (public, R216)."""
        return dict(self._model_profile)

    @property
    def model_profile_speed_defaults(self) -> dict[str, float]:
        """Compressor bounds before manual overrides, as used in snapshots."""
        model = str(self.entry.data.get("model") or "")
        datasheet = _get_datasheet(self._datasheet_merged, model)
        return _model_profile.speed_defaults(datasheet, self.rps_learned)

    @property
    def rps_learned(self) -> dict[str, Any]:
        """#467: compressor speed range learned from this installation."""
        return dict(self._rps_learned)

    @property
    def datasheet_sources(self) -> dict[str, str]:
        """Per-model origin: 'bundled' | 'user'. Public API (R216)."""
        out: dict[str, str] = {}
        for k, v in self._datasheet_merged.items():
            if isinstance(v, dict):
                out[k] = str(v.get("source", "bundled"))
        return out

    def _resolve_outdoor_temp(self, snap: Any) -> float | None:
        """Resolve outdoor temp with attr fallback for datasheet normalization.

        Primary: ``snap.last_record['outdoor_temp']``. Fallback:
        ``snap.attrs['R1T-Outdoor air temp.']`` (ESPAltherma raw key).
        Returns None if neither source has a usable value.
        """
        t_out = _safe_float_opt((snap.last_record or {}).get("outdoor_temp"))
        if t_out is None:
            raw_attrs = getattr(snap, "attrs", None) or {}
            # Canonical label via the alias layer: the individual source
            # (ESPAltherma v2 entities) publishes "Outdoor air temp.(R1T)",
            # the monolithic sensor "R1T-Outdoor air temp.". Reading only
            # the raw key left cop_normalized_a7w35 null on prod-1.
            t_out = _safe_float_opt(
                build_compat_view(raw_attrs).get(ATTR_OUTDOOR_AIR_R1T)
            )
        return t_out

    def _steady_heating_view(self, now: float, attrs: dict[str, Any] | None = None) -> dict[str, Any] | None:
        """#415: compat view of the live attrs while heating runs steadily.

        Steady = detector running in heating for >= STEADY_RUN_S and no
        defrost; otherwise None.
        """
        det = self.detector.snapshot()
        start = det.get("start_ts")
        if (
            det.get("state") != "running" or det.get("mode") != MODE_HEATING
            or not isinstance(start, (int, float))
            or now - float(start) < STEADY_RUN_S
        ):
            return None
        if attrs is None:
            attrs = getattr(getattr(self, "data", None), "attrs", None) or {}
        view = build_compat_view(attrs)
        if tolerant_on(view.get(ATTR_DEFROST_OPERATION)):
            return None
        # #239: the BUH's electricity without its heat is not the heat pump
        if _buh_running(attrs):
            return None
        return view

    def _steady_live_lwt(self, now: float, attrs: dict[str, Any] | None = None) -> float | None:
        """#415 / #623: the leaving water to judge the tracking with, or None.

        #415: the setpoint and the LWT must come from the same moment (the
        last stored heating sample can be an hour old). #623: one live
        reading cannot say the unit is behind: the guard collects the last
        hour and judges its settled readings (steady heating, 30 min into
        the run, 20 min after a defrost) once it holds 30 min of them.
        Returned: the current target plus their mean gap, so a water still
        warming up, a raised target, or a unit holding back at part speed
        never reads as a shortfall. ``_tracking_hold`` says why not.
        """
        self._tracking_hold = None
        if attrs is None:
            attrs = getattr(getattr(self, "data", None), "attrs", None) or {}
        sp = _safe_float_opt(attrs.get(ATTR_LW_SETPOINT))
        try:
            view = self._steady_heating_view(now, attrs)
        except Exception:
            _LOGGER.debug("steady live LWT unavailable", exc_info=True)
            return None
        if view is None or sp is None:
            return None
        j = self._lwt_motion().judge(now, self._rps_top())
        self._tracking_hold = j.hold
        self._tracking_window = {"collected_min": round(j.collected_s / 60.0),
                                 "gap_k": j.gap, "rps": j.rps}
        if j.hold or j.gap is None:
            return None
        return round(sp + j.gap, 2)

    def lwt_tracking_now(self) -> dict[str, Any] | None:
        """#623: the tracking time frame as the Performance card reads it
        (it has no history): why it is not judged, or the settled hour's
        mean gap and compressor speed. None before the first reading."""
        mo = getattr(self, "_lwt_motion_state", None)
        if mo is None or not mo.rows:
            return None
        j = mo.judge(mo.rows[-1].t, self._rps_top())
        up = self.heat_uptake_now()
        return {"hold": j.hold, "gap_k": None if j.gap is None else round(j.gap, 1),
                "collected_min": round(j.collected_s / 60.0),
                "rps": None if j.rps is None else round(j.rps),
                **({"surplus_k": up.over_k} if up.on else {})}     # #1632

    def _lwt_motion(self) -> LwtMotion:
        """#623: the last 60 minutes of leaving water and its target."""
        mo = getattr(self, "_lwt_motion_state", None)
        if mo is None:
            mo = self._lwt_motion_state = LwtMotion()
        return mo

    def _record_lwt_motion(self, now: float, snap: DataSnapshot | None = None) -> None:
        """#623: one reading per tick for the tracking time frame."""
        attrs = snap.attrs if snap is not None else getattr(getattr(self, "data", None), "attrs", None) or {}
        try:
            view = build_compat_view(attrs)
            steady = self._steady_heating_view(now, attrs) is not None
        except Exception:  # pragma: no cover - defensive, attrs are a dict
            _LOGGER.debug("tracking reading unavailable", exc_info=True)
            return
        start = self.detector.snapshot().get("start_ts")
        ends = [float(x) for x in (getattr(self, "_last_defrost_end_ts", 0.0),
                                    getattr(self, "_last_defrost_ts", 0.0))
                if isinstance(x, (int, float)) and not isinstance(x, bool) and x > 0]
        settled = settled_at(now, steady=steady,
                             run_start=float(start) if isinstance(start, (int, float)) else None,
                             last_defrost=max(ends) if ends else None)
        # For long-term curve evidence, prove the three inputs came from
        # the same fresh report. A current timestamp on another input of a
        # split feed does not prove that the target or LWT was refreshed.
        source = getattr(self, "source_entity", None)
        curve_ok = (snap is not None and source is not None and snap.source_entity_ids == (source,)
                    and not (snap.is_hybrid or snap.is_bivalent or snap.boiler_active)
                    and 0 < snap.last_success_ts <= now <= snap.last_success_ts + LWT_MAX_GAP_S)
        self._lwt_motion().record(
            now, _safe_float_opt(view.get("Leaving water temp. before BUH (R1T)")),
            _safe_float_opt(attrs.get(ATTR_LW_SETPOINT)),
            _safe_float_opt(view.get(ATTR_INV_FREQUENCY_RPS)), settled, curve_ok=curve_ok)
        self._room_mean().record(now, self._room_now(attrs))

    def heat_uptake_now(self) -> HeatUptake:
        """#1632: whether the water stays far above its target while heating."""
        found = getattr(self, "_heat_uptake", None)
        if found is None:
            found = self._heat_uptake = HeatUptake()
        return found

    def _record_heat_uptake(self, now: float, snap: DataSnapshot) -> None:
        """#1632: one reading per tick, only while the heat pump alone heats the rooms."""
        if not 0 <= now - snap.last_success_ts <= 4 * UPDATE_INTERVAL_SECONDS:
            self.heat_uptake_now().hold(now, lost=True)     # old values of a silent source
            return
        view = build_compat_view(snap.attrs)
        heating = (snap.state == "running" and snap.mode == MODE_HEATING and not snap.boiler_active
                   and not tolerant_on(view.get(ATTR_DEFROST_OPERATION)) and not _buh_running(snap.attrs))
        self.heat_uptake_now().update(
            now, _safe_float_opt(view.get(ATTR_LEAVING_WATER_BEFORE_BUH)),
            _safe_float_opt(snap.attrs.get(ATTR_LW_SETPOINT)), heating=heating)

    def _room_mean(self) -> TimeMean:
        """#623: the room temperature over the last hour (curve advice)."""
        rm = getattr(self, "_room_mean_state", None)
        if rm is None:
            rm = self._room_mean_state = TimeMean()
        return rm

    def _room_now(self, attrs: dict[str, Any]) -> float | None:
        """The room temperature the curve advice reads: the indoor sensor
        of the options, else the controller's own room temperature.

        #1875: a configured sensor without a reading (startup, unavailable) is
        waited for, as control does (#1679); the unit's value can be degrees off."""
        entity = getattr(self, "indoor_temp_entity", None)
        room = read_configured_temperature_c(getattr(self, "hass", None), entity)
        return room if room is not None or entity else _safe_float_opt(_stooklijn_room(attrs).get("room_c"))

    def _rps_top(self) -> float | None:
        """#623: top compressor speed: the model profile's, else learned."""
        prof = getattr(self, "_model_profile", None) or {}
        entry = getattr(self, "entry", None)
        model = str(entry.data.get("model") or "") if entry is not None else ""
        manual = (prof.get("fields") or {}).get("rps_max") if prof.get("model") == model else None
        return _safe_float_opt(manual or (getattr(self, "_rps_learned", None) or {}).get("rps_max"))

    def _track_cop_ds_pct(self, now: float, pct: Any) -> None:
        """#415: keep COP-vs-datasheet values of steady heating (1 h)."""
        win = getattr(self, "_cop_ds_window", None)
        if win is None:
            win = self._cop_ds_window = deque()
        while win and win[0][0] < now - COP_DS_WINDOW_S:
            win.popleft()
        if not isinstance(pct, (int, float)) or isinstance(pct, bool):
            return
        try:
            steady = self._steady_heating_view(now) is not None
        except Exception:
            _LOGGER.debug("steady state unavailable", exc_info=True)
            return
        if steady:
            win.append((now, float(pct)))

    def _datasheet_not_judged(self, snap: Any) -> str | None:
        """#569: why the live COP is not judged against the datasheet."""
        if snap.cop_vs_datasheet_pct is None:
            return None
        compat = build_compat_view(getattr(snap, "attrs", None) or {})
        flow, dt_k = _flow_from_attrs(compat), _dt_from_attrs(compat)
        heat_kw = flow / 60.0 * 4.186 * dt_k if flow and dt_k and dt_k > 0 else None
        ds = snap.datasheet or {}
        rated = _safe_float_opt(ds.get("kw"))
        return _datasheet_not_judged(
            snap.cop_source, snap.electrical_power_source, heat_kw, rated)

    def _resolve_lwt_for_datasheet(self, snap: Any) -> float | None:
        """LWT voor A7/W35 normalisatie (#415: live R1T first, same moment
        as the COP; the stooklijn cache is the last stored sample)."""
        lwt = _safe_float_opt(
            build_compat_view(getattr(snap, "attrs", None) or {}).get(
                "Leaving water temp. before BUH (R1T)"
            )
        )
        if lwt is None:
            lwt = _safe_float_opt(self._stooklijn_cache.get("huidige_lwt"))
        return lwt

    def _resolve_cop_for_datasheet(self, snap: Any) -> float | None:
        """COP voor A7/W35: snap.cop eerst, dan ESP Stats fallback."""
        cop = getattr(snap, "cop", None)
        if not (
            isinstance(cop, (int, float)) and not isinstance(cop, bool) and cop > 0
        ):
            cop = _safe_float_opt(
                (getattr(snap, "attrs", None) or {}).get("Stats: COP estimated")
            )
        if cop is None:
            return None
        cop = float(cop)
        if math.isnan(cop) or math.isinf(cop) or cop <= 0 or cop > MAX_COP:
            _LOGGER.debug("#388 cop gate reject: %.2f", cop)
            return None
        return cop

    async def _refresh_datasheet_state(
        self,
        now: float,
        lwt_now: float | None,
        t_out: float | None,
        cop_meas: float | None,
    ) -> None:
        """Compute datasheet-normalized COP (C3a) for the current tick."""
        if not self._datasheet_user_loaded:
            try:
                await self.async_reload_user_datasheets()
            except UserDatasheetError:
                _LOGGER.warning(
                    "user datasheet store unreadable; falling back to bundled"
                )
                self._datasheet_user = {}
                _bundled = await asyncio.get_running_loop().run_in_executor(
                    None, _load_bundled_datasheets
                )
                self._datasheet_merged = _merge_datasheets(_bundled, {})
                self._datasheet_user_loaded = True
        if not self._datasheet_defaults:
            self._datasheet_defaults = (
                await asyncio.get_running_loop().run_in_executor(
                    None, _load_datasheet_defaults
                )
            )
        try:
            model = self.entry.data.get("model", MODEL_BASISPROFIEL)
        except Exception:
            model = MODEL_BASISPROFIEL
        ds_raw = _get_datasheet(self._datasheet_merged, model)
        # #467: the user's values and the learned compressor range, per value
        ds_raw = _model_profile.apply_profile(
            ds_raw, getattr(self, "_model_profile", None), model,
            getattr(self, "_rps_learned", None),
            getattr(self, "_hmax_learned", None),
        )
        ds: dict[str, Any] | None = None
        if ds_raw is not None:
            defaults = self._datasheet_defaults
            lwt_max = ds_raw.get("lwt_max")
            buh_offset = defaults.get("buh_above_offset_c", -5)
            buh_above = (
                lwt_max + buh_offset
                if isinstance(lwt_max, (int, float))
                else None
            )
            ds = {
                **ds_raw,
                "model": model,
                "outdoor_min_c": defaults.get("outdoor_min_c"),
                "outdoor_max_c": defaults.get("outdoor_max_c"),
                "defrost_below_c": defaults.get("defrost_below_c"),
                "off_above_c": defaults.get("off_above_c"),
                "buh_above_c": buh_above,
            }
        out: dict[str, Any] = {
            "datasheet": ds,
            "cop_normalized_a7w35": None,
            "cop_vs_datasheet_pct": None,
            "model": model,
            "updated_ts": now,
        }
        if ds is None or cop_meas is None or lwt_now is None or t_out is None:
            # #423: log when the missing inputs change, not on every tick
            _missing = (ds is None, cop_meas is None, lwt_now is None, t_out is None)
            if getattr(self, "_gate1_logged", None) != _missing:
                self._gate1_logged = _missing
                _LOGGER.debug(
                    "v1.22.11 #388 gate-1 null: ds=%s cop=%s lwt=%s t_out=%s",
                    ds is not None, cop_meas, lwt_now, t_out,
                )
            self._datasheet_cache = out
            return
        ref = next(
            (pt for pt in ds["points"] if pt.get("label") == "A7/W35"),
            None,
        )
        if ref is None or float(ref.get("cop", 0)) <= 0:
            _LOGGER.debug(
                "v1.22.11 #388 gate-2 ref invalid: ref=%s", ref,
            )
            self._datasheet_cache = out
            return
        # #175: datasheet COP at the live point from the nearest datasheet
        # points (Carnot only bridges the remaining distance); a model with
        # only A7/W35 keeps the v1.22.11 Carnot normalisation exactly.
        live_ref = _datasheet_cop_at(ds["points"], float(t_out), float(lwt_now))
        if live_ref is None or live_ref["cop"] <= 0:
            _LOGGER.debug(
                "v1.22.11 #388 gate-3 no lift: lwt=%s t_out=%s",
                lwt_now, t_out,
            )
            self._datasheet_cache = out
            return
        ref_cop = float(ref["cop"])
        cop_live = float(live_ref["cop"])
        cop_norm = cop_meas * ref_cop / cop_live
        pct = (cop_meas - cop_live) / cop_live * 100.0
        out["cop_normalized_a7w35"] = round(cop_norm, 3)
        out["cop_vs_datasheet_pct"] = round(pct, 2)
        out["cop_datasheet_live"] = round(cop_live, 2)
        out["reference_point"] = live_ref["point"]
        out["reference_distance_k"] = live_ref["distance_k"]
        out["reference_points_used"] = live_ref["points_used"]
        out["defrost_dip"] = live_ref.get("defrost_dip")
        out["lwt_ref"] = live_ref.get("lwt_ref")
        self._datasheet_cache = out

    async def _maybe_refresh_stooklijn(
        self, now: float, *, force: bool = False, snapshot: DataSnapshot | None = None
    ) -> None:
        if self.db is None:
            return
        from .engine.cop_analyzer import bucket_for_outdoor

        # A2 (v1.22.8): BUH-skip -- onderdruk heating-curve advies zolang
        # backup-heater het werk doet. Voorkomt vals lower_lwt advies
        # (issue #353). Bewust NIET gated op `if not force` -- setup-pad
        # (line ~3380) moet ook geen vals advies schrijven.
        observation = snapshot if snapshot is not None else getattr(self, 'data', None)
        _attrs = getattr(observation, 'attrs', None) or {}
        view = build_compat_view(_attrs) if isinstance(_attrs, dict) else {}
        outdoor_raw = view.get(ATTR_OUTDOOR_AIR_R1T)
        live_outdoor = None if isinstance(outdoor_raw, bool) else _safe_float_opt(outdoor_raw)
        live_bucket = bucket_for_outdoor(live_outdoor)
        _buh_on = False
        if isinstance(_attrs, dict):
            _buh_on = (
                tolerant_on(_attrs.get(ATTR_BUH_STEP1))
                or tolerant_on(_attrs.get(ATTR_BUH_STEP2))
            )
        if _buh_on:
            _cache = getattr(self, '_stooklijn_cache', {})
            if _cache.get('reason') != 'buh_active':
                self._stooklijn_cache = _suppressed_stooklijn({
                    'state': 'keep', 'reason': 'buh_active',
                    'huidige_lwt': None, 'optimale_lwt': None,
                    'besparing_cop_pct': 0.0, 'comfort_impact': 0.0,
                    'betrouwbaarheid': 0.0, 'bucket': '', 'samples': 0,
                    'buckets': {}, 'setpoint_lwt': None, 'doel_setpoint': None,
                    'step_c': 0, 'delta_c': 0.0, 'tracking_error': None,
                    'err_indoor': None, 'urgency': 0.0, 'comfort_cap': None,
                    'offset_delta_c': 0.0, 'slope_delta': None,
                }, _cache)
                self._stooklijn_cache_ts = now
            return
        # A2 (v1.22.8): BUH-off transitie -- forceer herberekening
        # volgende tick als cache nog op buh_active staat.
        if getattr(self, '_stooklijn_cache', {}).get('reason') == 'buh_active':
            self._stooklijn_cache_ts = 0.0
        # 52b3: DHW-check FIRST -- must run before cache-check,
        # otherwise the 1-hour cache short-circuits the DHW skip.
        if not force:
            _mode = getattr(observation, 'mode', None)
            if _mode == 'dhw':
                cache = getattr(self, '_stooklijn_cache', {})
                if cache.get('reason') != 'dhw_active':
                    self._stooklijn_cache = _suppressed_stooklijn({
                        'state': 'no_data',
                        'reason': 'dhw_active',
                        'huidige_lwt': None,
                        'optimale_lwt': None,
                        'besparing_cop_pct': 0.0,
                        'comfort_impact': 0.0,
                        'betrouwbaarheid': 0.0,
                        'bucket': '',
                        'samples': 0,
                        'buckets': {},
                        'setpoint_lwt': None,
                        'doel_setpoint': None,
                        'step_c': 0,
                        'delta_c': 0.0,
                        'tracking_error': None,
                        'err_indoor': None,
                        'urgency': 0.0,
                        'comfort_cap': None,
                    }, cache)
                    self._stooklijn_cache_ts = now
                return
        cache_ts = getattr(self, '_stooklijn_cache_ts', 0.0)
        cache = getattr(self, '_stooklijn_cache', {})
        if (not force and 0.0 < cache_ts and (now - cache_ts) < 3600.0
                and cache.get('bucket') == live_bucket and cache.get('reason') != 'dhw_active'
                # #1875: advice made without the room is renewed once the sensor reads
                and not ((cache.get('room_window') or {'room_c': 0}).get('room_c') is None
                         and self._room_now(_attrs if isinstance(_attrs, dict) else {}) is not None)):
            return
        if cache and cache.get('bucket') != live_bucket:
            # Do not keep surfacing the previous band's action if SQLite is
            # slow or unavailable during the weather transition.
            self._stooklijn_cache = {
                'state': 'no_data', 'reason': 'insufficient_samples', 'bucket': live_bucket,
                'buckets': cache.get('buckets', {}), 'samples': 0, 'step_c': 0,
            }
            self._stooklijn_cache_ts = 0.0
        try:
            # #239: strict heat-pump COP, no samples with the BUH running
            rows = await self.db.async_fetch_cop_samples(
                days=30, include_artifacts=False, include_buh=False,
            )
        except Exception:
            return
        if not isinstance(rows, list):
            return
        try:
            from .engine.cop_analyzer import (
                CopSample,
                analyze_stooklijn,
                bucket_summary,
                curve_flatness,
            )
            samples: list[CopSample] = []
            for r in rows:
                if not isinstance(r.get('cop'), (int, float)):
                    continue
                if float(r['cop']) <= 0.0:
                    continue
                # Issue #218: heating curve only uses pure-HP samples
                if r.get('boiler_active'):
                    continue
                samples.append(CopSample(
                    cop=float(r['cop']),
                    lwt=r.get('lwt'),
                    outdoor=r.get('outdoor'),
                    flow_lmin=r.get('flow_lmin'),
                    defrost=False,
                    data_quality='Good',
                    power_stable=bool(r.get('power_stable')),
                    mode=str(r.get('mode') or 'unknown'),
                    ts=float(r.get('ts') or 0.0),
                ))
            from .const import ATTR_LW_SETPOINT
            comfort_min = float(
                self.options.get('comfort_min_c', DEFAULT_COMFORT_MIN_C)
            )
            comfort_max = float(
                self.options.get('comfort_max_c', DEFAULT_COMFORT_MAX_C)
            )
            _sp = view.get(ATTR_LW_SETPOINT)
            setpoint_lwt = _safe_float_opt(_sp) if not isinstance(_sp, bool) else None
            if setpoint_lwt is not None and not math.isfinite(setpoint_lwt):
                setpoint_lwt = None
            # Tweakers feedback: the controller's own room temperature and
            # room setpoint feed the advice too (the card already shows them),
            # so "raise the curve" is only advised when the room is cold.
            _room = _stooklijn_room(_attrs)
            # the user's own room setpoint, else the controller's RT setpoint,
            # else the home profile's reference indoor temperature (#613)
            rt_setpoint, rt_source = resolve_room_setpoint(
                getattr(self, 'hass', None), getattr(self, 'options', None), _room.get('room_setpoint_c'))
            # #623: the room over the last hour; one reading (a door, the
            # sun on the sensor) only guards, it never moves the curve alone
            _rm = self._room_mean().mean(now)
            indoor_avg = _rm[0] if _rm else self._room_now(_attrs if isinstance(_attrs, dict) else {})
            self._room_window = {"room_c": indoor_avg, "collected_min": _rm[1] if _rm else None}
            advies = analyze_stooklijn(
                samples,
                comfort_min=comfort_min,
                indoor_avg=indoor_avg,
                rt_setpoint=rt_setpoint,
                setpoint_lwt=setpoint_lwt,
                comfort_max=comfort_max,
                tracking_lwt=self._steady_live_lwt(now, view),
                overheat_k=_recent_overheat_k(getattr(self, '_heat_loss', None), now),
                room_settled=_rm is not None,
                live_outdoor=live_outdoor,
                now=now,
            )
            buckets = bucket_summary(samples)
            self._stooklijn_cache = {
                'state': advies.state,
                'reason': advies.reason,
                'optimale_lwt': advies.optimale_lwt,
                'huidige_lwt': advies.huidige_lwt,
                'besparing_cop_pct': advies.besparing_cop_pct,
                'comfort_impact': advies.comfort_impact,
                'betrouwbaarheid': advies.betrouwbaarheid,
                'bucket': live_bucket,
                'samples': advies.samples,
                'buckets': buckets,
                'setpoint_lwt': advies.setpoint_lwt,
                'doel_setpoint': advies.doel_setpoint,
                'step_c': advies.step_c,
                'delta_c': advies.delta_c,
                'tracking_error': advies.tracking_error,
                # #623: why the tracking was not judged (warming up, ...)
                'tracking_hold': getattr(self, '_tracking_hold', None),
                'tracking_window': getattr(self, '_tracking_window', None),
                'room_window': getattr(self, '_room_window', None),
                'room_target_c': rt_setpoint,
                'room_target_source': rt_source,
                'err_indoor': advies.err_indoor,
                'urgency': advies.urgency,
                'comfort_cap': advies.comfort_cap,
                'offset_delta_c': advies.offset_delta_c,
                'slope_delta': advies.slope_delta,
                # #582: why a cooler curve: the room ran warm on mild days
                'overheating': (getattr(self, '_heat_loss', None) or {}).get('overheating'),
                'curve_flatness': curve_flatness(buckets),
            }
            self._stooklijn_cache_ts = now
        except Exception:
            return

    async def async_setup_stooklijn(self) -> None:
        if self._stooklijn_unsub is not None:
            return
        self._stooklijn_unsub = async_track_time_change(
            self.hass,
            self._async_stooklijn_callback,
            hour=4, minute=0, second=0,
        )
        _LOGGER.info('Stooklijn hook scheduled at 04:00 local')

    async def _async_stooklijn_callback(self, _now: Any) -> None:
        try:
            await self.async_run_stooklijn_analysis()
        except Exception:
            _LOGGER.exception('Scheduled stooklijn analysis failed')

    async def async_run_stooklijn_analysis(self) -> dict[str, Any]:
        if self.db is None:
            return {'ok': False, 'reason': 'no_db'}
        now = time.time()
        try:
            await self._maybe_refresh_stooklijn(now, force=True)
            await self._refresh_cop_today(now)
        except Exception:
            _LOGGER.exception('stooklijn refresh failed')
            return {'ok': False, 'reason': 'refresh_failed'}
        await self._maybe_notify_cop_low(now, self._cop_today_cache)
        await self._maybe_notify_stooklijn(now, self._stooklijn_cache)
        cache = self._stooklijn_cache or {}
        return {
            'ok': True,
            'state': cache.get('state', 'unknown'),
            'samples': cache.get('samples', 0),
        }

    async def _maybe_notify_cop_low(
        self, now: float, cop_today: dict[str, Any]
    ) -> None:
        if not isinstance(cop_today, dict) or not cop_today:
            return
        cop = cop_today.get('cop')
        if not isinstance(cop, (int, float)) or isinstance(cop, bool) or not math.isfinite(cop):
            return
        if float(cop) >= COP_LOW_THRESHOLD:
            return
        samples = cop_today.get('samples_today') or 0
        if (not isinstance(samples, (int, float)) or isinstance(samples, bool)
                or not math.isfinite(samples) or samples < COP_LOW_MIN_SAMPLES):
            return
        if not passes_filters('cop_low', 'warning', self.options, now, zone=ha_timezone(getattr(self, "hass", None))):
            return
        last = self._last_alert_sent.get('cop_low')
        _cop_window_min = float(
            self.options.get('alert_agg_cop_low_min', 30)
        )
        if last is not None and 0 <= now - last < _cop_window_min * 60.0:
            return
        from types import SimpleNamespace

        from .engine.notification_engine import build_cop_low_message
        msg = build_cop_low_message(
            float(cop), int(samples),
            language=self._notify_language(),
            emoji_enabled=bool(self.options.get('notify_emoji_enabled', True)),
         full_model=self._notify_full_model, zone=ha_timezone(getattr(self, "hass", None)))
        alert = SimpleNamespace(
            persistent=bool(self.options.get("persistent_enabled", True)),
            message=msg,
            notif_id='daikin_cop_low',
            alert_type='cop_low',
            context={
                "cop": float(cop),
                "samples": int(samples),
                "mode": self._resolve_cop_sample_mode(),
            },
        )
        try:
            delivery = await self._emit_alert(alert)
            if delivery.succeeded:
                self._last_alert_sent['cop_low'] = now
                self._schedule_alert_save()
        except Exception:
            _LOGGER.exception('cop_low notify failed')

    async def _maybe_notify_stooklijn(
        self, now: float, cache: dict[str, Any]
    ) -> None:
        if not isinstance(cache, dict) or not cache:
            return
        state = cache.get('state')
        if state not in ('lower_lwt', 'raise_lwt'):
            return
        if any(isinstance(cache.get(key), bool) for key in ('betrouwbaarheid', 'besparing_cop_pct', 'comfort_impact')):
            return
        try:
            betrouw = float(cache.get('betrouwbaarheid') or 0.0)
            besparing = float(cache.get('besparing_cop_pct') or 0.0)
            impact = float(cache.get('comfort_impact') or 0.0)
        except (TypeError, ValueError, OverflowError):
            return
        if (not all(math.isfinite(value) for value in (betrouw, besparing, impact))
                or betrouw < STOOKLIJN_MIN_CONFIDENCE
                or besparing < STOOKLIJN_MIN_SAVINGS_PCT):
            return
        if not passes_filters('stooklijn_advies', 'warning', self.options, now, zone=ha_timezone(getattr(self, "hass", None))):
            return
        last = self._last_alert_sent.get('stooklijn_advies')
        _stook_window_min = float(
            self.options.get('alert_agg_stooklijn_advies_min', 10080)
        )
        if last is not None and 0 <= now - last < _stook_window_min * 60.0:
            return
        from types import SimpleNamespace

        from .engine.notification_engine import build_stooklijn_message
        msg = build_stooklijn_message(
            cache,
            language=self._notify_language(),
            emoji_enabled=bool(self.options.get('notify_emoji_enabled', True)),
         full_model=self._notify_full_model, zone=ha_timezone(getattr(self, "hass", None)))
        alert = SimpleNamespace(
            persistent=bool(self.options.get("persistent_enabled", True)),
            message=msg,
            notif_id='daikin_stooklijn',
            alert_type='stooklijn_advies',
        )
        try:
            delivery = await self._emit_alert(alert)
            if delivery.succeeded:
                self._last_alert_sent['stooklijn_advies'] = now
                self._schedule_alert_save()
        except Exception:
            _LOGGER.exception('stooklijn notify failed')

    def _resolve_cop_sample_mode(self, snap: DataSnapshot | None = None) -> str:
        """Return mode string for cop_samples row.

        Bug I (batch 52b7): snap.mode is 'unknown' during active DHW cycles.
        Fall back to classify_mode(snap.attrs), which reads I/U operation mode.

        Issue #128: prefer detector.state when it is cycle-committed. The
        detector's state machine is cycle-aware and correctly tracks
        compound-mode DHW, while snap.mode remains 'unknown' through
        transition windows.
        """
        det = getattr(self, "detector", None)
        if snap is None and det is not None:
            det_state = getattr(det, "state", None)
            if isinstance(det_state, str) and det_state in ("heating", "dhw"):
                return det_state
        data = snap if snap is not None else getattr(self, 'data', None)
        if data is not None:
            raw = getattr(data, 'mode', None)
            if raw is not None:
                norm = str(raw).strip().lower()
                if norm and norm != 'unknown':
                    return norm
        attrs = getattr(data, 'attrs', None) if data is not None else None
        if attrs:
            # 52b7b: direct I/U lookup -- classify_mode gates on
            # compressor state and returns 'unknown' during DHW-off.
            for key in ('I/U operation mode', 'iu_operation_mode',
                        'ATTR_IU_OPERATION_MODE'):
                iu = attrs.get(key)
                if isinstance(iu, str):
                    n = iu.strip().lower()
                    if n in ('dhw', 'heating', 'cooling'):
                        return n
            try:
                from .engine.cycle_detector import classify_mode
                cm = classify_mode(attrs)
            except Exception:
                cm = 'unknown'
            if cm and cm != 'unknown':
                return cm
        return 'unknown'

    def _record_tick_health(self) -> None:  # DIAG-V1224B (defensive)
        import time as _t
        now = _t.time()
        buf = getattr(self, "_tick_timestamps", None)
        if buf is None:
            return
        prev = buf[-1] if buf else None
        buf.append(now)
        if prev is not None:
            gap = now - prev
            self._last_gap_s = gap
            if gap > getattr(self, "_largest_gap_s", 0.0):
                self._largest_gap_s = gap
            ui = getattr(self, "update_interval", None)
            expected = ui.total_seconds() if ui else 30.0
            if gap > expected * 1.5:
                self._gap_count_24h = getattr(self, "_gap_count_24h", 0) + 1
            elif gap < expected * 0.5:
                self._duplicate_ts_count = getattr(self, "_duplicate_ts_count", 0) + 1
        cutoff = now - 86400
        while buf and buf[0] < cutoff:
            buf.popleft()
        self._samples_last_24h = len(buf)
        if not getattr(self, '_samples_window_primed', False):
            _ui = getattr(self, 'update_interval', None)
            _iv = _ui.total_seconds() if _ui else 30.0
            _up = _t.monotonic() - getattr(self, '_uptime_start_monotonic', _t.monotonic())
            self._samples_expected_since_start = int(_up / _iv)
            # #515: after a day the 24 h buffer no longer holds every sample
            # since the start (prod: 26.5 % reported while 2878 / 2880)
            if _up >= 86400:
                self._samples_window_primed = True
        attrs = getattr(getattr(self, "data", None), "attrs", {}) or {}
        non_num: list[str] = []
        nulls: list[str] = []
        # #423: names the compat view adds (aliases) are not source values
        _aliases = _alias_copies(attrs)
        for k, v in attrs.items():
            if k in _aliases:
                continue
            if v is None:
                nulls.append(k)
            elif not isinstance(v, (int, float, bool)):
                non_num.append(k)
        self._non_numeric_attrs = non_num[:20]
        self._null_attrs_last_tick = nulls[:20]

    def _record_exception(self, exc: BaseException) -> None:  # DIAG-V1224B
        import time as _t
        self._last_exception = f"{type(exc).__name__}: {exc}"
        self._last_exception_ts = _t.time()
        self._last_exception_traceback = "".join(
            traceback.format_exception(type(exc), exc, exc.__traceback__)
        )[-4096:]

    def _track_mode_transition(self, snap: Any, now: float) -> None:
        """v1.19.9 #122: track non-unknown mode transitions.

        Extracted from _async_update_data for testability. Only
        non-unknown -> different-non-unknown counts (idle is a pause,
        not a mode switch). First observed mode also sets change_ts
        (bootstrap cycle start = new cycle boundary).
        """
        _new_mode = getattr(snap, "mode", None)
        if not isinstance(_new_mode, str):
            return
        if not _new_mode or _new_mode == "unknown":
            return
        if _new_mode != self._last_observed_mode:
            buf = getattr(self, "_transitions", None)  # DIAG-V1224B (defensive)
            if buf is not None:
                buf.append({
                    "ts": now,
                    "from": self._last_observed_mode or "unknown",
                    "to": _new_mode,
                })
            self._last_mode_change_ts = now
            self._last_observed_mode = _new_mode

    _dhw_meter_gap_window: tuple[float, float] | None = None
    _observed_dhw_meter_gap_ts: float | None = None
    _ml_shadow_dhw_endpoint: tuple[tuple[object, ...], float] | None = None

    async def _maybe_collect_cop_sample(
        self, now: float, snap: DataSnapshot | None = None,
    ) -> None:
        if self.db is None:
            return
        # A backwards wall-clock adjustment can leave the interval marker
        # and a persisted row in the future. Only seed from eligible history.
        if self._last_cop_sample_ts > now:
            self._ml_shadow_dhw_endpoint = None
            self._last_cop_sample_ts = 0.0
            self._cop_sample_seed_done = False
        if not getattr(self, "_cop_sample_seed_done", False):
            self._cop_sample_seed_done = True
            try:
                last_ts = await self.db.async_get_max_cop_sample_ts(at_or_before=now)
                if last_ts is not None and 0 <= last_ts <= now:
                    self._last_cop_sample_ts = float(last_ts)
                    _LOGGER.debug(
                        "cop_sample timer seeded from DB: last_ts=%.0f",
                        self._last_cop_sample_ts,
                    )
            except Exception as err:
                _LOGGER.debug(
                    "cop_sample seed failed (non-fatal): %s", err
                )
        interval = COP_SAMPLE_INTERVAL_S
        if (now - self._last_cop_sample_ts) < interval:
            if snap is not None:
                await _mark_observed_dhw_meter_gap(self, now, snap)
            return
        # v1.19.9 #122/#127-Q3: settle window after mode transition.
        # Daikin compressor needs ~300s to reach steady-state after
        # switching between heating and dhw. Samples within that window
        # are transition artifacts (RFI #127 Q4 sample id=148 had
        # cop=19.5 immediately post-mode-switch).
        # R601: defensive access -- partial mocks in older tests don't
        # set _last_mode_change_ts; treat missing/non-numeric as 0.0
        # (bootstrap, allow sample).
        _last_mc_raw = getattr(self, "_last_mode_change_ts", 0.0)
        _last_mc: float = (
            float(_last_mc_raw)
            if isinstance(_last_mc_raw, (int, float))
            and not isinstance(_last_mc_raw, bool)
            else 0.0
        )
        if _last_mc > 0.0:
            _opts = getattr(self, "options", None) or {}
            _settle_s = float(
                _opts.get("cop_settle_time_s", 300.0) or 300.0
            )
            _age = now - _last_mc
            if 0.0 <= _age < _settle_s:
                _LOGGER.debug(
                    "v1.19.9 #122: cop sample blocked by settle window "
                    "(age=%.0fs < %.0fs)",
                    _age, _settle_s,
                )
                if snap is not None:
                    await _mark_observed_dhw_meter_gap(self, now, snap)
                return
        data_obj = snap if snap is not None else getattr(self, "data", None)
        cop_attrs: dict[str, Any] = {}
        if snap is not None:
            # DataUpdateCoordinator publishes self.data only after the tick
            # returns. Use the same validated COP, source and observation as
            # the live sensors, not a second read of an external COP sensor.
            from .binary_sensor import SOURCE_STALE_FACTOR
            last_report = snap.last_success_ts
            if (not math.isfinite(last_report) or last_report <= 0
                    or not 0 <= now - last_report <= SOURCE_STALE_FACTOR * UPDATE_INTERVAL_SECONDS):
                return
            if snap.state == "running" and not _cop_scope_verified(self, now, snap):
                # A known DHW scope rejection matters even without a COP
                # scalar, otherwise adjacent valid samples bridge the gap.
                if self._resolve_cop_sample_mode(snap) == "dhw":
                    _observe_dhw_meter_gap(self, now)
                    result = await self.db.async_store_cop_sample({"ts": now, "dhw_meter_gap": True})
                    if result in ("stored", "queued"):
                        self._last_cop_sample_ts = now
                return
            if snap.cop_source == "cop_sensor" and not self._cop_sensor_report_fresh(snap, now):
                return
            raw: Any = snap.cop
            if raw is None or not math.isfinite(raw) or not 0 < raw <= MAX_COP:
                return
        else:
            # Pre-tick compatibility: callers without a current snapshot may
            # still supply the legacy global COP sensor payload.
            raw = None
            if self.cop_sensor_entity:
                st = self.hass.states.get(self.cop_sensor_entity)
                if st is not None and st.state not in (None, "unknown", "unavailable", "", "0.0", "0"):
                    raw = st.state
                    cop_attrs = dict(st.attributes or {})
            if raw is None:
                dc = getattr(data_obj, "cop", None)
                if dc is not None:
                    try:
                        if float(dc) > 0.0:
                            raw = str(dc)
                    except (TypeError, ValueError):
                        pass
            if raw is None:
                return

        # Issue #218 (Block 3C.1): skip samples during boiler-only operation.
        # When the gas boiler is producing heat and the HP compressor is idle,
        # any COP reading on the source is stale (last HP cycle) — not a
        # valid HP-COP sample. Co-fire (HP on + boiler on) is allowed; the
        # boiler_contribution_samples field tracks co-fire separately.
        # R555 (M2 2b-2): isinstance guards — bool(MagicMock()) is True.
        # Only real booleans pass through. Truthy non-bool -> treated inactive.
        _ba = getattr(data_obj, 'boiler_active', False)
        _ba = _ba if isinstance(_ba, bool) else False
        # v1.17.2: boiler-flag gated on is_hybrid; non-EVLQ template drift
        # would otherwise skip valid HP samples AND flag them as co-fire
        # (which downstream cop_today/stooklijn filters then remove).
        if not _boiler_signals_trusted(data_obj):  # #288: + bivalent
            _ba = False
        _st = getattr(data_obj, 'state', '')
        _hp_on = isinstance(_st, str) and _st == 'running'
        if _ba and not _hp_on:
            return
        # #605: no sample with the compressor off. The pump's overrun with
        # a small dT over the standby draw read as COP 5-10 (flow 15 l/min,
        # dT 0.2 K, 25 W: 8.4); such rows also rebuild runs that never
        # happened (#419 lost-run rebuild reads cop_samples).
        if (snap is not None or (isinstance(_st, str) and _st)) and not _hp_on:
            return
        # M2 2b-2: derive granular mode from heat/dhw flags (isinstance-guarded).
        _bh = getattr(data_obj, 'boiler_heat_active', False)
        _bh = _bh if isinstance(_bh, bool) else False
        _bd = getattr(data_obj, 'boiler_dhw_active', False)
        _bd = _bd if isinstance(_bd, bool) else False
        if not _boiler_signals_trusted(data_obj):  # #288: + bivalent
            _bh = False
            _bd = False
        if _bh and _bd:
            _boiler_mode = 'both'
        elif _bh:
            _boiler_mode = 'heat'
        elif _bd:
            _boiler_mode = 'dhw'
        else:
            _boiler_mode = ''

        source_attrs = getattr(data_obj, 'attrs', None) if data_obj is not None else None
        if not isinstance(source_attrs, dict):
            source_attrs = {}
        _r1t_before: float | None = None
        _rps_now: Any = None
        if source_attrs:
            compat = build_compat_view(source_attrs)
            _rps_now = compat.get('INV frequency (rps)')
            mapped: dict[str, Any] = {'state': raw}
            _r1t_before = compat.get(
                'Leaving water temp. before BUH (R1T)'
            )
            # #423: R1T (before the BUH) is the heat pump's own LWT; the
            # curve advice learned R2T, which the BUH raises while it runs
            _lwt = compat.get('Leaving water temp. before BUH (R1T)')
            if _lwt is None:
                _lwt = compat.get('Leaving water temp. after BUH (R2T)')
            if _lwt is not None:
                mapped['leaving_temp'] = _lwt
            _inlet = compat.get('Inlet water temp.(R4T)')
            if _inlet is not None:
                mapped['inlet_temp'] = _inlet
            _outdoor = compat.get('Outdoor air temp.(R1T)')
            if _outdoor is not None:
                mapped['outdoor_temperature'] = _outdoor
            _flow = compat.get('Flow sensor (l/min)')
            if _flow is not None:
                mapped['flow_rate'] = _flow
            _defrost = compat.get('Defrost Operation')
            if _defrost is not None:
                mapped['defrost_operation'] = _defrost
            if (
                mapped.get('leaving_temp') is not None
                and mapped.get('outdoor_temperature') is not None
            ):
                mapped['data_quality'] = 'Good'
            else:
                mapped['data_quality'] = 'Partial'
            # Parse gate only: the stored stability is observed from the
            # meter below (#1222), never assumed.
            mapped['power_stable'] = True
        else:
            # Legacy fallback: pre-v1.13.2 behavior for callers without
            # source attrs. Preserves test contracts.
            mapped = dict(cop_attrs)
            mapped['state'] = raw

        from .engine.cop_analyzer import parse_global_cop_attrs
        sample = parse_global_cop_attrs(mapped)
        if sample is None or sample.cop <= 0.0:
            return
        if sample.defrost:
            return
        if sample.data_quality != 'Good':
            return
        if not sample.power_stable:
            return
        _mode = self._resolve_cop_sample_mode(snap) if snap is not None else self._resolve_cop_sample_mode()
        if not _ba and _boiler_demand_unverified(source_attrs, _mode, hybrid=(
            _boiler_signals_trusted(data_obj) or DaikinCycleMLCoordinator._is_hybrid_install(self)
        )):
            # An unknown gas contribution is not a pure HP COP sample.
            # Never bridge reliable DHW endpoints over an unknown interval.
            self._cop_power_prev = None
            if _mode == "dhw":
                _observe_dhw_meter_gap(self, now)
                result = await self.db.async_store_cop_sample({"ts": now, "dhw_meter_gap": True})
                if result in ("stored", "queued"):
                    self._last_cop_sample_ts = now
            return
        sample_power = snap.power_w if snap is not None else _read_power_safe(self)
        buh_active = _buh_running(source_attrs)
        if snap is None and not _cop_scope_verified(self, now, None):
            return
        supply = sample.lwt if _mode == "cooling" else _r1t_before
        row = {
            'ts': now,
            'cop': sample.cop,
            'lwt': sample.lwt,
            'outdoor': sample.outdoor,
            'r1t': _r1t_before,
            'r4t': getattr(sample, 'inlet', None),
            'flow_lmin': sample.flow_lmin,
            # #1222: legacy column. The source path stores what was observed;
            # the legacy COP sensor path keeps the flag the sensor reported.
            'power_stable': True,
            'mode': str(_mode),
            'source': 'interval',
            'cop_source': snap.cop_source if snap is not None else None,
            'boiler_active': 1 if _ba else 0,
            'boiler_mode': _boiler_mode,
            # #239: kept for system COP, left out of the curve advice
            'buh_active': 1 if buh_active else 0,
            # #473: heat, electrical input and compressor speed of the sample
            **_sample_heat_fields(
                sample.flow_lmin, supply,
                getattr(sample, 'inlet', None), sample.cop,
                sample_power, _rps_now, mode=_mode,
            ),
        }
        # #1222: where the power came from and whether the meter readings at
        # both ends of the sample interval were similar.
        from .storage.cop_provenance import classify as _power_provenance
        report = _cop_meter_report(self, now, sample_power)
        previous = getattr(self, '_cop_power_prev', None)
        comparable = (
            (previous[0], previous[2])
            if report is not None and previous is not None
            and report[0] == previous[1][0] and report[1] > previous[1][1]
            else None
        )
        _basis, _stability = _power_provenance(
            sample_power, row.get('power_w'), now, comparable)
        row['power_basis'] = _basis
        row['power_stability'] = _stability
        if source_attrs:
            row['power_stable'] = _stability == 'similar_endpoints'
        # v1.19.9 #123: 3-tier Carnot classifier (RFI #127 Q1, factor 0.65).
        # reject: physically impossible -> do not store.
        # flag:   suspect -> store with is_transition_artifact=1.
        # accept: normal operation -> store with flag=0.
        # not_applicable: cooling / missing data / lwt<=outdoor -> store as-is.
        from .engine.physics import below_cop_floor, classify_cop_sample

        _cls = classify_cop_sample(
            mode=str(_mode),
            lwt=_as_opt_float(row.get('lwt')),
            outdoor=_as_opt_float(row.get('outdoor')),
            cop=_as_opt_float(row.get('cop')),
        )
        if _cls == 'reject':
            _LOGGER.warning(
                "v1.19.9 #123: rejected physically impossible COP=%s "
                "(lwt=%s, outdoor=%s, mode=%s)",
                row.get('cop'), row.get('lwt'), row.get('outdoor'),
                str(_mode),
            )
            # v1.19.9 #123: track rejects for cop_physically_impossible alert.
            # R601: defensive access -- partial mocks in older wire tests
            # (test_v1199_cop_gate_wire) don't set these fields.
            _cur = getattr(self, "_cop_rejected_today_count", 0)
            if isinstance(_cur, int) and not isinstance(_cur, bool):
                self._cop_rejected_today_count = _cur + 1
            else:
                self._cop_rejected_today_count = 1
            _cur_ts = getattr(self, "_cop_rejected_today_first_ts", 0.0)
            if not isinstance(_cur_ts, (int, float)) or isinstance(_cur_ts, bool):
                _cur_ts = 0.0
            if _cur_ts <= 0.0:
                self._cop_rejected_today_first_ts = now
            return
        # #369: COP < 1.0 while heating/DHW is a start-up transient; flag it
        # so it stays out of every COP aggregate (#391 filter).
        if _cls == 'flag' or below_cop_floor(
            str(_mode), _as_opt_float(row.get('cop'))
        ):
            row['is_transition_artifact'] = 1
        shadow_endpoint = False
        if snap is not None:
            from . import ml_shadow
            ml_shadow.observe_endpoint_context(self, snap, str(_mode))
            result = await self.db.async_store_cop_sample(row)
            accepted = result in ("stored", "queued")
            backup_meter = getattr(self, "buh_power_sensor", None)
            # Split-meter DHW shadow cannot train on a queued observation.
            # Preserve established acceptance for other providers and modes.
            shadow_endpoint = result == "stored" or str(_mode) != "dhw" or not (
                isinstance(backup_meter, str) and backup_meter
            )
        else:
            accepted = await self.db.async_insert_cop_sample(row)
        if accepted:
            self._last_cop_sample_ts = now
            self._cop_power_prev = (
                (now, report, sample_power) if report is not None and sample_power is not None else None
            )
            if snap is not None and shadow_endpoint:
                await ml_shadow.collect(self, snap, row)

    # ---------- Batch 6b-3b alert dispatch ----------

    def _effective_threshold(
        self, key: str, default: int, *, mode: str | None = None,
        adaptive: AdaptiveThresholds | None = None,
        policy: Mapping[str, Any] | None = None,
    ) -> int:
        """Return the cutoff for the supplied mode/learner, or the live context."""
        opts = (self.options or {}) if policy is None else policy
        if not opts.get("adaptive_thresholds_enabled", False):
            return default
        if mode is None:
            mode = self._resolve_adaptive_mode()
        if mode is None:
            return default
        try:
            learner = self.adaptive if adaptive is None else adaptive
            learned = learner.suggest(mode)
        except Exception:
            return default
        value = int(learned.get(key, default))
        if key == "short_run_threshold_min":
            # #408 A: the learner took p20 (p5 since #443) of this install's own run
            # lengths, so frequent short runs teach it that short is
            # normal (prod-1: 2 min vs configured 20) and short_run stops
            # firing. Never go below half of the configured value.
            value = max(value, (int(default) + 1) // 2)
        return value

    def _resolve_adaptive_mode(self) -> str | None:
        """#245: Resolve mode for adaptive threshold lookups.

        Falls back: current mode -> last cycle mode -> dominant adaptive
        mode. Needed because snap.mode is "unknown" whenever the HP is
        idle (majority of the time). Prior code passed snap.mode directly
        to adaptive methods, which then looked up empty dict entries.
        """
        data = getattr(self, "data", None)
        if data is None:
            return None
        cur = getattr(data, "mode", None)
        if isinstance(cur, str) and cur and cur != "unknown":
            return cur
        last_record = getattr(data, "last_record", None) or {}
        last = last_record.get("mode") if isinstance(last_record, dict) else None
        if isinstance(last, str) and last and last != "unknown":
            return last
        try:
            result = self.adaptive.dominant_mode()
        except Exception:
            return None
        return result if isinstance(result, str) else None

    async def async_save_adaptive_state(self) -> bool:
        if self.db is None:
            return False
        try:
            from .const import MODEL_STATE_ADAPTIVE
            async with self._model_state_lock():
                await self._drain_cycle_learning()
                await self.db.async_set_model_state(
                    MODEL_STATE_ADAPTIVE, self.adaptive.to_dict()
                )
            return True
        except Exception:
            _LOGGER.exception("adaptive save failed")
            return False

    async def async_rescore_history(self) -> dict[str, Any] | None:
        """#421: rescore stored cycles once with the proportional formula.

        Runs before the store is hydrated, so the today / last-cycle
        sensors start from the new scores. Never raises.
        """
        if self.db is None:
            return None
        try:
            stats: dict[str, Any] = await self.db.async_rescore_all_cycles(
                lambda rows, events: rescore_history(rows, self.options, events, day_at=self._report_day)
            )
            return stats
        except Exception:
            _LOGGER.exception("quality rescore failed")
            return None

    async def _maybe_relearn_off_samples(self) -> bool:
        """#415: relearn off-time samples once from the cycles table.

        Before #415 ``off_s`` held the pause plus the cycle's own run
        time, so the learned ``good_off`` threshold was inflated. Never
        raises; a failure leaves the marker unset and retries next start.
        """
        if self.db is None:
            return False
        try:
            marker = await self.db.async_get_model_state(OFF_RELEARN_MARKER)
            if isinstance(marker, dict) and marker.get("completed"):
                return False
            gaps = await self.db.async_cycle_off_gaps()
            n = self.adaptive.replace_off_samples(gaps)
            if not await self.async_save_adaptive_state():
                return False
            await self.db.async_set_model_state(
                OFF_RELEARN_MARKER, {"completed": True, "samples": n},
            )
            _LOGGER.info("off-time relearn (#415): %s samples", n)
            return True
        except Exception:
            _LOGGER.exception("off-time relearn failed")
            return False

    async def _maybe_ml_v2_relearn(self) -> bool:
        """#443: relearn every ML model once from the cycles table.

        Runs when the marker is missing, when it carries another ML
        version, or when the restored baseline is not a v2 baseline (a
        downgrade wrote v1 state over it). Never raises; a failure leaves
        the marker unset and retries on the next start.
        """
        if self.db is None:
            return False
        try:
            marker = await self.db.async_get_model_state(ML_V2_RELEARN_MARKER)
            current = (
                isinstance(marker, dict)
                and marker.get("completed")
                and marker.get("ml_version") == ML_VERSION
                and isinstance(self.baseline, BehaviourBaseline)
                and self.baseline._migrated_from_dim is None
            )
            if current:
                return False
            stats: dict[str, Any] = {
                "repair": await self.db.async_repair_co_fire_cop(),
            }
            stats.update(await self.async_relearn_models(days=90))
            if stats.get("reason") == "persist_failed":
                return False
            kmeans = stats.get("kmeans")
            if kmeans and not kmeans.get("ok") and kmeans.get("reason") != "too_few":
                # A baseline checkpoint alone does not complete the upgrade.
                return False
            await self.db.async_set_model_state(
                ML_V2_RELEARN_MARKER,
                {"completed": True, "ml_version": ML_VERSION, **stats},
            )
            _LOGGER.info("ML v2 relearn (#443): %s", stats)
            return True
        except Exception:
            _LOGGER.exception("ML v2 relearn failed")
            return False

    async def async_relearn_models(self, days: int = 90) -> dict[str, Any]:
        """#443: replay stored cycles into a fresh baseline + adaptive runs,
        then retrain the k-means. Used by the relearn and the
        recompute_baseline service. Raises on DB errors.
        """
        async with self._model_state_lock():
            try:
                await self._drain_cycle_learning()
            except Exception:
                _LOGGER.exception("Could not recover pending cycle learning before relearn")
                return {"samples": 0, "reason": "persist_failed"}
            stats = await self._relearn_cycle_models(days)
        if stats["samples"] > 0:
            km = await self.async_run_kmeans(days=days)
            stats["kmeans"] = {k: km.get(k) for k in ("ok", "n", "k", "assigned", "reason") if k in km}
        return stats

    async def _relearn_cycle_models(self, days: int) -> dict[str, Any]:
        if self.db is None:
            return {"samples": 0}
        cycles = await self.db.async_fetch_cycles_for_relearn(days=days, closed_by=time.time())
        fresh = BehaviourBaseline()
        replay_adaptive = AdaptiveThresholds(_configured_adaptive_min_samples(self.options))
        runs: dict[str, list[float]] = {}
        for rec in cycles:
            if rec.get("is_transient"):
                continue
            mode = rec.get("mode") or "unknown"
            dur = rec.get("duration_s")
            segment = is_run_segment(rec)
            self._ml_score_cycle(
                rec, mode, cop_avg=rec.get("cop_avg"),
                lwt_avg=rec.get("lwt_avg"), baseline=fresh, segment=segment,
                adaptive=replay_adaptive,
            )
            # Score against earlier rows only, as on live completion. Keep
            # persisted off-time and day-count samples outside this replay.
            if not segment and isinstance(dur, (int, float)) and dur > 0:
                runs.setdefault(mode, []).append(float(dur))
                replay_adaptive.observe_cycle(mode, dur)
        if not fresh.total_samples():
            return {"cycles": len(cycles), "samples": 0, "reason": "no_data"}
        kept = 0
        rebuilt_adaptive = None
        if runs:
            rebuilt_adaptive = AdaptiveThresholds.from_dict(self.adaptive.to_dict())
            kept = rebuilt_adaptive.replace_run_samples(runs)
        try:
            await self.db.async_publish_relearn_models(
                fresh.to_dict(),
                rebuilt_adaptive.to_dict() if rebuilt_adaptive is not None else None,
            )
        except Exception:
            _LOGGER.exception("Relearned model checkpoint failed")
            return {"cycles": len(cycles), "samples": 0, "reason": "persist_failed"}
        self.baseline = fresh
        if rebuilt_adaptive is not None:
            self.adaptive = rebuilt_adaptive
        return {"cycles": len(cycles), "samples": fresh.total_samples(), "adaptive_runs": kept}


    async def async_load_adaptive_state(self) -> bool:
        if self.db is None:
            return False
        try:
            from .const import MODEL_STATE_ADAPTIVE
            self._adaptive_unread = True
            data = await self.db.async_get_model_state(MODEL_STATE_ADAPTIVE)
            self._adaptive_unread = False
            if data:
                # Restore observations, not the policy saved alongside them.
                # Older databases may have a different or omitted minimum.
                restored = AdaptiveThresholds.from_dict({
                    **data, "min_samples": _configured_adaptive_min_samples(self.options),
                })
                if restored.total_samples() == 0 and restored.sample_count()["days"] == 0 and any(
                    data.get(key) for key in ("run_min", "off_min", "daily_cycles")
                ):
                    return False
                self.adaptive = restored
                return True
        except Exception:
            _LOGGER.exception("adaptive load failed")
        return False

    async def _async_flush_accumulators(self) -> None:
        """Best-effort flush of accumulators and touched ML state.

        Called from async_unload_entry (before db.async_close) and
        _async_handle_shutdown (HA EVENT_HOMEASSISTANT_STOP).

        Each flush is isolated so one failure never blocks downstream
        (R378 pattern). Idempotent — safe to call twice if both the
        stop event and entry unload fire during shutdown.
        """
        # #423: let a background accumulator write finish first
        pending = getattr(self, "_persist_task", None)
        if pending is not None and not pending.done():
            # A cancelled background checkpoint is not a cancelled shutdown.
            # Keep cancellation of this caller separate from the child result.
            await asyncio.shield(asyncio.gather(pending, return_exceptions=True))
        saves: tuple[str, ...] = ("_persist_runtime_acc", "_persist_forecast_acc", "_persist_energy_acc",
                                 "_persist_detector_state", "_persist_unpaired")
        # A normal stop or reload can arrive between periodic checkpoints.
        # Don't rewrite untouched learner state on an idle/partial startup.
        if getattr(self, "_ml_cycle_seen", False):
            saves += ("async_save_baseline_state", "async_save_adaptive_state")
        if getattr(self, "_hybrid_activity", None) is not None:
            saves += ("_persist_hybrid_activity",)
        for _name in saves:
            try:
                await getattr(self, _name)()
            except Exception:
                _LOGGER.exception("flush %s failed", _name)

    async def _async_handle_shutdown(self, _event: Any = None) -> None:
        """v1.12.0 (#104): HA shutdown handler — flush all accumulators.

        Registered via entry.async_on_unload(hass.bus.async_listen_once(
        EVENT_HOMEASSISTANT_STOP, ...)) in async_setup_entry. Fires on
        graceful HA stop (OS reboot, docker stop, `ha core restart`).
        Does NOT close the DB — HA tears down the entry via unload.
        """
        _LOGGER.info("Daikin Cycle ML shutdown flush")
        _kbu = getattr(self, "_kmeans_backfill_unsub", None)
        if _kbu is not None:
            try:
                _kbu()
            except Exception:
                _LOGGER.debug(
                    "kmeans backfill cancel failed", exc_info=True
                )
            self._kmeans_backfill_unsub = None
        await self._async_flush_accumulators()

    async def _persist_detector_state(self) -> None:
        """Persist detector state to model_state. Never raises."""
        if self.db is None:
            return
        try:
            from .const import DETECTOR_STATE_KEY
            payload = self.detector.to_dict()
            await self.db.async_set_model_state(DETECTOR_STATE_KEY, payload)
        except Exception:
            _LOGGER.exception("detector state persist failed")

    _detector_restore_read_failed = False

    async def _restore_detector_once(self) -> bool:
        """#417: restore the detector at most once, before detection runs."""
        if getattr(self, "_detector_restore_done", False) or self.db is None:
            return False
        restored = await self._restore_detector_state()
        self._detector_restore_done = not self._detector_restore_read_failed
        return restored

    async def _restore_detector_state(self) -> bool:
        """Restore detector state from model_state. Never raises."""
        if self.db is None:
            return False
        try:
            from .const import DETECTOR_STATE_KEY
            self._detector_restore_read_failed = True
            payload = await self.db.async_get_model_state(DETECTOR_STATE_KEY)
            self._detector_restore_read_failed = False
            if not payload:
                return False
            self.detector.restore_from_dict(payload, time.time())
            if self.detector.state == "running":
                snap = self.detector.snapshot()
                _LOGGER.info(
                    "Detector state restored: start_ts=%s mode=%s",
                    snap.get("start_ts"), snap.get("mode"),
                )
                return True
        except Exception:
            _LOGGER.exception("detector state restore failed")
        return False

    def _track_setpoint(self, attrs: dict[str, Any]) -> int:
        """Track LW-setpoint changes within a rolling window.

        Returns the number of changes currently inside the window.
        """
        if self._setpoint_history is None:
            self._setpoint_history = deque()
        from .const import (
            ATTR_LW_SETPOINT,
            DEFAULT_SETPOINT_OSC_MIN_DELTA,
            DEFAULT_SETPOINT_OSC_WINDOW_MIN,
        )
        raw = attrs.get(ATTR_LW_SETPOINT)
        val = None
        if raw is not None:
            try:
                val = float(raw)
            except (TypeError, ValueError):
                val = None

        try:
            window_min = int(self.options.get(
                "setpoint_osc_window_min",
                DEFAULT_SETPOINT_OSC_WINDOW_MIN,
            ))
        except (TypeError, ValueError):
            window_min = DEFAULT_SETPOINT_OSC_WINDOW_MIN
        if window_min <= 0:
            window_min = DEFAULT_SETPOINT_OSC_WINDOW_MIN

        try:
            min_delta = float(self.options.get(
                "setpoint_osc_min_delta",
                DEFAULT_SETPOINT_OSC_MIN_DELTA,
            ))
        except (TypeError, ValueError):
            min_delta = DEFAULT_SETPOINT_OSC_MIN_DELTA
        if min_delta <= 0:
            min_delta = DEFAULT_SETPOINT_OSC_MIN_DELTA

        now = time.time()
        if (val is not None and self._last_setpoint is not None
                and abs(val - self._last_setpoint) >= min_delta):
            self._setpoint_history.append((now, val))
        if val is not None:
            self._last_setpoint = val

        cutoff = now - (window_min * 60)
        hist = self._setpoint_history
        while hist and hist[0][0] < cutoff:
            hist.popleft()

        return len(hist)

    def _compute_setpoint_oscillating(self) -> bool:
        """Return True if setpoint changes in window exceed threshold."""
        from .const import DEFAULT_SETPOINT_OSC_THRESHOLD

        # v1.22.1: Guard against false positives when compressor is off (idle).
        # The weather-dependent curve adjusts the LWT setpoint even when
        # there is no heating demand. This is not oscillation.
        detector = getattr(self, "detector", None)
        if detector is not None and getattr(detector, "state", None) == "idle":
            if self._setpoint_history:
                self._setpoint_history.clear()
            return False

        try:
            th = int(self.options.get(
                "setpoint_oscillation_threshold",
                DEFAULT_SETPOINT_OSC_THRESHOLD,
            ))
        except (TypeError, ValueError):
            th = DEFAULT_SETPOINT_OSC_THRESHOLD
        if th <= 0:
            th = DEFAULT_SETPOINT_OSC_THRESHOLD
        hist = self._setpoint_history
        if hist is None:
            return False
        if len(hist) < th:
            return False
        # Q4: require at least one direction reversal (sign flip of
        # consecutive deltas). Guards against slow monotonic drift.
        vals: list[float] = []
        for item in hist:
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                try:
                    vals.append(float(item[1]))
                except (TypeError, ValueError):
                    continue
        if len(vals) < th:
            return False
        for i in range(len(vals) - 2):
            d1 = vals[i + 1] - vals[i]
            d2 = vals[i + 2] - vals[i + 1]
            if (d1 > 0) != (d2 > 0):
                return True
        return False

    async def _refresh_7d_rollups(self) -> None:
        """PR E: refresh 7d aggregate cache (defrost count, BUH ratio).

        Never raises. On failure, cached values remain unchanged so a
        transient DB error does not silently disable the alerts.
        """
        _db = getattr(self, "db", None)
        if _db is None:
            return
        try:
            rows = await _db.async_daily_summary(days=7)
            _events: dict[str, dict[str, Any]] = {}
            try:
                # Legacy runtime rows may contain BUH minutes but no defrost
                # count. Only an observed zero may override the cycle fallback.
                _ev = await _db.async_runtime_events_by_day(preserve_unknown_defrost=True)
                if isinstance(_ev, dict):
                    _events = _ev
                await self._refresh_defrost_limit(_db, rows, _events)
            except Exception:
                _LOGGER.debug("runtime events 7d failed", exc_info=True)
            # #667: the legionella cycle needs the BUH: not counted as overuse (option, on by default)
            if (getattr(self, "options", None) or {}).get("buh_penalty_legionella_waived", True):
                _leg = getattr(_db, "async_legionella_buh_since", None)
                if _leg is not None:
                    try:
                        _add_legionella_buh(_events, await _leg(time.time() - 8 * 86400))
                    except Exception:
                        _LOGGER.debug("legionella BUH 7d failed", exc_info=True)
            try:
                _dds = await _db.async_defrost_duration_since(
                    time.time() - (7 * 86400)
                )
                self._defrost_7d_duration_s = _dds
            except Exception:
                _LOGGER.debug("defrost 7d duration failed", exc_info=True)
            _buh = sum(int(r.get("buh_count", 0) or 0) for r in rows)
            _cyc = sum(int(r.get("cycles", 0) or 0) for r in rows)
            self._buh_7d_count = _buh
            # BUH ratio = BUH minutes / compressor minutes over 7 days.
            # The old cycle ratio (cycles with any BUH / cycles) flagged a
            # 20 h run with 9 min of BUH as "BUH" (prod-1: 0.444 while
            # BUH ran 10 min/day). Cycle ratio stays as the fallback when
            # no per-day BUH minutes are stored yet.
            _time_ratio = _buh_time_ratio(rows, _events)
            if _time_ratio is not None:
                self._buh_7d_ratio = _time_ratio
            else:
                self._buh_7d_ratio = round(_buh / _cyc, 3) if _cyc > 0 else 0.0
            # I1: db_retention_warning cache (never raises here;
            # sub-helper swallows its own exceptions and returns
            # an empty dict on failure, leaving the previous cache in place)
            self._db_retention_stale = await self._compute_db_retention_stale()
            # I2: kmeans_retrain_stale cache (same pattern, helper swallows exceptions)
            self._kmeans_stale = await self._compute_kmeans_stale()
            # I6: finalize yesterday's baseline (before compute uses it)
            await self._persist_energy_baseline()
            # I6: energy_daily_anomaly cache (same pattern)
            self._energy_daily_anomaly = await self._compute_energy_daily_anomaly()
            self._avg_duration_7d_min = await self._compute_avg_duration_7d_min()
            # #467: compressor speed range of this installation
            _rps_since = getattr(_db, "async_rps_since", None)
            if _rps_since is not None:
                _now = time.time()
                self._rps_learned = _model_profile.learn_rps(
                    await _rps_since(_now - _model_profile.LEARN_DAYS * 86400.0),
                    await _rps_since(_now - _model_profile.PEAK_DAYS * 86400.0))
            await self._refresh_hmax_learned(_db)
        except Exception:
            _LOGGER.exception("7d rollup refresh failed")

    async def _refresh_defrost_limit(
        self, db: Any, rows: list[dict[str, Any]],
        events: dict[str, dict[str, Any]],
    ) -> None:
        """#463: defrost events of the last 7 days against a limit that
        follows the weather and the running hours (engine/defrost_limit).
        On a DB error the previous result stays in place."""
        now = time.time()
        tz = self._report_zone()
        today = _report_sources.local_day(now, tz)
        cutoff_day = (datetime.date.fromisoformat(today) - timedelta(days=6)).isoformat()
        start_h, _ = _report_sources.hour_start_bounds(cutoff_day, today, tz)
        try:
            hourly = await db.async_query_cop_hourly(since_ts=start_h * 3600.0, until_ts=now)
        except Exception:
            _LOGGER.debug("cop_hourly for defrost limit failed", exc_info=True)
            return
        def localtime(ts: float) -> time.struct_time:
            return datetime.datetime.fromtimestamp(ts, tz).timetuple()

        res = defrost_limit.compute(
            rows, events, hourly or [], cutoff_day=cutoff_day, last_day=today, localtime=localtime,
        )
        self._defrost_7d = res
        self._defrost_7d_sum = int(res["events_7d"])

    async def _compute_db_retention_stale(self) -> dict[str, Any]:
        """I1: count rows past retention for db_retention_warning.

        Returns {} on failure or no DB, so a transient error leaves
        the previous cached state in place (alert stays suppressed
        rather than false-firing).
        """
        _db = getattr(self, "db", None)
        if _db is None:
            return {}
        try:
            opts = dict(self.options or {})
            alert_days = int(opts.get(
                "alert_retention_days", DEFAULT_ALERT_RETENTION_DAYS,
            ))
            cycle_days = int(opts.get(
                "cycle_retention_days", DEFAULT_CYCLE_RETENTION_DAYS,
            ))
            now = time.time()
            stale_alerts = await _db.async_count_alerts_before(
                now - alert_days * 86400.0
            )
            stale_cycles = await _db.async_count_cycles_before(
                now - cycle_days * 86400.0
            )
            return {
                "fired": (stale_alerts > 100) or (stale_cycles > 100),
                "stale_alerts": int(stale_alerts),
                "stale_cycles": int(stale_cycles),
                "alert_retention_days": alert_days,
                "cycle_retention_days": cycle_days,
            }
        except Exception:
            _LOGGER.exception("db_retention count failed")
            return {}

    async def _compute_kmeans_stale(self) -> dict[str, Any]:
        """I2: compute kmeans retrain staleness for kmeans_retrain_stale.

        Returns {} on failure or no DB, so a transient error leaves
        the previous cached state in place (alert stays suppressed
        rather than false-firing). Does not fire if last_ok_ts is
        absent (fresh install or legacy payload without I2 fields).
        """
        _db = getattr(self, "db", None)
        if _db is None:
            return {}
        try:
            data = await _db.async_get_model_state(
                "kmeans_state", default={}
            ) or {}
            if not isinstance(data, dict):
                return {}
            last_ok_ts = data.get("last_ok_ts")
            _failures_raw = data.get("consecutive_failures", 0)
            try:
                _failures_i = int(_failures_raw) if _failures_raw is not None else 0
            except (TypeError, ValueError):
                _failures_i = 0
            if last_ok_ts is None:
                return {
                    "fired": False,
                    "hours_since_ok": None,
                    "last_ok_ts": None,
                    "last_attempt_ts": data.get("last_attempt_ts"),
                    "consecutive_failures": _failures_i,
                    "last_failure_reason": data.get("last_failure_reason"),
                    "stale_after_days": KMEANS_STALE_AFTER_DAYS,
                }
            now = time.time()
            hours_since_ok = (now - float(last_ok_ts)) / 3600.0
            fired = hours_since_ok > KMEANS_STALE_AFTER_DAYS * 24
            return {
                "fired": fired,
                "hours_since_ok": round(hours_since_ok, 1),
                "last_ok_ts": float(last_ok_ts),
                "last_attempt_ts": data.get("last_attempt_ts"),
                "consecutive_failures": _failures_i,
                "last_failure_reason": data.get("last_failure_reason"),
                "stale_after_days": KMEANS_STALE_AFTER_DAYS,
            }
        except Exception:
            _LOGGER.exception("kmeans stale count failed")
            return {}

    async def _compute_energy_daily_anomaly(self) -> dict[str, Any]:
        """I6: compute today's electrical energy anomaly vs per-mode baseline.

        Always populates candidate fields (mode, today_el_kwh, baseline_el_mean,
        baseline_el_sigma, z_score, samples) from the most-relevant mode even
        when the alert does not fire, so Test-all and diagnostics show real
        current state instead of zeros.

        Display candidate = highest today_el_kwh.
        Fire candidate    = highest z-score among modes passing all gates
                            (n >= MIN_DAYS, sigma > 0, today_el >= FLOOR,
                            z > SIGMA_THRESHOLD).
        If a fire candidate exists, it drives the result and fired=True.
        Else the display candidate drives the result with fired=False.
        If no candidate at all (all energies corrupt), returns zero-dict.

        Returns {} on DB failure/no-DB so transient errors leave the
        previous cache in place (matches I1/I2 suppression pattern).
        """
        _db = getattr(self, "db", None)
        if _db is None:
            return {}
        try:
            baseline_state = await _db.async_get_model_state(
                "thermal_daily_baseline", default={}
            ) or {}
            if not isinstance(baseline_state, dict):
                return {}

            today = self._report_day(time.time())
            energy_today = await _db.async_get_model_state(
                f"energy_acc.{today}", default={}
            ) or {}
            if not isinstance(energy_today, dict):
                return {}

            best_display: dict[str, Any] | None = None
            best_display_el = -1.0
            best_fire: dict[str, Any] | None = None
            best_fire_z = 0.0

            for mode in ("heating", "dhw", "cooling"):
                try:
                    today_el = float(
                        energy_today.get(f"{mode}_el_kwh", 0.0) or 0.0
                    )
                except (TypeError, ValueError):
                    continue

                n = 0
                mean = 0.0
                sigma = 0.0
                b = baseline_state.get(mode)
                if isinstance(b, dict):
                    try:
                        n = int(b.get("n", 0) or 0)
                        mean = float(b.get("mean", 0.0) or 0.0)
                        m2 = float(b.get("m2", 0.0) or 0.0)
                    except (TypeError, ValueError):
                        n, mean, m2 = 0, 0.0, 0.0
                    sigma = (m2 / n) ** 0.5 if n > 0 else 0.0

                z = (today_el - mean) / sigma if sigma > 0 else 0.0
                candidate = {
                    "mode": mode,
                    "today_el_kwh": round(today_el, 2),
                    "baseline_el_mean": round(mean, 2) if n >= 1 else None,
                    "baseline_el_sigma": round(sigma, 2) if n >= 2 else None,
                    "z_score": round(z, 2) if n >= 2 and sigma > 0 else None,
                    "samples": n,
                }

                if today_el > best_display_el:
                    best_display = candidate
                    best_display_el = today_el

                if n < ENERGY_ANOMALY_MIN_DAYS:
                    continue
                if sigma <= 0.0:
                    continue
                if today_el < ENERGY_ANOMALY_FLOOR_KWH:
                    continue
                if z <= ENERGY_ANOMALY_SIGMA_THRESHOLD:
                    continue
                if best_fire is None or z > best_fire_z:
                    best_fire = candidate
                    best_fire_z = z

            if best_fire is not None:
                result = dict(best_fire)
                result["fired"] = True
            elif best_display is not None:
                result = dict(best_display)
                result["fired"] = False
            else:
                result = {
                    "fired": False,
                    "mode": None,
                    "today_el_kwh": 0.0,
                    "baseline_el_mean": None,
                    "baseline_el_sigma": None,
                    "z_score": None,
                    "samples": 0,
                }
            result["threshold_sigma"] = ENERGY_ANOMALY_SIGMA_THRESHOLD
            return result
        except Exception:
            _LOGGER.exception("energy anomaly count failed")
            return {}

    async def _persist_energy_baseline(self) -> None:
        """I6: finalize yesterday's electrical kWh into per-mode Welford baseline.

        Runs from _refresh_7d_rollups (1h tick). For each mode, if
        last_day in thermal_daily_baseline != yesterday, read
        energy_acc.<yesterday> from model_state and Welford-update the
        {mean, m2, n, last_day} state, then persist.

        Gap-skip: if energy_acc.<yesterday> is missing (restart, outage),
        it is treated as empty (all modes zero); last_day advances without
        a Welford update so the gap is skipped, not retried. If a single
        mode's value is 0 or corrupt, only that mode's last_day advances
        with no update. Matches design decision "skip gaps silently".

        Never raises; DB failures leave baseline untouched.
        """
        _db = getattr(self, "db", None)
        if _db is None:
            return
        try:
            state = await _db.async_get_model_state(
                "thermal_daily_baseline", default={}
            ) or {}
            if not isinstance(state, dict):
                state = {}

            # Ensure every mode key exists
            for mode in ("heating", "dhw", "cooling"):
                if not isinstance(state.get(mode), dict):
                    state[mode] = {"mean": 0.0, "m2": 0.0, "n": 0, "last_day": ""}

            # Yesterday's local-day key (matches _energy_day_key convention)
            yesterday = local_day(time.time(), -1)

            energy_y = await _db.async_get_model_state(
                f"energy_acc.{yesterday}", default={}
            ) or {}
            if not isinstance(energy_y, dict):
                return

            changed = False
            for mode in ("heating", "dhw", "cooling"):
                b = state[mode]
                if b.get("last_day") == yesterday:
                    continue  # already finalized
                try:
                    x = float(energy_y.get(f"{mode}_el_kwh", 0.0) or 0.0)
                except (TypeError, ValueError):
                    continue
                if x <= 0.0:
                    # Nothing to contribute; still advance last_day to avoid
                    # repeatedly scanning the same empty day.
                    b["last_day"] = yesterday
                    changed = True
                    continue
                # Welford update
                try:
                    n = int(b.get("n", 0) or 0)
                    mean = float(b.get("mean", 0.0) or 0.0)
                    m2 = float(b.get("m2", 0.0) or 0.0)
                except (TypeError, ValueError):
                    n, mean, m2 = 0, 0.0, 0.0
                n_new = n + 1
                delta = x - mean
                mean_new = mean + delta / n_new
                delta2 = x - mean_new
                m2_new = m2 + delta * delta2
                b["mean"] = mean_new
                b["m2"] = m2_new
                b["n"] = n_new
                b["last_day"] = yesterday
                changed = True

            if changed:
                await _db.async_set_model_state("thermal_daily_baseline", state)
        except Exception:
            _LOGGER.exception("energy baseline finalize failed")
            return



    def _p1p2_outage_identity(self) -> tuple[str, str, tuple[tuple[str, str, str], ...]] | None:
        """Current registered identity of the selected MQTT route, not liveness."""
        if not self.p1p2_map and self.p1p2_prefix is None:
            return None  # Automatic selection alone does not establish a bridge identity.
        resolution = self._source_resolution
        mapping = resolution.get("mapping") if resolution.get("mode") == SOURCE_TYPE_P1P2 else None
        if not isinstance(mapping, Mapping) or not all(
            isinstance(role, str) and isinstance(eid, str) for role, eid in mapping.items()
        ):
            return None
        if self.p1p2_map and mapping != self.p1p2_map:
            return None
        ids = tuple(dict.fromkeys(mapping.values()))
        if len(ids) < 2 or len(ids) != len(mapping):
            return None
        registry = er.async_get(self.hass)
        scopes = set()
        routes = []
        for role, eid in mapping.items():
            entity = registry.async_get(eid)
            if (entity is None or entity.platform != "mqtt" or entity.disabled_by is not None
                    or not entity.device_id or not entity.config_entry_id):
                return None
            scopes.add((entity.device_id, entity.config_entry_id))
            routes.append((role, eid, entity.id))
        if len(scopes) != 1:
            return None
        ((device_id, config_entry_id),) = scopes
        config = self.hass.config_entries.async_get_entry(config_entry_id)
        if config is None or config.domain != "mqtt":
            return None
        return device_id, config_entry_id, tuple(sorted(routes))

    _esp_outage_scope: tuple[tuple[str, str | None, str | None], tuple[str, ...]] | None = None

    _esp_missing_since: dict[str, tuple[float | None, float]] | None = None
    _esp_outage_clock: tuple[float, float] | None = None

    def _esp_outage_alert(self, snap: DataSnapshot, threshold: float) -> bool:
        """Require missing or unavailable entities on the last usable ESP source."""
        binding = (self.source_type, getattr(self, "source_entity", None), self.individual_prefix)
        now, monotonic_now = time.time(), time.monotonic()
        prior_clock = self._esp_outage_clock
        self._esp_outage_clock = (now, monotonic_now)
        # Backdate a first observation using HA's wall timestamp only if
        # wall and monotonic clocks agree since the last poll.
        stable_clock = prior_clock is not None and 0 <= monotonic_now - prior_clock[1] and (
            abs((now - prior_clock[0]) - (monotonic_now - prior_clock[1])) <= 2
        )
        known = self._esp_outage_scope
        if known is not None and known[0] != binding:
            self._esp_outage_scope = known = None
            self._esp_missing_since = None
        ids = snap.source_entity_ids or ()
        states = tuple(self.hass.states.get(entity_id) for entity_id in ids)
        usable = tuple(
            state is not None and state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN)
            for state in states
        )
        if any(usable):
            self._esp_missing_since = None
            if all(usable) and not snap.missing_attrs:
                self._esp_outage_scope = (binding, ids)
            elif known is not None and not set(ids).issubset(known[1]):
                self._esp_outage_scope = None
            return False
        if known is None:
            return False
        previous = self._esp_missing_since or {}
        still_missing: dict[str, tuple[float | None, float]] = {}
        outage_ages = []
        for entity_id in known[1]:
            state = self.hass.states.get(entity_id)
            if state is not None and state.state != STATE_UNAVAILABLE:
                self._esp_missing_since = None
                return False
            changed = state.last_changed.timestamp() if state is not None else None
            previous_stamp = previous.get(entity_id)
            if previous_stamp and previous_stamp[0] == changed and previous_stamp[1] <= monotonic_now:
                since = previous_stamp[1]
            elif stable_clock and changed is not None and 0 <= now - changed:
                since = monotonic_now - (now - changed)
            else:
                since = monotonic_now
            still_missing[entity_id] = (changed, since)
            outage_ages.append(monotonic_now - since)
        self._esp_missing_since = still_missing
        return min(outage_ages) > threshold

    def _source_stale_alert(self, snap: DataSnapshot) -> bool:
        """Keep measurement freshness separate from an outage notification."""
        from .binary_sensor import SOURCE_STALE_FACTOR, _is_source_stale

        source_type = getattr(self, "source_type", None)
        if source_type in (SOURCE_TYPE_AUTO, SOURCE_TYPE_MONOLITHIC, SOURCE_TYPE_INDIVIDUAL):
            return DaikinCycleMLCoordinator._esp_outage_alert(
                self, snap, SOURCE_STALE_FACTOR * UPDATE_INTERVAL_SECONDS,
            )
        if source_type != SOURCE_TYPE_P1P2:
            return _is_source_stale(snap, self)
        last_ok = snap.last_success_ts
        if not isinstance(last_ok, (int, float)) or not last_ok > 0:
            return False  # No prior usable report, e.g. still starting up.
        now = time.time()
        threshold = SOURCE_STALE_FACTOR * UPDATE_INTERVAL_SECONDS
        age = now - last_ok
        if not math.isfinite(age) or age < 0:
            return False
        known = getattr(self, "_p1p2_outage_scope", None)
        if age <= threshold:
            if known is None and snap.source_entity_ids and not snap.missing_attrs:
                self._p1p2_outage_scope = self._p1p2_outage_identity()
            return False
        if known is None or self._p1p2_outage_identity() != known:
            return False  # No initial identity or a route was rebound since it was observed.
        unavailable_since = []
        for _, eid, _ in known[2]:
            state = self.hass.states.get(eid)
            if state is None or state.state != STATE_UNAVAILABLE:
                return False  # Silence, retained online, missing and mixed states are unknown.
            unavailable_since.append(state.last_changed.timestamp())
        return now - max(unavailable_since) > threshold

    def _source_outage_context(self) -> dict[str, str | float] | None:
        source_type = getattr(self, "source_type", None)
        if source_type == SOURCE_TYPE_P1P2:
            return {"source_type": SOURCE_TYPE_P1P2}
        if source_type in (SOURCE_TYPE_AUTO, SOURCE_TYPE_MONOLITHIC, SOURCE_TYPE_INDIVIDUAL):
            return {"source_type": "espaltherma_unavailable"}
        return None

    def _alert_binary_states(self, snap: DataSnapshot) -> dict[str, bool]:
        """Snapshot the 4 alert-relevant binary states."""
        now = time.time()
        short_run_th = self._effective_threshold(
            "short_run_threshold_min",
            int(self.options.get("short_run_threshold_min", 20)),
        ) * 60
        pend_hour = int(self.options.get("pendulum_cycles_per_hour", 4))
        pend_day = self._effective_threshold(
            "pendulum_cycles_per_day",
            int(self.options.get("pendulum_cycles_per_day", 40)),
        )

        last = self.store.last_cycle()
        dur = (last or {}).get("duration_s")
        # #246: skip transient pump-only LWT sampling pulses
        # v1.19.7 #259: a stale cycle (end_ts > 1h ago) is not a live short-run
        _run_stale = False
        _run_end_ts = (last or {}).get("end_ts")
        if isinstance(_run_end_ts, (int, float)) and (now - _run_end_ts) > 3600.0:
            _run_stale = True
        # v1.22.5 #339: Suppress short-run alerts for DHW tail cycles
        _is_dhw_tail = _is_transient_int((last or {}).get("is_dhw_tail"))
        if not _is_dhw_tail and last:
            _cycles = self.store.cycles()
            if len(_cycles) >= 2 and _cycles[-2].get("mode") == "dhw":
                _gap = (last.get("start_ts", now) - _cycles[-2].get("end_ts", 0))
                if _gap < 900:  # 15 minutes
                    _is_dhw_tail = True

        is_short_run = (
            isinstance(dur, (int, float))
            and not _is_transient_int((last or {}).get("is_transient"))
            and not is_run_segment(last or {})
            and not _run_stale
            and not _is_dhw_tail
            and dur < short_run_th
        )
        # #605: one rule with binary_sensor._is_short_off; a pause or run
        # already alerted is not alerted again after the aggregation window
        _pause = short_off_pause_of(self, snap, now, dhw_tail=bool(_is_dhw_tail))
        is_short_off = _pause is not None and _pause.get("key") != getattr(
            self, "_short_off_alerted_key", None)
        self._short_off_pending_key = _pause.get("key") if _pause else None
        _run_key = short_run_key(last if isinstance(last, dict) else None)
        self._short_run_pending_key = _run_key if is_short_run else None
        if is_short_run and _run_key is not None and _run_key == getattr(
                self, "_short_run_alerted_key", None):
            is_short_run = False
        # v1.19.6 scope A: HEATING-only (mirror binary_sensor._is_pendulum_hourly)
        is_pend_h = (
            self.store.cycles_in_window_mode(now, 3600, MODE_HEATING) >= pend_hour
        )
        # v1.19.7 #11: short cycling pattern (mirror _is_short_cycling_pattern)
        _sc_mc = int(self.options.get("short_cycling_min_cycles", 3))
        _sc_wm = int(self.options.get("short_cycling_window_min", 60))
        _sc_thr = int(self.options.get("short_run_threshold_min", 20)) * 60
        _sc_n = 0
        with contextlib.suppress(TypeError, ValueError, AttributeError):
            _sc_n = int(self.store.count_short_in_window_mode(
                now, _sc_wm * 60, _sc_thr, MODE_HEATING))
        is_short_cycling_pattern = _sc_n >= _sc_mc
        is_pend_d = (
            len(self.store.non_transient_today(now)) >= pend_day
        )
        is_ml_anom = bool(
            getattr(snap, "anomaly", None)
            and getattr(snap.anomaly, "is_anomaly", False)
        )
        # PR E: P1 alert triggers (v1.9.0)
        from .binary_sensor import SOURCE_STALE_FACTOR
        from .const import (
            BUH_7D_RATIO_THRESHOLD_DEFAULT,
            COP_DEGRADATION_WEEK_PCT_THRESHOLD,
            DEFROST_7D_COUNT_THRESHOLD_DEFAULT,
            UPDATE_INTERVAL_SECONDS,
        )
        _cop_week_pct = getattr(snap, "cop_degradation_week_pct", None)
        is_cop_degradation = (
            isinstance(_cop_week_pct, (int, float))
            and _cop_week_pct < COP_DEGRADATION_WEEK_PCT_THRESHOLD
        )
        # #463: a fixed count only when the user set one; otherwise the
        # weather-aware limit (engine/defrost_limit).
        _defrost_7d = int(getattr(self, "_defrost_7d_sum", 0) or 0)
        _dl = getattr(self, "_defrost_7d", None) or {}
        if "defrost_7d_count_threshold" in self.options or not _dl:
            _defrost_thr = int(self.options.get(
                "defrost_7d_count_threshold", DEFROST_7D_COUNT_THRESHOLD_DEFAULT,
            ))
            is_defrost_excessive = _defrost_7d > _defrost_thr
        else:
            is_defrost_excessive = bool(_dl.get("excessive"))
        _buh_thr = float(self.options.get(
            "buh_7d_ratio_threshold", BUH_7D_RATIO_THRESHOLD_DEFAULT,
        ))
        _buh_7d_ratio = float(getattr(self, "_buh_7d_ratio", 0.0) or 0.0)
        is_buh_excessive = _buh_7d_ratio > _buh_thr
        is_source_stale = DaikinCycleMLCoordinator._source_stale_alert(self, snap)
        _ = SOURCE_STALE_FACTOR * UPDATE_INTERVAL_SECONDS  # keep import used
        is_missing_attributes = len(getattr(snap, "missing_attrs", []) or []) > 0
        # PR F: P2 alert triggers (v1.9.0)
        _dhw_cph = 0
        with contextlib.suppress(Exception):
            _dhw_cph = int(self.store.cycles_in_window_mode(now, 3600, MODE_DHW))
        _dhw_thr = int(self.options.get(
            "dhw_pendulum_cycles_per_hour", DEFAULT_DHW_PENDULUM_CPH,
        ))
        is_dhw_pendulum = _dhw_cph >= _dhw_thr
        _hcr_cph = 0
        with contextlib.suppress(Exception):
            _hcr_cph = int(self.store.non_transient_in_window(now, 3600))
        _hcr_base = int(self.options.get("pendulum_cycles_per_hour", 4))
        is_high_cycle_rate = _hcr_cph > _hcr_base * HIGH_CYCLE_RATE_MULTIPLIER
        # #415: rolling mean of steady heating, not the tick value
        _cop_ds_pct = _window_mean(
            getattr(self, "_cop_ds_window", None), COP_DS_MIN_SAMPLES,
        )
        is_cop_vs_datasheet_low = (
            isinstance(_cop_ds_pct, (int, float))
            and _cop_ds_pct < COP_VS_DATASHEET_LOW_PCT
        )
        return {
            "short_run": bool(is_short_run),
            "short_cycling_pattern": bool(is_short_cycling_pattern),
            "short_off": bool(is_short_off),
            "pendulum_hourly": bool(is_pend_h),
            "pendulum_daily": bool(is_pend_d),
            "ml_anomaly": is_ml_anom,
            "setpoint_osc": self._compute_setpoint_oscillating(),
            "cop_degradation": bool(is_cop_degradation),
            "defrost_excessive": bool(is_defrost_excessive),
            "buh_excessive": bool(is_buh_excessive),
            "source_stale": bool(is_source_stale),
            "cop_physically_impossible": int(
                getattr(self, "_cop_rejected_today_count", 0) or 0
            ) > 0,
            "missing_attributes": bool(is_missing_attributes),
            "dhw_pendulum": bool(is_dhw_pendulum),
            "high_cycle_rate": bool(is_high_cycle_rate),
            "cop_vs_datasheet_low": bool(is_cop_vs_datasheet_low),
            "db_retention_warning": bool(
                getattr(self, "_db_retention_stale", {}).get("fired", False)
            ),
            "kmeans_retrain_stale": bool(
                getattr(self, "_kmeans_stale", {}).get("fired", False)
            ),
            "energy_daily_anomaly": bool(
                getattr(self, "_energy_daily_anomaly", {}).get("fired", False)
            ),
            # #574: a person changed what a blueprint controls; a blueprint hunts
            **control_alerts(self)[0],
        }

    def _ml_score_cycle(
        self,
        record: dict[str, Any],
        mode: str,
        *,
        cop_avg: float | None,
        lwt_avg: float | None,
        segment: bool = False,
        baseline: BehaviourBaseline | None = None,
        adaptive: AdaptiveThresholds | None = None,
        policy: Mapping[str, Any] | None = None,
    ) -> AnomalyResult:
        """#443 ML v2: score a closed cycle's behaviour, then learn it.

        Transients and boiler co-fire cycles are neither scored nor
        learned (the boiler's heat inflates COP / thermal power / dT).
        A short run or a split segment drops the run length: short_run
        and the pendulum detectors already alert on it, and the baseline
        must not learn that short is normal.
        """
        _boiler_n = int(record.get("boiler_contribution_samples", 0) or 0)
        if record.get("is_transient") or _boiler_n > 0:
            return AnomalyResult(
                is_anomaly=False, severity="normal", max_abs_z=0.0,
                top_dim=None, top_dim_value=0.0, message="Not scored",
                details={"reason": "co_fire" if _boiler_n else "transient"},
            )
        values = behaviour_values(
            record, cop_avg=cop_avg, lwt_avg=lwt_avg,
            thermal_kw_avg=record.get("thermal_kw_avg"),
        )
        options = self.options if policy is None else policy
        dur = values.get("duration_s")
        short_s = 60.0 * float(self._effective_threshold(
            "short_run_threshold_min",
            int(options.get("short_run_threshold_min", 20) or 20),
            mode=mode,
            adaptive=adaptive, policy=policy,
        ))
        if segment or (dur is not None and dur < short_s):
            values["duration_s"] = None
        return evaluate_behaviour(
            baseline if baseline is not None else self.baseline,
            mode, values, record.get("outdoor_temp"),
            options=options,
        )

    def _assign_cluster(
        self,
        mode: str | None,
        values: dict[str, float | None],
        *,
        record: dict[str, Any] | None = None,
        model: dict[str, Any] | None = None,
    ) -> int | None:
        """#443: cluster id from the mode's v2 model (None: no model)."""
        rec = record or {}
        if rec.get("is_transient") or int(
            rec.get("boiler_contribution_samples") or 0
        ) > 0:
            return None
        return kmeans_v2.assign(self._kmeans_v2 if model is None else model, mode, values)

    def cluster_label(self, cluster_id: int | None) -> str | None:
        if cluster_id is None:
            return None
        return self._cluster_labels.get(cluster_id)

    async def _load_kmeans_state(self) -> bool:
        """Load the v2 model; a v1 state (no ``version``) is ignored."""
        if self.db is None:
            return False
        try:
            data = await self.db.async_get_model_state("kmeans_state")
            if not isinstance(data, dict) or not data.get("modes"):
                return False
            if data.get("version") != kmeans_v2.KMEANS_VERSION:
                _LOGGER.info("kmeans_state is v1: retrained by the ML v2 relearn")
                return False
            # A corrupt mode directory must not reach the startup repair
            # that matches historic cycle IDs to centroids.
            kmeans_v2.mode_id_bases(data)
            self._apply_kmeans_state(data)
            return True
        except Exception:
            _LOGGER.debug("load kmeans_state failed", exc_info=True)
            return False

    async def async_setup_status_updates(self) -> None:
        """Schedule periodic status summaries (opt-in)."""
        if self._status_update_unsub is not None:
            return
        opts = self.options or {}
        if not opts.get("status_update_enabled", False):
            _LOGGER.debug("status updates disabled by options")
            return
        try:
            hours = int(opts.get("status_update_interval_hours", 24))
        except (TypeError, ValueError):
            hours = 24
        hours = max(hours, 1)
        self._status_update_unsub = async_track_time_interval(
            self.hass,
            self._async_status_update_callback,
            timedelta(hours=hours),
        )
        _LOGGER.info("status updates scheduled every %sh", hours)

    async def _async_status_update_callback(self, _now: Any) -> None:
        try:
            await self.async_emit_status_update()
        except Exception:
            _LOGGER.exception("Scheduled status update failed")

    async def _build_rich_status_snapshot(self) -> dict[str, Any]:
        """Extended snapshot for the rich status report."""
        base = self._build_status_snapshot()
        snap = self.data
        opts = self.options or {}
        base['target_cph'] = int(opts.get('pendulum_cycles_per_hour', 4) or 4)
        base['target_cpd'] = int(opts.get('target_cycles_per_day', 8) or 8)
        try:
            import time as _t
            now = _t.time()
            if self.store is not None and hasattr(self.store, 'cycles_in_window'):
                base['cycles_per_hour'] = int(self.store.cycles_in_window(now, 3600))
        except Exception:
            base['cycles_per_hour'] = None
        try:
            if self.store is not None and hasattr(self.store, 'counters_snapshot'):
                c = self.store.counters_snapshot() or {}
                base['short_runs_today'] = c.get('short_runs')
                base['good_cycles_today'] = c.get('good_cycles')
        except Exception:
            _LOGGER.debug("snapshot counters failed", exc_info=True)
        # #443: ESPAltherma labels too (snap.attrs, compat view); _snap_attr
        # only reads dicts, so it needs no guard
        base['lwt'] = self._snap_attr(
            snap, 'leaving_water_temp', ATTR_LEAVING_WATER_AFTER_BUH)
        base['indoor'] = self._snap_attr(
            snap, 'indoor_temp', ATTR_INDOOR_AMBIENT_R1T)
        base['outdoor'] = self._snap_attr(
            snap, 'outdoor_temp', ATTR_OUTDOOR_AIR_R1T)
        base['flow_lmin'] = self._snap_attr(
            snap, 'flow_lmin', ATTR_FLOW_SENSOR)
        try:
            last = getattr(snap, 'last_cycle', None)
            if isinstance(last, dict):
                base['thermal_kw'] = last.get('thermal_kw_avg')
        except Exception:
            _LOGGER.debug("snapshot last_cycle failed", exc_info=True)
        try:
            base['cop_today'] = getattr(self, '_cop_today_value', None)
            base['cop_today_samples'] = getattr(self, '_cop_today_samples', None)
        except Exception:  # pragma: no cover
            _LOGGER.debug("snapshot cop_today failed", exc_info=True)
        try:
            if self.db is not None:
                base.update(await self._db_cycle_stats())
        except Exception:
            _LOGGER.debug("snapshot db_stats failed", exc_info=True)
        return base

    async def _db_cycle_stats(self) -> dict[str, Any]:
        """Return DB aggregates for status report (defensive)."""
        import time as _t
        out: dict[str, Any] = {'db_total': None, 'db_7d': None, 'db_30d': None, 'db_avg_duration_min': None}
        if self.db is None:
            return out
        now = _t.time()
        try:
            getter = getattr(self.db, 'async_count_cycles_since', None)
            if callable(getter):
                out['db_total'] = await getter(0)  # pylint: disable=not-callable
                out['db_7d'] = await getter(now - 7 * 86400)  # pylint: disable=not-callable
                out['db_30d'] = await getter(now - 30 * 86400)  # pylint: disable=not-callable
            avg_getter = getattr(self.db, 'async_avg_duration_since', None)
            if callable(avg_getter):
                avg_s = await avg_getter(now - 7 * 86400)  # pylint: disable=not-callable
                if avg_s is not None:
                    out['db_avg_duration_min'] = float(avg_s) / 60.0
        except Exception:
            _LOGGER.warning("db_cycle_stats failed", exc_info=True)
        return out

    async def async_emit_status_update(self) -> str:
        """Build and dispatch one status summary. Returns message."""
        from .const import NOTIF_ID_STATUS

        snap_dict = await self._build_rich_status_snapshot()
        opts = self.options or {}
        emoji = bool(opts.get("notify_emoji_enabled", True))
        lang = self._notify_language(opts)
        msg = build_status_message(
            snap_dict, emoji_enabled=emoji, language=lang,
            full_model=self._notify_full_model, zone=ha_timezone(getattr(self, "hass", None)),
        )

        try:
            await self.hass.services.async_call(
                "persistent_notification",
                "create",
                {
                    "title": "Daikin Cycle ML",
                    "message": msg,
                    "notification_id": NOTIF_ID_STATUS,
                },
                blocking=False,
            )
        except Exception:
            _LOGGER.exception("status persistent_notification failed")

        svc = opts.get("notify_service")
        if svc and "." in str(svc):
            await self._dispatch_notify(str(svc), msg, context="status")

        return msg

    def _build_status_snapshot(self) -> dict[str, Any]:
        import time as _t
        snap = self.data
        store = self.store
        counters = {}
        if store is not None and hasattr(store, "counters_snapshot"):
            try:
                counters = store.counters_snapshot()
            except Exception:
                counters = {}
        last = None
        if store is not None and hasattr(store, "last_cycle"):
            try:
                last = store.last_cycle()
            except Exception:
                last = None
        opts = self.options or {}
        cyc_today = counters.get("cycles_today") or counters.get("total_today")
        tgt = opts.get("target_cycles_per_day", 8)
        q = last.get("quality_score") if isinstance(last, dict) else None
        ago = None
        if isinstance(last, dict) and last.get("end_ts"):
            try:
                ago = int((_t.time() - float(last["end_ts"])) / 60)
            except (TypeError, ValueError):
                ago = None
        sev = None
        anomaly = getattr(snap, "anomaly", None)
        if anomaly is not None:
            sev = getattr(anomaly, "severity", None)
        advice_list = getattr(snap, "advice", None) or []
        top_advice = None
        if advice_list:
            first = advice_list[0]
            top_advice = (
                getattr(first, "title", None)
                or getattr(first, "text", None)
                or str(first)
            )
        return {
            "mode": getattr(snap, "mode", "unknown"),
            "state": getattr(snap, "state", "idle"),
            "cycles_today": cyc_today,
            "target_cpd": tgt,
            "last_cycle_ago_min": ago,
            "quality_last": q,
            "anomaly_severity": sev,
            "baseline_samples": self.baseline.total_samples(),
            "baseline_modes": self.baseline.modes(),
            "top_advice": top_advice,
        }

    def _snap_attr(self, snap: Any, *keys: str) -> Any:
        attrs = {}
        if snap is not None:
            for _attr_name in ("attrs", "attributes", "raw_attrs"):
                _a = getattr(snap, _attr_name, None)
                if isinstance(_a, dict) and _a:
                    attrs = _a
                    break
        attrs = build_compat_view(attrs)
        for k in keys:
            v = attrs.get(k)
            if v is not None:
                return v
        return None

    def _setpoint_current(self, snap: Any) -> Any:
        v = self._snap_attr(snap,
            "lwt_setpoint", "target_lwt", "lw_setpoint",
            ATTR_LW_SETPOINT, "setpoint")
        if v is not None:
            return v
        hist = getattr(self, "_setpoint_history", None) or []
        if hist:
            last = hist[-1]
            if isinstance(last, (list, tuple)) and len(last) >= 2:
                return last[1]
            return last
        return None

    def _setpoint_target(self, snap: Any) -> Any:
        return self._snap_attr(snap,
            "target_lwt", "lwt_target", "calculated_lwt",
            ATTR_TARGET_COND_TEMP, "target_cond_temp")

    def _setpoint_delta(self, snap: Any) -> Any:
        hist = getattr(self, "_setpoint_history", None) or []
        vals = []
        for item in hist:
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                try:
                    vals.append(float(item[1]))
                except (TypeError, ValueError):
                    continue
            else:
                try:
                    vals.append(float(item))
                except (TypeError, ValueError):
                    continue
        if len(vals) < 2:
            return None
        return max(vals) - min(vals)

    def _last_duration_min(self) -> int | None:
        try:
            last = self.store.last_cycle()
            if isinstance(last, dict):
                d = last.get("duration_s")
                if d is not None:
                    return int(float(d) / 60)
        except Exception:
            _LOGGER.debug("last_duration_min failed", exc_info=True)
        return None

    async def _compute_avg_duration_7d_min(self) -> int | None:
        """Average cycle duration (minutes) over last 7d, or None."""
        db = getattr(self, "db", None)
        if db is None:
            return None
        getter = getattr(db, "async_avg_duration_since", None)
        if getter is None:
            return None
        try:
            avg_s = await getter(time.time() - (7 * 86400))
        except Exception:
            _LOGGER.debug("avg_duration_7d_min query failed", exc_info=True)
            return None
        if avg_s is None:
            return None
        return int(round(float(avg_s) / 60.0))

    def _build_alert_context(self, snap: Any) -> dict[str, Any]:
        opts = self.options or {}
        now = time.time()
        cph = 0
        cyc_today = 0
        with contextlib.suppress(Exception):
            cph = int(self.store.cycles_in_window(now, 3600))
        with contextlib.suppress(Exception):
            # v1.19.6 (scope B): use non_transient_today so the
            # pendulum_daily alert message matches its trigger count
            # (_is_pendulum_daily uses non_transient_today since FIX-3).
            cyc_today = len(self.store.non_transient_today(now))
        _dhw_cph_ctx = 0
        with contextlib.suppress(Exception):
            _dhw_cph_ctx = int(self.store.cycles_in_window_mode(now, 3600, MODE_DHW))
        # SB-2 (R331): global advice bleed disabled in v1.8.1.
        # Per-alert advice comes from ALERT_ADVICE in status_report.
        # Previous block (snap.advice[0].title -> advice_text)
        # removed: every alert carried the same first-advice string
        # (e.g. 'Low dT' bled onto ML-anomaly alerts).
        # See git history / R331 for pre-fix version.
        advice_text = ""
        # (end SB-2 block)
        _ds_mean = _window_mean(getattr(self, "_cop_ds_window", None), COP_DS_MIN_SAMPLES)
        mode_str = "unknown"
        if snap is not None:
            _m = str(getattr(snap, "mode", "") or "").strip()
            if _m and _m.lower() != "unknown":
                mode_str = _m
        if mode_str == "unknown":
            try:
                _last = self.store.last_cycle()
                if isinstance(_last, dict):
                    _lm = str(_last.get("mode", "") or "").strip()
                    if _lm and _lm.lower() != "unknown":
                        mode_str = _lm
            except Exception:
                pass
        if mode_str == "unknown":
            _mode_raw = self._snap_attr(
                snap, "operation_mode", "I/U operation mode"
            )
            if _mode_raw:
                _mode_s = str(_mode_raw).strip().lower()
                if _mode_s in ("heating", "cooling", "dhw"):
                    mode_str = _mode_s
                elif "heat" in _mode_s:
                    mode_str = "heating"
                elif "cool" in _mode_s:
                    mode_str = "cooling"
                elif "dhw" in _mode_s or "water" in _mode_s:
                    mode_str = "dhw"
        lwt_set = self._setpoint_current(snap)
        lwt_tgt = self._setpoint_target(snap)
        delta = self._setpoint_delta(snap)
        out_t = self._snap_attr(
            snap, "outdoor_temp", "outdoor", ATTR_OUTDOOR_AIR_R1T
        )
        lwt_act = self._snap_attr(
            snap, "leaving_water_temp", "lwt", ATTR_LEAVING_WATER_AFTER_BUH
        )
        in_t = self._snap_attr(
            snap, "indoor_temp", "indoor", ATTR_INDOOR_AMBIENT_R1T
        )
        flow = self._snap_attr(
            snap, "flow_lmin", "flow", ATTR_FLOW_SENSOR
        )
        avg_dur = self._last_duration_min()
        # #515: the anomaly scores the run that just closed; its mode, not the
        # live one (a heating run closed by a switch to hot water read "DHW")
        ml_mode = mode_str
        with contextlib.suppress(Exception):
            _closed = self.store.last_cycle()
            if isinstance(_closed, dict) and str(_closed.get("mode") or "") not in ("", "unknown"):
                ml_mode = str(_closed["mode"])

        def _f(v: Any, digits: int = 1) -> str | None:
            if v is None:
                return None
            try:
                return ("%." + str(digits) + "f") % float(v)
            except (TypeError, ValueError):
                return None

        _ce = getattr(self, "config_entry", None)
        _ks = getattr(self, "_kmeans_stale", {}) or {}
        _ea = getattr(self, "_energy_daily_anomaly", {}) or {}
        _ad = getattr(self, "_avg_duration_7d_min", None)
        _defrost_seconds = getattr(self, "_defrost_7d_duration_s", None)
        _d7d = int(round(_defrost_seconds / 60.0)) if _defrost_seconds is not None else None
        ctx: dict[str, dict[str, Any]] = {
            "pendulum": {
                "target_cph": opts.get("pendulum_cycles_per_hour", 4),
                "target_cpd": opts.get("pendulum_cycles_per_day", 40),
                "cph": cph, "cycles_today": cyc_today,
                "mode": mode_str, "lwt_setpoint": _f(lwt_set),
                "last_duration_min": avg_dur,
                "outdoor": _f(out_t), "advice": advice_text,
            },
            "pendulum_hourly": {
                "target_cph": opts.get("pendulum_cycles_per_hour", 4),
                "target_cpd": opts.get("pendulum_cycles_per_day", 40),
                "cph": cph, "cycles_today": cyc_today,
                "mode": mode_str, "lwt_setpoint": _f(lwt_set),
                "last_duration_min": avg_dur,
                "avg_duration_7d_min": _ad,
                "outdoor": _f(out_t), "advice": advice_text,
            },
            "pendulum_daily": {
                "target_cph": opts.get("pendulum_cycles_per_hour", 4),
                "target_cpd": opts.get("pendulum_cycles_per_day", 40),
                "cph": cph, "cycles_today": cyc_today,
                "mode": mode_str, "lwt_setpoint": _f(lwt_set),
                "last_duration_min": avg_dur,
                "avg_duration_7d_min": _ad,
                "outdoor": _f(out_t), "advice": advice_text,
            },
            "short_run": {
                "threshold_min": opts.get("short_run_threshold_min", 20),
                "duration_min": None, "mode": mode_str,
                "lwt_setpoint": _f(lwt_set), "lwt_actual": _f(lwt_act),
                "indoor": _f(in_t), "flow": _f(flow),
                "outdoor": _f(out_t), "advice": advice_text,
            },
            "short_off": {
                "threshold_min": opts.get("short_off_threshold_min", 5),
                "off_min": None, "mode": mode_str,
                "lwt_setpoint": _f(lwt_set),
                "indoor": _f(in_t), "flow": _f(flow),
                "outdoor": _f(out_t), "advice": advice_text,
            },
            "short_cycling_pattern": {
                "min_cycles": opts.get("short_cycling_min_cycles", 3),
                "window_min": opts.get("short_cycling_window_min", 60),
                "threshold_min": opts.get("short_run_threshold_min", 20),
                "mode": mode_str,
                "outdoor": _f(out_t),
                "advice": advice_text,
            },
            "ml_anomaly": {
                "mode": ml_mode, "z_max": None, "top_dim": None,
                "last_duration_min": avg_dur,
                "avg_duration_7d_min": _ad,
                "outdoor": _f(out_t), "advice": advice_text,
            },
            "setpoint_osc": {
                "osc_count": len(self._setpoint_history or []),
                "window_min": int(self.options.get("setpoint_osc_window_min", 30) or 30),
                "threshold": int(self.options.get("setpoint_oscillation_threshold", 6) or 6),
                "lwt_setpoint": _f(lwt_set),
                "lwt_target": _f(lwt_tgt if lwt_tgt is not None else lwt_set),
                "delta_max": _f(delta), "mode": mode_str,
                "advice": advice_text,
            },
            # PR E: P1 alert contexts (v1.9.0)
            "cop_degradation": {
                "week_pct": _f(getattr(snap, "cop_degradation_week_pct", None)),
                "threshold_pct": "-15",
                "trend_30d": _f(getattr(snap, "cop_trend_30d", None)),
                "mode": mode_str,
                "outdoor": _f(out_t),
                "advice": advice_text,
            },
            "cop_physically_impossible": {
                "count": int(
                    getattr(self, "_cop_rejected_today_count", 0) or 0
                ),
                "mode": mode_str,
                "advice": advice_text,
            },
            "defrost_excessive": {
                **_defrost_context(self, opts),
                "duration_7d_min": _d7d,
                "mode": mode_str,
                "outdoor": _f(out_t),
                "advice": advice_text,
            },
            "buh_excessive": {
                "buh_ratio_7d": float(getattr(self, "_buh_7d_ratio", 0.0) or 0.0),
                "threshold_ratio": float(opts.get(
                    "buh_7d_ratio_threshold",
                    BUH_7D_RATIO_THRESHOLD_DEFAULT,
                )),
                "buh_count_7d": int(getattr(self, "_buh_7d_count", 0) or 0),
                "mode": mode_str,
                "outdoor": _f(out_t),
                "advice": advice_text,
            },
            "source_stale": {
                **(DaikinCycleMLCoordinator._source_outage_context(self) or {}),
                "age_s": _f(round(now - float(getattr(snap, "last_success_ts", 0.0) or 0.0), 1)) if getattr(snap, "last_success_ts", 0) else 0.0,
                "threshold_s": 60.0,
                "source_sensor": (_ce.data.get("source_sensor", "?") if _ce else "?"),
                "mode": mode_str,
                "advice": advice_text,
            },
            "missing_attributes": {
                "missing_count": len(getattr(snap, "missing_attrs", []) or []),
                "missing_list": (", ".join((getattr(snap, "missing_attrs", []) or [])[:3]) + ("…" if len(getattr(snap, "missing_attrs", []) or []) > 3 else "")),
                "source_sensor": (_ce.data.get("source_sensor", "?") if _ce else "?"),
                "mode": mode_str,
                "advice": advice_text,
            },
            # PR F: P2 alert contexts (v1.9.0)
            "dhw_pendulum": {
                "dhw_cph": int(_dhw_cph_ctx),
                "target_cph": int(opts.get(
                    "dhw_pendulum_cycles_per_hour", DEFAULT_DHW_PENDULUM_CPH,
                )),
                "mode": mode_str,
                "outdoor": _f(out_t),
                "advice": advice_text,
            },
            "high_cycle_rate": {
                "cph": int(cph),
                "target_cph": int(opts.get("pendulum_cycles_per_hour", 4)),
                "multiplier": float(HIGH_CYCLE_RATE_MULTIPLIER),
                "mode": mode_str,
                "outdoor": _f(out_t),
                "advice": advice_text,
            },
            "cop_vs_datasheet_low": {
                # #605: the 1 h mean that raised the alert, not this tick
                # (prod-1: "COP differs 42.2 %" under "COP below datasheet")
                "pct_diff": _f(_ds_mean if _ds_mean is not None
                               else getattr(snap, "cop_vs_datasheet_pct", None)),
                # #605: the cache key is cop_datasheet_live (cop_expected
                # was never set, the text always read "(datasheet)")
                "cop_expected": str(
                    getattr(self, "_datasheet_cache", {}).get("cop_datasheet_live")
                    or "datasheet"
                ),
                "mode": mode_str,
                "outdoor": _f(out_t),
                "advice": advice_text,
            },
            "db_retention_warning": {
                "stale_alerts": int(
                    getattr(self, "_db_retention_stale", {}).get(
                        "stale_alerts", 0
                    )
                ),
                "stale_cycles": int(
                    getattr(self, "_db_retention_stale", {}).get(
                        "stale_cycles", 0
                    )
                ),
                "alert_retention_days": int(
                    getattr(self, "_db_retention_stale", {}).get(
                        "alert_retention_days", DEFAULT_ALERT_RETENTION_DAYS
                    )
                ),
                "cycle_retention_days": int(
                    getattr(self, "_db_retention_stale", {}).get(
                        "cycle_retention_days", DEFAULT_CYCLE_RETENTION_DAYS
                    )
                ),
                "mode": mode_str,
                "advice": advice_text,
            },
            "kmeans_retrain_stale": {
                "hours_since_ok": (
                    int(round(_ks.get("hours_since_ok", 0) or 0))
                    if _ks.get("hours_since_ok") is not None
                    else 0
                ),
                "last_ok_ts": _format_last_ok_ts(_ks.get("last_ok_ts"), ha_timezone(getattr(self, "hass", None))),
                "consecutive_failures": int(
                    _ks.get("consecutive_failures", 0) or 0
                ),
                "last_failure_reason": (
                    _ks.get("last_failure_reason") or "\u2014"
                ),
                "mode": mode_str,
                "advice": _kmeans_advice(
                    _ks.get("last_failure_reason"),
                    str(opts.get("language", "en") or "en"),
                ),
            },
            "energy_daily_anomaly": {
                "mode": (_ea.get("mode") or mode_str or "\u2014"),
                "today_el_kwh": float(_ea.get("today_el_kwh", 0.0) or 0.0),
                "baseline_el_mean": _ea.get("baseline_el_mean"),
                "baseline_el_sigma": _ea.get("baseline_el_sigma"),
                "z_score": _ea.get("z_score"),
                "samples": int(_ea.get("samples", 0) or 0),
                "advice": "",
            },
        }
        # Resolve last cycle record: prefer per-tick snap.last_record
        # (set on cycle-completion ticks), fall back to persisted store
        # for non-completion ticks. Fixes duration_min showing em-dash
        # despite sensor.last_cycle rendering real data.
        last = getattr(snap, "last_record", None) if snap is not None else None
        if not isinstance(last, dict) or not isinstance(
            last.get("duration_s"), (int, float)
        ):
            try:
                _store_last = self.store.last_cycle()
                if isinstance(_store_last, dict):
                    last = _store_last
            except Exception:
                pass
        if isinstance(last, dict):
            dur = last.get("duration_s")
            if dur is not None:
                with contextlib.suppress(TypeError, ValueError):
                    ctx["short_run"]["duration_min"] = int(float(dur) / 60)
        # #605: the measured pause before the last run, not the time since
        # it closed ("after 35 min (less than 5 min)" on prod-1)
        _pause = short_off_pause_of(self, snap, now)
        if _pause is not None:
            ctx["short_off"]["off_min"] = max(1, round(float(_pause["off_s"]) / 60))
        anomaly = getattr(snap, "anomaly", None) if snap else None
        if anomaly is not None:
            z = getattr(anomaly, "max_abs_z", None)
            td = getattr(anomaly, "top_dim", None)
            if z is not None:
                with contextlib.suppress(TypeError, ValueError):
                    ctx["ml_anomaly"]["z_max"] = round(float(z), 2)
            if td is not None:
                try:
                    from .ml.features import FEATURE_NAMES
                    _idx = int(td)
                    if 0 <= _idx < len(FEATURE_NAMES):
                        ctx["ml_anomaly"]["top_dim"] = FEATURE_NAMES[_idx]
                    else:
                        ctx["ml_anomaly"]["top_dim"] = "dim " + str(td)
                except Exception:
                    _LOGGER.debug("alert ctx top_dim failed", exc_info=True)
        ctx.update(control_alerts(self)[1])  # #574
        return ctx

    async def async_emit_test_alert(
        self, alert_kind: str, *, ignore_filters: bool = False
    ) -> str:
        """Dispatch one sample alert for the OptionsFlow test button."""
        import time as _t

        from .engine.notification_engine import (
            BINARY_ALERT_MAP,
            AlertSpec,
            build_cop_low_message,
            build_stooklijn_message,
            evaluate_alerts,
        )

        if alert_kind == "status_summary":
            return await self.async_emit_status_update()

        if alert_kind == "all_alerts":
            return await self._emit_all_test_alerts(ignore_filters=ignore_filters)

        opts = dict(self.options or {})
        if ignore_filters:
            opts["quiet_hours_enabled"] = False
            opts["alert_aggregation_minutes"] = 0
            for k in list(opts.keys()):
                if k.startswith(("alert_group_", "alert_enabled_")):
                    opts[k] = True

        now = _t.time()
        persistent = bool(opts.get("persistent_enabled", True))
        filtered = (
            "[filtered] No alert produced. Use the ignore-filters "
            "toggle or check alert_enabled_* / alert_group_* / quiet_hours / "
            "aggregation options."
        )

        if alert_kind in {"cop_low", "stooklijn_advies"} and not passes_filters(
            alert_kind, "warning", opts, now, zone=ha_timezone(getattr(self, "hass", None)),
        ):
            return filtered

        if alert_kind == "cop_low":
            msg = build_cop_low_message(
                COP_LOW_THRESHOLD - TEST_ALERT_DELTA, 8,
                language=self._notify_language(opts),
                emoji_enabled=bool(opts.get("notify_emoji_enabled", True)),
             full_model=self._notify_full_model, zone=ha_timezone(getattr(self, "hass", None)))
            spec = AlertSpec(
                alert_type="cop_low",
                severity="warning",
                message=msg,
                notif_id="daikin_cycle_ml_test_cop_low",
                dedupe_key="cop_low",
                persistent=persistent,
            )
            await self._emit_alert(spec)
            return msg

        if alert_kind == "stooklijn_advies":
            fake = {
                "state": "ok",
                "besparing_cop_pct": 12.0,
                "comfort_impact": -0.3,
                "betrouwbaarheid": 0.75,
                "samples": 42,
            }
            msg = build_stooklijn_message(
                fake,
                language=self._notify_language(opts),
                emoji_enabled=bool(opts.get("notify_emoji_enabled", True)),
             full_model=self._notify_full_model, zone=ha_timezone(getattr(self, "hass", None)))
            spec = AlertSpec(
                alert_type="stooklijn_advies",
                severity="warning",
                message=msg,
                notif_id="daikin_cycle_ml_test_stooklijn",
                dedupe_key="stooklijn_advies",
                persistent=persistent,
            )
            await self._emit_alert(spec)
            return msg

        target_bkeys = [
            bkey
            for bkey, spec_tuple in BINARY_ALERT_MAP.items()
            if spec_tuple[0] == alert_kind or bkey == alert_kind
        ]
        if not target_bkeys:
            raise ValueError("unknown alert_kind: " + str(alert_kind))

        states = dict.fromkeys(target_bkeys, True)
        ctx = self._build_alert_context(self.data)
        alerts = evaluate_alerts(
            states,
            opts,
            now,
            {},
            context=ctx,
            zone=ha_timezone(getattr(self, "hass", None)),
            language=self._notify_language(opts),
            **self._boiler_kwargs_for_alerts(),
         full_model=self._notify_full_model)
        if not alerts:
            return filtered
        parts = []
        for a in alerts:
            await self._emit_alert(replace(a, notif_id=f"daikin_cycle_ml_test_{a.alert_type}"))
            parts.append(a.message)
        return "\n---\n".join(parts)

    async def _emit_all_test_alerts(self, *, ignore_filters: bool = False) -> str:
        """Emit one of each alert type for verification."""
        from .engine.notification_engine import (
            BINARY_ALERT_MAP,
            AlertSpec,
        )
        from .engine.status_report import (
            build_cop_low_report,
            build_rich_alert,
            build_stooklijn_report,
)

        opts = dict(self.options or {})
        if ignore_filters:
            opts["quiet_hours_enabled"] = False
            opts["alert_aggregation_minutes"] = 0
            for k in list(opts.keys()):
                if k.startswith(("alert_group_", "alert_enabled_")):
                    opts[k] = True
        persistent = bool(opts.get("persistent_enabled", True))
        emoji = bool(opts.get("notify_emoji_enabled", True))
        lang = self._notify_language(opts)
        ctx_all = self._build_alert_context(self.data)
        now = time.time()
        zone = ha_timezone(getattr(self, "hass", None))

        parts: list[str] = []
        seen: set[str] = set()
        for bkey, spec_tuple in BINARY_ALERT_MAP.items():
            if bkey in seen:
                continue
            seen.add(bkey)
            alert_type, severity, _ = spec_tuple
            if not passes_filters(alert_type, severity, opts, now, zone=zone):
                continue
            ctx = ctx_all.get(bkey) or ctx_all.get(alert_type) or {}
            msg = build_rich_alert(
                bkey, severity, ctx,
                language=lang, emoji_enabled=emoji,
             full_model=self._notify_full_model, zone=zone)
            spec = AlertSpec(
                alert_type=alert_type,
                severity=severity,
                message=msg,
                notif_id="daikin_cycle_ml_test_" + bkey,
                dedupe_key="test_" + bkey,
                persistent=persistent,
            )
            await self._emit_alert(spec)
            parts.append("=== " + bkey + " ===\n" + msg)

        if passes_filters("cop_low", "warning", opts, now, zone=zone):
            cop_msg = build_cop_low_report(
                COP_LOW_THRESHOLD - TEST_ALERT_DELTA, 8,
                language=lang, emoji_enabled=emoji,
             full_model=self._notify_full_model, zone=zone)
            await self._emit_alert(AlertSpec(
                alert_type="cop_low", severity="warning",
                message=cop_msg,
                notif_id="daikin_cycle_ml_test_cop_low",
                dedupe_key="test_cop_low", persistent=persistent,
            ))
            parts.append("=== cop_low ===\n" + cop_msg)

        if passes_filters("stooklijn_advies", "warning", opts, now, zone=zone):
            fake_stook = {
                "state": "lower_lwt",
                "step_c": 2,
                "besparing_cop_pct": 12.0,
                "comfort_impact": -0.3,
                "betrouwbaarheid": 0.75,
                "samples": 42,
            }
            stook_msg = build_stooklijn_report(fake_stook, language=lang, emoji_enabled=emoji, full_model=self._notify_full_model, zone=zone)
            await self._emit_alert(AlertSpec(
                alert_type="stooklijn_advies", severity="warning",
                message=stook_msg,
                notif_id="daikin_cycle_ml_test_stooklijn",
                dedupe_key="test_stooklijn", persistent=persistent,
            ))
            parts.append("=== stooklijn_advies ===\n" + stook_msg)

        return "\n\n".join(parts) or "[filtered] No alerts produced."

    async def _async_dispatch_alerts(
        self, snap: DataSnapshot, *, source_only: bool = False
    ) -> None:
        """Evaluate + emit alerts. Never raises."""
        try:
            now = time.time()
            if source_only:
                from .binary_sensor import SOURCE_STALE_FACTOR

                states = {"source_stale": DaikinCycleMLCoordinator._source_stale_alert(self, snap)}
                ctx = {"source_stale": DaikinCycleMLCoordinator._source_outage_context(self) or {
                    "age_s": round(now - snap.last_success_ts, 1),
                    "threshold_s": SOURCE_STALE_FACTOR * UPDATE_INTERVAL_SECONDS,
                    "source_sensor": self.source_entity,
                    "mode": snap.mode,
                }}
            else:
                # #605: Keep the rollup refresh bounded and off unavailable ticks.
                if now - float(getattr(self, "_rollups_7d_ts", 0.0) or 0.0) >= ROLLUPS_7D_EVERY_S:
                    self._rollups_7d_ts = now
                    await self._bounded_refresh("rollups_7d", self._refresh_7d_rollups())
                states = self._alert_binary_states(snap)
                ctx = self._build_alert_context(snap)
            entry_id = getattr(getattr(self, "entry", None), "entry_id", None)
            if isinstance(entry_id, str):
                sync_source_stale_repair(
                    self.hass, entry_id, outage=bool(states.get("source_stale")),
                    has_observation=snap.last_success_ts > 0, options=self.options,
                )
                sync_p1p2_raw_repair(self.hass, entry_id, self)
            skip = await self._retry_alerts(states, now, source_only)
            alerts = evaluate_alerts(
                states, self.options, now, self._last_alert_sent,
                context=ctx,
                zone=ha_timezone(getattr(self, "hass", None)),
                language=self._notify_language(),
                **({} if source_only else self._boiler_kwargs_for_alerts()),
             full_model=self._notify_full_model)
            for alert in alerts:
                if alert.alert_type in skip:
                    continue
                await self._record_detected_alert(alert, now)
                # History persistence can cross a quiet-hours or mute boundary.
                if not passes_filters(alert.alert_type, alert.severity, self.options, time.time(),
                                      zone=ha_timezone(getattr(self, "hass", None))):
                    continue
                key = self._one_shot_alert_key(alert.alert_type)
                delivery = await self._emit_alert(alert)
                if delivery.succeeded:
                    self._mark_alert_handoff(alert.alert_type, now, key)
                if delivery.failed or not delivery.succeeded:
                    # Even with no configured channel, keep one history row
                    # for this occurrence instead of writing on every poll.
                    delay = _ALERT_RETRY_DELAYS_S[0] if delivery.failed else _ALERT_RETRY_COOLDOWN_S
                    self._alert_retries[alert.alert_type] = _AlertRetry(
                        alert, key, now, now + delay, delivery,
                    )
        except Exception:
            _LOGGER.exception("Alert dispatch failed")

    def _one_shot_alert_key(self, alert_type: str) -> float | None:
        if alert_type == "short_off":
            return getattr(self, "_short_off_pending_key", None)
        if alert_type == "short_run":
            return getattr(self, "_short_run_pending_key", None)
        return None

    def _mark_alert_handoff(self, alert_type: str, now: float, key: float | None) -> None:
        self._last_alert_sent[alert_type] = now
        # Associate success with the original occurrence, not a newer run or
        # pause that may have appeared while the first one awaited its retry.
        if alert_type == "short_off":
            self._short_off_alerted_key = key
        elif alert_type == "short_run":
            self._short_run_alerted_key = key
        self._schedule_alert_save()

    async def _record_detected_alert(self, alert: AlertSpec, now: float) -> None:
        self._alerts_today_dirty = True
        db = getattr(self, "db", None)
        if db is not None:
            try:
                await db.async_insert_alert(
                    alert_type=alert.alert_type, severity=alert.severity,
                    message=alert.message, ts=now, texts=alert.texts,
                )
            except Exception:
                _LOGGER.debug("alert DB persist failed: %s", alert.alert_type, exc_info=True)

    async def _retry_alerts(
        self, states: Mapping[str, bool], now: float, source_only: bool,
    ) -> set[str]:
        retries = getattr(self, "_alert_retries", None)
        if retries is None:
            retries = self._alert_retries = {}
        skip: set[str] = set()
        for kind, pending in list(retries.items()):
            if source_only and kind != "source_stale":
                continue
            if kind == "source_stale" and not states.get("source_stale", False):
                # Don't report an outage after the source has recovered.
                del retries[kind]
                continue
            if not pending.delivery.failed:
                same_occurrence = (
                    pending.one_shot_key is not None
                    and pending.one_shot_key == self._one_shot_alert_key(kind)
                )
                if now >= pending.due_at and not same_occurrence:
                    del retries[kind]
                    continue
                skip.add(kind)
                continue
            skip.add(kind)
            if now - pending.occurred_at > _ALERT_RETRY_LIFETIME_S or not passes_filters(
                kind, pending.alert.severity, self.options, time.time(), zone=ha_timezone(getattr(self, "hass", None)),
            ):
                self._finish_alert_retry(retries, kind, pending, now)
                continue
            if now < pending.due_at:
                continue
            result = await self._emit_alert(pending.alert, channels=pending.delivery.failed)
            if result.succeeded and not pending.delivery.succeeded:
                self._mark_alert_handoff(kind, now, pending.one_shot_key)
            pending.delivery = _AlertDelivery(
                result.succeeded or pending.delivery.succeeded, result.failed,
            )
            pending.attempts += 1
            if result.failed and pending.attempts < len(_ALERT_RETRY_DELAYS_S):
                pending.due_at = now + _ALERT_RETRY_DELAYS_S[pending.attempts]
            else:
                self._finish_alert_retry(retries, kind, pending, now)
        return skip

    @staticmethod
    def _finish_alert_retry(
        retries: dict[str, _AlertRetry], kind: str, pending: _AlertRetry, now: float,
    ) -> None:
        if pending.delivery.succeeded:
            del retries[kind]
            return
        pending.delivery = _AlertDelivery()
        pending.due_at = now + _ALERT_RETRY_COOLDOWN_S

    @property
    def _notify_full_model(self) -> str:
        """Model-SKU for notification subtitle; empty in test-shells."""
        return getattr(self, "_full_model_display", "")

    @property
    def notify_health(self) -> dict[str, Any]:
        """#367: notify-dispatch health snapshot (for diagnostics)."""
        return {
            "fail_streak": int(self._notify_fail_streak),
            "fail_target_configured": bool(self._notify_fail_target),
            "fail_logged_count": len(self._notify_fail_logged),
            "currently_failing": self._notify_fail_streak > 0,
        }

    async def _dispatch_notify(
        self, svc: str, message: str, context: str = "alert",
        data: Mapping[str, Any] | None = None, *, title: str = "",
    ) -> bool:
        """Central notify dispatch. Returns True on success.

        Logs WARNING (not exception) on failure and dedupes per service.
        Dedupe state cleared on success so a service that recovers and
        then goes down again is logged once more.
        """
        if not (isinstance(svc, str) and "." in svc):
            return False
        domain, name = svc.split(".", 1)
        payload: dict[str, Any] = {"message": message}
        if title:
            payload["title"] = title
        if data:
            # #645 PR4: mobile app actions (legacy notify services only;
            # notify entities take a plain message)
            payload["data"] = dict(data)
        # HA 2025.11+: Telegram (and other integrations) expose notify
        # *entities* (notify.telegram_<chat>) sent to via notify.send_message;
        # the legacy notify.<name> service no longer exists for them.
        if (
            domain == "notify"
            and not self.hass.services.has_service(domain, name)
            and self.hass.states.get(svc) is not None
        ):
            domain, name = "notify", "send_message"
            payload.pop("data", None)
            payload["entity_id"] = svc
            payload["message"] = self._format_for_notify_entity(svc, message)
        try:
            await self.hass.services.async_call(
                domain, name, payload, blocking=False,
            )
            self._notify_fail_streak = 0
            self._notify_fail_target = ""
            self._notify_fail_logged.discard(svc)
            return True
        except ServiceNotFound:
            self._notify_fail_streak += 1
            self._notify_fail_target = str(svc)
            if svc not in self._notify_fail_logged:
                self._notify_fail_logged.add(svc)
                _LOGGER.warning(
                    "notify service %s not found (context=%s); "
                    "further failures for this service suppressed",
                    svc, context,
                )
            return False
        except Exception as err:
            self._notify_fail_streak += 1
            self._notify_fail_target = str(svc)
            if svc not in self._notify_fail_logged:
                self._notify_fail_logged.add(svc)
                _LOGGER.warning(
                    "notify service %s failed (context=%s): %s; "
                    "further failures for this service suppressed",
                    svc, context, err,
                )
            return False

    def _notify_language(self, options: Mapping[str, Any] | None = None) -> str:
        """#463: alert language. English unless the user chose one; "auto"
        follows the Home Assistant language (en / nl / fr, else English)."""
        hass = getattr(self, "hass", None)
        ha_lang = getattr(getattr(hass, "config", None), "language", None)
        return resolve_language(
            self.options if options is None else options,
            ha_lang if isinstance(ha_lang, str) else None,
        )

    def _format_for_notify_entity(self, entity_id: str, message: str) -> str:
        """Escape the text for a Telegram bot's parse mode (#451).

        Other notify entities get the text unchanged.
        """
        ent = er.async_get(self.hass).async_get(entity_id)
        if ent is None or ent.platform != "telegram_bot":
            return message
        entry = (
            self.hass.config_entries.async_get_entry(ent.config_entry_id)
            if ent.config_entry_id else None
        )
        mode = entry.options.get("parse_mode") if entry is not None else None
        return escape_for_parse_mode(message, mode if isinstance(mode, str) else None)

    async def _emit_alert(
        self, alert: Any, *, channels: frozenset[str] | None = None,
    ) -> _AlertDelivery:
        """Report HA handoff independently for the enabled channels."""
        succeeded = False
        failed: set[str] = set()
        if (
            alert.persistent and self.options.get("persistent_enabled", True)
            and (channels is None or _PERSISTENT_ALERT_CHANNEL in channels)
        ):
            entry = getattr(self, "entry", None)
            entry_id = getattr(entry, "entry_id", None)
            entry_title = getattr(entry, "title", None)
            notif_id = (
                f"{alert.notif_id}_{entry_id}" if isinstance(entry_id, str)
                else alert.notif_id
            )
            title = (
                f"Daikin Cycle ML ({entry_title})"
                if isinstance(entry_title, str) and entry_title else "Daikin Cycle ML"
            )
            try:
                await self.hass.services.async_call(
                    "persistent_notification",
                    "create",
                    {
                        "title": title,
                        "message": alert.message,
                        "notification_id": notif_id,
                    },
                    blocking=False,
                )
            except Exception:
                failed.add(_PERSISTENT_ALERT_CHANNEL)
                _LOGGER.exception("persistent_notification failed")
            else:
                succeeded = True
        svc = self.options.get("notify_service")
        if isinstance(svc, str) and "." in svc and (channels is None or svc in channels):
            # Keep the dashboard token separate even if an unusual domain
            # uses a service name resembling a persistent notification.
            if await self._dispatch_notify(svc, alert.message, context="alert"):
                succeeded = True
            else:
                failed.add(svc)
        return _AlertDelivery(succeeded, frozenset(failed))


# ---------------------------------------------------------------------
# I2 (v1.9.0): kmeans_retrain_stale render helpers
# ---------------------------------------------------------------------
def _read_power_safe(coord: Any) -> float | None:
    """#473: live electrical power in W, or None (no meter / no hass)."""
    reader = getattr(coord, "_read_power_w", None)
    if reader is None or getattr(coord, "hass", None) is None:
        return None
    try:
        v = reader()
    except (AttributeError, TypeError, ValueError):
        return None
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else None


def _cop_meter_report(coord: Any, now: float, watts: float | None) -> tuple[str, float] | None:
    """Get the independent HA report backing a COP sample's meter value."""
    entity = getattr(coord, "power_sensor", None)
    if not isinstance(entity, str) or not entity or watts is None or not math.isfinite(watts) or watts <= 0:
        return None
    state = coord.hass.states.get(entity)
    reported = getattr(state, "last_reported", None)
    if not isinstance(reported, datetime.datetime):
        return None
    stamp = reported.timestamp()
    if not 0 <= now - stamp <= ENERGY_DT_CAP_S:
        return None
    unit = state.attributes.get("unit_of_measurement")
    if not isinstance(unit, str) or unit not in PowerConverter.VALID_UNITS:
        return None
    try:
        reported_watts = _normalize_power_w(float(state.state), unit)
    except (TypeError, ValueError):
        return None
    return (entity, stamp) if reported_watts == watts else None


async def _mark_observed_dhw_meter_gap(coord: DaikinCycleMLCoordinator, now: float, snap: DataSnapshot) -> None:
    """Keep a fresh confirmed BUH draw between ordinary COP samples."""
    from .binary_sensor import SOURCE_STALE_FACTOR

    start = snap.cycle_start_ts
    window = (start, coord._last_cop_sample_ts)
    backup = getattr(coord, "buh_power_sensor", None)
    if (
        snap.state != "running" or snap.mode != "dhw"
        or not 0 < start <= now or window == getattr(coord, "_dhw_meter_gap_window", None)
        or snap.last_success_ts <= 0
        or not 0 <= now - snap.last_success_ts <= SOURCE_STALE_FACTOR * UPDATE_INTERVAL_SECONDS
        or not isinstance(backup, str) or not backup or not getattr(coord, "power_sensor", None)
    ):
        return
    power = _cop_backup_w(coord, now, backup)
    if power is not None and power > 0:
        _observe_dhw_meter_gap(coord, now)
        result = await coord.db.async_store_cop_sample({"ts": now, "dhw_meter_gap": True})
        if result in ("stored", "queued"):
            coord._dhw_meter_gap_window = window


def _observe_dhw_meter_gap(coord: DaikinCycleMLCoordinator, now: float) -> None:
    """Break live endpoint continuity before attempting a best-effort write."""
    coord._observed_dhw_meter_gap_ts = now
    coord._cop_power_prev = None
    coord._ml_shadow_dhw_endpoint = None


def _cop_scope_verified(coord: DaikinCycleMLCoordinator, now: float, snap: DataSnapshot | None) -> bool:
    """On split installs, require the stored COP to belong to the main input."""
    backup = getattr(coord, "buh_power_sensor", None)
    if not isinstance(backup, str) or not backup:
        return True
    # Without a fresh explicit zero and matching full input, do not let an
    # ambiguous scalar feed curve or ML shadow consumers.
    return (
        snap is not None and not _buh_running(snap.attrs)
        and _cop_backup_w(coord, now, backup) == 0
        and snap.electrical_power_source == "power_meter"
        and snap.power_w is not None and snap.electrical_power_w == snap.power_w
        and _cop_meter_report(coord, now, snap.power_w) is not None
    )


def _cop_backup_w(coord: DaikinCycleMLCoordinator, now: float, backup: str) -> float | None:
    """Get fresh backup power only from a device distinct from the main meter."""
    if backup == getattr(coord, "power_sensor", None):
        return None
    state = coord.hass.states.get(backup)
    reported = getattr(state, "last_reported", None)
    if not isinstance(reported, datetime.datetime) or not 0 <= now - reported.timestamp() <= ENERGY_DT_CAP_S:
        return None
    return coord._power_from_buh_meter()


def _boiler_demand_unverified(attrs: Mapping[str, Any], mode: str, *, hybrid: bool) -> bool:
    """Shared-loop heat cannot be assigned to HP without mode-specific gas-off evidence."""
    if mode not in ("heating", "dhw"):
        return False
    compatible = build_compat_view(attrs)
    if not (hybrid or _bivalent_present_from_attrs(compatible)):
        return False
    demand = compatible.get(ATTR_BOILER_OPERATION_DEMAND if mode == "heating" else ATTR_BOILER_DHW_DEMAND)
    return not (demand is False
                or type(demand) in (int, float) and demand == 0
                or isinstance(demand, str) and demand.strip().lower() in ("off", "false", "0", "no"))


def _sample_heat_fields(
    flow_lmin: Any, r1t: Any, r4t: Any, cop: Any, power_w: Any, rps: Any,
    *, mode: str = "heating",
) -> dict[str, float | None]:
    """#473: thermal magnitude from flow and mode-specific ΔT; power from the
    meter, else thermal / COP; rps as reported. None when not measurable."""
    def f(v: Any) -> float | None:
        try:
            x = float(v)
        except (TypeError, ValueError):
            return None
        return x if math.isfinite(x) else None

    fl, a, b, c = f(flow_lmin), f(r1t), f(r4t), f(cop)
    delta = (b - a if mode == "cooling" else a - b) if a is not None and b is not None else None
    thermal = fl / 60.0 * delta * 4.186 if fl and fl > 0 and delta is not None and delta > 0 else None
    pw = f(power_w)
    if pw is None and thermal is not None and c and c > 0:
        pw = thermal / c * 1000.0
    sp = f(rps)
    return {"thermal_kw": round(thermal, 3) if thermal is not None else None,
            "power_w": round(pw, 1) if pw is not None else None,
            "rps": sp if sp is not None and sp > 0 else None}


def _defrost_limit_value(coord: Any, opts: Mapping[str, Any]) -> int:
    """#463: the weekly defrost limit in use (a set option, else the
    weather-aware limit, else the default count)."""
    dl = getattr(coord, "_defrost_7d", None) or {}
    if "defrost_7d_count_threshold" in opts or not dl.get("limit_7d"):
        return int(opts.get("defrost_7d_count_threshold", DEFROST_7D_COUNT_THRESHOLD_DEFAULT))
    return int(dl["limit_7d"])


def _defrost_context(coord: Any, opts: Mapping[str, Any]) -> dict[str, Any]:
    """Explain the effective rule without changing how the alert fires."""
    result = getattr(coord, "_defrost_7d", None) or {}
    count = int(getattr(coord, "_defrost_7d_sum", 0) or 0)
    limit = _defrost_limit_value(coord, opts)
    warm_days = result.get("warm_days", 0)
    # A configured count replaces both weather-aware triggers.
    warm_rule = (
        "defrost_7d_count_threshold" not in opts
        and warm_days >= defrost_limit.WARM_DAYS
    )
    return {
        "count_7d": count,
        "threshold": limit,
        "run_h_7d": result.get("run_h_7d"),
        "count_limit_exceeded": count > limit,
        "warm_days": warm_days if warm_rule else None,
        "warm_c": f"{defrost_limit.WARM_C:g}",
        "warm_day_events": defrost_limit.WARM_DAY_EVENTS,
    }


def _format_last_ok_ts(ts: Any, zone: datetime.tzinfo | None = None) -> str:
    """Format a last_ok_ts epoch as YYYY-MM-DD HH:MM on Home Assistant's
    clock (#1379, not the host's); em-dash if absent."""
    if not isinstance(ts, (int, float)):
        return "\u2014"
    try:
        import datetime as _dt
        return _dt.datetime.fromtimestamp(float(ts), zone).strftime("%Y-%m-%d %H:%M")
    except (ValueError, OSError, OverflowError):
        return "\u2014"


def _kmeans_advice(reason: Any, language: str) -> str:
    """Return reason-derived advice string (falls back to None-key entry)."""
    table = KMEANS_ADVICE_BY_REASON.get(language, KMEANS_ADVICE_BY_REASON["en"])
    if reason in table:
        return table[reason]
    return table.get(None, "")


# IQS runtime-data / strict-typing: the config entry carries its coordinator
type DaikinCycleMLConfigEntry = ConfigEntry[DaikinCycleMLCoordinator]
