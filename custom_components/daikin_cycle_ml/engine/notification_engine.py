"""Notification engine v2 (12c): dynamic messages + emoji + status builder."""
from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, tzinfo
from typing import Any

from ..const import (
    ALERT_DEDUP_DEFAULTS,
    ALERT_DEDUP_OPTION_PREFIX,
    ALERT_DEDUP_OPTION_SUFFIX,
    ALERT_GROUP_MAP,
    ALERT_TYPE_EMOJI,
    NOTIF_ID_BUH_EXCESSIVE,
    NOTIF_ID_COP_DEGRADATION,
    NOTIF_ID_COP_PHYSICALLY_IMPOSSIBLE,
    NOTIF_ID_COP_VS_DATASHEET_LOW,
    NOTIF_ID_DB_RETENTION_WARNING,
    NOTIF_ID_DEFROST_EXCESSIVE,
    NOTIF_ID_DHW_PENDULUM,
    NOTIF_ID_BLUEPRINT_HUNTING,
    NOTIF_ID_BLUEPRINT_MANUAL_CHANGE,
    NOTIF_ID_ENERGY_DAILY_ANOMALY,
    NOTIF_ID_HIGH_CYCLE_RATE,
    NOTIF_ID_KMEANS_RETRAIN_STALE,
    NOTIF_ID_MISSING_ATTRIBUTES,
    NOTIF_ID_ML_ANOMALY,
    NOTIF_ID_PENDULUM_DAILY,
    NOTIF_ID_PENDULUM_HOURLY,
    NOTIF_ID_SETPOINT_OSC,
    NOTIF_ID_SHORT_CYCLING_PATTERN,
    NOTIF_ID_SHORT_OFF,
    NOTIF_ID_SHORT_RUN,
    NOTIF_ID_SOURCE_STALE,
    SEVERITY_EMOJI,
)
from .alert_texts import resolve_language
from .status_report import (
    ALERT_TITLES,
    build_cop_low_report,
    build_rich_alert,
    build_status_report,
    build_stooklijn_report,
)

_LOGGER = logging.getLogger(__name__)

# #423: last aggregation window per alert type already logged
_SUPPRESS_LOGGED: dict[str, float] = {}

DEFAULT_QUIET_START = "22:00"
DEFAULT_QUIET_END = "07:00"
DEFAULT_AGG_MIN = 30

SEV_WARNING = "warning"
SEV_CRITICAL = "critical"
SEV_INFO = "info"


@dataclass(frozen=True)
class AlertSpec:
    """A single alert to be emitted."""

    alert_type: str
    severity: str
    message: str
    notif_id: str
    dedupe_key: str
    persistent: bool = True
    context: dict[str, Any] | None = None
    texts: dict[str, str] | None = None  # #1579: the message in every language, for the cards


# trigger binary key -> (alert_type, severity, message template)
# The severity follows the action level of the alert text (alert_texts.LEVEL,
# reviewed in #463): no action needed = info, keep an eye on it = warning,
# action needed = critical (the only level that passes quiet hours).

BINARY_ALERT_MAP: dict[str, tuple[str, str, str]] = {
    "pendulum_hourly": (
        "pendulum_hourly",
        SEV_WARNING,
        "Pendulum hourly\n{cph} cycles/h (target \u2264 {target_cph}){advice}",
    ),
    "pendulum_daily": (
        "pendulum_daily",
        SEV_WARNING,
        "Pendulum daily\n{cycles_today} cycles today (target \u2264 {target_cpd}){advice}",
    ),
    "short_run": (
        "short_run",
        SEV_INFO,
        "Short run detected\n{duration_min} min (threshold {threshold_min} min){advice}",
    ),
    "short_off": (
        "short_off",
        SEV_INFO,
        "Short off detected\n{off_min} min (threshold {threshold_min} min){advice}",
    ),
    "ml_anomaly": (
        "ml_anomaly",
        SEV_INFO,
        "ML anomaly ({mode})\nz={z_max} \u00b7 top: {top_dim}{advice}",
    ),
    "setpoint_osc": (
        "setpoint_osc",
        SEV_INFO,
        "Setpoint oscillation\n{osc_count} changes in {window_min} min{advice}",
    ),
    "cop_degradation": (
        "cop_degradation",
        SEV_WARNING,
        "COP degradation\n{week_pct}% vs last week (threshold \u2264 {threshold_pct}%){advice}",
    ),
    "defrost_excessive": (
        "defrost_excessive",
        SEV_WARNING,
        "Defrost excessive\n{count_7d} defrosts in 7d (threshold \u2264 {threshold}){advice}",
    ),
    "buh_excessive": (
        "buh_excessive",
        SEV_WARNING,
        "Backup heater excessive\nBUH ratio {buh_ratio_7d} over 7d (threshold \u2264 {threshold_ratio}){advice}",
    ),
    "source_stale": (
        "source_stale",
        SEV_CRITICAL,
        "Source sensor stale\nNo update for {age_s} s (threshold {threshold_s} s){advice}",
    ),
    "cop_physically_impossible": (
        "cop_physically_impossible",
        SEV_WARNING,
        "Physically impossible COP detected\n{count} sample(s) rejected today{advice}",
    ),
    "missing_attributes": (
        "missing_attributes",
        SEV_WARNING,
        "Missing attributes\n{missing_count} required attributes absent{advice}",
    ),
    "dhw_pendulum": (
        "dhw_pendulum",
        SEV_WARNING,
        "DHW pendulum\n{dhw_cph} DHW cycles/h (target \u2264 {target_cph}){advice}",
    ),
    "high_cycle_rate": (
        "high_cycle_rate",
        SEV_WARNING,
        "High cycle rate\n{cph} cycles/h (\u2264 {target_cph} \u00d7 {multiplier}){advice}",
    ),
    "cop_vs_datasheet_low": (
        "cop_vs_datasheet_low",
        SEV_INFO,
        "COP below datasheet\n{pct_diff}% vs expected {cop_expected}{advice}",
    ),
    "db_retention_warning": (
        "db_retention_warning",
        SEV_WARNING,
        "Database retention warning\n{stale_alerts} stale alerts, {stale_cycles} stale cycles{advice}",
    ),
    "kmeans_retrain_stale": (
        "kmeans_retrain_stale",
        SEV_INFO,
        "K-means retrain stale\n{hours_since_ok} h since OK ({consecutive_failures} fails){advice}",
    ),
    "energy_daily_anomaly": (
        "energy_daily_anomaly",
        SEV_WARNING,
        "Energy daily anomaly\n{mode} {today_el_kwh} kWh \u00b7 {z_score}\u03c3 (baseline {baseline_el_mean}\u00b1{baseline_el_sigma}){advice}",
    ),
    "short_cycling_pattern": (
        "short_cycling_pattern",
        SEV_WARNING,
        "Short cycling pattern\n{min_cycles} short runs in {window_min} min (threshold {threshold_min} min each){advice}",
    ),
    # #574: official blueprints (control.py)
    "blueprint_manual_change": (
        "blueprint_manual_change",
        SEV_WARNING,
        "Manual change\n{entity}: {old} -> {new} while {automation} controls it{advice}",
    ),
    "blueprint_hunting": (
        "blueprint_hunting",
        SEV_WARNING,
        "Blueprint hunting\n{automation}: {reason} ({count}){advice}",
    ),
}

NOTIF_ID_BY_TYPE = {
    "pendulum_hourly": NOTIF_ID_PENDULUM_HOURLY,
    "pendulum_daily": NOTIF_ID_PENDULUM_DAILY,
    "short_run": NOTIF_ID_SHORT_RUN,
    "short_cycling_pattern": NOTIF_ID_SHORT_CYCLING_PATTERN,
    "short_off": NOTIF_ID_SHORT_OFF,
    "ml_anomaly": NOTIF_ID_ML_ANOMALY,
    "setpoint_osc": NOTIF_ID_SETPOINT_OSC,
    "cop_degradation": NOTIF_ID_COP_DEGRADATION,
    "defrost_excessive": NOTIF_ID_DEFROST_EXCESSIVE,
    "buh_excessive": NOTIF_ID_BUH_EXCESSIVE,
    "source_stale": NOTIF_ID_SOURCE_STALE,
    "cop_physically_impossible": NOTIF_ID_COP_PHYSICALLY_IMPOSSIBLE,
    "missing_attributes": NOTIF_ID_MISSING_ATTRIBUTES,
    "dhw_pendulum": NOTIF_ID_DHW_PENDULUM,
    "high_cycle_rate": NOTIF_ID_HIGH_CYCLE_RATE,
    "cop_vs_datasheet_low": NOTIF_ID_COP_VS_DATASHEET_LOW,
    "db_retention_warning": NOTIF_ID_DB_RETENTION_WARNING,
    "kmeans_retrain_stale": NOTIF_ID_KMEANS_RETRAIN_STALE,
    "energy_daily_anomaly": NOTIF_ID_ENERGY_DAILY_ANOMALY,
    "blueprint_manual_change": NOTIF_ID_BLUEPRINT_MANUAL_CHANGE,
    "blueprint_hunting": NOTIF_ID_BLUEPRINT_HUNTING,
}


class _SafeDict(dict[str, Any]):
    """Leave {unknown_key} intact instead of raising KeyError."""

    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def _format_message(
    template: str, context: Mapping[str, Any] | None
) -> str:
    """Fill template placeholders from context; leave template if empty."""
    if not context:
        return template
    try:
        return template.format_map(_SafeDict(context))
    except Exception:
        return template


def _prefix_emoji(
    message: str,
    alert_type: str,
    severity: str,
    emoji_enabled: bool,
) -> str:
    if not emoji_enabled:
        return message
    emoji = ALERT_TYPE_EMOJI.get(alert_type) or SEVERITY_EMOJI.get(severity, "")
    if not emoji:
        return message
    return f"{emoji} {message}"


# Quiet hours are typed as free text: "22:30", "22:30:00" (a time picker),
# "22.30" / "22u30" (Dutch) or "7".
_HHMM = re.compile(r"^\s*(\d{1,2})(?:\s*[:.hHuU]\s*(\d{1,2})?)?(?:\s*[:.]\s*\d{1,2})?\s*$")


def _parse_hhmm(value: str | None, fallback: str) -> tuple[int, int]:
    """(hour, minute) of a typed time; the fallback when it is not a time.

    Before, only "HH:MM" was read: "22:30:00" and "22.30" silently fell back
    to the default quiet hours."""
    for src in (value, fallback):
        m = _HHMM.match(str(src)) if src is not None else None
        if m and int(m.group(1)) < 24 and int(m.group(2) or 0) < 60:
            return int(m.group(1)), int(m.group(2) or 0)
    return 0, 0


def _in_quiet_hours(
    now: float, start: tuple[int, int], end: tuple[int, int], *, zone: tzinfo | None = None
) -> bool:
    import time as _t
    if zone is None:
        tm = _t.localtime(now)
        cur = tm.tm_hour * 60 + tm.tm_min
    else:
        local = datetime.fromtimestamp(now, zone)
        cur = local.hour * 60 + local.minute
    s = start[0] * 60 + start[1]
    e = end[0] * 60 + end[1]
    if s == e:
        return False
    if s < e:
        return s <= cur < e
    return cur >= s or cur < e


def _opt_float(
    options: Mapping[str, Any] | None, key: str, default: float
) -> float:
    if not options:
        return default
    try:
        return float(options.get(key, default))
    except (TypeError, ValueError):
        return default


def passes_filters(
    alert_type: str,
    severity: str,
    options: Mapping[str, Any] | None,
    now: float,
    *,
    zone: tzinfo | None = None,
) -> bool:
    """Shared alert gate: per-alert switch, group gating and quiet hours.

    Extracted from evaluate_alerts so standalone emitters
    (cop_low, stooklijn_advies) apply the same filtering rules.
    Critical severity bypasses quiet hours only; opt-outs apply to all.
    """
    options = options or {}
    if options.get(f"alert_enabled_{alert_type}", True) is False:
        _LOGGER.debug("alert disabled: %s", alert_type)
        return False
    group = ALERT_GROUP_MAP.get(alert_type)
    if group and options.get(f"alert_group_{group}", True) is False:
        _LOGGER.debug("group disabled: %s (%s)", alert_type, group)
        return False
    if severity != SEV_CRITICAL and bool(options.get("quiet_hours_enabled", False)):
        start = _parse_hhmm(options.get("quiet_hours_start"), DEFAULT_QUIET_START)
        end = _parse_hhmm(options.get("quiet_hours_end"), DEFAULT_QUIET_END)
        if _in_quiet_hours(now, start, end, zone=zone):
            _LOGGER.debug("quiet hours: suppressing %s", alert_type)
            return False
    return True


# Issue #218 (Block 3C.2): alerts suppressed when boiler-dominant
# (boiler_active AND HP compressor idle). These patterns are normal
# during boiler operation and would fire false-positives on hybrid installs.
_BOILER_SUPPRESSED_ALERTS = frozenset({
    "pendulum_hourly", "pendulum_daily", "short_run", "short_off",
})


# M2 (v1.15.0): DHW-cycle alerts suppressed only during boiler-DHW-only.
# HP DHW compressor cycles are not meaningful while the gas boiler produces
# DHW on a hybrid install. dhw_pendulum is the only alert in this class;
# heat-mode boiler activity continues to use _BOILER_SUPPRESSED_ALERTS above.
_BOILER_DHW_SUPPRESSED_ALERTS = frozenset({
    "dhw_pendulum",
})


def evaluate_alerts(
    binary_states: Mapping[str, bool],
    options: Mapping[str, Any] | None,
    now: float,
    last_sent: Mapping[str, float] | None = None,
    *,
    context: Mapping[str, Mapping[str, Any]] | None = None,
    emoji_enabled: bool | None = None,
    language: str | None = None,
    boiler_active: bool = False,
    hp_running: bool = True,
    boiler_dhw_active: bool = False,
    full_model: str = "",
    zone: tzinfo | None = None,
) -> list[AlertSpec]:
    """Return alerts to dispatch now.

    Rules:
      - Only alerts whose triggering binary is True.
      - Same alert_type suppressed within alert_aggregation_minutes.
      - In quiet hours, non-critical alerts are dropped.
      - Per-alert_type context dict fills message templates.
      - Emoji prefix per severity/alert_type unless disabled.
    """
    options = options or {}
    last_sent = last_sent or {}
    context = context or {}
    if emoji_enabled is None:
        emoji_enabled = bool(options.get("notify_emoji_enabled", True))

    # #463: an explicit language wins; otherwise the option (HA language is
    # resolved by the coordinator, which passes it in). Unknown -> English.
    _lang = resolve_language({"notification_language": language} if language else options, None)

    agg_min = _opt_float(options, "alert_aggregation_minutes", DEFAULT_AGG_MIN)
    persistent_enabled = bool(options.get("persistent_enabled", True))

    emitted: dict[str, AlertSpec] = {}
    for bkey, spec in BINARY_ALERT_MAP.items():
        if not binary_states.get(bkey, False):
            continue
        alert_type, severity, _ = spec
        # Defensive: guards future alert_type collisions. PR B made all
        # BINARY_ALERT_MAP alert_types unique, so this is currently dead.
        if alert_type in emitted:  # pragma: no cover
            continue
        # Issue #218 (Block 3C.2): suppress HP-cycle alerts during boiler-only
        if boiler_active and not hp_running and alert_type in _BOILER_SUPPRESSED_ALERTS:
            continue
        # M2 (v1.15.0): DHW-cycle alerts suppressed only during boiler-DHW-only
        if boiler_dhw_active and not hp_running and alert_type in _BOILER_DHW_SUPPRESSED_ALERTS:
            continue
        if not passes_filters(alert_type, severity, options, now, zone=zone):
            continue
        _per_key = f"{ALERT_DEDUP_OPTION_PREFIX}{alert_type}{ALERT_DEDUP_OPTION_SUFFIX}"
        _per_type_default = ALERT_DEDUP_DEFAULTS.get(alert_type, agg_min)
        _per_min = _opt_float(options, _per_key, _per_type_default)
        prev = last_sent.get(alert_type)
        if isinstance(prev, (int, float)) and 0 <= now - float(prev) < _per_min * 60.0:
            # #423: once per aggregation window, not on every tick
            if _SUPPRESS_LOGGED.get(alert_type) != prev:
                _SUPPRESS_LOGGED[alert_type] = float(prev)
                _LOGGER.debug(
                    "aggregation window (%s, %s min): suppressing %s",
                    _per_key, _per_min, alert_type,
                )
            continue
        notif_id = NOTIF_ID_BY_TYPE.get(alert_type, f"daikin_cycle_ml_{alert_type}")
        ctx = context.get(alert_type) if context else None
        texts = {
            lang: build_rich_alert(
                bkey, severity, ctx or {},
                language=lang, emoji_enabled=emoji_enabled,
                full_model=full_model, zone=zone,
            )
            for lang in ALERT_TITLES
        }
        emitted[alert_type] = AlertSpec(
            alert_type=alert_type,
            severity=severity,
            message=texts[_lang],
            notif_id=notif_id,
            dedupe_key=alert_type,
            persistent=persistent_enabled,
            texts=texts,
        )

    return list(emitted.values())


def build_status_message(
    snapshot: Mapping[str, Any],
    context: Mapping[str, Any] | None = None,
    emoji_enabled: bool = True,
    language: str | None = None,
    full_model: str = "",
    zone: tzinfo | None = None,
) -> str:
    """Rich sectioned status report (Batch 37)."""
    lang = language or (context.get('language') if context else None) or 'en'
    return build_status_report(
        snapshot, language=lang, emoji_enabled=bool(emoji_enabled),
        full_model=full_model, zone=zone,
    )


def build_stooklijn_message(
    cache: Mapping[str, Any],
    language: str | None = None,
    emoji_enabled: bool = True,
    full_model: str = "",
    zone: tzinfo | None = None,
) -> str:
    """Bilingual stooklijn report (Batch 37)."""
    return build_stooklijn_report(
        cache, language=(language or 'en'), emoji_enabled=bool(emoji_enabled),
        full_model=full_model, zone=zone,
    )


def build_cop_low_message(
    cop: float,
    samples: int,
    language: str | None = None,
    emoji_enabled: bool = True,
    full_model: str = "",
    zone: tzinfo | None = None,
) -> str:
    """Bilingual low-COP report (Batch 37)."""
    return build_cop_low_report(
        cop, samples, language=(language or 'en'), emoji_enabled=bool(emoji_enabled),
        full_model=full_model, zone=zone,
    )

async def async_send_notification(
    hass: Any, target: str, message: str
) -> bool:
    """Send to a notify target. Entity first, legacy fallback."""
    if not isinstance(target, str) or "." not in target:
        return False
    _domain, _name = target.split(".", 1)
    if not _name:
        return False
    try:
        _state = hass.states.get(target)
    except Exception:
        _state = None
    if _state is not None:
        try:
            await hass.services.async_call(
                "notify", "send_message",
                {"message": message},
                target={"entity_id": target},
                blocking=False,
            )
            return True
        except Exception:
            return False
    try:
        _svcs = hass.services.async_services()
        if isinstance(_svcs, dict):
            _notify_svcs = _svcs.get("notify") or {}
            if _name in _notify_svcs:
                await hass.services.async_call(
                    "notify", _name, {"message": message},
                    blocking=False,
                )
                return True
    except Exception:
        _LOGGER.debug("notify entity path failed", exc_info=True)
    if _domain != "notify":
        _LOGGER.warning(
            "Refused non-notify target %s", target
        )
        return False
    return False
