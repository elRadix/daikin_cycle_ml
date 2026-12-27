"""Compressor cycle detection for Daikin Cycle ML."""
from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from ..const import (
    ATTR_3WAY_VALVE,
    ATTR_BUH_STEP1,
    ATTR_BUH_STEP2,
    ATTR_COMPRESSOR_ON_P1P2,
    ATTR_COP,
    ATTR_DEFROST_OPERATION,
    ATTR_FLOW_SENSOR,
    ATTR_INLET_WATER_R4T,
    ATTR_INV_FREQUENCY_RPS,
    ATTR_IU_OPERATION_MODE,
    ATTR_LEAVING_WATER_AFTER_BUH,
    ATTR_LEAVING_WATER_BEFORE_BUH,
    ATTR_OPERATION_MODE,
    ATTR_OUTDOOR_AIR_R1T,
    ATTR_WATER_PUMP_OPERATION,
    DEFAULT_COMPRESSOR_RPS_THRESHOLD,
    DEFAULT_FALLBACK_POWER_THRESHOLD_W,
    DEFROST_BUH_RECOVERY_S,
    MAX_CYCLE_DURATION_S,
    MAX_THERMAL_KW,
    MIN_THERMAL_SAMPLES,
    OP_MODE_COOLING,
    OP_MODE_DHW,
    OP_MODE_HEATING,
    STATE_IDLE,
    STATE_RUNNING,
    tolerant_on,
)
from .attribute_compat import build_compat_view
from .thermal import flow_reversed

_LOGGER = logging.getLogger(__name__)

_MODE_MAP = {
    "heating": OP_MODE_HEATING.lower(),
    "cooling": OP_MODE_COOLING.lower(),
    "dhw": OP_MODE_DHW.lower(),
}


def _safe_float(value: Any) -> float | None:
    """Return value as float if it is a real number, else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


MAX_RESUME_GAP_S: float = 6 * 3600.0
# #421: a sample counts for the time since the previous one, at most 5 min
MAX_TICK_GAP_S: float = 300.0
# #454: some units (EDLA monobloc) stop the compressor for a few minutes
# inside a defrost (4-way valve reversal). While the unit reports defrost,
# a compressor stop keeps the run open, up to this long.
DEFROST_HOLD_MAX_S: float = 20 * 60.0
"""Maximum gap (seconds) at which a RUNNING detector state may be resumed."""


PUMP_OFF_MAX_SAMPLES: int = 20
"""Consecutive pump-off samples in RUNNING before closing the cycle."""


VALVE_DEBOUNCE_S: float = 30.0
"""Debounce for valve-corroborated mode transitions."""


MODE_DEBOUNCE_S: float = 60.0
"""Debounce for mode-string transitions without valve corroboration."""


def _mode_tokens(raw: str) -> set[str]:
    """Split "Heating + DHW" / "Cooling/DHW" into lowercase tokens."""
    s = raw.strip().lower().replace("/", "+")
    return {t.strip() for t in s.split("+") if t.strip()}


def _parse_valve(attrs: Mapping[str, Any]) -> str | None:
    """Return ON/OFF from 3-way valve attr, or None if absent/invalid."""
    if not isinstance(attrs, Mapping):
        return None
    raw = attrs.get(ATTR_3WAY_VALVE)
    if isinstance(raw, bool):
        return "ON" if raw else "OFF"
    if not isinstance(raw, str):
        return None
    v = raw.strip().upper()
    return v if v in ("ON", "OFF") else None


def _float_list(value: Any) -> list[float]:
    """Return a list of floats, dropping non-numeric entries."""
    if not isinstance(value, list):
        return []
    out: list[float] = []
    for item in value:
        if isinstance(item, bool):
            continue
        if isinstance(item, (int, float)):
            out.append(float(item))
    return out


def _pump_is_off(value: Any) -> bool:
    """True if pump is *explicitly* reported off.

    Recognised off-forms: ``False``, ``'OFF'``, ``'FALSE'``, ``'NO'``,
    or an empty string. Missing (``None``) and any numeric value return
    ``False`` — a missing attribute is not the same as a reported off,
    and the ESPAltherma source reports pump as str/bool, never as int.

    R307 originally used ``pump is False``, an identity check. The
    source attribute passes through attribute_reader._normalize()
    which may return ``bool``, ``str`` (``'OFF'``/``'ON'``),
    ``float``, or ``None``. When the value is not the ``False``
    singleton, the R307 close-path was skipped and the detector
    could remain RUNNING for hours (issue #49).
    """
    if value is False:
        return True
    if value is None:
        return False  # missing attr != reported off; fall-through handles it
    if isinstance(value, str):
        return value.strip().upper() in ("OFF", "FALSE", "NO", "")
    # Numerics (0, 0.0) and any other type are treated as unknown, not off:
    # the ESPAltherma source reports pump as str ("ON"/"OFF"), never as int.
    return False


def detect_compressor_on(
    attrs: Mapping[str, Any],
    options: Mapping[str, Any] | None = None,
    power_w: float | None = None,
    *,
    boiler_active: bool = False,
) -> bool:
    """True if RPS above threshold OR power above OR (flow+COP) evidence.

    v1.19.7 #261: third signal — when RPS reports "Invalid" (common during
    low modulation after defrost), the compressor is still running if the
    water pump is circulating (flow>5) AND COP shows active heat production
    (>1.5 = better than resistive heater). Confirmed on prod-1: 68/69
    samples in a 6h gap that the current detector missed have flow>5 and
    COP>1.5. The single miss is a defrost-recovery sample at COP=0.61.
    """
    opts = options or {}
    rps_thr = float(
        opts.get("compressor_rps_threshold", DEFAULT_COMPRESSOR_RPS_THRESHOLD)
    )
    pwr_thr = float(
        opts.get("fallback_power_threshold_w", DEFAULT_FALLBACK_POWER_THRESHOLD_W)
    )
    rps = _safe_float(attrs.get(ATTR_INV_FREQUENCY_RPS))
    if rps is not None and rps > rps_thr:
        return True
    # #615: a P1/P2 bridge without the frequency reports the compressor on/off
    p1p2_on = attrs.get(ATTR_COMPRESSOR_ON_P1P2)
    if rps is None and p1p2_on in ("ON", "OFF"):
        return bool(p1p2_on == "ON")
    # #514: power is evidence only while the unit's speed is unknown, or no
    # backup heater runs: a meter that carries the backup heater (P1 phase)
    # read 3 kW at a valid 0 rps and opened a 2 min "hot-water run"
    buh_on = _is_on(attrs, ATTR_BUH_STEP1) or _is_on(attrs, ATTR_BUH_STEP2)
    if power_w is not None and power_w > pwr_thr and not (rps is not None and buh_on):
        return True
    # Gas can maintain water flow after the heat pump stops, while COP is
    # still reporting the previous run. Do not let that indirect evidence
    # overrule a known zero speed during trusted boiler operation.
    if boiler_active and rps == 0.0:
        return False
    flow = _safe_float(attrs.get(ATTR_FLOW_SENSOR))
    cop = _safe_float(attrs.get(ATTR_COP))
    return flow is not None and flow > 5.0 and cop is not None and cop > 1.5


IDLE_FLOW_LPM: float = 1.0
RAMP_DOWN_S: float = 180.0   # #1628: the pump runs on for up to 2 min with the label "DHW"


def idle_dhw_label(attrs: Mapping[str, Any]) -> bool:
    """#1482: the indoor unit reads "DHW" as its idle label, not a tank run.

    When the room thermostat turns off, the I/U operation mode changes to
    "DHW" while the compressor ramps down for a minute or two (see also
    #582). A tank run has the 3-way valve on the tank; here the valve
    explicitly reports the space circuit and no water flows. Without a
    valve or flow reading nothing changes.
    """
    if classify_mode(attrs) != "dhw" or _parse_valve(attrs) != "OFF":
        return False
    flow = _safe_float(attrs.get(ATTR_FLOW_SENSOR))
    return flow is not None and flow < IDLE_FLOW_LPM


def classify_mode(attrs: Mapping[str, Any]) -> str:
    """Return "heating"|"cooling"|"dhw"|"unknown".

    Token-based matching handles compound I/U modes like
    "Heating + DHW" and "Cooling/DHW". DHW wins because the 3-way
    valve is diverted to the tank and heating is paused (not
    concurrent). Reference: issue #116, handoff v91.0 R441/R442.
    """
    for raw in (attrs.get(ATTR_IU_OPERATION_MODE), attrs.get(ATTR_OPERATION_MODE)):
        if isinstance(raw, str):
            mode = _mode_from_text(raw)
            if mode != "unknown":
                return mode
    return "unknown"


def _mode_from_text(raw: str) -> str:
    """Mode of one operation-mode text (#413).

    Exact tokens first; then, like ESPAltherma's own statistics, a text
    containing "cool" is cooling ("Auto Cool", "Cooling Storage") and one
    containing "heat" is heating ("Auto Heat", "Heating Storage").
    """
    tokens = _mode_tokens(raw)
    if OP_MODE_DHW.lower() in tokens:
        return "dhw"
    for key, val in _MODE_MAP.items():
        if val in tokens:
            return key
    low = raw.lower()
    if "cool" in low:
        return "cooling"
    if "heat" in low:
        return "heating"
    return "unknown"


def _compute_dt(attrs: Mapping[str, Any]) -> float | None:
    """Magnitude of leaving-minus-inlet water temperature, abs.

    #423: leaving = R1T (before the BUH), the heat pump's own leaving
    temperature; R2T (after the BUH) only as fallback. With R2T the BUH's
    heat inflated dT while it ran.
    """
    leaving = _safe_float(attrs.get(ATTR_LEAVING_WATER_BEFORE_BUH))
    if leaving is None:
        leaving = _safe_float(attrs.get(ATTR_LEAVING_WATER_AFTER_BUH))
    inlet = _safe_float(attrs.get(ATTR_INLET_WATER_R4T))
    if leaving is None or inlet is None:
        return None
    return abs(leaving - inlet)


def _is_on(attrs: Mapping[str, Any], key: str) -> bool:
    """#308: delegate to tolerant_on."""
    return tolerant_on(attrs.get(key))




def _apply_thermal_sanity_gate(
    thermal_kw_avg: float | None,
    *,
    n_samples: int | None = None,
) -> float | None:
    """v1.13.0 #129: NULL thermal_kw_avg on physical impossibilities.

    Magnitude gate only -- a single steady-state sample is a valid
    measurement; 0-sample artifacts land in the extreme (>MAX) bucket.
    """
    if n_samples is not None and n_samples < MIN_THERMAL_SAMPLES:
        _LOGGER.info(
            "thermal_kw_avg: n=%d < MIN=%d, nulling",
            n_samples, MIN_THERMAL_SAMPLES,
        )
        return None
    if thermal_kw_avg is not None and thermal_kw_avg > MAX_THERMAL_KW:
        _LOGGER.info(
            "thermal_kw_avg %.2f > MAX_THERMAL_KW %.2f, nulling",
            thermal_kw_avg, MAX_THERMAL_KW,
        )
        return None
    return thermal_kw_avg
class CycleDetector:
    """Stateful detector: idle <-> running, emits cycle record on close."""

    def __init__(self, options: Mapping[str, Any] | None = None, dhw_present: bool = True) -> None:
        self._options = dict(options or {})
        self._dhw_present = dhw_present
        self._state = STATE_IDLE
        self._start_ts: float | None = None
        self._mode: str = "unknown"
        self._last_seen_ts: float | None = None
        self._previous_tick_ts: float | None = None
        # #419: the compressor did not stop between the previous cycle and
        # this one (mode split or the 48 h cap): no pause, and
        # its length is a segment of a longer run, not a run of its own.
        self._continued: bool = False
        self._cap_continuation_ts: float | None = None
        self._rps_samples: list[float] = []
        self._dt_samples: list[float] = []
        self._outdoor_samples: list[float] = []
        self._buh_used = False
        self._buh_s: float = 0.0  # #421: step-weighted BUH seconds
        self._now: float | None = None
        self._defrost_seen_ts: float | None = None  # last tick with a defrost
        self._tick_dt: float = 0.0
        self._defrost_s: float = 0.0  # #421: defrost seconds in the cycle
        self._defrost_used = False
        self._defrost_hold_s = 0.0
        self._thermal_kw_samples: list[float] = []
        self._pump_off_count: int = 0
        self._pending_mode: str | None = None
        self._pending_mode_since: float = 0.0
        self._label_since: float | None = None   # #1628: "DHW" on the space circuit, in a heating or cooling run
        self._label_held = False                 # no readings now: the label gets its time again
        self._boiler_samples: int = 0
        self._boiler_heat_samples: int = 0
        self._boiler_dhw_samples: int = 0

    def _classify_mode(self, attrs: Mapping[str, Any]) -> str:
        mode = classify_mode(attrs)
        if not self._dhw_present:
            # #413: no tank -> never DHW, but a cooling run stays cooling
            return "cooling" if mode == "cooling" else "heating"
        if mode in ("heating", "cooling", "unknown") and _parse_valve(attrs) == "ON":
            return "dhw"
        return mode

    @property
    def state(self) -> str:
        return self._state

    def ramp_down(self, now: float) -> bool:
        """#1628: the run still ends as heating or cooling, although the unit says "DHW".

        The room thermostat turned off: the label changes at once, but the pump
        runs on and the 3-way valve stays on the space circuit. A label that
        lasts longer than ``RAMP_DOWN_S`` counts again: then the valve reading
        may be the one that is wrong. Time without readings is no such evidence."""
        return self._label_since is not None and (self._label_held or 0 <= now - self._label_since < RAMP_DOWN_S)

    def _watch_label(self, attrs: Mapping[str, Any], now: float, broken: bool) -> None:
        self._label_held = False
        if (self._state != STATE_RUNNING or self._mode not in ("heating", "cooling")
                or classify_mode(attrs) != "dhw" or _parse_valve(attrs) != "OFF"):
            self._label_since = None
        elif self._label_since is None or broken:
            self._label_since = now

    def interrupt_interval(self) -> None:
        """Keep the open run, without carrying elapsed time or debounce evidence."""
        self._previous_tick_ts = None
        self._pending_mode = None
        self._pending_mode_since = 0.0
        self._label_held = self._label_since is not None

    def snapshot(self) -> dict[str, Any]:
        return {
            "state": self._state,
            "start_ts": self._start_ts,
            "mode": self._mode,
            "rps_samples": len(self._rps_samples),
            "dt_samples": len(self._dt_samples),
            "buh_used": self._buh_used,
            "defrost_used": self._defrost_used,
        }

    def partial_record(self, now: float) -> dict[str, Any]:
        """Return a scoreable record for the in-progress cycle (#316).

        Empty dict when IDLE. Does not mutate state; safe to call on
        every tick. Used by the live-quality refresh so quality_today
        shows a running score during long cycles instead of 0% until
        the close.
        """
        if self._state != STATE_RUNNING or self._start_ts is None:
            return {}
        start = self._start_ts
        duration = max(0, int(now - start))
        rps_avg = (
            sum(self._rps_samples) / len(self._rps_samples)
            if self._rps_samples else None
        )
        dt_avg = (
            sum(self._dt_samples) / len(self._dt_samples)
            if self._dt_samples else None
        )
        outdoor = self._outdoor_samples[-1] if self._outdoor_samples else None
        return {
            "start_ts": start,
            "end_ts": now,
            "duration_s": duration,
            "mode": self._mode,
            "thermal_kw_avg": _apply_thermal_sanity_gate(
                sum(self._thermal_kw_samples) / len(self._thermal_kw_samples)
                if self._thermal_kw_samples else None,
                n_samples=len(self._thermal_kw_samples),
            ),
            "rps_max": max(self._rps_samples) if self._rps_samples else None,
            "rps_avg": rps_avg,
            "dT_max": max(self._dt_samples) if self._dt_samples else None,
            "dT_avg": dt_avg,
            "outdoor_temp": outdoor,
            "buh_used": self._buh_used,
            "defrost_used": self._defrost_used,
        }

    def to_dict(self) -> dict[str, Any]:
        """Serialize an active run or a recently observed hard-cap boundary."""
        if self._state != STATE_RUNNING:
            if self._cap_continuation_ts is None:
                return {}
            return {"state": STATE_IDLE, "cap_continuation_ts": self._cap_continuation_ts}
        return {
            "state": self._state,
            "start_ts": self._start_ts,
            "last_seen_ts": self._last_seen_ts,
            "continued": self._continued,
            "mode": self._mode,
            "rps_samples": list(self._rps_samples),
            "dt_samples": list(self._dt_samples),
            "outdoor_samples": list(self._outdoor_samples),
            "buh_used": self._buh_used,
            "buh_s": self._buh_s,
            "defrost_s": self._defrost_s,
            "defrost_hold_s": self._defrost_hold_s,
            "defrost_seen_ts": self._defrost_seen_ts,
            "defrost_used": self._defrost_used,
            "thermal_kw_samples": list(self._thermal_kw_samples),
            "pending_mode": self._pending_mode,
            "pending_mode_since": self._pending_mode_since,
            "boiler_samples": self._boiler_samples,
            "boiler_heat_samples": self._boiler_heat_samples,
            "boiler_dhw_samples": self._boiler_dhw_samples,
        }

    def restore_from_dict(self, payload: Any, now: float) -> None:
        """Restore fresh run or cap state; ignore invalid or stale payloads."""
        if not isinstance(payload, dict) or not payload:
            return
        if payload.get("state") == STATE_IDLE:
            cap_ts = _safe_float(payload.get("cap_continuation_ts"))
            if cap_ts is not None and 0 <= now - cap_ts <= MAX_TICK_GAP_S:
                self._cap_continuation_ts = cap_ts
            return
        if payload.get("state") != STATE_RUNNING:
            return
        start_ts = payload.get("start_ts")
        if isinstance(start_ts, bool) or not isinstance(start_ts, (int, float)):
            return
        # #417: the gap is the time the detector did not see the cycle
        # (HA down), not the run's age: prod-1 runs last up to 11 h, and a
        # restart late in a run dropped all of it. Payloads written before
        # #417 have no last_seen_ts and fall back to start_ts.
        seen = payload.get("last_seen_ts")
        ref = (
            float(seen)
            if isinstance(seen, (int, float)) and not isinstance(seen, bool)
            else float(start_ts)
        )
        if not 0 <= start_ts <= ref <= now:
            return
        gap = now - ref
        if gap > MAX_RESUME_GAP_S:
            _LOGGER.warning(
                "Detector resume gap %.0fs exceeds max %.0fs; abandoning cycle",
                gap, MAX_RESUME_GAP_S,
            )
            return
        self._state = STATE_RUNNING
        self._start_ts = float(start_ts)
        # Keep the observation for a subsequent save, without attributing
        # the interval across restart to the first new sample.
        self._last_seen_ts = ref
        self._previous_tick_ts = None
        self._mode = str(payload.get("mode") or "unknown")
        self._continued = payload.get("continued") is True
        self._rps_samples = _float_list(payload.get("rps_samples"))
        self._dt_samples = _float_list(payload.get("dt_samples"))
        self._outdoor_samples = _float_list(payload.get("outdoor_samples"))
        self._buh_used = bool(payload.get("buh_used", False))
        _bs = payload.get("buh_s")
        self._buh_s = (
            float(_bs) if isinstance(_bs, (int, float)) and not isinstance(_bs, bool)
            else 0.0
        )
        _ds = payload.get("defrost_s")
        self._defrost_s = (
            float(_ds) if isinstance(_ds, (int, float)) and not isinstance(_ds, bool)
            else 0.0
        )
        self._defrost_used = bool(payload.get("defrost_used", False))
        hold = _safe_float(payload.get("defrost_hold_s"))
        self._defrost_hold_s = (
            min(hold, DEFROST_HOLD_MAX_S)
            if hold is not None and 0 <= hold <= DEFROST_HOLD_MAX_S + MAX_TICK_GAP_S else 0.0
        )
        defrost_seen = _safe_float(payload.get("defrost_seen_ts"))
        self._defrost_seen_ts = (
            defrost_seen if defrost_seen is not None
            and defrost_seen <= ref and 0 <= now - defrost_seen <= DEFROST_BUH_RECOVERY_S else None
        )
        self._thermal_kw_samples = _float_list(payload.get("thermal_kw_samples"))
        _pm = payload.get("pending_mode")
        self._pending_mode = _pm if isinstance(_pm, str) else None
        _pms = payload.get("pending_mode_since")
        self._pending_mode_since = (
            float(_pms)
            if isinstance(_pms, (int, float)) and not isinstance(_pms, bool)
            else 0.0
        )
        _bs = payload.get("boiler_samples")
        self._boiler_samples = (
            int(_bs) if isinstance(_bs, int) and not isinstance(_bs, bool) else 0
        )
        _bhs = payload.get("boiler_heat_samples")
        self._boiler_heat_samples = (
            int(_bhs) if isinstance(_bhs, int) and not isinstance(_bhs, bool) else 0
        )
        _bds = payload.get("boiler_dhw_samples")
        self._boiler_dhw_samples = (
            int(_bds) if isinstance(_bds, int) and not isinstance(_bds, bool) else 0
        )

    def _reset_running(self) -> None:
        self._state = STATE_IDLE
        self._start_ts = None
        self._mode = "unknown"
        self._label_since = None
        self._label_held = False
        self._rps_samples = []
        self._dt_samples = []
        self._outdoor_samples = []
        self._buh_used = False
        self._buh_s = 0.0
        self._defrost_s = 0.0
        self._defrost_used = False
        self._defrost_hold_s = 0.0
        self._thermal_kw_samples = []
        self._pump_off_count = 0
        self._pending_mode = None
        self._pending_mode_since = 0.0
        self._boiler_samples = 0
        self._boiler_heat_samples = 0
        self._boiler_dhw_samples = 0

    def _accumulate(self, attrs: Mapping[str, Any]) -> None:
        rps = _safe_float(attrs.get(ATTR_INV_FREQUENCY_RPS))
        if rps is not None:
            self._rps_samples.append(rps)
        dt = _compute_dt(attrs)
        if dt is not None:
            self._dt_samples.append(dt)
        out = _safe_float(attrs.get(ATTR_OUTDOOR_AIR_R1T))
        if out is not None:
            self._outdoor_samples.append(out)
        steps = int(_is_on(attrs, ATTR_BUH_STEP1)) + int(_is_on(attrs, ATTR_BUH_STEP2))
        defrost = _is_on(attrs, ATTR_DEFROST_OPERATION)
        now: float | None = getattr(self, "_now", None)
        if defrost and now is not None:
            self._defrost_seen_ts = now
        last: float | None = getattr(self, "_defrost_seen_ts", None)
        # BUH during a defrost and while the water recovers belongs to the
        # defrost (its own penalty): it says nothing about the run
        in_defrost = defrost or (last is not None and now is not None and now - last <= DEFROST_BUH_RECOVERY_S)
        if steps and not in_defrost:
            self._buh_used = True
            # #421: BUH time per cycle, step 2 counts double (2 x 3 kW)
            self._buh_s += self._tick_dt * steps
        if defrost:
            self._defrost_used = True
            self._defrost_s += self._tick_dt
        flow = _safe_float(attrs.get(ATTR_FLOW_SENSOR))
        if flow is not None and dt is not None and dt > 0:
            # P = m_dot * cp * dT ; m_dot = flow_lmin/60 kg/s ; cp = 4.18 kJ/kgK
            kw = (flow / 60.0) * 4.18 * dt
            # The quality dT is a magnitude. During a proven reversal it
            # describes heat taken out, not positive delivered output.
            self._thermal_kw_samples.append(
                0.0 if defrost and flow_reversed(dict(attrs), self._mode) else kw
            )

    def _close(self, now: float) -> dict[str, Any]:
        start = self._start_ts or now
        duration = max(0, int(now - start))
        rps_avg = (
            sum(self._rps_samples) / len(self._rps_samples)
            if self._rps_samples else None
        )
        dt_avg = (
            sum(self._dt_samples) / len(self._dt_samples)
            if self._dt_samples else None
        )
        outdoor = (
            self._outdoor_samples[-1] if self._outdoor_samples else None
        )
        record = {
            "start_ts": start,
            "end_ts": now,
            "duration_s": duration,
            "mode": self._mode,
            "thermal_kw_avg": _apply_thermal_sanity_gate(
                sum(self._thermal_kw_samples) / len(self._thermal_kw_samples)
                if self._thermal_kw_samples else None,
                n_samples=len(self._thermal_kw_samples),
            ),
            "rps_max": max(self._rps_samples) if self._rps_samples else None,
            "rps_avg": rps_avg,
            "dT_max": max(self._dt_samples) if self._dt_samples else None,
            "dT_avg": dt_avg,
            "outdoor_temp": outdoor,
            "buh_used": self._buh_used,
            "buh_s": round(self._buh_s, 1),
            "defrost_s": round(self._defrost_s, 1),
            "defrost_used": self._defrost_used,
            "boiler_contribution_samples": self._boiler_samples,
            "boiler_heat_samples": self._boiler_heat_samples,
            "boiler_dhw_samples": self._boiler_dhw_samples,
            "ended_by": "stop",
            "continued": self._continued,
        }
        self._continued = False
        self._cap_continuation_ts = None
        self._reset_running()
        return record

    def _split_mode(self, attrs: Mapping[str, Any]) -> str:
        """Mode evidence for a split of a running cycle.

        The indoor mode (I/U operation mode) when the source has it. #487:
        an EDLA ESPAltherma v1 definition has no I/U operation mode, and its
        "Operation Mode" is the outdoor unit's refrigerant mode, which stays
        "Heating" while the tank is heated; there the 3-way valve is the only
        DHW signal. It is only read while the compressor runs (the valve
        rests ON after a power loss, with the compressor off).
        """
        mode = classify_mode(attrs)
        if mode == "dhw" and idle_dhw_label(attrs):
            return "unknown"          # #1482: a heating run ramping down
        if mode == "dhw" and self._now is not None and self.ramp_down(self._now):
            return "unknown"          # #1628: the same, with the pump still running
        if not self._dhw_present:
            # Opening has a heating fallback; an ignored DHW reading is
            # not evidence that an already running cooling cycle switched.
            return "unknown" if mode == "dhw" else mode
        if isinstance(attrs.get(ATTR_IU_OPERATION_MODE), str):
            return mode
        if _parse_valve(attrs) == "ON" and mode in ("heating", "unknown"):
            return "dhw"
        return mode

    def _should_split(self, attrs: Mapping[str, Any], now: float) -> bool:
        """Debounce a change in the operating mode without a compressor stop.

        Require recognizable mode evidence. Valve ON corroborates a DHW
        mode reported by the indoor unit and shortens the usual debounce
        from 60 s to 30 s; a valve-only indication uses 60 s (#487).
        """
        current = self._split_mode(attrs)
        if current == self._mode or current == "unknown" or (
            self._mode == "unknown" and current != "dhw"
        ):
            self._pending_mode = None
            self._pending_mode_since = 0.0
            return False

        debounce = MODE_DEBOUNCE_S
        if (
            current == "dhw"
            and isinstance(attrs.get(ATTR_IU_OPERATION_MODE), str)
            and _parse_valve(attrs) == "ON"
        ):
            debounce = VALVE_DEBOUNCE_S
        if self._pending_mode != current:
            self._pending_mode = current
            self._pending_mode_since = now
            return False
        return (now - self._pending_mode_since) >= debounce

    def _record_boiler_sample(
        self, *, active: bool, heat: bool, dhw: bool
    ) -> None:
        """Increment co-fire counters. M2 (v1.15.0): heat + dhw split.

        active ORs heat+dhw for backward compat (caller may pass only
        boiler_active=True without heat/dhw kwargs — older API).
        """
        if active:
            self._boiler_samples += 1
        if heat:
            self._boiler_heat_samples += 1
        if dhw:
            self._boiler_dhw_samples += 1

    def update(
        self,
        attrs: Mapping[str, Any],
        now: float,
        power_w: float | None = None,
        boiler_active: bool = False,
        boiler_heat_active: bool = False,
        boiler_dhw_active: bool = False,
    ) -> dict[str, Any] | None:
        attrs = build_compat_view(attrs)
        prev_seen = self._previous_tick_ts
        self._previous_tick_ts = now
        self._last_seen_ts = now  # #417: resume gap = downtime, not run age
        # #421: time this sample stands for (a gap > 5 min counts nothing)
        gap = now - prev_seen if prev_seen is not None else 0.0
        self._tick_dt = gap if 0.0 < gap <= MAX_TICK_GAP_S else 0.0
        broken = prev_seen is None or gap < 0 or gap > MAX_TICK_GAP_S
        if broken:
            self._pump_off_count = 0
            self._pending_mode = None
            self._pending_mode_since = 0.0
        self._now = now
        """Process one sample. Returns cycle record on close, else None.

        R307: pump=OFF in RUNNING state is a soft signal, not a hard stop,
        as long as the compressor is still running. Only after
        PUMP_OFF_MAX_SAMPLES consecutive pump-off samples is the cycle
        closed. In IDLE state pump=OFF is still an unconditional skip.

        R315: any RUNNING cycle exceeding MAX_CYCLE_DURATION_S is force-
        closed on the next tick, regardless of pump/compressor state.
        """
        pump = attrs.get(ATTR_WATER_PUMP_OPERATION)
        if self._start_ts is not None and now < self._start_ts:
            _LOGGER.debug("Clock skew detected (now < start_ts), ignoring sample")
            return None
        self._watch_label(attrs, now, broken)

        on = detect_compressor_on(attrs, self._options, power_w, boiler_active=boiler_active)
        in_defrost = _is_on(attrs, ATTR_DEFROST_OPERATION)
        rps = _safe_float(attrs.get(ATTR_INV_FREQUENCY_RPS))
        stopped = not on and not in_defrost and (
            (rps is not None and rps == 0.0) or attrs.get(ATTR_COMPRESSOR_ON_P1P2) == "OFF"
        )

        # A visible stop at the cap is a real stop, not an artificial split.
        # Unknown input still enforces the cap without claiming continuity.
        if self._state == STATE_RUNNING and self._start_ts is not None:
            if (now - self._start_ts) > MAX_CYCLE_DURATION_S:
                _LOGGER.warning(
                    "Cycle exceeded hard cap %.0fs (start=%s mode=%s); forcing close",
                    MAX_CYCLE_DURATION_S, self._start_ts, self._mode,
                )
                record = self._close(now)
                if stopped:
                    record["ended_by"] = "boiler" if boiler_active else "stop"
                else:
                    record["ended_by"] = "cap"
                    if on:
                        self._cap_continuation_ts = now
                return record

        # A transient unknown sample does not erase positive evidence at the
        # cap; an observed stop or a long gap does.
        if self._cap_continuation_ts is not None and (
            stopped or not 0 <= now - self._cap_continuation_ts <= MAX_TICK_GAP_S
        ):
            self._cap_continuation_ts = None

        if in_defrost:
            # Reversing the refrigerant flow during defrost is not a
            # heating/cooling transition. Require new evidence afterward.
            self._pending_mode = None
            self._pending_mode_since = 0.0
        if on:
            self._defrost_hold_s = 0.0

        # R307 + R772 (#285): IDLE + pump=OFF is only a skip when the
        # compressor is not running. Two cases legitimately report
        # pump=OFF while the compressor is still working:
        #   1. DHW tank warmup — 3-way valve diverts the pump, but the
        #      compressor keeps producing heat.
        #   2. ESPAltherma template drift — pump sensor value stale
        #      while RPS/flow/COP evidence says compressor is on.
        # The old unconditional early-return left the detector stuck
        # IDLE for hours (prod-1 evidence: 708min gap, 68 samples with
        # flow=17+ and cop=6+, RPS=26). Issue #285.
        if _pump_is_off(pump) and self._state == STATE_IDLE and not on:
            return None

        # R561 (issue #218): boiler-only operation is NOT an HP cycle.
        # When the hybrid gas boiler is producing heat and the HP compressor
        # is idle, skip cycle opening / close any running HP cycle. Prevents
        # phantom "short cycle" alerts on hybrid installs.
        if boiler_active and not on:
            if self._state == STATE_RUNNING:
                # #648: the hybrid's gas boiler heats the water during a
                # defrost; the run goes on once the defrost is over
                if self._defrost_hold(attrs):
                    return None
                record = self._close(now)
                # #648: the boiler took over; the pause after it is its turn
                record["ended_by"] = "boiler"
                return record
            return None

        # R307: tolerate pump-off while the compressor runs. When the
        # compressor is off, use the same defrost hold for either pump state.
        if on and _pump_is_off(pump) and self._state == STATE_RUNNING:
            self._record_boiler_sample(
                active=boiler_active, heat=boiler_heat_active, dhw=boiler_dhw_active,
            )
            self._accumulate(attrs)
            self._pump_off_count += 1
            if self._pump_off_count >= PUMP_OFF_MAX_SAMPLES:
                return self._close(now)
            return None

        self._pump_off_count = 0

        if self._state == STATE_IDLE:
            if on:
                self._state = STATE_RUNNING
                self._start_ts = now
                self._continued = self._cap_continuation_ts is not None
                self._cap_continuation_ts = None
                self._mode = self._classify_mode(attrs)
                self._tick_dt = 0.0
                self._accumulate(attrs)
                self._record_boiler_sample(
                    active=boiler_active,
                    heat=boiler_heat_active,
                    dhw=boiler_dhw_active,
                )
            return None

        if on:
            closed_segment = None
            if not in_defrost and self._should_split(attrs, now):
                mode = self._split_mode(attrs)
                closed_segment = self._close(now)
                closed_segment["ended_by"] = "split"
                self._state = STATE_RUNNING
                self._start_ts = now
                self._continued = True
                self._mode = mode
                self._tick_dt = 0.0
            # The confirming sample belongs to the new segment, just like
            # its other measurements. Close the prior segment first.
            self._record_boiler_sample(
                active=boiler_active,
                heat=boiler_heat_active,
                dhw=boiler_dhw_active,
            )
            self._accumulate(attrs)
            return closed_segment

        # #454: the compressor stops inside a defrost (EDLA: 0 rps for ~2 min
        # in a 9 min defrost). That is part of the run, not its end.
        if self._defrost_hold(attrs):
            return None

        return self._close(now)

    def _defrost_hold(self, attrs: Mapping[str, Any]) -> bool:
        """#454: keep the run open while the unit reports defrost, up to
        DEFROST_HOLD_MAX_S of compressor stop."""
        if (
            _is_on(attrs, ATTR_DEFROST_OPERATION)
            and getattr(self, "_defrost_hold_s", 0.0) < DEFROST_HOLD_MAX_S
        ):
            self._defrost_hold_s = getattr(self, "_defrost_hold_s", 0.0) + self._tick_dt
            self._accumulate(attrs)
            return True
        return False
