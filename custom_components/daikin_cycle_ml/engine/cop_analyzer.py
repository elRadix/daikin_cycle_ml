"""Batch 14a: COP / stooklijn analysis from global_cop attributes."""
from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass
from typing import Any

from ..const import (
    COMFORT_TOLERANCE,
    ROOM_OK_K,
    K_EMIT_DEFAULT,
    LWT_STEP_MAX,
    LWT_STEP_MIN,
    LWT_TRACKING_TOLERANCE,
)

_NUM_RE = re.compile(r'-?\d+(?:\.\d+)?')
STOOKLIJN_RECENT_WINDOW_S = 48 * 3600


def _parse_float(value: Any) -> float | None:
    """v1.19.9 #635: robust float parser.

    Hybrid strategy:
      1. int/float direct (bool rejected to avoid phantom 1.0/0.0)
      2. string: strip, reject invalid/unknown/unavailable keywords
      3. EU decimal pre-process ("1,5" -> "1.5")
      4. try float(s) -- handles scientific notation ("5.0e2")
      5. fall back to _NUM_RE.search(s) -- handles suffixes ("5.0 kW")

    Rejects: NaN, inf (would poison aggregates), ambiguous commas
    ("1,5,0", "1,500" with 3-digit tail -> cannot disambiguate).
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        f = float(value)
    elif isinstance(value, str):
        s = value.strip()
        if not s:
            return None
        low = s.lower()
        if "invalid" in low or "unknown" in low or "unavailable" in low:
            return None
        # EU decimal: exactly one comma, no dot; only if tail is
        # 1-2 digits (decimal fraction) or leading 0 (0,5)
        # v1.19.9 #637: pre-fix had `if len(parts) == 2: ... else:
        # return None` but count(",")==1 guarantees split(",") yields
        # exactly 2 parts -- the else was dead code (never reached,
        # never coverable). Removed.
        if s.count(",") == 1 and "." not in s:
            int_part, frac_part = s.lstrip("-").split(",")
            if frac_part and (
                len(frac_part) <= 2 or int_part in ("0", "")
            ):
                s = s.replace(",", ".")
            else:
                return None
        elif "," in s:
            return None
        # Try direct float first (scientific notation)
        try:
            f = float(s)
        except ValueError:
            # Fallback: extract first number (suffix support)
            m = _NUM_RE.search(s)
            if not m:
                return None
            try:
                f = float(m.group(0))
            except ValueError:  # pragma: no cover
                return None
    else:
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    return f
def _parse_bool(value: Any) -> bool:
    """v1.19.9 #635: robust bool parser.

    Pre-fix only accepted 'ON' string literals; rejected TRUE, yes, 1,
    and other common variants silently (returning False).
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().upper() in ("ON", "TRUE", "YES", "1")
    return False
T_REF_STOOKLIJN: float = 20.0


def _slope_delta(
    delta_c: float,
    outdoor: float | None,
) -> float | None:
    """Derive Daikin stooklijn slope correction from an LWT delta."""
    if outdoor is None:
        return None
    denom = T_REF_STOOKLIJN - outdoor
    if abs(denom) < 0.1:
        return None
    return round(delta_c / denom, 4)


@dataclass
class CopSample:
    cop: float
    lwt: float | None = None
    inlet: float | None = None
    delta_t: float | None = None
    thermal_kw: float | None = None
    elec_kw: float | None = None
    outdoor: float | None = None
    flow_lmin: float | None = None
    buh: bool = False
    defrost: bool = False
    power_stable: bool = False
    data_quality: str = 'unknown'
    mode: str = 'unknown'
    ts: float = 0.0

    @property
    def valid(self) -> bool:
        return (
            math.isfinite(self.cop)
            and self.cop > 0.0
            and not self.defrost
            and self.data_quality == 'Good'
        )


@dataclass
class StooklijnAdvies:
    state: str = 'unknown'
    huidige_lwt: float | None = None
    optimale_lwt: float | None = None
    besparing_cop_pct: float = 0.0
    comfort_impact: float = 0.0
    betrouwbaarheid: float = 0.0
    bucket: str = ''
    samples: int = 0
    setpoint_lwt: float | None = None
    doel_setpoint: float | None = None
    step_c: int = 0
    delta_c: float = 0.0
    tracking_error: float | None = None
    err_indoor: float | None = None
    urgency: float = 0.0
    comfort_cap: float | None = None
    reason: str = ''
    offset_delta_c: float = 0.0
    slope_delta: float | None = None
    outdoor: float | None = None


def parse_global_cop_attrs(attrs: dict[str, Any] | None) -> CopSample | None:
    if not attrs:
        return None
    cop = _parse_float(attrs.get('state') or attrs.get('cop'))
    if cop is None:
        return None
    flow_raw = attrs.get('flow_rate')
    flow = None
    if isinstance(flow_raw, str):
        if not flow_raw.lower().startswith('invalid'):
            flow = _parse_float(flow_raw)
    else:
        flow = _parse_float(flow_raw)
    return CopSample(
        cop=cop,
        lwt=_parse_float(attrs.get('leaving_temp')),
        inlet=_parse_float(attrs.get('inlet_temp')),
        delta_t=_parse_float(attrs.get('delta_t')),
        thermal_kw=_parse_float(attrs.get('thermal_power')),
        elec_kw=_parse_float(attrs.get('electrical_input')),
        outdoor=_parse_float(attrs.get('outdoor_temperature')),
        flow_lmin=flow,
        buh=_parse_bool(attrs.get('backup_heater_active')),
        # v1.19.9 #635: pre-fix only 'ON' string matched; bool True,
        # int 1, and lowercase variants silently became False, letting
        # defrost samples pass the classifier as valid. Use _parse_bool
        # which accepts all variants (same helper as power_stable).
        defrost=_parse_bool(attrs.get('defrost_operation')),
        power_stable=_parse_bool(attrs.get('power_stable')),
        data_quality=str(attrs.get('data_quality', 'unknown')),
    )


def _temperature(value: float | None) -> float | None:
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
        return None
    return value


def bucket_for_outdoor(temp: float | None) -> str:
    temp = _temperature(temp)
    if temp is None:
        return 'unknown'
    lo = int(temp // 2) * 2
    if lo < -10:
        return '-10-'
    if lo >= 20:
        return '20+'
    return f"{lo}-{lo + 2}"


def _group_by_bucket(samples: list[CopSample]) -> dict[str, list[CopSample]]:
    out: dict[str, list[CopSample]] = {}
    for s in samples:
        if not s.valid:
            continue
        b = bucket_for_outdoor(s.outdoor)
        out.setdefault(b, []).append(s)
    return out


def _avg(xs: list[float]) -> float | None:
    return sum(xs) / len(xs) if xs else None


# #415: sentinel, tracking_lwt not given -> last heating sample (legacy)
_LEGACY: Any = object()


# #582: a room that stayed above the comfort maximum on recent days asks for
# a cooler curve, whatever the COP history of the band says
OVERHEAT_NO_OVERRIDE = ('no_recent_heating', 'unit_tracking_behind')


def analyze_stooklijn(
    samples: list[CopSample],
    comfort_min: float = 20.0,
    indoor_avg: float | None = None,
    *,
    now: float | None = None,
    setpoint_lwt: float | None = None,
    comfort_max: float = 24.0,
    rt_setpoint: float | None = None,
    tracking_lwt: Any = _LEGACY,
    overheat_k: float | None = None,
    room_settled: bool = True,
    live_outdoor: Any = _LEGACY,
) -> StooklijnAdvies:
    """Heating-curve advice. ``overheat_k`` (#582): how far the room's day
    mean stayed above ``comfort_max`` on the last days while the unit heated.
    ``room_settled`` (#623): ``indoor_avg`` is a mean over a time frame; only
    then may the room alone move the curve (see ``_room_override``).
    The coordinator always supplies ``live_outdoor``, including None when
    unavailable. Omitting it retains the historical-only analyzer interface.
    """
    indoor_avg = _temperature(indoor_avg)
    advies = _analyze_stooklijn(
        samples, comfort_min, indoor_avg, now=now, setpoint_lwt=setpoint_lwt,
        comfort_max=comfort_max, rt_setpoint=rt_setpoint, tracking_lwt=tracking_lwt,
        live_outdoor=live_outdoor,
    )
    advies = _overheat_override(advies, overheat_k, indoor_avg, comfort_min, setpoint_lwt)
    if room_settled:
        _room_override(advies, indoor_avg, comfort_min, comfort_max, setpoint_lwt)
    _guard_step(advies, indoor_avg, comfort_min, comfort_max, setpoint_lwt)
    return advies


ROOM_STEP_K = 0.5          # #623: 1 K of curve per 0.5 K of settled room error
ROOM_WARM_K = 1.0          # lower from 1 K too warm (the card's r_warm), raise
                           # from ROOM_OK_K too cold (the card's r_cool)
ROOM_OVERRIDE_FROM = ('keep', 'raise_lwt')


def _set_step(advies: StooklijnAdvies, step: int, setpoint_lwt: float | None, reason: str) -> None:
    advies.state = 'lower_lwt' if step < 0 else 'raise_lwt' if step else 'keep'
    advies.reason = reason
    advies.step_c = abs(step)
    advies.delta_c = float(step)
    advies.doel_setpoint = round(setpoint_lwt + step, 1) if step and setpoint_lwt is not None else None
    advies.besparing_cop_pct = min(abs(step) * 2.0, 15.0) if step < 0 else 0.0
    advies.comfort_impact = round(step * K_EMIT_DEFAULT, 2)
    advies.offset_delta_c = advies.delta_c
    advies.slope_delta = _slope_delta(advies.delta_c, advies.outdoor)


def _guard_step(advies: StooklijnAdvies, indoor_avg: float | None, comfort_min: float,
                comfort_max: float, setpoint_lwt: float | None) -> None:
    """Directional guard on the actual whole-degree action, after overrides."""
    if not advies.step_c:
        return
    if indoor_avg is None:
        _set_step(advies, 0, setpoint_lwt, 'no_indoor_sensor')
        return
    lower = advies.delta_c < 0
    headroom = indoor_avg - comfort_min if lower else comfort_max - indoor_avg
    cap = max(0.0, headroom / K_EMIT_DEFAULT)
    advies.comfort_cap = round(cap, 2)
    # Absorb floating-point error at an exact whole-degree boundary.
    supported = min(advies.step_c, math.floor(cap + 1e-9))
    if supported < advies.step_c:
        reason = advies.reason if supported else (
            'comfort_floor_reached' if lower else 'comfort_ceiling_reached'
        )
        _set_step(advies, -supported if lower else supported, setpoint_lwt, reason)


def _room_override(advies: StooklijnAdvies, indoor_avg: float | None, comfort_min: float,
                   comfort_max: float, setpoint_lwt: float | None) -> None:
    """#623 (HVAC): the room against its own setpoint, over a settled time frame.

    The bucket comparison above only moves the curve when the target differs
    from what the unit ran before in this weather: a room that sits 1 K too
    warm (or too cold) on a curve equal to its history stayed "keep"
    forever. A room mean more than ROOM_WARM_K above its setpoint lowers the
    curve (1 K per 0.5 K, at most LWT_STEP_MAX), also while the water is
    below its target (the room is warm anyway). A room mean more than
    ROOM_OK_K below raises it only when the water was judged to reach its
    target (tracking measured and within tolerance): a unit that is behind,
    still warming up or holding back is not helped by a higher target.
    """
    err = advies.err_indoor
    if err is None or indoor_avg is None or advies.huidige_lwt is None or advies.reason == 'no_recent_heating':
        return
    step = int(min(LWT_STEP_MAX, max(LWT_STEP_MIN, round(abs(err) / ROOM_STEP_K))))
    if err < -ROOM_WARM_K and indoor_avg >= comfort_min and (
            advies.state in ROOM_OVERRIDE_FROM or (advies.state == 'lower_lwt' and advies.step_c < step)):
        _set_step(advies, -step, setpoint_lwt, 'room_above_setpoint')
        return
    te = advies.tracking_error
    if (err > ROOM_OK_K and indoor_avg < comfort_max and advies.state == 'keep'
            and advies.reason in ('within_deadband', 'low_confidence', 'comfort_ceiling_reached', 'insufficient_samples', '')
            and te is not None and abs(te) <= LWT_TRACKING_TOLERANCE):
        _set_step(advies, step, setpoint_lwt, 'room_below_setpoint')


def _overheat_override(advies: StooklijnAdvies, overheat_k: float | None, indoor_avg: float | None,
                       comfort_min: float, setpoint_lwt: float | None) -> StooklijnAdvies:
    """#582: the room's day mean above the comfort maximum lowers the curve."""
    if (overheat_k is None or overheat_k <= 0 or advies.state not in ('keep', 'raise_lwt')
            or advies.huidige_lwt is None or advies.reason in OVERHEAT_NO_OVERRIDE
            or (indoor_avg is not None and indoor_avg < comfort_min)):
        return advies
    step = int(min(LWT_STEP_MAX, max(LWT_STEP_MIN, round(overheat_k / K_EMIT_DEFAULT))))
    _set_step(advies, -step, setpoint_lwt, 'room_too_warm')
    return advies


def _analyze_stooklijn(
    samples: list[CopSample],
    comfort_min: float = 20.0,
    indoor_avg: float | None = None,
    *,
    now: float | None = None,
    setpoint_lwt: float | None = None,
    comfort_max: float = 24.0,
    rt_setpoint: float | None = None,
    tracking_lwt: Any = _LEGACY,
    live_outdoor: Any = _LEGACY,
) -> StooklijnAdvies:
    """Heating-curve advice from the COP history of the outdoor band.

    ``tracking_lwt`` (#415): the LWT measured at the same moment as
    ``setpoint_lwt``. The coordinator passes the live R1T while the
    compressor runs steadily, else None (no tracking judgement). Left
    out, the last heating sample is used (legacy contract).
    """
    advies = StooklijnAdvies()
    _input_len = len(samples)
    samples = [s for s in samples if s.mode in ('heating', 'unknown')]
    if _input_len > 0 and not samples:
        advies.state = 'no_data'
        advies.reason = 'no_recent_heating'
        return advies
    grouped = _group_by_bucket(samples)
    if not grouped:
        return advies
    # 52b2: recent selection = laatste 'heating' binnen 48u window
    now_ts = now if now is not None else time.time()
    recent = None
    for s in reversed(samples):
        if not s.valid:
            continue
        if s.ts > 0 and (now_ts - s.ts) > STOOKLIJN_RECENT_WINDOW_S:
            continue
        recent = s
        break
    if recent is None:
        advies.state = 'no_data'
        advies.reason = 'no_recent_heating'
        return advies
    outdoor = recent.outdoor if live_outdoor is _LEGACY else live_outdoor
    current_bucket = bucket_for_outdoor(outdoor)
    advies.bucket = current_bucket
    advies.outdoor = _temperature(outdoor)
    bucket_samples = grouped.get(current_bucket, [])
    # COP-only rows are still useful in the diagnostic summary but a
    # temperature fit must be based on paired observations in this band.
    lwts = [lwt for sample in bucket_samples
            if (lwt := _temperature(sample.lwt)) is not None and current_bucket != 'unknown']
    if live_outdoor is _LEGACY:
        reference_lwt = _temperature(recent.lwt)
    else:
        reference_lwt = lwts[-1] if lwts else None
    advies.huidige_lwt = reference_lwt
    advies.setpoint_lwt = setpoint_lwt
    advies.samples = len(lwts)
    advies.betrouwbaarheid = min(len(lwts) / 10.0, 1.0)
    avg_lwt = _avg(lwts)
    if current_bucket == 'unknown' or not bucket_samples:
        advies.state = 'no_data'
        advies.reason = 'insufficient_samples'
        return advies
    if avg_lwt is None or len(lwts) < 5:
        advies.reason = 'insufficient_samples'
        return advies
    if len(lwts) < 18:
        advies.reason = 'insufficient_samples'
    advies.optimale_lwt = round(avg_lwt, 1)
    if reference_lwt is None:
        return advies
    if setpoint_lwt is None:
        # Without a live water target, compare the measured band, then let
        # the same final comfort guard constrain the proposed action.
        diff = reference_lwt - avg_lwt
        if indoor_avg is not None and indoor_avg < comfort_min and diff >= -1.5:
            advies.state = 'keep'
            advies.reason = 'comfort_floor_reached'
        elif abs(diff) > 1.5:
            _set_step(advies, -2 if diff > 0 else 2, None, '')
        else:
            _set_step(advies, 0, None, advies.reason)
        return advies
    # B13: dynamic LWT step vs setpoint + comfort dual-loop
    _track = reference_lwt if tracking_lwt is _LEGACY else tracking_lwt
    advies.tracking_error = (
        round(setpoint_lwt - float(_track), 2)
        if isinstance(_track, (int, float)) and not isinstance(_track, bool)
        else None
    )
    if rt_setpoint is not None and indoor_avg is not None:
        advies.err_indoor = round(rt_setpoint - indoor_avg, 2)
    if indoor_avg is None:
        advies.state = 'keep'
        advies.step_c = 0
        advies.delta_c = 0.0
        advies.reason = 'no_indoor_sensor'
        return advies
    diff_cop = setpoint_lwt - avg_lwt
    advies.urgency = round(min(abs(diff_cop) / LWT_STEP_MAX, 1.0), 3)
    if diff_cop > 0:
        comfort_cap = max(0.0, (indoor_avg - comfort_min) / K_EMIT_DEFAULT)
    else:
        comfort_cap = max(0.0, (comfort_max - indoor_avg) / K_EMIT_DEFAULT)
    advies.comfort_cap = round(comfort_cap, 2)
    target = min(abs(diff_cop), comfort_cap, LWT_STEP_MAX)
    target *= advies.betrouwbaarheid
    _tracking_behind = (
        advies.tracking_error is not None
        and abs(advies.tracking_error) > LWT_TRACKING_TOLERANCE
    )
    if _tracking_behind:
        target *= 0.5
    if target + 1e-9 < LWT_STEP_MIN:
        advies.state = 'keep'
        advies.step_c = 0
        advies.delta_c = 0.0
        if _tracking_behind:
            advies.reason = 'unit_tracking_behind'
        elif abs(diff_cop) < COMFORT_TOLERANCE:
            advies.reason = 'within_deadband'
        elif comfort_cap < LWT_STEP_MIN:
            advies.reason = ('comfort_floor_reached' if diff_cop > 0
                             else 'comfort_ceiling_reached')
        else:
            advies.reason = 'low_confidence'
        return advies
    # A warmer curve only makes sense when the room is too cold, a cooler one
    # only when the room is not: the advice never contradicts the comfort
    # reading (Tweakers: "raise the curve, the room stays below its setpoint"
    # next to "comfortable: room 22.5 for a setpoint of 22").
    if diff_cop < 0:
        cold = (advies.err_indoor > ROOM_OK_K if advies.err_indoor is not None
                else indoor_avg < comfort_min)
        if not cold:
            advies.state = 'keep'
            advies.step_c = 0
            advies.delta_c = 0.0
            advies.reason = 'room_warm_enough'
            return advies
    elif advies.err_indoor is not None and advies.err_indoor > ROOM_OK_K:
        advies.state = 'keep'
        advies.step_c = 0
        advies.delta_c = 0.0
        advies.reason = 'comfort_floor_reached'
        return advies
    step_c = min(int(target + 0.5), int(LWT_STEP_MAX))
    _set_step(advies, -step_c if diff_cop > 0 else step_c, setpoint_lwt, '')
    return advies


def _bucket_sort_key(k: str) -> int:
    if k == 'unknown':
        return 9999
    if k == '20+':
        return 20
    if k == '-10-':
        return -10
    m = re.match(r'(-?\d+)', k)
    return int(m.group(1)) if m else 0


FLAT_CURVE_MIN_SPAN_K = 10.0   # #582: outdoor span of the bands compared
FLAT_CURVE_MAX_LWT_K = 2.0     # LWT change over that span that reads as flat
FLAT_CURVE_MIN_N = 20


def curve_flatness(buckets: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    """#582: a weather curve lowers the flow temperature as it gets milder. The
    same LWT from frost to mild weather (a fixed flow temperature or a flat
    curve) overheats the house on mild days."""
    pts = sorted((_bucket_sort_key(k), float(v['lwt'])) for k, v in buckets.items()
                 if isinstance(v, dict) and isinstance(v.get('lwt'), (int, float))
                 and (v.get('n_paired', v.get('n')) or 0) >= FLAT_CURVE_MIN_N and k != 'unknown')
    if len(pts) < 3 or pts[-1][0] - pts[0][0] < FLAT_CURVE_MIN_SPAN_K:
        return None
    lwts = [lwt for _, lwt in pts]
    spread = round(max(lwts) - min(lwts), 1)
    return {'flat': spread <= FLAT_CURVE_MAX_LWT_K, 'lwt_spread_c': spread,
            'outdoor_span_k': pts[-1][0] - pts[0][0]}


def bucket_summary(
    samples: list[CopSample],
    *,
    include_modes: tuple[str, ...] | None = ('heating', 'unknown'),
) -> dict[str, dict[str, Any]]:
    """Summarize COP samples per outdoor-temperature bucket.

    By default only heating-related samples (heating and unknown)
    are considered, matching analyze_stooklijn. Pass
    include_modes=None to disable filtering (diagnostics use only).
    """
    if include_modes is not None:
        samples = [s for s in samples if s.mode in include_modes]
    grouped = _group_by_bucket(samples)
    items: list[tuple[int, str, dict[str, Any]]] = []
    for k, group in grouped.items():
        cops = [s.cop for s in group]
        lwts = [lwt for sample in group if (lwt := _temperature(sample.lwt)) is not None]
        items.append((
            _bucket_sort_key(k), k, {
                'cop': round(sum(cops) / len(cops), 2),
                'n': len(group),
                'n_paired': len(lwts) if k != 'unknown' else 0,
                'lwt': round(sum(lwts) / len(lwts), 1) if lwts else None,
            },
        ))
    items.sort(key=lambda t: t[0])
    return {k: v for _, k, v in items}
