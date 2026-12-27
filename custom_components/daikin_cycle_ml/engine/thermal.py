"""engine/thermal.py - thermal cascade helpers (B0).

Extracted from sensor.py so coordinator can reuse the FEAT-2 cascade
without importing the sensor platform (platform-layer smell).
"""
from __future__ import annotations

from typing import (
    Any,
)

from ..const import (
    ATTR_BE_COP,
    ATTR_BIVALENT_OPERATION,
    ATTR_BOILER_DHW_DEMAND,
    ATTR_BOILER_OPERATION_DEMAND,
    ATTR_DHW_TANK_TEMP,
    ATTR_FLOW_SENSOR,
    ATTR_HYBRID_OP_MODE,
    ATTR_INLET_WATER_R4T,
    ATTR_INV_FREQUENCY_2_RPS,
    ATTR_INV_FREQUENCY_RPS,
    ATTR_LEAVING_WATER_AFTER_BUH,
    R5T_DISCONNECTED_THRESHOLD,
    RPS_KW_FACTOR,
    WATER_DENSITY_KG_L,
    WATER_SPECIFIC_HEAT_KJ_KG_K,
)


def safe_float(v: Any) -> float | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    return None


DT_MIN_K = 1.5  # v1.19.9 #123/#127-Q3: below it the +/-0.3 K sensor error makes COP unreliable


def dt_supply_input(attrs: dict[str, Any]) -> tuple[str, float] | None:
    """The actual source key and temperature used for the water ΔT."""
    for key in ("Leaving water temp. before BUH (R1T)", "Leaving water temp.(R1T)", ATTR_LEAVING_WATER_AFTER_BUH):
        if (value := safe_float(attrs.get(key))) is not None:
            return key, value
    return None


def dt_signed_from_attrs(attrs: dict[str, Any]) -> float | None:
    """#570: supply minus return water (K), signed.

    Supply is R1T before the backup heater (compressor only); without it
    the water after the backup heater (BUH-only installs). Positive while
    the water is heated, negative while it is cooled (cooling mode, or a
    defrost that takes heat from the water). None below ``DT_MIN_K``.
    """
    supply = dt_supply_input(attrs)
    r4t = safe_float(attrs.get(ATTR_INLET_WATER_R4T))
    if supply is None or r4t is None:
        return None
    delta = supply[1] - r4t
    if abs(delta) < DT_MIN_K:
        return None
    return round(delta, 2)


def dt_from_attrs(attrs: dict[str, Any]) -> float | None:
    """The size of the water dT (K): ``abs(dt_signed_from_attrs)``.

    Callers want the heat moved in either mode (cooling reads positive
    too); :func:`flow_reversed` tells when the water is cooled while the
    unit heats (a defrost), so that heat is not booked as output.
    """
    d = dt_signed_from_attrs(attrs)
    return abs(d) if d is not None else None


def flow_reversed(attrs: dict[str, Any], mode: str) -> bool:
    """#570: the water is cooled in heating / DHW, or heated in cooling."""
    d = dt_signed_from_attrs(attrs)
    if d is None:
        return False
    return d < 0 if mode in ("heating", "dhw") else (d > 0 if mode == "cooling" else False)


def rps_from_attrs(attrs: dict[str, Any]) -> float | None:
    return safe_float(attrs.get(ATTR_INV_FREQUENCY_RPS))


def flow_from_attrs(attrs: dict[str, Any]) -> float | None:
    return safe_float(attrs.get(ATTR_FLOW_SENSOR))


def safe_bool(v: Any) -> bool:
    """Robust bool: True for True / "ON" / "TRUE" / "1" / "YES" / non-zero."""
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        return v.strip().upper() in ("ON", "TRUE", "1", "YES")
    if isinstance(v, (int, float)):
        return v != 0
    return False


def boiler_active_from_attrs(attrs: dict[str, Any]) -> bool:
    """True if the gas boiler is actively producing heat or DHW.

    Hybrid-only. Returns False when the attributes are absent (non-hybrid
    installations unaffected — no boiler, no impact).
    """
    return (
        safe_bool(attrs.get(ATTR_BOILER_OPERATION_DEMAND))
        or safe_bool(attrs.get(ATTR_BOILER_DHW_DEMAND))
    )


def bivalent_present_from_attrs(attrs: dict[str, Any]) -> bool:
    """#288: True when the source publishes 'Bivalent Operation'.

    The ESPAltherma register is commented out by default; a user only
    enables it on a bivalent install (HP + external boiler, C-02 != 0).
    Presence (any non-None value) is the opt-in: absent -> unchanged
    monovalent behaviour.
    """
    return attrs.get(ATTR_BIVALENT_OPERATION) is not None


def boiler_signals_trusted(obj: Any) -> bool:
    """#288: boiler demand signals count on hybrid OR bivalent installs.

    Only real booleans are accepted (bool(MagicMock()) is True); anything
    else is treated as False so ambiguous snapshots never suppress HP logic.
    """
    hyb = getattr(obj, "is_hybrid", False)
    biv = getattr(obj, "is_bivalent", False)
    return (hyb is True) or (biv is True)


def boiler_heat_active_from_attrs(attrs: dict[str, Any]) -> bool:
    """True iff boiler is producing HEAT (Boiler Operation Demand ON).

    M2 (v1.15.0): splits boiler co-fire tracking into heat vs DHW.
    'Boiler Operation Demand' is the heat side; 'Boiler DHW Demand' is
    the DHW side. boiler_active = OR(heat, dhw); this helper isolates heat.
    """
    return safe_bool(attrs.get(ATTR_BOILER_OPERATION_DEMAND))


def dhw_tank_temp_from_attrs(attrs: dict[str, Any]) -> float | None:
    """Return DHW tank temp, or None when the sensor reports a disconnected
    sentinel value (< -20 °C). Intergas boilers have their own DHW, so the
    Daikin R5T probe reports -40.7 °C on hybrid installs.
    """
    v = safe_float(attrs.get(ATTR_DHW_TANK_TEMP))
    if v is not None and v < R5T_DISCONNECTED_THRESHOLD:
        return None
    return v


_HYBRID_MODE_OPTIONS: tuple[str, ...] = (
    "H/P only", "Hybrid", "Boiler only",
)
_HYBRID_MODE_ALIASES: dict[str, str] = {
    "hp only": "H/P only",
    "h/p": "H/P only",
    "hp": "H/P only",
    "boiler": "Boiler only",
}


def hybrid_mode_from_attrs(attrs: dict[str, Any]) -> str:
    """Return normalized hybrid operating mode string.

    H3 (v1.15.0): normalizes case-insensitive + whitespace variants of
    the three valid modes. Returns 'unknown' for unrecognized values
    (so the sensor enum never shows garbage). Empty string when the
    attr is absent (non-hybrid).
    """
    v = attrs.get(ATTR_HYBRID_OP_MODE)
    if v is None:
        return ""
    s = str(v).strip()
    if not s:
        return ""
    for opt in _HYBRID_MODE_OPTIONS:
        if s.lower() == opt.lower():
            return opt
    alias = _HYBRID_MODE_ALIASES.get(s.lower())
    if alias is not None:
        return alias
    return "unknown"


def boiler_efficiency_cop_from_attrs(attrs: dict[str, Any]) -> float | None:
    """Gas boiler efficiency COP (BE COP). Info-only; never mixed with HP COP."""
    return safe_float(attrs.get(ATTR_BE_COP))


def secondary_rps_from_attrs(attrs: dict[str, Any]) -> float | None:
    """Hybrid EVLQ fallback: channel-2 rps (some installs report 0 on ch.1)."""
    return safe_float(attrs.get(ATTR_INV_FREQUENCY_2_RPS))


def _flow_dt_kw(flow_lmin: float, dt_k: float) -> float:
    """Q [kW] = flow[L/min] * rho[kg/L] * cp[kJ/kg/K] * dT[K] / 60."""
    return round(
        flow_lmin * WATER_DENSITY_KG_L
        * WATER_SPECIFIC_HEAT_KJ_KG_K * dt_k / 60.0,
        3,
    )


def compute_thermal_power_live(
    *,
    power_w: float | None,
    cop: float | None,
    flow_lmin: float | None,
    dt_k: float | None,
    rps: float | None,
    mode: str = "heating",
    reversed_flow: bool = False,
) -> tuple[float | None, str]:
    """FEAT-2 cascade: power*COP -> flow*dT -> rps_heuristic -> idle.

    #570: ``reversed_flow`` (a defrost cools the water): flow*dT is heat
    taken out, not output, so that step gives 0 (``reversed``).

    R486: DHW prefers flow_dt (R4T is physical cold side; user-configured
    COP is heating-biased and overestimates DHW thermal). All other modes
    keep the original order (power_cop first).

    Returns (thermal_kw, calculation_source).
    """
    if (mode == "dhw" and flow_lmin is not None and dt_k is not None
            and flow_lmin > 0 and dt_k > 0):
        return (0.0, "reversed") if reversed_flow else (_flow_dt_kw(flow_lmin, dt_k), "flow_dt")
    if power_w is not None and cop is not None and power_w > 0 and cop > 0:
        return round(power_w * cop / 1000.0, 3), "power_cop"
    if flow_lmin is not None and dt_k is not None and flow_lmin > 0 and dt_k > 0:
        return (0.0, "reversed") if reversed_flow else (_flow_dt_kw(flow_lmin, dt_k), "flow_dt")
    if rps is not None and rps > 0:
        # No absolute flow does not make an observed reversed direction
        # disappear. Do not book a positive speed-only heat estimate.
        return (0.0, "reversed") if reversed_flow else (round(rps * RPS_KW_FACTOR, 3), "rps_heuristic")
    return None, "idle"


# Live temperatures for the native efficiency card: label -> attribute key.
# First present label wins (v1 monolithic and v2 names via the compat view).
LIVE_TEMP_LABELS: dict[str, tuple[str, ...]] = {
    "lwt_c": ("Leaving water temp. before BUH (R1T)", ATTR_LEAVING_WATER_AFTER_BUH),
    "lwt_after_buh_c": (ATTR_LEAVING_WATER_AFTER_BUH,),
    "return_c": (ATTR_INLET_WATER_R4T,),
    "outdoor_c": ("Outdoor air temp.(R1T)", "R1T-Outdoor air temp."),
    "lw_setpoint_c": ("LW setpoint (main)",),
    "room_c": ("Indoor ambient temp. (R1T)",),
    "room_setpoint_c": ("RT setpoint",),
    "refrigerant_liquid_c": ("Refrig. Temp. liquid side (R3T)",),
}


def live_temps_from_view(view: dict[str, Any]) -> dict[str, float | None]:
    """Live water / air / room temperatures from a compat view (None = absent)."""
    out: dict[str, float | None] = {}
    for key, labels in LIVE_TEMP_LABELS.items():
        val: float | None = None
        for label in labels:
            val = safe_float(view.get(label))
            if val is None:
                txt = view.get(label)
                if isinstance(txt, str):
                    try:
                        val = float(txt)
                    except ValueError:
                        val = None
            if val is not None:
                break
        out[key] = val
    return out
