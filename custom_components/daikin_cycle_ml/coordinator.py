Warning: truncated output (original token count: 106728)
Total output lines: 9282

"""DataUpdateCoordinator for Daikin Cycle ML."""
from __future__ import annotations

from .model_metadata import effective_supply_phases

import asyncio
import contextlib
import functools
import logging
import math
import sqlite3
import time
import traceback
from collections import deque
from collections.abc import Callable, Coroutine, Mapping
from copy import deepcopy
from dataclasses import dataclass, field, replace
import datetime
from datetime import timedelta
from typing import TYPE_CHECKING, Any, Concatenate, ParamSpec, TypeVar, cast

from homeassistant.const import ATTR_DEVICE_CLASS, ATTR_UNIT_OF_MEASUREMENT, UnitOfPower
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceNotFound
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import (
    async_call_later,
    async_track_time_change,
    async_track_time_interval,
)
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import PowerConverter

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
from .engine import energy_evidence as _energy_evidence
from .engine.action_engine import generate_advice
from .engine.anomaly_engine import AnomalyResult, evaluate_behaviour
from .engine.attribute_compat import build_compat_view
from .engine.attribute_reader import missing_required, read
from .engine import defrost_limit, hydraulic_evidence
from .engine.cycle_events import pause_for as _pause_for
from .engine.cycle_events import is_run_segment, short_run_key
from .engine import hmax_learning as _hmax_learning
from .engine import hybrid_activity as _hybrid_stats
from .p1p2_mqtt_receipts import exact_phase_reports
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
from .repairs import async_check_repairs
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
_KMEANS_BACKFILL_DELAY_S = 300


_PERSISTENT_ALERT_CHANNEL = "persistent_notification"
_ALERT_RETRY_DELAYS_S = (60.0, 120.0)
_ALERT_RETRY_LIFETIME_S = 300.0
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
        if st is None or st.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
            return None
        # ClimateEntity publishes its target in HA's display unit, not the
        # device's native unit; the state has no unit on the target attribute.
        val = temperature_to_celsius(st.attributes.get("temperature"), hass.config.units.temperature_unit)
    else:
        val = read_configured_temperature_c(hass, entity_id)
    return val if val is not None and 5.0 <= val <= 35.0 else None


def resolve_room_setpoint(hass: Any, options: Any, controller_sp: Any) -> tuple[float | None, str | None]:
    """#613: the room temperature wanted and where it comes from: the
    *Room setpoint* option (``entity``), else the Daikin room thermostat's
    RT setpoint (``controller``), else the home profile's reference indoor
    temperature (``profile``); (None, None) when none is known."""
    opts = options if isinstance(options, Mapping) else {}
    own = room_setpoint_from_entity(hass, opts.get(CONF_ROOM_SETPOINT_ENTITY))
    if own is not None:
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
    """Normalize power reading to Watt (kW -> W, W/unknown stays W)."""
    if value is None:
        return None
    if unit == "kW":
        return value * 1000.0
    return value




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
    if isinstance(qs, int):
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
        statistics_during_period, hass, start, None, {entity_id}, "hour", None, {"mean"})
    return list((res or {}).get(entity_id) or [])


def _pick_room(choice: str, sensor: float | None, unit: float | None) -> tuple[float | None, str | None]:
    """#495: the room temperature for the building values, by the home
    profile's choice: ``auto`` (the setup's room sensor, else the unit's or
    P1/P2 thermostat's reading), ``sensor``, ``unit`` or ``combined``."""
    if choice == "unit":
        return unit, ("controller" if unit is not None else None)
    if choice == "sensor":
        return sensor, ("sensor" if sensor is not None else None)
    if choice == "combined" and sensor is not None and unit is not None and abs(sensor - unit) <= ROOM_COMBINE_MAX_K:
        return (sensor + unit) / 2.0, "combined"
    if sensor is not None:
        return sensor, "sensor"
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
    _expect_models: dict[str, Any] | None = None  # #547
    _forecast_hours: dict[str, dict[str, float]] | None = None  # #547
    _forecast_start: float | None = None
    _forecast_zone: str | None = None
    _forecast_from_midnight: bool = False
    _forecast_totals: dict[str, float] | None = None
    _weather: dict[str, Any] | None = None  # #547 A PR 4: last hourly weather forecast
    _energy_day_key: str = ""
    _last_energy_tick_ts: float = 0.0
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
            for k, v in last.items()
            if isinstance(v, (int, float))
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
            try:
                data = await self.db.async_get_model_state("baseline_state")
                if data:
                    self.baseline = BehaviourBaseline.from_dict(data)
                    if getattr(self.baseline, "_migrated_from_dim", None) is not None:
                        # #443: v1 state (12-dim MultiBaseline); the ML v2
                        # relearn below replays the cycles table into it.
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
        recent_since = now - win_s
        prev_since = now - 2.0 * win_s
        baseline_since = now - (base_s + win_s)
        try:
            recent_rows = await self.db.async_query_cop_hourly(
                since_ts=recent_since, until_ts=now, mode="heating"
            )
            prev_rows = await self.db.async_query_cop_hourly(
                since_ts=prev_since, until_ts=recent_since,
                mode="heating",
            )
            baseline_rows = await self.db.async_query_cop_hourly(
                since_ts=baseline_since, until_ts=recent_since,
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

    async def _drain_cycle_learning(self, through: int | None = None) -> AnomalyResult | None:
        """Caller holds the model lock; staged models never leak before commit."""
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
        if self.db is None:
            return {"ok": False, "reason": "no_db"}
        try:
            cycles = await self.db.async_fetch_cycles_for_relearn(days=days)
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

    def _read_power_w(self) -> float | None:
        """FEAT-2: read power sensor and norm…56728 tokens truncated…se None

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
                lambda rows, events: rescore_history(rows, self.options, events)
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
            await self.async_save_adaptive_state()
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
        cycles = await self.db.async_fetch_cycles_for_relearn(days=days)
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
            data = await self.db.async_get_model_state(MODEL_STATE_ADAPTIVE)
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
            with contextlib.suppress(Exception):
                await pending
        saves: tuple[str, ...] = ("_persist_runtime_acc", "_persist_energy_acc", "_persist_detector_state")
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

    async def _restore_detector_once(self) -> bool:
        """#417: restore the detector at most once, before detection runs."""
        if getattr(self, "_detector_restore_done", False) or self.db is None:
            return False
        self._detector_restore_done = True
        return await self._restore_detector_state()

    async def _restore_detector_state(self) -> bool:
        """Restore detector state from model_state. Never raises."""
        if self.db is None:
            return False
        try:
            from .const import DETECTOR_STATE_KEY
            payload = await self.db.async_get_model_state(DETECTOR_STATE_KEY)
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
                _ev = await _db.async_runtime_events_by_day()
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
                self._rps_learned = _model_profile.learn_rps(await _rps_since(
                    time.time() - _model_profile.LEARN_DAYS * 86400.0))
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
                "count_7d": int(getattr(self, "_defrost_7d_sum", 0) or 0),
                "threshold": _defrost_limit_value(self, opts),
                "run_h_7d": (getattr(self, "_defrost_7d", None) or {}).get("run_h_7d"),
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
                if k.startswith("alert_group_"):
                    opts[k] = True

        now = _t.time()
        persistent = bool(opts.get("persistent_enabled", True))
        filtered = (
            "[filtered] No alert produced. Use the ignore-filters "
            "toggle or check alert_group_* / quiet_hours / "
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
                if k.startswith("alert_group_"):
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
                    message=alert.message, ts=now,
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
                kind, pending.alert.severity, self.options, now, zone=ha_timezone(getattr(self, "hass", None)),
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
    if unit not in {"W", "kW"}:
        return None
    try:
        reported_watts = _normalize_power_w(float(state.state), unit)
    except (TypeError, ValueError):
        return None
    return (entity, stamp) if reported_watts == watts else None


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
