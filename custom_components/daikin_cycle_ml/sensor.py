"""Sensor platform for Daikin Cycle ML (Batch 31c).

9 container sensors. Detail values exposed as attributes.
Example:
    sensor.daikin_cycle_ml_last_cycle         = 85       (quality_score)
    state_attr(..., "mode")                    = "heating"
    state_attr(..., "cluster")                 = "normal"
    state_attr(..., "thermal_kw_avg")          = 3.48
"""
from __future__ import annotations

from .model_metadata import effective_supply_phases

import contextlib
import json
import logging
import math
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import ExtraStoredData, RestoreEntity

from .blueprint_support import automation_attrs
from .defrost_learning_view import plan_attributes
from .const import (
    ATTR_IU_OPERATION_MODE,
    ATTR_OPERATION_MODE,
    DEFAULT_GOOD_DT_K,
    DOMAIN,
    UPDATE_INTERVAL_SECONDS,
)
from .const import buh_step_kw_for_model as _buh_step_kw_for_model, configured_buh_kw
from .control import control_summary, dhw_changes
from .coordinator import DaikinCycleMLConfigEntry, DaikinCycleMLCoordinator, DataSnapshot
from .espaltherma_power_limit import power_limit_observation
from .engine import energy_totals as et
from .engine.alert_texts import resolve_language as _resolve_language
from .engine.attribute_compat import build_compat_view as _build_compat_view
from .engine.cycle_detector import classify_mode
from .engine.quality_scorer import LEGACY_QUALITY_VERSION, MIXED_QUALITY_VERSION, quality_version
from .engine.runtime_source import (
    compressor_starts_today,
    daily_attrs,
    defrost_count_today,
    native_today_is_daily,
    read_native_buh_minutes,
    read_native_compressor_minutes,
    read_native_compressor_starts,
    read_native_defrost_count,
    read_native_hourly_starts,
)  # v1.22.8
from .engine.thermal import (
    compute_thermal_power_live as _compute_thermal_power_live,
)
from .engine.thermal import (
    dt_from_attrs as _dt_from_attrs,
)
from .engine.thermal import (
    dt_signed_from_attrs as _dt_signed_from_attrs,
)
from .engine.thermal import (
    flow_from_attrs as _flow_from_attrs,
)
from .engine.thermal import (
    flow_reversed as _flow_reversed,
)
from .engine.thermal import live_temps_from_view as _live_temps_from_view
from .engine.thermal import (
    rps_from_attrs as _rps_from_attrs,
)
from .engine.thermal import (
    safe_float as _safe_float,
)
from .engine.timer_health import is_stale
from .entity import DaikinCycleMLEntity, async_remove_stale_entities
from .ha_clock import ha_timezone
from .storage.store import _is_transient_int
from .engine.cycle_events import SPLIT_GAP_S, continues
from .const import MAX_CYCLE_DURATION_S
from .temperature_sensor import read_configured_temperature_c

_ALERTS_ATTR_MAX_ITEMS = 10
_ALERTS_ATTR_BYTE_LIMIT = 14 * 1024  # 14 KB safety margin under HA's 16384
_ALERT_TEXTS_BYTE_LIMIT = 48 * 1024  # #1579: texts per language, live state only (not recorded)

PARALLEL_UPDATES = 0  # read-only platform, HA serializes updates


_LOGGER = logging.getLogger(__name__)


def _now() -> float:
    return time.time()




def _avg(values: list[Any]) -> float | None:
    xs = [v for v in (_safe_float(x) for x in values) if v is not None]
    return sum(xs) / len(xs) if xs else None


def _max_or_none(values: list[Any]) -> float | None:
    xs = [v for v in (_safe_float(x) for x in values) if v is not None]
    return max(xs) if xs else None


def _min_or_none(values: list[Any]) -> float | None:
    xs = [v for v in (_safe_float(x) for x in values) if v is not None]
    return min(xs) if xs else None


def _ratio(num: float, denom: float) -> float | None:
    try:
        if denom <= 0:
            return None
        return round(100.0 * num / denom, 2)
    except (TypeError, ValueError):
        return None










def _value_cop_normalized_a7w35(
    s: DataSnapshot, c: DaikinCycleMLCoordinator
) -> float | None:
    """C3a: Carnot-normalized COP at reference A7/W35."""
    if getattr(s, "state", "running") != "running":
        return None
    return s.cop_normalized_a7w35


def _value_hp_specs(
    s: DataSnapshot, c: DaikinCycleMLCoordinator
) -> str | None:
    """C3a: configured heat pump model key (specs sensor)."""
    return s.datasheet_model


def _target_dt_k(c: DaikinCycleMLCoordinator | None) -> float:
    opts = getattr(c, "options", None)
    raw = opts.get("good_dt_threshold_k") if isinstance(opts, dict) else None
    val = _safe_float_text(raw) if isinstance(raw, str) else raw
    if isinstance(val, (int, float)) and not isinstance(val, bool) and 2.0 <= val <= 15.0:
        return float(val)
    return DEFAULT_GOOD_DT_K


def _attrs_hp_specs(
    s: DataSnapshot, c: DaikinCycleMLCoordinator
) -> dict[str, Any]:
    """C3a: full datasheet of the configured model (static specs)."""
    ds = s.datasheet
    # #492: the ΔT target set in the integration (good_dt_threshold_k), so
    # the efficiency card judges flow and ΔT against the same value
    target_dt = _target_dt_k(c)
    if not ds:
        return {
            "configured": False,
            "model": s.datasheet_model,
            "reason": "no datasheet for this model",
            "target_dt_k": target_dt,
        }
    installer = dict(getattr(c, "installer_settings", None) or {})
    return {
        "configured": True,
        "target_dt_k": target_dt,
        # #512: the ΔT the installer set on the unit ([9-09]), read by the
        # P1/P2 bridge, shown next to the integration's own target
        "installer_target_dt_k": installer.get("target_dt"),
        "installer_settings": installer,
        "model": ds.get("model"),
        "source": ds.get("source"),
        "family": ds.get("family"),
        "kw": ds.get("kw"),
        "lwt_min": ds.get("lwt_min"),
        "lwt_max": ds.get("lwt_max"),
        "outdoor_min_c": ds.get("outdoor_min_c"),
        "outdoor_max_c": ds.get("outdoor_max_c"),
        "nom_cop": ds.get("nom_cop"),
        "scop_w35": ds.get("scop_w35"),
        "scop_w55": ds.get("scop_w55"),
        "refrigerant": ds.get("refrigerant"),
        "gwp": ds.get("gwp"),
        "charge_kg": ds.get("charge_kg"),
        "buh_above_c": ds.get("buh_above_c"),
        "defrost_below_c": ds.get("defrost_below_c"),
        "off_above_c": ds.get("off_above_c"),
        "points": list(ds.get("points") or []),
        "datasheet_sources": (
            dict(c.datasheet_sources) if c is not None else {}
        ),
        # #467: model profile (user values per value) + learned compressor range
        "rps_min": ds.get("rps_min"),
        "rps_max": ds.get("rps_max"),
        "value_sources": dict(ds.get("value_sources") or {}),
        "hmax_basis": ds.get("hmax_basis"),
        # #478: product-table maximum at A7/W35 and maximum power input
        # (Daikin), the A7/W35 anchor of the maximum-heat estimate
        "hc_max_a7": ds.get("hc_max_a7"),
        "max_input_kw": ds.get("max_input_kw"),
        "hmax_anchor": ds.get("hmax_anchor"),
        "profile": dict(ds.get("profile") or {}),
        "rps_learned": dict(getattr(c, "rps_learned", None) or {}) if c is not None else {},
        # #473: maximum heat learned per band, with sample counts
        "hmax_learned": dict(getattr(c, "hmax_learned", None) or {}) if c is not None else {},
    }


def _attrs_cop_normalized_a7w35(
    s: DataSnapshot, c: DaikinCycleMLCoordinator
) -> dict[str, Any]:
    """Attributes for cop_normalized_a7w35 sensor (C3a)."""
    ds = s.datasheet or {}
    ref_cop = next(
        (pt.get("cop") for pt in (ds.get("points") or [])
         if pt.get("label") == "A7/W35"),
        None,
    )
    return {
        "model": s.datasheet_model,
        "family": ds.get("family"),
        "kw": ds.get("kw"),
        "lwt_min": ds.get("lwt_min"),
        "lwt_max": ds.get("lwt_max"),
        "nom_cop": ds.get("nom_cop"),
        "scop_w35": ds.get("scop_w35"),
        "scop_w55": ds.get("scop_w55"),
        "ref_cop_a7w35": ref_cop,
        "source": ds.get("source"),
        "cop_normalized_a7w35": s.cop_normalized_a7w35,
        "cop_measured": s.cop,
    }


def _hl_value(c: DaikinCycleMLCoordinator, key: str) -> Any:
    """#495: a heat-loss value, only once the fit passed its gate."""
    res = getattr(c, "heat_loss", None) or {}
    return res.get(key) if res.get("published") else None


def _attrs_peak_load(c: DaikinCycleMLCoordinator) -> dict[str, Any]:
    """#495 PR 5: the peak load, the installer comparison and the home profile."""
    res = getattr(c, "heat_loss", None) or {}
    out = dict(res.get("peak") or {})
    inst = res.get("installer") or {}
    out.update({"installer_calc_w": inst.get("calc_w"), "installer_diff_pct": inst.get("diff_pct")})
    out["profile"] = res.get("profile")
    return out


def _attrs_heat_loss(s: DataSnapshot, c: DaikinCycleMLCoordinator) -> dict[str, Any]:
    res = getattr(c, "heat_loss", None) or {}
    keys = ("published", "reason", "scatter", "sigma_w_k", "gains_w", "solar_w", "r2", "balance_point_c",
            "t_in_mean", "t_out_range", "valid_days", "reconstructed_days", "rejected", "method", "points",
            "ua_night_w_k", "nights", "turnover_c", "pmin", "turnover_advice")
    out = {k: res.get(k) for k in keys}
    # #571: a fit of a few days can come out negative (-43.7 W/K, r2 0.03):
    # a heat loss is never below zero, so no learning value is shown then
    ua = res.get("ua_w_k")
    out["ua_w_k_learning"] = None if res.get("published") or not (isinstance(ua, (int, float)) and ua > 0) else ua
    return out


def _attrs_degree_days(s: DataSnapshot, c: DaikinCycleMLCoordinator) -> dict[str, Any]:
    """#495: every scheme today, yesterday and the season (degree days)."""
    d = getattr(c, "degree_days", None) or {}
    return {
        "scheme": d.get("scheme"), "today_all": d.get("today_all"),
        "outdoor_mean_today": d.get("outdoor_mean_today"), "yesterday": d.get("yesterday"),
        "season_dd": (d.get("season") or {}).get("dd"), "season_since": d.get("season_since"),
    }


def _attrs_heat_per_dd(s: DataSnapshot, c: DaikinCycleMLCoordinator) -> dict[str, Any]:
    """#495: heating kWh per degree day over 7 / 30 days and the season."""
    d = getattr(c, "degree_days", None) or {}
    return {"scheme": d.get("scheme"), **{k: d.get(k) for k in ("week", "month", "season", "last_season")}}


def _value_cop_vs_datasheet_pct(
    s: DataSnapshot, c: DaikinCycleMLCoordinator
) -> float | None:
    """C3a: live COP deviation (%) vs the datasheet at the live point (#175).

    #515: space heating only. The datasheet points are space-heating points;
    hot water compared with them read -48 % "critical" on a sound unit."""
    if getattr(s, "state", "running") != "running":
        return None
    return _ds_pct_space_heating(s)


def _ds_pct_space_heating(s: DataSnapshot) -> float | None:
    if str(getattr(s, "mode", "heating") or "heating") not in ("heating", "unknown"):
        return None
    return s.cop_vs_datasheet_pct


def _attrs_cop_vs_datasheet_pct(
    s: DataSnapshot, c: DaikinCycleMLCoordinator
) -> dict[str, Any]:
    """Attributes for cop_vs_datasheet_pct sensor (C3a)."""
    ds = s.datasheet or {}
    ref_cop = next(
        (pt.get("cop") for pt in (ds.get("points") or [])
         if pt.get("label") == "A7/W35"),
        None,
    )
    pct = _ds_pct_space_heating(s)
    ref = getattr(s, "cop_datasheet_ref", None) or {}
    not_judged = ref.get("not_judged")
    if pct is None:
        band = None
    elif not_judged and pct < 0:
        # #569: below the datasheet on an estimate or at low output is shown,
        # not judged ("power_estimated" / "low_output")
        band = str(not_judged)
    elif pct >= 0:
        band = "on_spec"
    elif pct >= -20:
        band = "below_spec"
    else:
        band = "critical"
    return {
        "model": s.datasheet_model,
        "ref_cop_a7w35": ref_cop,
        "cop_normalized_a7w35": s.cop_normalized_a7w35,
        # #175: datasheet COP expected at the live outdoor / water point
        "cop_datasheet_live": ref.get("cop_datasheet_live"),
        "reference_point": ref.get("reference_point"),
        "reference_distance_k": ref.get("reference_distance_k"),
        "reference_lwt_c": ref.get("lwt_ref"),
        "defrost_dip": ref.get("defrost_dip"),
        "not_judged": not_judged,
        # #569: no power meter and no COP sensor: the COP's electricity is
        # ESPAltherma's estimate (stable, also between runs, for the cards)
        "power_estimated": not (getattr(c, "power_sensor", None)
                                or getattr(c, "cop_sensor_entity", None)),
        "cop_measured": s.cop,
        "deviation_pct": pct,
        "band": band,
    }


def _value_thermal_power_live(
    s: DataSnapshot, c: DaikinCycleMLCoordinator
) -> float | None:
    if getattr(s, "report_hold", None) in ("reports_out_of_window", "mixed_reports", "missing_reports", "missing_source"):
        return s.display_balance.get("heat_pump_kw")
    if getattr(s, "state", "running") != "running":
        return 0.0
    kw, _ = _compute_thermal_power_live(
        power_w=s.power_w,
        cop=s.cop,
        flow_lmin=_flow_from_attrs(s.attrs),
        dt_k=_dt_from_attrs(s.attrs),
        rps=_rps_from_attrs(s.attrs),
        mode=s.mode,
        reversed_flow=_flow_reversed(s.attrs, s.mode),
    )
    return kw


def _attrs_thermal_power_live(
    s: DataSnapshot, c: DaikinCycleMLCoordinator
) -> dict[str, Any]:
    meter = getattr(s, "split_power_display", None)
    meter_wire = {"split_power": meter.payload()} if meter is not None else {}
    if getattr(s, "report_hold", None) in ("reports_out_of_window", "mixed_reports", "missing_reports", "missing_source"):
        raw_inputs = {}
        if s.report_hold == "missing_source" and s.hydraulics_source_unavailable and s.attrs:
            # Preserve the last raw readings for diagnostics only. A held
            # composite cannot produce a qualified heat-arrival observation.
            signed_dt = _dt_signed_from_attrs(s.attrs)
            raw_inputs = {"input_flow_lmin": _flow_from_attrs(s.attrs),
                          "input_dt_signed_k": signed_dt,
                          "input_dt_k": abs(signed_dt) if signed_dt is not None else None,
                          "input_rps": _rps_from_attrs(s.attrs)}
        return {"calculation_source": s.display_balance.get("source", "none"),
                "report_hold": s.report_hold, "heat_arrival_sample": None,
                "display_readings": s.display_readings,
                "hydraulics_source_unavailable": True, **raw_inputs, **meter_wire}
    power_w = s.power_w
    cop = s.cop
    flow_lmin = _flow_from_attrs(s.attrs)
    dt_signed_k = _dt_signed_from_attrs(s.attrs)
    dt_k = abs(dt_signed_k) if dt_signed_k is not None else None
    rps = _rps_from_attrs(s.attrs)
    from .heat_arrival_tracker import heat_sample, paired_entities, sources_fresh  # noqa: PLC0415

    # AUTO may supplement missing values; only use the selected source's mode.
    missing = getattr(s, "missing_attrs", ()) or ()
    input_operation_mode = classify_mode({
        key: s.attrs.get(key)
        for key in (ATTR_IU_OPERATION_MODE, ATTR_OPERATION_MODE)
        if key not in missing
    })
    _, source = _compute_thermal_power_live(
        power_w=power_w, cop=cop, flow_lmin=flow_lmin,
        dt_k=dt_k, rps=rps,
        mode=s.mode,
        reversed_flow=_flow_reversed(s.attrs, s.mode),
    )
    return {
        "input_power_w": power_w if power_w is not None else getattr(s, "electrical_power_w", None),
        "input_power_source": "power_meter" if power_w is not None else getattr(s, "electrical_power_source", None),
        "input_cop": cop,
        **meter_wire,
        "input_flow_lmin": flow_lmin,
        "input_dt_k": dt_k,
        "input_dt_signed_k": dt_signed_k,
        "input_rps": rps,
        "input_operation_mode": input_operation_mode,
        "calculation_source": source,
        "heat_arrival_sample": heat_sample(s, flow=flow_lmin, dt_k=dt_k, rps=rps,
                                           reversed_flow=_flow_reversed(s.attrs, s.mode))
        if paired_entities(c) is not None and sources_fresh(s, getattr(c, "hass", None)) else None,
        **_live_temps(s, c),
        # #623: the last hour of settled heating (Performance card "at its limit")
        "lwt_tracking": _lwt_tracking(c),
        "hydraulic_observation": getattr(s, "hydraulic_observation", {}),
        "hydraulics_assisted": getattr(s, "boiler_active", False) is True,
        "hydraulics_source_unavailable": getattr(s, "hydraulics_source_unavailable", False),
        "hydraulics_frozen_stop_observed": getattr(s, "hydraulics_frozen_stop_observed", False),
        "unavailable_hydraulic_inputs": list(getattr(s, "unavailable_hydraulic_inputs", ())),
    }


def _lwt_tracking(c: DaikinCycleMLCoordinator) -> dict[str, Any] | None:
    fn = getattr(c, "lwt_tracking_now", None)
    out = fn() if callable(fn) else None
    return out if isinstance(out, dict) else None


def _live_temps(s: DataSnapshot, c: DaikinCycleMLCoordinator) -> dict[str, Any]:
    """Live temperatures for the native efficiency card.

    The room temperature of the configured indoor sensor wins over the
    controller's own room sensor.
    """
    temps: dict[str, Any] = dict(
        _live_temps_from_view(_build_compat_view(getattr(s, "attrs", None) or {}))
    )
    hass = getattr(c, "hass", None)
    room = read_configured_temperature_c(hass, getattr(c, "indoor_temp_entity", None))
    if room is not None:
        temps["room_c"] = room
    # the user's own room setpoint, else the controller's RT setpoint, else
    # the home profile's reference indoor temperature (#613); the card says
    # where it comes from and where to set it when there is none
    from .coordinator import resolve_room_setpoint
    sp, src = resolve_room_setpoint(hass, getattr(c, "options", None), temps.get("room_setpoint_c"))
    temps["room_setpoint_c"] = sp
    temps["room_setpoint_source"] = src
    return temps


def _safe_float_text(v: Any) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _avg_off_time(cycles: list[Any]) -> float | None:
    if len(cycles) < 2:
        return None
    sorted_cycles = sorted(cycles, key=lambda c: c.get("end_ts") or 0)
    offs = []
    for i in range(1, len(sorted_cycles)):
        pe = _safe_float(sorted_cycles[i - 1].get("end_ts"))
        cs = _safe_float(sorted_cycles[i].get("start_ts"))
        if pe is not None and cs is not None and cs >= pe:
            offs.append(cs - pe)
    return sum(offs) / len(offs) if offs else None


def _last(c: DaikinCycleMLCoordinator) -> dict[str, Any]:
    return c.store.last_cycle() or {}


def _cluster_label(
    s: DataSnapshot, c: DaikinCycleMLCoordinator
) -> str | None:
    cid = getattr(s, "cluster_id", None)
    if cid is None:
        return None
    try:
        return c.cluster_label(cid) or None
    except Exception:
        return None


# --- attr builders -----------------------------------------------------

def _attrs_cycle_state(s: DataSnapshot, c: DaikinCycleMLCoordinator) -> dict[str, Any]:
    """FEAT-1 configured entities + #574 blueprint support (entity_map,
    controls, automation; the first two stay out of the recorder)."""
    out = _attrs_configured(s, c)
    if out:
        out.update(automation_attrs(s, c))
    return out


def _attrs_configured(s: DataSnapshot, c: DaikinCycleMLCoordinator) -> dict[str, Any]:
    """FEAT-1: expose configured entity_ids for cards/automations.

    Values come live from entry.data + entry.options. OptionsFlowWithReload
    ensures these refresh on every OptionsFlow submit. Only entity_ids,
    model and language are exposed; notify_service is intentionally omitted
    (could leak target names).
    """
    entry = getattr(c, "entry", None)
    if entry is None:
        return {}
    data = dict(entry.data or {})
    opts = dict(entry.options or {})
    return {
        "configured_source_sensor": data.get("source_sensor"),
        "configured_power_sensor": opts.get("power_sensor_entity"),
        "configured_buh_power_sensor": opts.get("buh_power_sensor_entity"),
        "configured_cop_sensor": opts.get("cop_sensor_entity"),
        "configured_indoor_sensor": opts.get("indoor_temp_sensor"),
        "configured_model": data.get("model"),
        "configured_language": _alert_language(opts, c),
        "configured_entry_id": entry.entry_id,
    }


def _attrs_current_cycle(s: DataSnapshot, c: DaikinCycleMLCoordinator) -> dict[str, Any]:
    running = s.state == "running"
    dur_min = None
    if running and s.cycle_start_ts > 0:
        dur_min = round(max(0.0, _now() - s.cycle_start_ts) / 60.0, 2)
    return {
        "duration_min": dur_min,
        "dt_k": _dt_from_attrs(s.attrs) if running else None,
        "rps": _rps_from_attrs(s.attrs) if getattr(s, "state", "running") == "running" else 0,
        "started_at": s.cycle_start_ts or None,
    }


def _attrs_alerts_today(
    s: DataSnapshot, c: DaikinCycleMLCoordinator,
) -> dict[str, Any]:
    """Alerts list for today, size-capped to fit HA Recorder 16KB limit.

    v1.22.10: busy days (27 alerts, 24.3KB) exceeded HA's 16384-byte
    Recorder cap -> HA silently dropped all attributes from history.
    Keep aggregates; progressively truncate the alerts list only when
    the serialized payload exceeds _ALERTS_ATTR_BYTE_LIMIT.
    Full history remains in SQLite and via services.get_alerts.
    """
    data = s.alerts_today or {}
    alerts = [{k: v for k, v in a.items() if k != "texts"} for a in data.get("alerts") or []]
    texts = [a.get("texts") for a in data.get("alerts") or []]
    total_alerts = len(alerts)

    def _with_texts(first: int, out: dict[str, Any]) -> dict[str, Any]:
        """Add the text per language, newest alert first, while it fits."""
        room = _ALERT_TEXTS_BYTE_LIMIT
        for alert, own in zip(out["alerts"], texts[first:], strict=False):
            room -= len(json.dumps(own)) if own else 0
            if room < 0:
                break
            if own:
                alert["texts"] = own
        return out

    def _build(alerts_list: list[dict[str, Any]]) -> dict[str, Any]:
        shown = len(alerts_list)
        return {
            "since": data.get("since"),
            "total": data.get("total", 0),
            "by_type": data.get("by_type", {}),
            "by_severity": data.get("by_severity", {}),
            "alerts": alerts_list,
            "alerts_shown": shown,
            "alerts_total": total_alerts,
            "truncated": (
                data.get("truncated", False) or shown < total_alerts
            ),
        }

    def _size(d: dict[str, Any]) -> int:
        return len(json.dumps(d, separators=(",", ":")))

    # Branch 1: full list fits
    out = _build(alerts)
    if _size(out) <= _ALERTS_ATTR_BYTE_LIMIT:
        return _with_texts(0, out)

    # Branch 2: cap to last N items
    capped = _build(alerts[-_ALERTS_ATTR_MAX_ITEMS:])
    if _size(capped) <= _ALERTS_ATTR_BYTE_LIMIT:
        capped["truncated_reason"] = "attr_size_limit"
        return _with_texts(max(0, total_alerts - _ALERTS_ATTR_MAX_ITEMS), capped)

    # Branch 3: even N items too big -> drop list (aggregates preserved)
    out = _build([])
    out["truncated_reason"] = "attr_size_limit"
    return out


def _round_min(seconds: Any) -> float | None:
    v = _safe_float(seconds)
    return round(v / 60.0, 1) if v is not None else None


def _attrs_last_cycle(s: DataSnapshot, c: DaikinCycleMLCoordinator) -> dict[str, Any]:
    r = _last(c)
    dur = _safe_float(r.get("duration_s"))
    return {
        "duration_min": round(dur / 60.0, 2) if dur is not None else None,
        "mode": r.get("mode"),
        "dt_max_k": _safe_float(r.get("dT_max")),
        "dt_avg_k": _safe_float(r.get("dT_avg")),
        "rps_max": _safe_float(r.get("rps_max")),
        "rps_avg": _safe_float(r.get("rps_avg")),
        "outdoor_temp": _safe_float(r.get("outdoor_temp")),
        "buh_used": bool(r.get("buh_used")),
        "defrost_used": bool(r.get("defrost_used")),
        # #421: what the quality score lost, per criterion
        "buh_min": _round_min(r.get("buh_s")),
        "defrost_min": _round_min(r.get("defrost_s")),
        "quality_penalties": (
            dict(r["quality_penalties"])
            if isinstance(r.get("quality_penalties"), dict) else None
        ),
        "start_ts": _safe_float(r.get("start_ts")),
        "end_ts": _safe_float(r.get("end_ts")),
        "cluster": _cluster_label(s, c),
        "thermal_kw_avg": _safe_float(r.get("thermal_kw_avg")),
    }


def _attrs_today(s: DataSnapshot, c: DaikinCycleMLCoordinator) -> dict[str, Any]:
    cycles = c.store.cycles_today(_now())
    short_runs = c.store.get("short_runs_today", 0)
    # #605: stored flags may be "0"/"1" strings (a "0" is truthy)
    transient = [cy for cy in cycles if _is_transient_int(cy.get("is_transient"))]
    non_transient = [cy for cy in cycles if not _is_transient_int(cy.get("is_transient"))]
    durations = [cy.get("duration_s") for cy in non_transient]   # #1875: a pulse is no run
    avg_dur = _avg(durations)
    avg_off = _avg_off_time(cycles)
    max_dur = _max_or_none(durations)
    min_dur = _min_or_none(durations)
    return {
        "cycles_last_hour": c.store.cycles_in_window(_now(), 3600),
        "short_runs": short_runs,
        "short_offs": c.store.get("short_offs_today", 0),
        "short_ratio_pct": _ratio(short_runs, len(cycles)),
        "transient_cycles_today": len(transient),
        "non_transient_cycles_today": len(non_transient),
        "transient_ratio_pct": _ratio(len(transient), len(cycles)),
        "avg_duration_min": round(avg_dur / 60.0, 2) if avg_dur else None,
        "avg_off_time_min": round(avg_off / 60.0, 2) if avg_off else None,
        "longest_cycle_min": round(max_dur / 60.0, 2) if max_dur else None,
        "shortest_cycle_min": round(min_dur / 60.0, 2) if min_dur else None,
    }


def _compute_quality_today(
    s: DataSnapshot, c: DaikinCycleMLCoordinator
) -> float | None:
    """Average of closed cycle scores + live score for open cycle (#316)."""
    # #1574: a pulse around a mode change is no run (the day table skips it too)
    closed = [cy for cy in c.store.cycles_today(_now())
              if cy.get("quality_score") is not None and not _is_transient_int(cy.get("is_transient"))]
    versions = (cy.get("quality_version", LEGACY_QUALITY_VERSION) for cy in closed)
    if quality_version(versions) == MIXED_QUALITY_VERSION:
        return None
    # The low-ΔT rule change only affects completed cycles.
    live = getattr(s, "quality_live", None)
    if live is None:
        live = getattr(s, "display_quality", None)
    scores = [cy["quality_score"] for cy in closed]
    if live is not None:
        scores.append(live)
    return _avg(scores)


def _attrs_quality_today(s: DataSnapshot, c: DaikinCycleMLCoordinator) -> dict[str, Any]:
    good = c.store.get("good_cycles_today", 0)
    bad = c.store.get("bad_cycles_today", 0)
    return {
        "good_cycles": good,
        "bad_cycles": bad,
        "good_ratio_pct": _ratio(good, good + bad),
        "live_score": getattr(s, "quality_live", None),
        "last_confirmed_score": getattr(s, "display_quality", None),
        "quality_as_of": getattr(s, "quality_as_of", None),
        "is_cycle_open": getattr(c.detector, "state", "idle") == "running",
        "live_cycle_duration_s": getattr(s, "quality_live_duration_s", None),
    }


def _attrs_source_health(s: DataSnapshot, c: DaikinCycleMLCoordinator) -> dict[str, Any]:
    stale = False
    if s.last_success_ts > 0:
        stale = is_stale(
            s.last_success_ts, _now(),
            2.0 * UPDATE_INTERVAL_SECONDS,
        )
    return {
        "report_hold": getattr(s, "report_hold", None),
        "missing_attrs_count": len(s.missing_attrs),
        "missing_attrs_list": list(s.missing_attrs),
        "last_sample_age_s": (
            round(max(0.0, _now() - s.last_sample_ts), 2)
            if s.last_sample_ts > 0 else None
        ),
        "coordinator_errors": s.errors_total,
        "is_stale": stale,
    }


def _value_learned(s: DataSnapshot, c: DaikinCycleMLCoordinator) -> int | None:
    """#423: the short-run threshold in use (learned, floored at half the
    configured value, or the configured value). The raw learned value is
    the attribute ``short_run_learned_min``; showing it as the state (2
    while 10 was used) was confusing on a card."""
    try:
        value: int | None = c._effective_threshold(
            "short_run_threshold_min",
            int(c.options.get("short_run_threshold_min", 20)),
        )
        return value
    except Exception:
        return None


def _attrs_learned(s: DataSnapshot, c: DaikinCycleMLCoordinator) -> dict[str, Any]:
    try:
        good_off = c.adaptive.learn_good_off_min(c._resolve_adaptive_mode())
    except Exception:
        good_off = None
    try:
        target_cpd = c.adaptive.learn_target_cycles_per_day()
    except Exception:
        target_cpd = None
    try:
        # #408 A: the threshold actually used (learned, bounded at half
        # of the configured short-run threshold).
        short_eff: int | None = c._effective_threshold(
            "short_run_threshold_min",
            int(c.options.get("short_run_threshold_min", 20)),
        )
    except Exception:
        short_eff = None
    try:
        short_learned = c.adaptive.learn_short_run_min(c._resolve_adaptive_mode())
    except Exception:
        short_learned = None
    return {
        "short_run_learned_min": short_learned,
        "good_off_min": good_off,
        "target_cycles_per_day": target_cpd,
        "adaptive_enabled": bool(c.options.get("adaptive_thresholds_enabled", False)),
        "short_run_effective_min": short_eff,
    }


def _attrs_cop_today(s: DataSnapshot, c: DaikinCycleMLCoordinator) -> dict[str, Any]:
    data = s.cop_today or {}
    return {
        "samples_today": data.get("samples_today"),
        "cop_min": data.get("cop_min"),
        "cop_max": data.get("cop_max"),
        "baseline_cop_verlies_pct": data.get("baseline_cop_verlies_pct"),
    }


def _attrs_cop_combined_today(s: DataSnapshot, c: DaikinCycleMLCoordinator) -> dict[str, Any]:
    data = s.cop_combined_today or {}
    return {
        "samples_today": data.get("samples_today"),
        "cop_min": data.get("cop_min"),
        "cop_max": data.get("cop_max"),
        "baseline_cop_verlies_pct": data.get("baseline_cop_verlies_pct"),
    }


def _attrs_spf_state(s: DataSnapshot, c: DaikinCycleMLCoordinator) -> dict[str, Any]:
    data = s.spf_state or {}
    return {
        "season_start_month": data.get("season_start_month"),
        "spf_season_n": data.get("spf_season_n"),
        "spf_ytd": data.get("spf_ytd"),
        "spf_ytd_n": data.get("spf_ytd_n"),
        "scop_365d": data.get("scop_365d"),
        "scop_365d_n": data.get("scop_365d_n"),
        "updated_ts": data.get("updated_ts"),
    }


def _cop_hourly_heating_mean(
    period: str,
) -> Callable[[DataSnapshot, DaikinCycleMLCoordinator], Any]:
    """Return value_fn: heating cop_mean for a period label."""
    def _fn(s: DataSnapshot, c: DaikinCycleMLCoordinator) -> Any:
        data = getattr(s, f"cop_hourly_{period}", None) or {}
        hm = (data.get("by_mode") or {}).get("heating") or {}
        return hm.get("cop_mean")
    return _fn


def _cop_hourly_mode_mean(
    mode: str, period: str,
) -> Callable[[DataSnapshot, DaikinCycleMLCoordinator], Any]:
    """Return value_fn: cop_mean for a specific mode + period (C1a)."""
    def _fn(s: DataSnapshot, c: DaikinCycleMLCoordinator) -> Any:
        data = getattr(s, f"cop_hourly_{period}", None) or {}
        bm = (data.get("by_mode") or {}).get(mode) or {}
        return bm.get("cop_mean")
    return _fn


def _attrs_cop_hourly(
    period: str,
) -> Callable[[DataSnapshot, DaikinCycleMLCoordinator], dict[str, Any]]:
    """Return attr_fn: full period breakdown."""
    def _fn(s: DataSnapshot, c: DaikinCycleMLCoordinator) -> dict[str, Any]:
        data = getattr(s, f"cop_hourly_{period}", None) or {}
        return {
            "period": period,
            "n_hours": data.get("n_hours"),
            "n_samples": data.get("n_samples"),
            "cop_p10": data.get("cop_p10"),
            "cop_p90": data.get("cop_p90"),
            "cop_min": data.get("cop_min"),
            "cop_max": data.get("cop_max"),
            # #515: samples taken before the mode was known (startup) count in
            # the totals above but are not a mode of their own
            "by_mode": {
                m: v for m, v in (data.get("by_mode") or {}).items() if m != "unknown"
            },
        }
    return _fn


def _attrs_cop_hourly_mode(
    mode: str, period: str,
) -> Callable[[DataSnapshot, DaikinCycleMLCoordinator], dict[str, Any]]:
    """Return attr_fn: mode-specific COP breakdown (C1a)."""
    def _fn(s: DataSnapshot, c: DaikinCycleMLCoordinator) -> dict[str, Any]:
        data = getattr(s, f"cop_hourly_{period}", None) or {}
        bm = (data.get("by_mode") or {}).get(mode) or {}
        return {
            "period": period, "mode": mode,
            "n_hours": bm.get("n_hours"),
            "n_samples": bm.get("n_samples"),
            "cop_mean": bm.get("cop_mean"),
            "cop_p10": bm.get("cop_p10"),
            "cop_p90": bm.get("cop_p90"),
            "cop_min": bm.get("cop_min"),
            "cop_max": bm.get("cop_max"),
            # #515: no other modes on a mode's own sensor (cop_mean_* has them)
        }
    return _fn

def _attrs_cop_curve_recent(
    s: DataSnapshot, c: DaikinCycleMLCoordinator,
) -> dict[str, Any]:
    data = s.cop_curve_recent or {}
    return {
        "window_hours": data.get("window_hours"),
        "n_points": data.get("n_points"),
        "modes_present": data.get("modes_present") or [],
        "updated_ts": data.get("updated_ts"),
        "points": data.get("points") or [],
    }

def _state_label(state: str, step_c: int, lang: str) -> str:
    """Localized state label (B11/B13)."""
    from .const import (
        STOOKLIJN_STATE_LABEL_DE,
        STOOKLIJN_STATE_LABEL_EN,
        STOOKLIJN_STATE_LABEL_FR,
        STOOKLIJN_STATE_LABEL_IT,
        STOOKLIJN_STATE_LABEL_NL,
        STOOKLIJN_STATE_LABEL_PL,
    )
    tbl = {
        'nl': STOOKLIJN_STATE_LABEL_NL, 'fr': STOOKLIJN_STATE_LABEL_FR, 'it': STOOKLIJN_STATE_LABEL_IT,
        'de': STOOKLIJN_STATE_LABEL_DE, 'pl': STOOKLIJN_STATE_LABEL_PL,
    }.get(lang, STOOKLIJN_STATE_LABEL_EN)
    tmpl = tbl.get(state) or state
    try:
        return str(tmpl).format(step=step_c)
    except (KeyError, IndexError, ValueError):
        return str(tmpl)


def _alert_language(options: Any, c: Any) -> str:
    """#463: notification language, English unless chosen ("auto" = HA language)."""
    ha_lang = getattr(getattr(getattr(c, "hass", None), "config", None), "language", None)
    return _resolve_language(
        options if isinstance(options, dict) else None,
        ha_lang if isinstance(ha_lang, str) else None,
    )


def _attrs_stooklijn(s: DataSnapshot, c: DaikinCycleMLCoordinator) -> dict[str, Any]:
    from .curve_advice import live_advice, presented
    data = s.stooklijn_advies or {}
    _lang = 'en'
    with contextlib.suppress(Exception):
        _lang = _alert_language(c.options, c)
    _state = str(data.get('state', 'unknown'))
    _step = int(data.get('step_c') or 0)
    return {
        'state_label': _state_label(_state, _step, _lang),
        'step_c': _step,
        'delta_c': data.get('delta_c'),
        'huidige_setpoint': data.get('setpoint_lwt'),
        'doel_setpoint': data.get('doel_setpoint'),
        'tracking_error': data.get('tracking_error'),
        # #623: why the tracking was not judged (collecting, rising, target_raised, held_back)
        'tracking_hold': data.get('tracking_hold'),
        # #623: the time frame behind it (settled minutes, mean gap, speed)
        'tracking_window': data.get('tracking_window'),
        # #623: the room mean the advice read (None minutes: one live reading)
        'room_window': data.get('room_window'),
        'room_target_c': data.get('room_target_c'),
        'room_target_source': data.get('room_target_source'),
        'comfort_cap': data.get('comfort_cap'),
        "optimale_lwt": data.get("optimale_lwt"),
        "reason": data.get("reason", ""),
        "huidige_lwt": data.get("huidige_lwt"),
        "besparing_cop_pct": data.get("besparing_cop_pct"),
        "comfort_impact": data.get("comfort_impact"),
        "betrouwbaarheid": data.get("betrouwbaarheid"),
        "bucket": data.get("bucket"),
        "samples": data.get("samples"),
        "buckets": data.get("buckets") or {},
        "offset_delta_c": data.get("offset_delta_c"),
        "slope_delta": data.get("slope_delta"),
        # #582: days the room stayed above the comfort maximum, and whether
        # the flow temperature follows the weather at all
        "overheating": data.get("overheating"),
        "curve_flatness": data.get("curve_flatness"),
        # #660: the whole two-point curve, from the house's own days
        "curve_2pt": presented(getattr(c, "curve_2pt", None), live_advice(s, c, data)),
        # #427: DHW too; the measured data stays (buckets, LWT)
        "suppressed_by": (
            data.get("reason")
            if data.get("reason") in ("buh_active", "dhw_active") else None
        ),
    }


ValueFn = Callable[[DataSnapshot, DaikinCycleMLCoordinator], Any]
AttrFn = Callable[[DataSnapshot, DaikinCycleMLCoordinator], dict[str, Any]]


# #646 §9: the unit of the cost totals is the home's currency
CURRENCY_UNIT = "currency"


def _total(c: Any, key: str) -> float | None:
    return et.state(getattr(c, "energy_totals", None), key)


def _published_hybrid(c: Any) -> dict[str, Any]:
    from .hybrid_cost_tracker import published  # pylint: disable=import-outside-toplevel
    return published(c)


def _right_pct(c: Any) -> float | None:
    """#644 PR 2: the month's right-source share in %, with proven comparable rates."""
    share = (_published_hybrid(c)["periods"].get("month") or {}).get("right_share")
    return round(float(share) * 100, 1) if isinstance(share, (int, float)) else None


def _total_attrs(c: Any, key: str) -> dict[str, Any]:
    acc = getattr(c, "energy_totals", None) or {}
    return {"days": acc.get(f"days_{key}", 0), "first_day": acc.get("first_day"),
            "through": acc.get("through")}


def _balance_view(s: DataSnapshot, c: DaikinCycleMLCoordinator) -> dict[str, Any]:
    if getattr(s, "report_hold", None):
        return getattr(s, "display_balance", {})
    return getattr(c, "thermal_battery", None) or {}


def _unknown_reason(key: str, snap: DataSnapshot, attrs: dict[str, Any]) -> str:
    """Explain missing measurements without substituting a numeric state."""
    if key == "plan":
        return str(attrs.get("reason") or ("no_next_action" if attrs.get("hours") else "collecting"))
    if key == "solar":
        return str(attrs.get("reason") or "no_current_solar_share")
    if key == "savings":
        return str(attrs.get("status") or "collecting")
    if key in ("cop_degradation_status", "cop_degradation_week_pct", "cop_trend_30d"):
        return "insufficient_comparable_history"
    if key in ("cop_normalized_a7w35", "cop_vs_datasheet_pct"):
        return snap.report_hold or ("no_datasheet" if not snap.datasheet else "no_valid_live_comparison")
    if key.startswith(("cop_", "spf_", "scop_")):
        return "no_eligible_samples_in_window"
    if key == "quality_today":
        return snap.report_hold or "no_eligible_cycle_score"
    if key == "building_heat_balance":
        if snap.display_balance.get("heat_pump_kw") is not None:
            return "missing_room_temperature_or_loss_fit"
        return snap.report_hold or "missing_heat_or_loss_inputs"
    if key == "hp_specs":
        return "model_not_configured"
    return str(attrs.get("reason") or snap.report_hold or "insufficient_data")


class DaikinCycleMLSensor(DaikinCycleMLEntity, SensorEntity):
    """Sensor backed by coordinator snapshot + cycle store."""

    def __init__(
        self,
        coordinator: DaikinCycleMLCoordinator,
        key: str,
        name: str,
        value_fn: ValueFn,
        *,
        attr_fn: AttrFn | None = None,
        device_class: SensorDeviceClass | None = None,
        state_class: SensorStateClass | None = None,
        unit: str | None = None,
        entity_category: str | None = None,
    ) -> None:
        super().__init__(coordinator, key, name)
        self._value_fn = value_fn
        self._attr_fn = attr_fn
        if device_class is not None:
            self._attr_device_class = device_class
        if state_class is not None:
            self._attr_state_class = state_class
        if unit is not None:
            self._attr_native_unit_of_measurement = unit
        if entity_category == "diagnostic":
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
        elif entity_category == "config":
            self._attr_entity_category = EntityCategory.CONFIG

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self._key == "control":
            from .native_runtime import ROOM_NIGHT_PROOF_SIGNAL

            self.async_on_remove(async_dispatcher_connect(
                self.hass, ROOM_NIGHT_PROOF_SIGNAL.format(self.coordinator.entry.entry_id), self.async_write_ha_state))

    @property
    def native_value(self) -> Any:
        snap = self.snapshot()
        if snap is None:
            return None
        try:
            value = self._value_fn(snap, self.coordinator)
        except Exception:
            _LOGGER.exception("Sensor %s value_fn failed", self._key)
            return None
        if self._key in ("avoided_cost_total", "heat_cost_total"):
            key = self._key.removesuffix("_total")
            scope = (getattr(self.coordinator, "energy_totals", None) or {}).get("monetary_currency") or {}
            # Recorder must never acquire a numeric state with a denomination
            # assigned from new HA configuration at reload.
            if (scope.get(key) != self._attr_native_unit_of_measurement
                    or scope.get(key) != self.hass.config.currency):
                return None
        if isinstance(value, float):
            return round(value, 2)
        return value

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self._attr_fn is None:
            return None
        snap = self.snapshot()
        if snap is None:
            return None
        try:
            attrs = self._attr_fn(snap, self.coordinator)
            # The control attributes already include this summary's state.
            # Native projection only maps a known "manual" to another known
            # value. Avoid a second full readiness pass just to test for unknown.
            value = (attrs or {}).get("legacy_state") if self._key == "control" else self.native_value
            if value in (None, "unknown") and not (attrs or {}).get("reason_unknown"):
                details = dict(attrs or {})
                details["reason_unknown"] = _unknown_reason(self._key, snap, details)
                return details
            return attrs
        except Exception:
            _LOGGER.exception("Sensor %s attr_fn failed", self._key)
            return None


_DAILY_METER_READERS = {
    "compressor_starts_today": read_native_compressor_starts,
    "defrost_count_today": read_native_defrost_count,
    "runtime_compressor_today": read_native_compressor_minutes,
    "runtime_buh_today": read_native_buh_minutes,
}
_RUNTIME_METERS = frozenset({"runtime_compressor_today", "runtime_buh_today"})


@dataclass(frozen=True, slots=True)
class _DailyMeterRestoreData(ExtraStoredData):
    """Persist the counter authority and last numeric floor for one local day."""

    unique_id: str | None
    day: date
    source: str
    floor: int | None

    def as_dict(self) -> dict[str, Any]:
        return {"unique_id": self.unique_id, "day": self.day.isoformat(),
                "source": self.source, "floor": self.floor}


class DaikinCycleMLDailyMeterSensor(DaikinCycleMLSensor, RestoreEntity):
    """Do not present a source change or same-day decrease as a meter reset."""

    _unrecorded_attributes = frozenset({"defrost_learning"})

    _meter_day: date | None = None
    _meter_source: str | None = None
    _meter_floor: int | None = None
    _meter_reason: str | None = None

    async def async_added_to_hass(self) -> None:
        """Restore today's authority before publishing to Recorder."""
        today = datetime.fromtimestamp(_now(), ha_timezone(self.hass)).date()
        if (stored := await self.async_get_last_extra_data()) is not None:
            data = stored.as_dict()
            if data.get("unique_id") == self.unique_id:
                source, floor = data.get("source"), data.get("floor")
                if data.get("day") == today.isoformat() and source in ("native", "computed"):
                    self._meter_day = today
                    self._meter_source = source
                    if type(floor) is int and floor >= 0:
                        self._meter_floor = floor
                elif self._key == "defrost_count_today" and data.get("native_day") == today.isoformat():
                    self._meter_day = today
                    self._meter_source = "native"
        if self._meter_source is not None and self._meter_floor is None:
            # Legacy defrost snapshots stored only native authority, not its floor.
            # Require confirmed identity and day from extra data before using
            # the last numeric state: an entity ID can be reused by an entry.
            last = await self.async_get_last_state()
            if last is not None and last.last_updated.astimezone(ha_timezone(self.hass)).date() == today:
                last_source = last.attributes.get("source")
                if (last_source in ("native", "computed")
                        and self._meter_source == last_source
                        and last.state.isascii() and last.state.isdecimal()):
                    value = int(last.state)
                    if last_source == "native" or value > 0:
                        self._meter_day = today
                        self._meter_source = last_source
                        self._meter_floor = value
        await super().async_added_to_hass()

    @property
    def extra_restore_state_data(self) -> ExtraStoredData | None:
        if self._meter_day is None or self._meter_source is None:
            return None
        return _DailyMeterRestoreData(self.unique_id, self._meter_day, self._meter_source, self._meter_floor)

    def _native_counter(self, snap: DataSnapshot, now: float, today: date) -> float | None:
        """Never borrow a missing meter from an earlier source snapshot."""
        stamp = snap.last_success_ts
        zone = ha_timezone(getattr(self.coordinator, "hass", None))
        raw = snap.attrs
        if not isinstance(raw, dict) or snap.hydraulics_source_unavailable or (
            stamp > 0 and datetime.fromtimestamp(stamp, zone).date() != today
        ):
            return None
        minutes = (now - _local_midnight(now, self.coordinator)) / 60.0
        return _DAILY_METER_READERS[self._key](daily_attrs(raw, minutes))

    def _computed_counter(self, snap: DataSnapshot) -> int:
        c = self.coordinator
        if self._key == "defrost_count_today":
            return _computed_defrost_count(c)
        if self._key == "compressor_starts_today":
            return len(_starts_today(snap, c))
        if self._key == "runtime_buh_today":
            return _computed_runtime_buh_today_s(c)
        return _computed_runtime_compressor_today_s(snap, c)

    @property
    def native_value(self) -> int | None:
        snap = self.snapshot()
        self._meter_reason = None
        if snap is None:
            return None
        now = _now()
        zone = ha_timezone(getattr(self.coordinator, "hass", None))
        today = datetime.fromtimestamp(now, zone).date()
        if snap.last_sample_ts > 0 and datetime.fromtimestamp(snap.last_sample_ts, zone).date() != today:
            self._meter_reason = "daily_meter_previous_day"
            return None
        if self._meter_day != today:
            self._meter_day, self._meter_source, self._meter_floor = today, None, None
        native = self._native_counter(snap, now, today)
        if self._meter_source is None:
            if native is not None:
                self._meter_source = "native"
            elif self._key != "defrost_count_today" and snap.report_hold in ("partial_source", "missing_source"):
                self._meter_reason = "daily_meter_source_incomplete"
                return None
            else:
                computed = self._computed_counter(snap)
                if computed > 0:
                    self._meter_source = "computed"
                    self._meter_floor = computed
                return max(0, computed)
        if self._meter_source == "native":
            if native is None:
                self._meter_reason = ("native_defrost_counter_missing" if self._key == "defrost_count_today"
                                      else "native_daily_meter_missing")
                return None
            value = int(round(native * 60)) if self._key in _RUNTIME_METERS else int(native)
        else:
            value = self._computed_counter(snap)
        if self._meter_floor is not None and value < self._meter_floor:
            self._meter_reason = ("defrost_counter_regressed" if self._key == "defrost_count_today"
                                  else "daily_meter_regressed")
            return None
        self._meter_floor = value
        return value

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        snap = self.snapshot()
        attrs = super().extra_state_attributes
        if snap is None or attrs is None:
            return attrs
        value = self.native_value
        source = self._meter_source or "computed"
        if self._meter_reason in ("native_defrost_counter_missing", "native_daily_meter_missing"):
            source = "native_missing"
        attrs["source"] = source
        if self._meter_reason is not None:
            attrs["reason_unknown"] = self._meter_reason
        if source != "native":
            if self._key == "runtime_compressor_today":
                derived = _attrs_runtime_compressor_today_s(snap, self.coordinator, allow_native=False)
                for key in ("heating_s", "dhw_s", "cooling_s"):
                    attrs[key] = derived[key]
            if self._key == "runtime_buh_today":
                attrs["total_s"] = value
                if value is None:
                    attrs["defrost_s"] = attrs["outside_defrost_s"] = None
                else:
                    derived = _attrs_runtime_buh_today_s(snap, self.coordinator, allow_native=False)
                    attrs.update({key: derived[key] for key in ("defrost_s", "outside_defrost_s")})
            if source == "native_missing":
                attrs["native_min" if self._key in _RUNTIME_METERS else "native_count"] = None
        elif value is None and self._key == "runtime_buh_today":
            attrs["total_s"] = attrs["defrost_s"] = attrs["outside_defrost_s"] = None
        return attrs


def _value_cop_degradation_status(
    s: DataSnapshot, c: DaikinCycleMLCoordinator
) -> Any:
    if s.cop_degradation_status == "none" and not s.cop_degradation_detail.get("valid"):
        return None
    return s.cop_degradation_status


def _attrs_cop_degradation_status(
    s: DataSnapshot, c: DaikinCycleMLCoordinator
) -> dict[str, Any]:
    d = s.cop_degradation_detail or {}
    return {
        "severity_raw": d.get("severity_raw", "none"),
        "severity_downgraded": d.get("severity_downgraded", False),
        "week_pct": d.get("week_pct"),
        "week_pct_raw": d.get("week_pct_raw"),
        "lwt_shift_detected": d.get("lwt_shift_detected", False),
        "lwt_shift_c": d.get("lwt_shift_c"),
        "threshold_pct": d.get("threshold_pct"),
        "critical_pct": d.get("critical_pct"),
        "valid": d.get("valid", False),
        "updated_ts": d.get("updated_ts"),
    }


def _value_cop_degradation_week_pct(
    s: DataSnapshot, c: DaikinCycleMLCoordinator
) -> Any:
    return s.cop_degradation_week_pct


def _attrs_cop_degradation_week_pct(
    s: DataSnapshot, c: DaikinCycleMLCoordinator
) -> dict[str, Any]:
    d = s.cop_degradation_detail or {}
    return {
        "mode": d.get("mode"),
        "window_days": d.get("window_days"),
        "n_samples_recent": d.get("n_samples_recent"),
        "n_samples_prev": d.get("n_samples_prev"),
        "n_days_recent": d.get("n_days_recent"),
        "n_days_prev": d.get("n_days_prev"),
        "n_matched_samples_recent": d.get("n_matched_samples_recent"),
        "n_matched_samples_prev": d.get("n_matched_samples_prev"),
        "n_matched_days_recent": d.get("n_matched_days_recent"),
        "n_matched_days_prev": d.get("n_matched_days_prev"),
        "matched_exclusion_skew": d.get("matched_exclusion_skew"),
        "n_bins_used": d.get("n_bins_used"),
        "dynamic_min_samples": d.get("dynamic_min_samples"),
        "bins_used": d.get("bins_used", []),
        "excluded_hours_recent": d.get("excluded_hours_recent"),
        "excluded_hours_prev": d.get("excluded_hours_prev"),
        "exclusion_skew": d.get("exclusion_skew"),
        "lwt_mean_recent": d.get("lwt_mean_recent"),
        "lwt_mean_prev": d.get("lwt_mean_prev"),
        "updated_ts": d.get("updated_ts"),
    }


def _value_cop_trend_30d(
    s: DataSnapshot, c: DaikinCycleMLCoordinator
) -> Any:
    return s.cop_trend_30d


def _attrs_cop_trend_30d(
    s: DataSnapshot, c: DaikinCycleMLCoordinator
) -> dict[str, Any]:
    d = s.cop_trend_detail or {}
    return {
        "mode": d.get("mode"),
        "window_days": d.get("window_days"),
        "baseline_days": d.get("baseline_days"),
        "recent_days": d.get("recent_days"),
        "n_hours_baseline": d.get("n_hours_baseline"),
        "n_hours_recent": d.get("n_hours_recent"),
        "outdoor_spread_baseline_c": d.get("outdoor_spread_baseline_c"),
        "fit_slope": d.get("fit_slope"),
        "fit_intercept": d.get("fit_intercept"),
        "fit_r2": d.get("fit_r2"),
        "cop_predicted_recent": d.get("cop_predicted_recent"),
        "cop_observed_recent": d.get("cop_observed_recent"),
        "threshold_pct": d.get("threshold_pct"),
        "critical_pct": d.get("critical_pct"),
        "valid": d.get("valid", False),
        "updated_ts": d.get("updated_ts"),
    }


# ---------- v1.6.0-C5: runtime/BUH/defrost/duty helpers ----------


def _resolve_attrs(
    s: DataSnapshot, c: DaikinCycleMLCoordinator
) -> dict[str, Any]:
    """v1.22.8: pick the non-empty attrs dict from snapshot or coordinator.

    Pre-v1.22.8 code used ``s.attrs if isinstance(s.attrs, dict) else
    c.last_attrs`` — an EMPTY dict on s.attrs blocked the populated
    ``c.last_attrs`` fallback, causing native-first resolvers to miss
    firmware counters whenever a snapshot was captured with attrs={}.

    This helper prefers whichever side carries data. When both are
    populated (normal steady-state) s.attrs wins (fresh from last tick).
    """
    _s_attrs = getattr(s, "attrs", None)
    _c_attrs = getattr(c, "last_attrs", None)
    if isinstance(_s_attrs, dict) and _s_attrs:
        return _s_attrs
    if isinstance(_c_attrs, dict) and _c_attrs:
        return _c_attrs
    return _s_attrs if isinstance(_s_attrs, dict) else {}


def _today_attrs(
    s: DataSnapshot, c: DaikinCycleMLCoordinator
) -> dict[str, Any]:
    """#466: attributes for the today sensors, without the native ESPAltherma
    today counters when they do not reset at midnight (no clock on the ESP)."""
    now = _now()
    return daily_attrs(_resolve_attrs(s, c), (now - _local_midnight(now, c)) / 60.0)


def _native_daily(s: DataSnapshot, c: DaikinCycleMLCoordinator) -> bool:
    """#466: False when the ESP's today counters do not reset at midnight."""
    now = _now()
    return native_today_is_daily(_resolve_attrs(s, c), (now - _local_midnight(now, c)) / 60.0)


def _local_midnight(now: float, c: DaikinCycleMLCoordinator | None = None) -> float:
    local = datetime.fromtimestamp(now, ha_timezone(getattr(c, "hass", None)))
    return local.replace(hour=0, minute=0, second=0, microsecond=0, fold=0).timestamp()


def _value_runtime_compressor_today_s(
    s: DataSnapshot, c: DaikinCycleMLCoordinator
) -> int:
    """v1.22.8 native-first + cross-midnight-aware computed fallback.

    Pre-v1.22.8 summed only ``store.cycles_today()`` (start_ts-day filter),
    missing two things: (a) cross-midnight cycle tails, (b) any open cycle
    whose row is not yet in the DB (row is created on close, not start).

    ESPAltherma v2 exposes ``Stats: Compressor run today (min)`` as the
    firmware's own wall-clock counter — correct by definition. Fallback
    uses ``cycles_intersecting`` (overlap-window sum) + open-cycle portion.
    """
    attrs = _today_attrs(s, c)
    native_min = read_native_compressor_minutes(attrs)
    if native_min is not None:
        return int(round(native_min * 60.0))
    return _computed_runtime_compressor_today_s(s, c)


def _computed_runtime_compressor_today_s(s: DataSnapshot, c: DaikinCycleMLCoordinator) -> int:
    now = _now()
    midnight = _local_midnight(now, c)
    total = 0.0
    try:  # v1.22.8 D5: iterate defensively (store may raise, return None, or yield garbage)
        for cy in (c.store.cycles_intersecting(midnight, now) or ()):
            try:
                st = float(cy.get("start_ts") or 0.0)
                en = float(cy.get("end_ts") or 0.0)
            except (TypeError, ValueError):
                continue
            ov = min(en, now) - max(st, midnight)
            if ov > 0:
                total += ov
    except Exception:
        pass
    if s.state == "running" and s.cycle_start_ts > 0:
        open_start = max(float(s.cycle_start_ts), midnight)
        total += max(0.0, now - open_start)
    return int(total)


def _value_runtime_buh_today_s(
    s: DataSnapshot, c: DaikinCycleMLCoordinator
) -> int:
    attrs = _today_attrs(s, c)
    native_min = read_native_buh_minutes(attrs)
    if native_min is not None:
        return int(round(native_min * 60.0))
    return _computed_runtime_buh_today_s(c)


def _computed_runtime_buh_today_s(c: DaikinCycleMLCoordinator) -> int:
    snap = c.runtime_snapshot
    totals = snap if isinstance(snap, dict) else {}
    return int(totals.get("buh_total_s", max(
        totals.get("buh_step1_s", 0.0), totals.get("buh_step2_s", 0.0)
    )))


def _starts_today(s: DataSnapshot, c: DaikinCycleMLCoordinator) -> list[tuple[float, str]]:
    """#605: compressor starts of today as (start_ts, mode).

    A record that continues a run (heating <-> DHW split, restart) is not a
    start and a pump-only transient pulse is not a compressor run; the open
    run is a start as soon as it began, not only once it closes (prod-1 at
    09:06: the 03:02 DHW split counted, the 05:45 heating start did not).
    """
    try:
        cycles = sorted(c.store.cycles_today(_now()) or [], key=lambda cy: float(cy.get("start_ts") or 0.0))
    except Exception:
        cycles = []
    out = _recorded_starts(c, cycles)
    now = _now()
    start = _open_compressor_start(s, c)
    if start is not None and _local_midnight(now, c) <= start[0] <= now + 60.0:
        zone = ha_timezone(getattr(c, "hass", None))
        if datetime.fromtimestamp(start[0], zone).date() == datetime.fromtimestamp(now, zone).date():
            out.append(start)
    return out


def _recorded_starts(
    c: DaikinCycleMLCoordinator, cycles: list[dict[str, Any]],
) -> list[tuple[float, str]]:
    # #605: after a restart the rows come from the database without the
    # continued flag: a split / cap segment is found by its gap to the
    # record before it (for the first one of the day: yesterday's last)
    prev: Mapping[str, Any] | None = None
    if cycles:
        first = float(cycles[0].get("start_ts") or 0.0)
        ends = [cy for cy in c.store.cycles() if isinstance(cy, Mapping)
                and isinstance(cy.get("end_ts"), (int, float)) and float(cy["end_ts"]) <= first + SPLIT_GAP_S
                and float(cy.get("start_ts") or 0.0) < first]
        prev = max(ends, key=lambda cy: float(cy["end_ts"])) if ends else None
    out: list[tuple[float, str]] = []
    for cy in cycles:
        if not _is_transient_int(cy.get("is_transient")) and not continues(
                cy, prev, cap_s=MAX_CYCLE_DURATION_S):
            out.append((float(cy.get("start_ts") or 0.0), str(cy.get("mode") or "unknown")))
        prev = cy
    return out


def _open_compressor_start(s: DataSnapshot, c: DaikinCycleMLCoordinator) -> tuple[float, str] | None:
    start = float(getattr(s, "cycle_start_ts", 0.0) or 0.0)
    det = getattr(c, "detector", None)
    if (getattr(s, "state", None) == "running" and start > 0
            and getattr(det, "_continued", False) is not True):
        return start, str(getattr(s, "mode", None) or "unknown")
    return None


def _starts_before_midnight(
    s: DataSnapshot, c: DaikinCycleMLCoordinator, lower: float, midnight: float,
) -> list[tuple[float, str]]:
    """Include the previous local day only where it intersects the rolling hour."""
    try:
        cycles = sorted(
            (cy for cy in c.store.cycles() if isinstance(cy.get("start_ts"), (int, float))
             and lower <= float(cy["start_ts"]) < midnight),
            key=lambda cy: float(cy["start_ts"]),
        )
        out = _recorded_starts(c, cycles)
    except Exception:
        out = []
    start = _open_compressor_start(s, c)
    if start is not None and lower <= start[0] < midnight:
        out.append(start)
    return out


def _value_compressor_starts_today(
    s: DataSnapshot, c: DaikinCycleMLCoordinator
) -> int:
    attrs = _today_attrs(s, c)
    computed = len(_starts_today(s, c))
    value, _src = compressor_starts_today(attrs, computed)
    return value


def _value_defrost_count_today(
    s: DataSnapshot, c: DaikinCycleMLCoordinator
) -> int:
    value, _src = defrost_count_today(_today_attrs(s, c), _computed_defrost_count(c))
    return value


def _computed_defrost_count(c: DaikinCycleMLCoordinator) -> int:
    snap = c.runtime_snapshot
    _snap = snap if isinstance(snap, dict) else {}
    try:
        return int(_snap.get("defrost_count", 0) or 0)
    except (TypeError, ValueError):
        return 0


def _value_defrost_duration_today_s(
    s: DataSnapshot, c: DaikinCycleMLCoordinator
) -> int:
    return int(c.runtime_snapshot["defrost_duration_s"])


def _value_duty_cycle_today_pct(
    s: DataSnapshot, c: DaikinCycleMLCoordinator
) -> float:
    now = _now()
    runtime = _value_runtime_compressor_today_s(s, c)
    elapsed = max(1.0, now - _local_midnight(now, c))
    raw = 100.0 * runtime / elapsed
    return round(max(0.0, min(100.0, raw)), 2)


def _buh_energy_kwh_est(
    c: DaikinCycleMLCoordinator, step1_s: float, step2_s: float
) -> float | None:
    try:
        model = c.entry.data.get("model") if c.entry else None
        s1_kw, s2_kw = _buh_step_kw_for_model(model)
        # #515: the step powers set in Configure win over the model's default
        opts = getattr(c, "options", None)
        if isinstance(opts, dict):
            s1_kw = configured_buh_kw(opts.get("buh_step1_kw"), s1_kw)
            s2_kw = configured_buh_kw(opts.get("buh_step2_kw"), s2_kw)
        return round(step1_s * s1_kw / 3600.0 + step2_s * s2_kw / 3600.0, 3)
    except Exception:
        return None


_ENERGY_MODES = ("heating", "dhw", "cooling")


def _value_energy_kwh(
    mode: str, kind: str
) -> Callable[[DataSnapshot, DaikinCycleMLCoordinator], float]:
    def _fn(s: DataSnapshot, c: DaikinCycleMLCoordinator) -> float:
        snap = c.energy_snapshot or {}
        mode_data = snap.get(mode) or {}
        # Keep Recorder's established monotonic series separate from the
        # additional day-scoped observations exposed in attributes.
        return round(float(mode_data.get(kind, 0.0)), 3)
    return _fn


def _value_energy_total_kwh(
    kind: str,
) -> Callable[[DataSnapshot, DaikinCycleMLCoordinator], float]:
    def _fn(s: DataSnapshot, c: DaikinCycleMLCoordinator) -> float:
        snap = c.energy_snapshot or {}
        return round(
            sum(
                float((snap.get(m) or {}).get(kind, 0.0))
                for m in _ENERGY_MODES
            ),
            3,
        )
    return _fn


def _attrs_energy_snapshot(
    s: DataSnapshot, c: DaikinCycleMLCoordinator
) -> dict[str, Any]:
    snap = c.energy_snapshot or {}
    out: dict[str, Any] = {}
    for mode in _ENERGY_MODES:
        m = snap.get(mode) or {}
        out[f"{mode}_th_kwh"] = round(float(m.get("th", 0.0)), 3)
        out[f"{mode}_el_kwh"] = round(float(m.get("el", 0.0)), 3)
    out["total_th_kwh"] = round(
        sum(float((snap.get(m) or {}).get("th", 0.0)) for m in _ENERGY_MODES),
        3,
    )
    out["total_el_kwh"] = round(
        sum(float((snap.get(m) or {}).get("el", 0.0)) for m in _ENERGY_MODES),
        3,
    )
    correction = getattr(c, "unpaired_energy_snapshot", None)
    if isinstance(correction, dict) and correction:
        total_el = total_duration = 0.0
        for mode in _ENERGY_MODES:
            extra = correction.get(mode)
            if extra is None:
                continue
            el, duration = extra["el"], extra["duration_s"]
            total_el += el
            total_duration += duration
            out[f"{mode}_unpaired_el_kwh"] = round(el, 3)
            out[f"{mode}_unpaired_duration_s"] = duration
            out[f"{mode}_observed_el_kwh"] = round(float((snap.get(mode) or {}).get("el", 0.0)) + el, 3)
        out["total_unpaired_el_kwh"] = round(total_el, 3)
        out["total_unpaired_duration_s"] = total_duration
        out["total_observed_el_kwh"] = round(
            sum(float((snap.get(m) or {}).get("el", 0.0)) for m in _ENERGY_MODES) + total_el, 3
        )
    return out


def _attrs_runtime_compressor_today_s(
    s: DataSnapshot, c: DaikinCycleMLCoordinator, *, allow_native: bool = True,
) -> dict[str, Any]:
    """v1.22.8: per-mode attribution with cross-midnight overlap + native source.

    Removes the pre-v1.22.8 BUH attribute leak (buh_step1_s / buh_step2_s /
    buh_total_s belonged on runtime_buh_today, not runtime_compressor_today).
    Adds ``source`` (native/computed) and ``native_min`` for transparency.
    ``cycle_count`` counts only cycles whose START_TS falls inside today
    (mirrors rollup attribution rule in async_rollup_day).
    """
    attrs = _today_attrs(s, c)
    native_min = read_native_compressor_minutes(attrs) if allow_native else None
    now = _now()
    midnight = _local_midnight(now, c)
    by_mode: dict[str, float] = {"heating": 0.0, "dhw": 0.0, "cooling": 0.0}
    cycle_count = 0
    closed_s = 0.0   # #1469: own durations of the closed runs that started today
    try:  # v1.22.8 D5: iterate defensively
        for cy in (c.store.cycles_intersecting(midnight, now) or ()):
            try:
                st = float(cy.get("start_ts") or 0.0)
                en = float(cy.get("end_ts") or 0.0)
            except (TypeError, ValueError):
                continue
            ov = min(en, now) - max(st, midnight)
            if ov > 0:
                mode = cy.get("mode") or "unknown"
                if mode in by_mode:
                    by_mode[mode] += ov
            if midnight <= st < now:
                cycle_count += 1
                closed_s += max(0.0, en - st)
    except Exception:
        pass
    # the open run counts like in the state (its row is written on close);
    # a run open since yesterday was missing from the split (state 9.9 h,
    # heating_s 0)
    if s.state == "running" and s.cycle_start_ts > 0 and s.mode in by_mode:
        by_mode[s.mode] += max(0.0, now - max(float(s.cycle_start_ts), midnight))
    detected = sum(by_mode.values())
    # #1469: the state is the firmware counter when there is one; the split
    # comes from detected runs. Scale the split to that total so the parts
    # add up to the state; the detected total stays visible.
    native_total = native_min * 60.0 if native_min is not None else None
    if native_total is not None and detected > 0:
        by_mode = {mode: secs * native_total / detected for mode, secs in by_mode.items()}
    return {
        "native_daily": _native_daily(s, c),  # #466
        "source": "native" if native_min is not None else "computed",
        "native_min": native_min,
        "heating_s": int(round(by_mode["heating"])),
        "dhw_s": int(round(by_mode["dhw"])),
        "cooling_s": int(round(by_mode["cooling"])),
        "detected_s": int(detected),
        # Closed, non-transient runs that started today (transient LWT
        # sampling pulses are counted in cycles_today, not here).
        "cycle_count": cycle_count,
        # #1469: the mean of those runs, not the whole day (cross-midnight
        # tail and open run included) divided by them.
        "avg_cycle_s": int(closed_s / cycle_count) if cycle_count else None,
    }


def _attrs_runtime_buh_today_s(
    s: DataSnapshot, c: DaikinCycleMLCoordinator, *, allow_native: bool = True,
) -> dict[str, Any]:
    snap = c.runtime_snapshot
    attrs = _today_attrs(s, c)
    native_min = read_native_buh_minutes(attrs) if allow_native else None
    _snap = snap if isinstance(snap, dict) else {}
    s1 = float(_snap.get("buh_step1_s", 0.0) or 0.0)
    s2 = float(_snap.get("buh_step2_s", 0.0) or 0.0)
    computed_total = int(_snap.get("buh_total_s", max(s1, s2)))
    # v1.22.8: total_s matches entity state (= _value_runtime_buh_today_s)
    if native_min is not None:
        entity_total = int(round(native_min * 60.0))
        source = "native"
    else:
        entity_total = computed_total
        source = "computed"
    return {
        "native_daily": _native_daily(s, c),  # #466
        "source": source,
        "native_min": native_min,
        "total_s": entity_total,
        "computed_total_s": computed_total,
        "step1_s": int(s1),
        "step2_s": int(s2),
        "step_split_source": "computed",
        **_buh_defrost_split(_snap, entity_total, computed_total),
        **_buh_energy(c, _snap, s1, s2),
    }


def _buh_defrost_split(snap: dict[str, Any], total: int, computed: int) -> dict[str, Any]:
    """BUH time during a defrost or its recovery (the unit protects the water)
    and the rest: only the rest says something about the curve or settings.
    The measured share scales the native total when the two differ."""
    d = float(snap.get("buh_defrost_s", 0.0) or 0.0)
    share = min(1.0, d / computed) if computed > 0 else 0.0
    in_defrost = int(round(total * share))
    return {"defrost_s": in_defrost, "outside_defrost_s": max(0, total - in_defrost)}


def _buh_energy(
    c: DaikinCycleMLCoordinator, snap: dict[str, Any], s1: float, s2: float
) -> dict[str, Any]:
    """#515: the backup heater's own meter when one is set, else step time x kW."""
    if getattr(c, "buh_power_sensor", None) and "buh_meter_kwh" in snap:
        return {
            "buh_energy_kwh_est": round(float(snap.get("buh_meter_kwh") or 0.0), 3),
            "buh_energy_source": "power_meter",
        }
    return {"buh_energy_kwh_est": _buh_energy_kwh_est(c, s1, s2), "buh_energy_source": "computed"}


def _attrs_compressor_starts_today(
    s: DataSnapshot, c: DaikinCycleMLCoordinator
) -> dict[str, Any]:
    """Use independent firmware counters when available. Modes come from cycles."""
    attrs = _today_attrs(s, c)
    starts = _starts_today(s, c)
    per_mode: dict[str, int] = {"heating": 0, "dhw": 0, "cooling": 0}
    for _ts, mode in starts:
        if mode in per_mode:
            per_mode[mode] += 1
    now = _now()
    hour_ago = now - 3600.0
    recent = sum(1 for ts, _m in starts if hour_ago <= ts <= now)
    midnight = _local_midnight(now, c)
    if hour_ago < midnight:
        recent += len(_starts_before_midnight(s, c, hour_ago, midnight))
    hourly = None
    if not s.report_hold and not _attrs_source_health(s, c)["is_stale"]:
        hourly = read_native_hourly_starts(attrs)
    computed_count = len(starts)
    native_count = read_native_compressor_starts(attrs)
    return {
        "native_daily": _native_daily(s, c),  # #466
        "source": "native" if native_count is not None else "computed",
        "native_count": int(native_count) if native_count is not None else None,
        "computed_count": computed_count,
        "native_minus_observed": native_count - computed_count if native_count is not None else None,
        "per_mode": per_mode,
        "per_mode_source": "computed",
        "starts_last_hour": hourly if hourly is not None else recent,
        "starts_last_hour_source": "native" if hourly is not None else "computed",
        "computed_starts_last_hour": recent,
    }


def _attrs_defrost_count_today(
    s: DataSnapshot, c: DaikinCycleMLCoordinator
) -> dict[str, Any]:
    """v1.22.8: source-honest attrs. Firmware exposes count but not duration."""
    snap = c.runtime_snapshot
    attrs = _today_attrs(s, c)
    native_daily = _native_daily(s, c)
    _snap = snap if isinstance(snap, dict) else {}
    computed_count = _computed_defrost_count(c)
    dur = float(_snap.get("defrost_duration_s", 0.0) or 0.0)
    native_count = read_native_defrost_count(attrs)
    result: dict[str, Any] = {
        "native_daily": native_daily,
        "source": "native" if native_count is not None else "computed",
        "native_count": int(native_count) if native_count is not None else None,
        "computed_count": computed_count,
        "avg_duration_s": round(dur / computed_count, 1) if computed_count > 0 else None,
        "avg_duration_source": "computed",
        "last_defrost_ts": _snap.get("last_defrost_ts") or None,
    }
    from .defrost_learning_view import live  # pylint: disable=import-outside-toplevel

    if (learning := live(c, _now())) is not None:
        result["defrost_learning"] = learning
    return result


def _attrs_defrost_duration_today_s(
    s: DataSnapshot, c: DaikinCycleMLCoordinator
) -> dict[str, Any]:
    """v1.22.8: computed-only source (ESPAltherma v2 exposes no native duration)."""
    snap = c.runtime_snapshot
    attrs = _today_attrs(s, c)
    _snap = snap if isinstance(snap, dict) else {}
    computed_count = int(_snap.get("defrost_count", 0) or 0)
    dur = float(_snap.get("defrost_duration_s", 0.0) or 0.0)
    native_count = read_native_defrost_count(attrs)
    return {
        "source": "computed",
        "native_available": False,
        "computed_count": computed_count,
        "native_count": int(native_count) if native_count is not None else None,
        "defrost_count": computed_count,
        "avg_duration_s": round(dur / computed_count, 1) if computed_count > 0 else None,
    }


def _attrs_duty_cycle_today_pct(
    s: DataSnapshot, c: DaikinCycleMLCoordinator
) -> dict[str, Any]:
    now = _now()
    runtime = _value_runtime_compressor_today_s(s, c)
    elapsed = max(1.0, now - _local_midnight(now, c))
    pct = 100.0 * runtime / elapsed
    if pct < 15.0:
        band = "low"
    elif pct < 60.0:
        band = "nominal"
    elif pct < 85.0:
        band = "high"
    else:
        band = "saturated"
    return {
        "runtime_s": runtime,
        "elapsed_s": int(elapsed),
        "band": band,
    }


def _attrs_daily_summary_recent(
    s: DataSnapshot, c: DaikinCycleMLCoordinator
) -> dict[str, Any]:
    """v1.7.1: attribute payload for the daily_summary_recent sensor.

    #427: ``events_by_day`` (real BUH minutes + defrost events per day,
    #400) comes from separate daily accumulators, not cycle rows.
    Keep the retained cycle window and also expose event-only dates in the
    card's recent reporting horizon, without creating any cycle rows.
    """
    payload = c.daily_summary_recent or {}
    oldest = payload.get("oldest_day")
    events = payload.get("events_by_day") or {}
    window = payload.get("_event_window")

    def include_event_day(day: str) -> bool:
        if window is None:
            return oldest is None or day >= oldest
        start, today = window
        if day > today or (oldest is not None and day < min(oldest, start)):
            return False
        # Compare canonical dates only; e.g. an impossible month-end is not a day.
        try:
            return date.fromisoformat(day).isoformat() == day
        except ValueError:
            return False

    return {
        "days_available": payload.get("days_available", 0),
        "days_count": payload.get("days_count", 0),
        "latest_day": payload.get("latest_day"),
        "oldest_day": oldest,
        "days": payload.get("days", []),
        "totals_by_mode": payload.get("totals_by_mode", {}),
        **({"hybrid_activity": payload["hybrid_activity"]} if "hybrid_activity" in payload else {}),
        "events_by_day": {
            day: ev for day, ev in sorted(events.items())
            if include_event_day(day)
        },
    }


def _value_electrical_power_estimated(
    s: DataSnapshot, c: DaikinCycleMLCoordinator
) -> float | None:
    """Electrical input estimate, or independently qualified split-meter total."""
    if (meter := s.split_power_display) is not None:
        return meter.total_w
    if getattr(s, "display_meter_w", None) is not None:
        return s.display_meter_w
    return getattr(s, "electrical_power_w", None)


def _attrs_electrical_power_estimated(
    s: DataSnapshot, c: DaikinCycleMLCoordinator
) -> dict[str, Any]:
    """v1.14.0: source + config context for electrical estimate."""
    from .const import (
        BUH_STEP1_KEY,
        BUH_STEP1_KW_DEFAULT,
        BUH_STEP2_KEY,
        BUH_STEP2_KW_DEFAULT,
        INV_PRIMARY_CURRENT_KEY,
        V2_STATS_KEY,
    )
    attrs = s.attrs or {}
    opts = getattr(c, "options", {}) or {}
    phases = effective_supply_phases(opts, (getattr(getattr(c, "entry", None), "data", None) or {}).get("model"))
    buh1_kw = float(opts.get("buh_step1_kw", BUH_STEP1_KW_DEFAULT))
    buh2_kw = float(opts.get("buh_step2_kw", BUH_STEP2_KW_DEFAULT))
    meter = getattr(s, "split_power_display", None)
    source = "power_meter" if getattr(s, "display_meter_w", None) is not None else getattr(s, "electrical_power_source", "none")
    if meter is not None:
        source = "power_meter" if meter.total_w is not None else "none"
    return {
        "source": source,
        **({"split_power": meter.payload()} if meter is not None else {}),
        "supply_phases": phases,
        "buh_step1_kw": buh1_kw,
        "buh_step2_kw": buh2_kw,
        "v2_stats_present": V2_STATS_KEY in attrs,
        "inv_current_a": attrs.get(INV_PRIMARY_CURRENT_KEY),
        "buh_step1_on": str(attrs.get(BUH_STEP1_KEY, "")).strip().upper() == "ON",
        "buh_step2_on": str(attrs.get(BUH_STEP2_KEY, "")).strip().upper() == "ON",
        # optional backup-heater meter, included in the state when set
        "buh_power_sensor": opts.get("buh_power_sensor_entity"),
        "buh_meter_w": getattr(s, "display_buh_meter_w", None),
    }


def _value_control(s: DataSnapshot, c: DaikinCycleMLCoordinator) -> str | None:
    """Display native activity without changing the tracker or granting control."""
    summary = control_summary(c)
    state: str | None = summary.get("state")
    if state != "manual":
        return state
    native = summary.get("native_control") or {}
    outcomes = set((native.get("functions") or {}).values())
    if outcomes.intersection({"sending", "sent", "waiting_readback", "readback_timeout", "returning"}):
        return "native_wait"
    if outcomes.intersection({"holding", "confirmed"}):
        return "native"
    if native.get("mode") == "act" or "act" in (native.get("function_modes") or {}).values():
        return "native_ready"
    if "act" in (native.get("requested_modes") or {}).values():
        return "native_blocked"   # #1822: set to automatic, but it cannot steer now (a lost connection)
    return state


def _attrs_control(s: DataSnapshot, c: DaikinCycleMLCoordinator) -> dict[str, Any]:
    out = dict(control_summary(c))
    if "state" in out:
        out["legacy_state"] = out.pop("state")
        out["readiness_scope"] = "blueprints"
    sources = getattr(s, "source_entity_ids", ()) or ()
    if sources and (limit := power_limit_observation(c.hass, sources, time.time())):
        out["espaltherma_power_limit"] = limit
    return out



def _solar_plan_attrs(c: Any) -> dict[str, Any]:
    """#641 PR 3: today's solar plan and the next boost window."""
    from .solar_planner import next_boost  # pylint: disable=import-outside-toplevel
    res = getattr(c, "solar_plan", None)
    if not isinstance(res, dict):
        return {}
    return {"plan": res, "next_boost": next_boost(res)}

SENSOR_DEFS: list[dict[str, Any]] = [
    {
        "key": "control", "name": "Control",
        "device_class": SensorDeviceClass.ENUM,
        "options": ["manual", "blueprint", "external", "mixed", "native", "native_ready", "native_wait", "native_blocked"],
        "value_fn": _value_control,
        "attr_fn": _attrs_control,
    },
    {
        "key": "thermal_power_live", "name": "Thermal power live",
        "state_class": SensorStateClass.MEASUREMENT,
        "device_class": SensorDeviceClass.POWER,
        "unit": "kW",
        "value_fn": _value_thermal_power_live,
        "attr_fn": _attrs_thermal_power_live,
    },
    {
        "key": "electrical_power_estimated",
        "name": "Electrical power estimated",
        "state_class": SensorStateClass.MEASUREMENT,
        "device_class": SensorDeviceClass.POWER,
        "unit": "W",
        "entity_category": "diagnostic",
        "value_fn": _value_electrical_power_estimated,
        "attr_fn": _attrs_electrical_power_estimated,
    },
    {
        "key": "hp_specs", "name": "HP specs",
        "entity_category": "diagnostic",
        "value_fn": _value_hp_specs,
        "attr_fn": _attrs_hp_specs,
    },
    {
        "key": "cop_normalized_a7w35", "name": "COP normalized A7W35",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "COP",
        "value_fn": _value_cop_normalized_a7w35,
        "attr_fn": _attrs_cop_normalized_a7w35,
    },
    {
        "key": "cop_vs_datasheet_pct", "name": "COP vs datasheet pct",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "%",
        "value_fn": _value_cop_vs_datasheet_pct,
        "attr_fn": _attrs_cop_vs_datasheet_pct,
    },
    {
        "key": "cop_degradation_status", "name": "COP degradation status",
        "device_class": SensorDeviceClass.ENUM,
        "options": ["none", "info", "warning", "critical"],
        "value_fn": _value_cop_degradation_status,
        "attr_fn": _attrs_cop_degradation_status,
    },
    {
        "key": "cop_degradation_week_pct", "name": "COP degradation week pct",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "%",
        "value_fn": _value_cop_degradation_week_pct,
        "attr_fn": _attrs_cop_degradation_week_pct,
    },
    {
        "key": "cop_trend_30d", "name": "COP trend 30d",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "%",
        "value_fn": _value_cop_trend_30d,
        "attr_fn": _attrs_cop_trend_30d,
    },
    {
        "key": "cycle_state", "name": "Cycle state",
        "value_fn": lambda s, c: s.state,
        "attr_fn": _attrs_cycle_state,
    },
    {
        "key": "current_cycle", "name": "Current cycle",
        "value_fn": lambda s, c: s.mode if s.state == "running" else "idle",
        "attr_fn": _attrs_current_cycle,
    },
    {
        "key": "last_cycle", "name": "Last cycle",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "score",
        "value_fn": lambda s, c: _last(c).get("quality_score"),
        "attr_fn": _attrs_last_cycle,
    },
    {
        "key": "alerts_today", "name": "Alerts today",
        "state_class": SensorStateClass.MEASUREMENT,
        "value_fn": lambda s, c: (s.alerts_today or {}).get("total", 0),
        "attr_fn": _attrs_alerts_today,
    },
    {
        "key": "cycles_today", "name": "Cycles today",
        "state_class": SensorStateClass.TOTAL_INCREASING,
        "value_fn": lambda s, c: len(c.store.cycles_today(_now())),
        "attr_fn": _attrs_today,
    },
    {
        "key": "quality_today", "name": "Quality today",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "score",
        "value_fn": _compute_quality_today,
        "attr_fn": _attrs_quality_today,
    },
    {
        "key": "runtime_compressor_today",
        "name": "Runtime compressor today",
        "state_class": SensorStateClass.TOTAL_INCREASING,
        "device_class": SensorDeviceClass.DURATION,
        "unit": "s",
        "value_fn": _value_runtime_compressor_today_s,
        "attr_fn": _attrs_runtime_compressor_today_s,
    },
    {
        "key": "runtime_buh_today",
        "name": "Runtime BUH today",
        "state_class": SensorStateClass.TOTAL_INCREASING,
        "device_class": SensorDeviceClass.DURATION,
        "unit": "s",
        "value_fn": _value_runtime_buh_today_s,
        "attr_fn": _attrs_runtime_buh_today_s,
    },
    {
        "key": "compressor_starts_today",
        "name": "Compressor starts today",
        "state_class": SensorStateClass.TOTAL_INCREASING,
        "value_fn": _value_compressor_starts_today,
        "attr_fn": _attrs_compressor_starts_today,
    },
    {
        "key": "defrost_count_today",
        "name": "Defrost count today",
        "state_class": SensorStateClass.TOTAL_INCREASING,
        "value_fn": _value_defrost_count_today,
        "attr_fn": _attrs_defrost_count_today,
    },
    {
        "key": "defrost_duration_today",
        "name": "Defrost duration today",
        "state_class": SensorStateClass.TOTAL_INCREASING,
        "device_class": SensorDeviceClass.DURATION,
        "unit": "s",
        "value_fn": _value_defrost_duration_today_s,
        "attr_fn": _attrs_defrost_duration_today_s,
    },
    {
        "key": "duty_cycle_today",
        "name": "Duty cycle today",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "%",
        "value_fn": _value_duty_cycle_today_pct,
        "attr_fn": _attrs_duty_cycle_today_pct,
    },
    {
        "key": "electrical_energy_heating_today",
        "name": "Electrical energy heating today",
        "state_class": SensorStateClass.TOTAL_INCREASING,
        "device_class": SensorDeviceClass.ENERGY,
        "unit": "kWh",
        "value_fn": _value_energy_kwh("heating", "el"),
        "attr_fn": _attrs_energy_snapshot,
    },
    {
        "key": "electrical_energy_dhw_today",
        "name": "Electrical energy dhw today",
        "state_class": SensorStateClass.TOTAL_INCREASING,
        "device_class": SensorDeviceClass.ENERGY,
        "unit": "kWh",
        "value_fn": _value_energy_kwh("dhw", "el"),
        "attr_fn": _attrs_energy_snapshot,
    },
    {
        "key": "electrical_energy_cooling_today",
        "name": "Electrical energy cooling today",
        "state_class": SensorStateClass.TOTAL_INCREASING,
        "device_class": SensorDeviceClass.ENERGY,
        "unit": "kWh",
        "value_fn": _value_energy_kwh("cooling", "el"),
        "attr_fn": _attrs_energy_snapshot,
    },
    {
        "key": "electrical_energy_total_today",
        "name": "Electrical energy total today",
        "state_class": SensorStateClass.TOTAL_INCREASING,
        "device_class": SensorDeviceClass.ENERGY,
        "unit": "kWh",
        "value_fn": _value_energy_total_kwh("el"),
        "attr_fn": _attrs_energy_snapshot,
    },
    {
        "key": "thermal_energy_heating_today",
        "name": "Thermal energy heating today",
        "state_class": SensorStateClass.TOTAL_INCREASING,
        "device_class": SensorDeviceClass.ENERGY,
        "unit": "kWh",
        "value_fn": _value_energy_kwh("heating", "th"),
        "attr_fn": _attrs_energy_snapshot,
    },
    {
        "key": "thermal_energy_cooling_today",
        "name": "Thermal energy cooling today",
        "state_class": SensorStateClass.TOTAL_INCREASING,
        "device_class": SensorDeviceClass.ENERGY,
        "unit": "kWh",
        "value_fn": _value_energy_kwh("cooling", "th"),
        "attr_fn": _attrs_energy_snapshot,
    },
    {
        "key": "source_health", "name": "Source health",
        "device_class": SensorDeviceClass.DURATION,
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": UnitOfTime.SECONDS,
        "value_fn": lambda s, c: (
            round(max(0.0, _now() - s.last_success_ts), 2)
            if s.last_success_ts > 0 else None
        ),
        "attr_fn": _attrs_source_health,
    },
    {
        "key": "learned_thresholds", "name": "Learned thresholds",
        "device_class": SensorDeviceClass.DURATION,
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": UnitOfTime.MINUTES,
        "value_fn": _value_learned,
        "attr_fn": _attrs_learned,
    },
    {
        "key": "cop_today", "name": "COP today",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "COP",
        # #523: a day value: it stays when the compressor stops (the running
        # gate of #285 is for live values only: thermal power, vs datasheet)
        "value_fn": lambda s, c: (s.cop_today or {}).get("cop"),
        "attr_fn": _attrs_cop_today,
    },
    {
        "key": "cop_combined_today", "name": "COP combined today",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "COP",
        "value_fn": lambda s, c: (s.cop_combined_today or {}).get("cop"),
        "attr_fn": _attrs_cop_combined_today,
    },
    {
        "key": "spf_season", "name": "SPF season",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "SPF",
        "value_fn": lambda s, c: (s.spf_state or {}).get("spf_season"),
        "attr_fn": _attrs_spf_state,
    },
    {
        "key": "spf_ytd", "name": "SPF YTD",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "SPF",
        "value_fn": lambda s, c: (s.spf_state or {}).get("spf_ytd"),
        "attr_fn": _attrs_spf_state,
    },
    {
        "key": "scop_running_365d", "name": "SCOP running 365d",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "SPF",
        "value_fn": lambda s, c: (s.spf_state or {}).get("scop_365d"),
        "attr_fn": _attrs_spf_state,
    },
    {
        # #508: headline of the last finished month (COP, kWh, change)
        "key": "last_month_report", "name": "Last month report",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "COP",
        "value_fn": lambda s, c: (getattr(c, "last_month_report", None) or {}).get("cop"),
        "attr_fn": lambda s, c: dict(getattr(c, "last_month_report", None) or {}),
    },
    {
        # #495: degree days so far today (configured scheme), season and yesterday
        "key": "degree_days_today", "name": "Degree days today",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "DD",
        "value_fn": lambda s, c: (getattr(c, "degree_days", None) or {}).get("today"),
        "attr_fn": _attrs_degree_days,
    },
    {
        # #495 PR 4: heat-loss coefficient of the house (published when confident)
        "key": "building_heat_loss", "name": "Building heat loss",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "W/K",
        "value_fn": lambda s, c: _hl_value(c, "ua_w_k"),
        "attr_fn": _attrs_heat_loss,
    },
    {
        # #495 PR 4: heat needed at the design temperature
        "key": "building_peak_load", "name": "Building peak load",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "kW",
        "value_fn": lambda s, c: ((getattr(c, "heat_loss", None) or {}).get("peak") or {}).get("kw"),
        "attr_fn": lambda s, c: _attrs_peak_load(c),
    },
    {
        # #495 PR 7: heat pump space heat minus what the house loses now (kW);
        # attributes: the floor battery, the turnover point
        "key": "building_heat_balance", "name": "Building heat balance",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "kW",
        "value_fn": lambda s, c: _balance_view(s, c).get("balance_kw"),
        "attr_fn": lambda s, c: dict(_balance_view(s, c)),
    },
    {
        # #495 PR 4: W/m² and class (needs the floor area, home profile)
        "key": "building_specific_load", "name": "Building specific load",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "W/m²",
        "value_fn": lambda s, c: ((getattr(c, "heat_loss", None) or {}).get("specific") or {}).get("w_m2"),
        "attr_fn": lambda s, c: dict((getattr(c, "heat_loss", None) or {}).get("specific") or {}),
    },
    {
        # #547 A PR 2: today's expected electricity; progress so far, tomorrow
        "key": "heat_forecast", "name": "Heat forecast",
        "state_class": SensorStateClass.MEASUREMENT,  # a forecast, not a meter
        "unit": "kWh",
        "value_fn": lambda s, c: (getattr(c, "heat_forecast", None) or {}).get("state"),
        "attr_fn": lambda s, c: {k: v for k, v in (getattr(c, "heat_forecast", None) or {}).items() if k != "state"},
    },
    {
        # #596: forecast-aware trim advice (opt-in, shadow mode)
        "key": "recommended_lwt_trim", "name": "Recommended LWT trim",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "K",
        "value_fn": lambda s, c: (getattr(c, "lwt_trim_advice", None) or {}).get("state"),
        "attr_fn": lambda s, c: {k: v for k, v in (getattr(c, "lwt_trim_advice", None) or {}).items() if k != "state"},
    },
    {
        # #651: hot water drawn today from the tank temperature (draws, standing loss)
        "key": "dhw_usage", "name": "DHW usage",
        "state_class": SensorStateClass.TOTAL_INCREASING,
        "device_class": SensorDeviceClass.ENERGY,
        "unit": "kWh",
        "value_fn": lambda s, c: (getattr(c, "dhw_usage", None) or {}).get("state"),
        "attr_fn": lambda s, c: {**{k: v for k, v in (getattr(c, "dhw_usage", None) or {}).items() if k != "state"},
                                 "schedule": getattr(c, "dhw_schedule", None),    # #642: reheats judged
                                 "blueprint_changes": dhw_changes(c)},            # beta.2: blueprint writes
    },
    {
        # #639: kWh saved this month against the frozen baseline (only when measured)
        "key": "savings", "name": "Savings",
        "state_class": SensorStateClass.MEASUREMENT,   # can be negative; resets each month
        "unit": "kWh",
        "value_fn": lambda s, c: (getattr(c, "savings", None) or {}).get("state"),
        "attr_fn": lambda s, c: {k: v for k, v in (getattr(c, "savings", None) or {}).items() if k != "state"},
    },
    {
        # #641: the heat pump's green share (solar, directly or through the battery)
        "key": "solar", "name": "Solar",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "%",
        "value_fn": lambda s, c: (getattr(c, "solar", None) or {}).get("state"),
        "attr_fn": lambda s, c: {k: v for k, v in (getattr(c, "solar", None) or {}).items() if k != "state"}
        | _solar_plan_attrs(c),
    },
    {
        # #652: today's timeline (prices, solar, outdoor, tank, runs) and the plan's actions
        "key": "plan", "name": "Plan",
        "value_fn": lambda s, c: ((getattr(c, "day_plan", None) or {}).get("next") or {}).get("kind")
        if getattr(c, "day_plan", None) else None,
        "attr_fn": lambda s, c: plan_attributes(c, _now()),
    },
    # #646 §9: running totals for long-term statistics / the Energy dashboard
    {
        "key": "savings_total", "name": "Savings total",
        "state_class": SensorStateClass.TOTAL,          # goes down on a day above the baseline
        "device_class": SensorDeviceClass.ENERGY,
        "unit": "kWh",
        "value_fn": lambda s, c: _total(c, "savings_kwh"),
        "attr_fn": lambda s, c: _total_attrs(c, "savings_kwh"),
    },
    {
        "key": "avoided_cost_total", "name": "Avoided cost total",
        "state_class": SensorStateClass.TOTAL,
        "device_class": SensorDeviceClass.MONETARY,
        "unit": CURRENCY_UNIT,
        "value_fn": lambda s, c: _total(c, "avoided_cost"),
        "attr_fn": lambda s, c: _total_attrs(c, "avoided_cost"),
    },
    {
        "key": "heat_cost_total", "name": "Heat cost total",
        "state_class": SensorStateClass.TOTAL,
        "device_class": SensorDeviceClass.MONETARY,
        "unit": CURRENCY_UNIT,
        "value_fn": lambda s, c: _total(c, "heat_cost"),
        "attr_fn": lambda s, c: _total_attrs(c, "heat_cost") | {"tariff": getattr(c, "price_cost", None)},   # #643
    },
    {
        "key": "green_energy_total", "name": "Green energy total",
        "state_class": SensorStateClass.TOTAL_INCREASING,
        "device_class": SensorDeviceClass.ENERGY,
        "unit": "kWh",
        "value_fn": lambda s, c: _total(c, "green_kwh"),
        "attr_fn": lambda s, c: _total_attrs(c, "green_kwh"),
    },
    {
        # #495: heating kWh per degree day, last 7 complete days
        "key": "heat_per_degree_day", "name": "Heat per degree day",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "kWh/DD",
        "value_fn": lambda s, c: ((getattr(c, "degree_days", None) or {}).get("week") or {}).get("kwh_per_dd"),
        "attr_fn": _attrs_heat_per_dd,
    },
    {
        "key": "heating_curve_advice", "name": "Heating curve advice",
        "value_fn": lambda s, c: (s.stooklijn_advies or {}).get("state", "unknown"),
        "attr_fn": _attrs_stooklijn,
    },
    {
        "key": "cop_mean_day", "name": "COP mean (24h)",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "COP",
        "value_fn": _cop_hourly_heating_mean("day"),
        "attr_fn": _attrs_cop_hourly("day"),
    },
    {
        "key": "cop_mean_week", "name": "COP mean (7d)",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "COP",
        "value_fn": _cop_hourly_heating_mean("week"),
        "attr_fn": _attrs_cop_hourly("week"),
    },
    {
        "key": "cop_mean_month", "name": "COP mean (30d)",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "COP",
        "value_fn": _cop_hourly_heating_mean("month"),
        "attr_fn": _attrs_cop_hourly("month"),
    },
    {
        "key": "cop_curve_recent", "name": "COP curve (48h)",
        "state_class": SensorStateClass.MEASUREMENT,
        "value_fn": lambda s, c: (s.cop_curve_recent or {}).get(
            "n_points"
        ),
        "attr_fn": _attrs_cop_curve_recent,
    },
    {
        "key": "cop_heating_day", "name": "COP heating (day)",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "COP",
        "value_fn": _cop_hourly_mode_mean("heating", "day"),
        "attr_fn": _attrs_cop_hourly_mode("heating", "day"),
    },
    {
        "key": "cop_heating_week", "name": "COP heating (week)",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "COP",
        "value_fn": _cop_hourly_mode_mean("heating", "week"),
        "attr_fn": _attrs_cop_hourly_mode("heating", "week"),
    },
    {
        "key": "cop_heating_month", "name": "COP heating (month)",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "COP",
        "value_fn": _cop_hourly_mode_mean("heating", "month"),
        "attr_fn": _attrs_cop_hourly_mode("heating", "month"),
    },
    {
        "key": "cop_dhw_day", "name": "COP DHW (day)",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "COP",
        "value_fn": _cop_hourly_mode_mean("dhw", "day"),
        "attr_fn": _attrs_cop_hourly_mode("dhw", "day"),
    },
    {
        "key": "cop_dhw_week", "name": "COP DHW (week)",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "COP",
        "value_fn": _cop_hourly_mode_mean("dhw", "week"),
        "attr_fn": _attrs_cop_hourly_mode("dhw", "week"),
    },
    {
        "key": "cop_dhw_month", "name": "COP DHW (month)",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "COP",
        "value_fn": _cop_hourly_mode_mean("dhw", "month"),
        "attr_fn": _attrs_cop_hourly_mode("dhw", "month"),
    },
    {
        "key": "cop_cooling_day", "name": "COP cooling (day)",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "COP",
        "value_fn": _cop_hourly_mode_mean("cooling", "day"),
        "attr_fn": _attrs_cop_hourly_mode("cooling", "day"),
    },
    {
        "key": "cop_cooling_week", "name": "COP cooling (week)",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "COP",
        "value_fn": _cop_hourly_mode_mean("cooling", "week"),
        "attr_fn": _attrs_cop_hourly_mode("cooling", "week"),
    },
    {
        "key": "cop_cooling_month", "name": "COP cooling (month)",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "COP",
        "value_fn": _cop_hourly_mode_mean("cooling", "month"),
        "attr_fn": _attrs_cop_hourly_mode("cooling", "month"),
    },
    {
        "key": "daily_summary_recent", "name": "Daily summary recent",
        "state_class": SensorStateClass.MEASUREMENT,
        "value_fn": lambda s, c: (c.daily_summary_recent or {}).get("state"),
        "attr_fn": _attrs_daily_summary_recent,
    },
    {
        "key": "hybrid_mode",
        "requires_hybrid": True, "name": "Hybrid mode",
        "device_class": SensorDeviceClass.ENUM,
        "options": ["H/P only", "Hybrid", "Boiler only", "unknown"],
        "entity_category": EntityCategory.DIAGNOSTIC,
        "value_fn": lambda s, c: (s.hybrid_mode or "unknown") if s.is_hybrid else None,
        "attr_fn": lambda s, c: (
            {"raw": s.hybrid_mode or "", "install_type": "hybrid"}
            if s.is_hybrid
            else {"install_type": "non_hybrid"}
        ),
    },
    {
        "key": "boiler_efficiency_cop",
        "requires_hybrid": True, "name": "Boiler efficiency COP",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "COP",
        "entity_category": EntityCategory.DIAGNOSTIC,
        "value_fn": lambda s, c: s.boiler_efficiency_cop if s.is_hybrid else None,
        "attr_fn": lambda s, c: (
            {"source": "BE COP", "info_only": True}
            if s.is_hybrid
            else {"info_only": True, "note": "hybrid install only"}
        ),
    },
    {
        # #644: heat delivered / gas burnt over the measured boiler runs
        "key": "boiler_gas_efficiency",
        "requires_hybrid": True, "name": "Boiler gas efficiency",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "%",
        "entity_category": EntityCategory.DIAGNOSTIC,
        "value_fn": lambda s, c: (getattr(c, "boiler_gas", None) or {}).get("state"),
        "attr_fn": lambda s, c: {k: v for k, v in (getattr(c, "boiler_gas", None) or {}).items() if k != "state"},
    },
    {
        # #644 PR 2: share of this month's heat made by the cheaper source
        "key": "heat_source_cost",
        "requires_hybrid": True, "name": "Heat source cost",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "%",
        "value_fn": lambda s, c: _right_pct(c),
        "attr_fn": lambda s, c: _published_hybrid(c),
    },
    {
        "key": "boiler_contribution_today_pct",
        "requires_hybrid": True,
        "name": "Boiler contribution today pct",
        "state_class": SensorStateClass.MEASUREMENT,
        "unit": "%",
        "entity_category": EntityCategory.DIAGNOSTIC,
        "value_fn": lambda s, c: (
            (s.cop_today or {}).get("boiler_pct") if s.is_hybrid else None
        ),
        "attr_fn": lambda s, c: (
            {
                "hint": "Percentage of today's HP samples taken during boiler "
                        "co-fire; excluded from cop_today to keep HP-COP pure",
            }
            if s.is_hybrid
            else {"hint": "hybrid install only"}
        ),
    },
]



def _migrate_entity_ids(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Entity-ID migrations (idempotent).

    v1.3.1: fix entity_ids from v1.3.0 translation bug.
    v1.4.0: BREAKING rename NL/vague SENSOR_DEFS keys -> EN slugs.
      Update entity_id + unique_id + translation_key in one call so
      the entity created on this same setup pass reconciles to the
      same registry row (no orphan).
    """
    registry = er.async_get(hass)
    entry_id = entry.entry_id
    entry_domain = entry.domain
    owned = {
        e.entity_id
        for e in er.async_entries_for_config_entry(
            registry, entry_id
        )
        if e.platform == DOMAIN
    }

    # v1.3.1 slug-only fixes (unique_id unchanged).
    slug_fixes = {
        "sensor.daikin_cycle_ml":               "sensor.daikin_cycle_ml_cop_mean_day",
        "sensor.daikin_cycle_ml_2":             "sensor.daikin_cycle_ml_cop_mean_week",
        "sensor.daikin_cycle_ml_3":             "sensor.daikin_cycle_ml_cop_mean_month",
        "sensor.daikin_cycle_ml_cop_curve_48h": "sensor.daikin_cycle_ml_cop_curve_recent",
    }
    for old_eid, new_eid in slug_fixes.items():
        if old_eid in owned and registry.async_get(new_eid) is None:
            registry.async_update_entity(old_eid, new_entity_id=new_eid)

    # v1.4.0 key renames: entity_id + unique_id + translation_key.
    #
    # Idempotency (issue #141): a prior run may have already updated the
    # unique_id but not the entity_id (partial migration, or user reverted
    # the entity_id by hand). In that case async_update_entity with
    # new_unique_id raises "Unique id ... is already in use" because the
    # target unique_id is owned by the very entity we are renaming.
    # Detect that case and update only entity_id + translation_key.
    key_fixes = {
        "today": "cycles_today",
        "cop_vandaag": "cop_today",
        "stooklijn_advies": "heating_curve_advice",
    }
    for old_key, new_key in key_fixes.items():
        old_eid = "sensor.daikin_cycle_ml_" + old_key
        new_eid = "sensor.daikin_cycle_ml_" + new_key
        new_uid = f"{entry_domain}_{entry_id}_{new_key}"
        old_entry = registry.async_get(old_eid)
        if old_entry is None or old_entry.entity_id not in owned:
            continue
        if registry.async_get(new_eid) is not None:
            # entity_id target occupied by a different entity -> skip
            continue
        if old_entry.unique_id == new_uid:
            # unique_id already migrated, only entity_id + translation_key
            registry.async_update_entity(
                old_eid,
                new_entity_id=new_eid,
                translation_key=new_key,
            )
        else:
            registry.async_update_entity(
                old_eid,
                new_entity_id=new_eid,
                new_unique_id=new_uid,
                translation_key=new_key,
            )

async def async_setup_entry(
    hass: HomeAssistant,
    entry: DaikinCycleMLConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coord = getattr(entry, "runtime_data", None)
    if coord is None:
        _LOGGER.error("Coordinator not found for %s", entry.entry_id)
        return
    _migrate_entity_ids(hass, entry)
    is_hybrid = bool(coord.data and getattr(coord.data, "is_hybrid", False))
    if not is_hybrid:
        hk = frozenset(d["key"] for d in SENSOR_DEFS if d.get("requires_hybrid"))
        async_remove_stale_entities(hass, entry.entry_id, hk)
    entities: list[SensorEntity] = [
        (
            DaikinCycleMLDailyMeterSensor if spec["key"] in _DAILY_METER_READERS
            else DaikinCycleMLLargeSensor if spec["key"] in LARGE_ATTR_SENSORS
            else DaikinCycleMLSensor
        )(
            coord,
            key=spec["key"],
            name=spec["name"],
            value_fn=spec["value_fn"],
            attr_fn=spec.get("attr_fn"),
            device_class=spec.get("device_class"),
            state_class=spec.get("state_class"),
            unit=hass.config.currency if spec.get("unit") == CURRENCY_UNIT else spec.get("unit"),
            entity_category=spec.get("entity_category"),
        )
        for spec in SENSOR_DEFS
        if not (spec.get("requires_hybrid") and not is_hybrid)
    ]
    from .emhass_export import EMHASSExportSensor

    entities.append(EMHASSExportSensor(coord))
    async_add_entities(entities)


# Sensors with attributes that can pass the recorder's 16 KB limit (31 days
# x modes, 48 h of hourly points, every alert of the day). The recorder then
# drops all their attributes and logs a warning on every update. The cards
# read the current state only, so these attributes stay out of the recorder.
LARGE_ATTR_SENSORS = frozenset({
    "daily_summary_recent", "cop_curve_recent", "alerts_today", "defrost_count_today",
    "hp_specs", "heating_curve_advice",
    "cycle_state",                                   # #574: entity_map, controls
    "control",                                       # #574: controllers, changes
    "building_heat_loss",                            # #495: points per day
    "heat_forecast",                                 # #547: hourly rows of today
    "dhw_usage",                                     # #651: today's draws
    "boiler_gas_efficiency",                         # #644: last boiler runs
    "savings",                                       # #639: days, periods
    "plan",                                          # #652: today's hourly rows
    "solar",                                         # #641: days, periods
    "heat_cost_total",                               # #643: tariff (days, periods)
    "heat_source_cost",                              # #644 PR 2: days, periods
})


class DaikinCycleMLLargeSensor(DaikinCycleMLSensor):
    """Sensor whose large attributes are not written to the recorder."""

    _unrecorded_attributes = frozenset({
        "days", "events_by_day", "totals_by_mode", "hybrid_activity",  # daily_summary_recent
        "points",                                    # cop_curve_recent, hp_specs
        "alerts", "by_type",                         # alerts_today
        "datasheet_sources",                         # hp_specs
        "buckets",                                   # heating_curve_advice
        "hourly",                                    # heat_forecast
        "entity_map", "controls",                    # cycle_state (#574)
        "dhw_schedule_write",                        # cycle_state (beta.2: Daikin schedules to write)
        "controllers", "changes", "controlled_entities",  # control (#574)
        "tuned", "blueprint_catalog",                # control (#625)
        "draws", "schedule", "profile", "setpoint_advice", "comfort_plan",   # dhw_usage (#651, #642)
        "blueprint_changes", "extra_boost", "volume_training", "observed_reheats", "last_observed_reheat", "learning_v2", "room_recovery", "stock", "tank_target", "solar_runs", "week_plan", "weak_use_candidates", "standing_loss_learning",        # dhw_usage (beta.2 / #894)
        "last_runs",                                 # boiler_gas_efficiency (#644)
        "curve_2pt",                                 # heating_curve_advice (#660)
        "periods", "by_control", "provisional",      # savings (#639; "days" above)
        "readiness", "backtest", "act_gate", "blueprint_trial",         # control (#646, #653)
        "advice_log",                               # control (#652), recent advice history
        "notification_log",                         # control (#1433), private notification history
        "price", "solar", "t_out", "tank", "tank_plan", "tariff_preview", "input_freshness", "outlook",  # plan (#652)
        "rolling", "defrost_learning", "defrost_review",  # bounded current learning/review
        "planner_health",                            # bounded local diagnostic evidence, not history
        "hp_plan", "room_plan", "house_demand", "forecast_validation", "runs", "actions", "spare", "delayed_heat_advice", "joint_heat_advice",
        "battery_advice",                            # read-only scenario and forecast receipt
        "today", "week", "month", "season", "year", "meters",   # solar (#641; "days" above)
        "plan", "next_boost",                        # solar (#641 PR 3)
        "tariff",                                    # heat_cost_total (#643 PR 2)
        "periods",                                   # heat_source_cost (#644 PR 2; "days" above)
    })


# --- backwards-compat wrappers (Batch 31cd) ---
# Original signature: (data: dict) -> dict
# Legacy tests call these with a plain data dict, not (snap, coordinator).
def _cop_today_attrs(data: Any) -> dict[str, Any]:
    """Legacy helper: extract COP today attributes from raw dict."""
    if not isinstance(data, dict) or not data:
        return {}
    return {
        "samples_today": data.get("samples_today"),
        "cop_min": data.get("cop_min"),
        "cop_max": data.get("cop_max"),
        "baseline_cop_verlies_pct": data.get("baseline_cop_verlies_pct"),
    }


def _stooklijn_attrs(data: Any) -> dict[str, Any]:
    """Legacy helper: extract stooklijn attributes from raw dict."""
    if not isinstance(data, dict) or not data:
        return {}
    return {
        "optimale_lwt": data.get("optimale_lwt"),
        "reason": data.get("reason", ""),
        "huidige_lwt": data.get("huidige_lwt"),
        "besparing_cop_pct": data.get("besparing_cop_pct"),
        "comfort_impact": data.get("comfort_impact"),
        "betrouwbaarheid": data.get("betrouwbaarheid"),
        "bucket": data.get("bucket"),
        "samples": data.get("samples"),
        "buckets": data.get("buckets") or {},
    }
